"""The job queue. Jobs are rows; workers lease them and keep renewing the lease."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models import ACTIVE_JOB, Job, JobLog, Model, Run, Worker, now

LEASE = timedelta(seconds=90)
ONLINE = timedelta(seconds=45)
MAX_ATTEMPTS = 3
MAX_LOG_LINE = 2000

LANES = {
    "train": "heavy",
    "evaluate": "light",
    "score": "light",
    "embed": "light",
    "predict": "light",
    "video": "light",
    "clip": "light",
    "track": "light",
    "video_run": "heavy",
    "import": "server",
    "export": "server",
    "frames": "server",
}
PRIORITY = {"predict": 10}


class LeaseLost(Exception):
    """The job was cancelled, finished, or given to another worker."""


def is_online(worker: Worker) -> bool:
    return worker.last_seen_at is not None and worker.last_seen_at > now() - ONLINE


def create(
    db: Session,
    kind: str,
    title: str,
    payload: dict[str, Any],
    *,
    project_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    worker_id: uuid.UUID | None = None,
) -> Job:
    job = Job(
        type=kind,
        lane=LANES[kind],
        title=title,
        payload=payload,
        project_id=project_id,
        created_by=user_id,
        target_worker_id=worker_id,
        priority=PRIORITY.get(kind, 0),
    )
    db.add(job)
    db.flush()
    return job


def claim(db: Session, lanes: list[str], worker: Worker | None = None) -> Job | None:
    """Lease the next job, skipping any another worker is taking right now."""
    query = (
        select(Job)
        .where(Job.status == "queued", Job.lane.in_(lanes))
        .order_by(Job.priority.desc(), Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if worker is not None:
        query = query.where(or_(Job.target_worker_id.is_(None), Job.target_worker_id == worker.id))
    job = db.scalar(query)
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    job.worker_id = worker.id if worker else None
    job.started_at = now()
    job.lease_expires_at = now() + LEASE
    job.progress, job.message = 0.0, ""
    db.commit()
    return job


def leased(db: Session, job_id: uuid.UUID, worker: Worker | None, attempt: int) -> Job:
    """Load a job for its current holder, locking it against the sweeper."""
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    holder = worker.id if worker else None
    if job is None or job.status != "running" or job.worker_id != holder or job.attempts != attempt:
        raise LeaseLost
    return job


def renew(job: Job, progress: float | None = None, message: str | None = None) -> None:
    job.lease_expires_at = now() + LEASE
    if progress is not None:
        job.progress = min(max(progress, 0.0), 1.0)
    if message is not None:
        job.message = message[:500]


def add_logs(db: Session, job: Job, lines: list[str]) -> None:
    # Postgres text cannot hold NUL characters.
    db.add_all(
        JobLog(job_id=job.id, line=line.replace("\x00", "")[:MAX_LOG_LINE]) for line in lines
    )


def finish(
    db: Session,
    job: Job,
    status: str,
    *,
    result: dict[str, Any] | None = None,
    error: str = "",
) -> None:
    job.status = status
    job.finished_at = now()
    job.lease_expires_at = None
    job.error = error.replace("\x00", "")[:4000]
    if result is not None:
        job.result = result
    if status == "succeeded":
        job.progress, job.message = 1.0, ""


def cancel(db: Session, job: Job) -> None:
    """Stop a queued job now, or ask the worker to stop a running one."""
    if job.status == "queued":
        finish(db, job, "cancelled")
    elif job.status == "running":
        job.cancel_requested = True
        job.message = "Stopping"


def retry(job: Job) -> None:
    job.status = "queued"
    job.attempts = 0
    job.cancel_requested = False
    job.error = job.message = ""
    job.progress = 0.0
    job.result = job.worker_id = job.started_at = job.finished_at = None
    job.lease_expires_at = None


def sweep(db: Session) -> int:
    """Recover jobs whose worker went silent. Returns how many were touched."""
    query = (
        select(Job)
        .where(Job.status == "running", Job.lease_expires_at < now())
        .with_for_update(skip_locked=True)
    )
    lost = list(db.scalars(query))
    for job in lost:
        if job.cancel_requested:
            finish(db, job, "cancelled")
        elif job.attempts >= MAX_ATTEMPTS:
            finish(db, job, "failed", error="The worker stopped responding several times.")
        else:
            add_logs(db, job, ["The worker stopped responding. Putting the job back in the queue."])
            job.status, job.worker_id, job.lease_expires_at = "queued", None, None
            job.message = "Waiting for a worker again"
    db.commit()
    return len(lost)


def release_worker(db: Session, worker: Worker) -> None:
    """Return everything a removed worker held to the shared queue."""
    db.execute(
        update(Job)
        .where(Job.worker_id == worker.id, Job.status == "running")
        .values(status="queued", worker_id=None, lease_expires_at=None)
    )
    db.execute(
        update(Job)
        .where(Job.target_worker_id == worker.id, Job.status.in_(ACTIVE_JOB))
        .values(target_worker_id=None)
    )


def is_busy_with_model(db: Session, model: Model) -> bool:
    query = select(Job.id).where(
        Job.status.in_(ACTIVE_JOB),
        or_(
            Job.payload["model_id"].astext == str(model.id),
            Job.payload["base_model_id"].astext == str(model.id),
        ),
    )
    return db.scalar(query.limit(1)) is not None


def run_for(db: Session, job: Job) -> Run | None:
    return db.scalar(select(Run).where(Run.job_id == job.id))
