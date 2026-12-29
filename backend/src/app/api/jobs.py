"""Background jobs: what is running, what went wrong, stop and retry."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import get_or_404, pick
from app.db import get_db
from app.models import Job, JobLog, User, Worker
from app.security import developer, viewer
from app.services import jobs

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def job_out(job: Job) -> dict[str, Any]:
    fields = (
        "id", "type", "title", "status", "progress", "message", "error", "result", "project_id",
        "cancel_requested", "attempts", "created_at", "started_at", "finished_at",
    )  # fmt: skip
    return pick(job, *fields)


@router.get("")
def list_jobs(
    project_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> list[dict[str, Any]]:
    query = select(Job, Worker.name).outerjoin(Worker, Worker.id == Job.worker_id)
    if project_id:
        query = query.where(Job.project_id == project_id)
    if status:
        query = query.where(Job.status.in_(status.split(",")))
    query = query.where(Job.type != "predict").order_by(Job.created_at.desc())
    rows = db.execute(query.limit(min(max(limit, 1), 200)))
    return [{**job_out(job), "worker": worker} for job, worker in rows]


@router.get("/{job_id}")
def read_job(
    job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    job = get_or_404(db, Job, job_id, "Job")
    worker = db.get(Worker, job.worker_id) if job.worker_id else None
    return {**job_out(job), "worker": worker.name if worker else None}


@router.get("/{job_id}/logs")
def read_logs(
    job_id: uuid.UUID, after: int = 0, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> list[dict[str, Any]]:
    query = select(JobLog).where(JobLog.job_id == job_id, JobLog.id > after)
    return [
        pick(line, "id", "at", "line") for line in db.scalars(query.order_by(JobLog.id).limit(1000))
    ]


@router.post("/{job_id}/cancel")
def cancel_job(
    job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(developer)
) -> dict[str, Any]:
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(404, "Job not found.")
    jobs.cancel(db, job)
    db.commit()
    return job_out(job)


@router.post("/{job_id}/retry")
def retry_job(
    job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(developer)
) -> dict[str, Any]:
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(404, "Job not found.")
    if job.status not in ("failed", "cancelled"):
        raise HTTPException(409, "Only failed or stopped jobs can be retried.")
    if run := jobs.run_for(db, job):
        run.history = []
    jobs.retry(job)
    db.commit()
    return job_out(job)
