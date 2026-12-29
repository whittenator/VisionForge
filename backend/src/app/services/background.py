"""Work the API process does itself: imports, exports and housekeeping."""

from __future__ import annotations

import tempfile
import threading
import uuid
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import delete, select

from app import security, storage
from app.db import SessionLocal
from app.models import Clip, Job, Project, Snapshot, now
from app.services import archives, jobs, videos
from app.services.archives import ArchiveError

log = structlog.get_logger()
POLL_SECONDS = 2
SWEEP_SECONDS = 15
RENEW_SECONDS = 20
KEEP_FILES = timedelta(days=7)
KEEP_JOBS = timedelta(days=30)
SHORT_LIVED = ("import", "score", "embed", "evaluate", "video", "clip", "track", "frames")


class Cancelled(Exception):
    pass


class _Lease:
    """Keeps a server job's lease alive and reports progress."""

    def __init__(self, job: Job) -> None:
        self.job_id, self.attempt = job.id, job.attempts
        self.cancelled = threading.Event()
        self._done = threading.Event()
        self._state: tuple[float, str] = (0.0, "")
        self._thread = threading.Thread(target=self._renew, daemon=True)

    def _push(self) -> None:
        with SessionLocal() as db:
            try:
                job = jobs.leased(db, self.job_id, None, self.attempt)
            except jobs.LeaseLost:
                self.cancelled.set()
                return
            jobs.renew(job, *self._state)
            if job.cancel_requested:
                self.cancelled.set()
            db.commit()

    def _renew(self) -> None:
        elapsed = 0
        while not self._done.wait(1):
            elapsed += 1
            if elapsed % 2 == 0:
                try:
                    self._push()
                except Exception:
                    log.exception("lease renewal failed", job_id=str(self.job_id))

    def progress(self, fraction: float, message: str) -> None:
        self._state = (fraction, message)
        if self.cancelled.is_set():
            raise Cancelled

    def __enter__(self) -> _Lease:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._done.set()
        self._thread.join()


def _work(job_id: uuid.UUID, lease: _Lease) -> dict[str, Any]:
    with SessionLocal() as db:
        job = db.get_one(Job, job_id)
        project = db.get(Project, job.project_id)
        if project is None:
            raise ArchiveError("The project was deleted.")
        if job.type == "import":
            with tempfile.TemporaryFile() as file:
                storage.copy_to(job.payload["key"], file)
                result = archives.import_zip(db, project, file, job.created_by, lease.progress)
            storage.delete_keys([job.payload["key"]])
            return result
        if job.type == "frames":
            clip = db.get(Clip, uuid.UUID(job.payload["clip_id"]))
            if clip is None:
                raise ArchiveError("The section was deleted.")
            every, labeled = job.payload["every"], job.payload["labeled"]
            return videos.use_frames(db, clip, every, labeled, job.created_by, lease.progress)
        snapshot_id = job.payload.get("snapshot_id")
        snapshot = db.get(Snapshot, uuid.UUID(snapshot_id)) if snapshot_id else None
        key = f"projects/{project.id}/exports/{job.id}.zip"
        return archives.export(db, project, job.payload["format"], snapshot, key, lease.progress)


def run_one() -> bool:
    """Run the next server job, if there is one."""
    with SessionLocal() as db:
        job = jobs.claim(db, ["server"])
        if job is None:
            return False
        lease = _Lease(job)
    status, result, error = "succeeded", None, ""
    with lease:
        try:
            result = _work(job.id, lease)
        except Cancelled:
            status = "cancelled"
        except ArchiveError as exc:
            status, error = "failed", str(exc)
        except Exception as exc:
            log.exception("server job failed", job_id=str(job.id))
            status, error = "failed", f"{type(exc).__name__}: {exc}"
    with SessionLocal() as db:
        try:
            held = jobs.leased(db, job.id, None, lease.attempt)
        except jobs.LeaseLost:
            return True
        jobs.finish(db, held, status, result=result, error=error)
        db.commit()
    return True


def housekeeping() -> None:
    with SessionLocal() as db:
        jobs.sweep(db)
        security.purge_expired(db, now())
        old = list(
            db.scalars(
                select(Job).where(
                    Job.type.in_(("export", "predict")), Job.finished_at < now() - KEEP_FILES
                )
            )
        )
        for job in old:
            if job.type == "export" and job.result:
                storage.delete_keys([job.result["key"]])
            if job.type == "predict" and "key" in job.payload:
                storage.delete_keys([job.payload["key"]])
            db.delete(job)
        # Finished imports, scoring and video jobs carry no history worth keeping for long.
        db.execute(
            delete(Job).where(
                Job.type.in_(SHORT_LIVED),
                Job.finished_at < now() - KEEP_JOBS,
            )
        )
        db.commit()


class Background:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._threads = [
            threading.Thread(target=self._loop, args=(run_one, POLL_SECONDS), daemon=True),
            threading.Thread(target=self._loop, args=(housekeeping, SWEEP_SECONDS), daemon=True),
        ]

    def _loop(self, action: Any, pause: int) -> None:
        while not self._stop.is_set():
            try:
                again = action()
            except Exception:
                log.exception("background task failed", task=action.__name__)
                again = False
            if not again:
                self._stop.wait(pause)

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=10)
