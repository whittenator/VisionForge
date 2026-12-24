"""Health checks, system status, alerts and metrics."""

from __future__ import annotations

import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import storage
from app.db import get_db
from app.models import Job, SystemState, User, Worker, now
from app.security import admin
from app.services import jobs
from app.settings import VERSION

router = APIRouter(tags=["system"])
DISK_WARNING = 0.85
BACKUP_AGE = timedelta(days=7)

_jobs = Gauge("vf_jobs", "Jobs by status", ["status"])
_failed = Gauge("vf_jobs_failed_last_hour", "Jobs that failed in the last hour")
_workers = Gauge("vf_worker_online", "1 if the worker is online", ["worker"])
_disk = Gauge("vf_disk_used_ratio", "Used share of the server's disk")
_backup = Gauge("vf_last_backup_timestamp_seconds", "When the last backup finished")


@router.get("/api/health")
def health() -> dict[str, str]:
    """The process is up."""
    return {"status": "ok", "version": VERSION}


@router.get("/api/ready")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    """The database and storage answer too."""
    try:
        db.execute(text("SELECT 1"))
        storage.ensure_bucket()
    except Exception as exc:
        raise HTTPException(503, "The database or storage is not available.") from exc
    return {"status": "ok"}


def _disk_used() -> float:
    usage = shutil.disk_usage(tempfile.gettempdir())
    return usage.used / (usage.used + usage.free)


def _last_backup(db: Session) -> datetime | None:
    row = db.get(SystemState, "last_backup")
    return datetime.fromtimestamp(float(row.value), UTC) if row else None


def _failed_since(db: Session, age: timedelta) -> int:
    query = select(func.count()).where(Job.status == "failed", Job.finished_at > now() - age)
    return db.scalar(query) or 0


@router.get("/api/system")
def system(db: Session = Depends(get_db), _: User = Depends(admin)) -> dict[str, Any]:
    workers = list(db.scalars(select(Worker)))
    failed = _failed_since(db, timedelta(days=1))
    disk, backup = _disk_used(), _last_backup(db)
    queued = db.scalar(select(func.count()).where(Job.status == "queued")) or 0
    try:
        storage.ensure_bucket()
        storage_ok = True
    except Exception:
        storage_ok = False
    alerts = [
        f"Worker {w.name} is offline." for w in workers if w.enabled and not jobs.is_online(w)
    ]
    if not storage_ok:
        alerts.append("File storage is not available.")
    if failed:
        alerts.append(f"{failed} job{'s' if failed != 1 else ''} failed in the last 24 hours.")
    if disk > DISK_WARNING:
        alerts.append(f"The disk is {disk:.0%} full.")
    if backup is None:
        alerts.append("There is no backup yet. Run ./scripts/backup.sh on the server.")
    elif backup < now() - BACKUP_AGE:
        alerts.append("The last backup is more than a week old.")
    return {
        "version": VERSION,
        "storage_ok": storage_ok,
        "disk_used": round(disk, 3),
        "last_backup": backup,
        "queued_jobs": queued,
        "workers_online": sum(jobs.is_online(w) for w in workers),
        "workers_total": len(workers),
        "alerts": alerts,
    }


@router.get("/metrics", include_in_schema=False)
def metrics(db: Session = Depends(get_db)) -> Response:
    """For Prometheus on the internal network. The web server does not expose it."""
    counts = dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    for status in ("queued", "running", "succeeded", "failed", "cancelled"):
        _jobs.labels(status).set(counts.get(status, 0))
    _failed.set(_failed_since(db, timedelta(hours=1)))
    _workers.clear()
    for worker in db.scalars(select(Worker).where(Worker.enabled)):
        _workers.labels(worker.name).set(jobs.is_online(worker))
    _disk.set(_disk_used())
    if backup := _last_backup(db):
        _backup.set(backup.timestamp())
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
