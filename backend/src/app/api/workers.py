"""Managing the machines that train and run models."""

from __future__ import annotations

import base64
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import security
from app.api.common import get_or_404, pick
from app.db import get_db
from app.models import Job, User, Worker
from app.security import admin, viewer
from app.services import audit, jobs
from app.settings import get_settings

log = structlog.get_logger()
router = APIRouter(prefix="/api/workers", tags=["workers"])
INSTALLER = Path(__file__).resolve().parent.parent / "install-worker.sh"
GPU = Literal["cuda", "rocm", "cpu"]


class NewWorker(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    gpu: GPU = "cuda"


class WorkerChange(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    enabled: bool | None = None


def worker_out(db: Session, worker: Worker) -> dict[str, Any]:
    running = db.scalars(
        select(Job.title).where(Job.worker_id == worker.id, Job.status == "running")
    )
    return {
        **pick(worker, "id", "name", "is_local", "enabled", "version", "hardware", "telemetry"),
        "last_seen_at": worker.last_seen_at,
        "online": jobs.is_online(worker),
        "jobs": list(running),
    }


def install_command(token: str, gpu: str) -> str:
    s = get_settings()
    url = s.public_url.rstrip("/")
    get, extra = "curl -fsSL", ""
    if certificate := _private_certificate(s.ca_url):
        # The command carries the certificate, so the machine needs no setup to trust it.
        encoded = base64.b64encode(certificate).decode()
        get = (
            f"echo {encoded} | base64 -d > visionforge-ca.pem && {get} --cacert visionforge-ca.pem"
        )
        extra = " VF_CA_FILE=visionforge-ca.pem"
    return (
        f"{get} {url}/api/workers/install.sh | "
        f"VF_URL={url} VF_TOKEN={token} VF_GPU={gpu} VF_IMAGE={s.worker_image}{extra} bash"
    )


def _private_certificate(url: str) -> bytes | None:
    if not url:
        return None
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return bytes(response.read())
    except urllib.error.HTTPError:
        return None  # the site has a public certificate
    except OSError as exc:
        log.warning("cannot read the private certificate", error=str(exc))
        return None


def _check_name(db: Session, name: str, worker: Worker | None = None) -> str:
    name = name.strip()
    clash = db.scalar(select(Worker).where(Worker.name == name))
    if not name or (clash and clash is not worker):
        raise HTTPException(
            409, f"There is already a worker called {name}." if name else "Enter a name."
        )
    return name


@router.get("/install.sh", response_class=PlainTextResponse)
def installer() -> str:
    """The install script. Contains no secrets, so it needs no sign-in."""
    return INSTALLER.read_text()


@router.get("")
def list_workers(db: Session = Depends(get_db), _: User = Depends(viewer)) -> list[dict[str, Any]]:
    query = select(Worker).order_by(Worker.is_local.desc(), Worker.name)
    return [worker_out(db, w) for w in db.scalars(query)]


@router.post("", status_code=201)
def add_worker(
    body: NewWorker, db: Session = Depends(get_db), user: User = Depends(admin)
) -> dict[str, Any]:
    token = security.new_token()
    worker = Worker(name=_check_name(db, body.name), token_hash=security.hash_token(token))
    db.add(worker)
    audit.record(db, user, "worker.add", worker.name)
    db.commit()
    return {**worker_out(db, worker), "command": install_command(token, body.gpu)}


@router.patch("/{worker_id}")
def change_worker(
    worker_id: uuid.UUID,
    body: WorkerChange,
    db: Session = Depends(get_db),
    user: User = Depends(admin),
) -> dict[str, Any]:
    worker = get_or_404(db, Worker, worker_id, "Worker")
    if body.name is not None:
        worker.name = _check_name(db, body.name, worker)
    if body.enabled is not None and body.enabled != worker.enabled:
        worker.enabled = body.enabled
        audit.record(db, user, "worker.enable" if body.enabled else "worker.disable", worker.name)
    db.commit()
    return worker_out(db, worker)


@router.post("/{worker_id}/new-token")
def new_token(
    worker_id: uuid.UUID,
    gpu: GPU = "cuda",
    db: Session = Depends(get_db),
    user: User = Depends(admin),
) -> dict[str, str]:
    """Replace a worker's token. The old one stops working at once."""
    worker = get_or_404(db, Worker, worker_id, "Worker")
    if worker.is_local:
        raise HTTPException(409, "The built-in worker's token is set in the server's .env file.")
    token = security.new_token()
    worker.token_hash = security.hash_token(token)
    audit.record(db, user, "worker.new_token", worker.name)
    db.commit()
    return {"command": install_command(token, gpu)}


@router.delete("/{worker_id}", status_code=204)
def remove_worker(
    worker_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(admin)
) -> None:
    worker = get_or_404(db, Worker, worker_id, "Worker")
    if worker.is_local:
        raise HTTPException(409, "The built-in worker can be switched off, but not removed.")
    jobs.release_worker(db, worker)
    audit.record(db, user, "worker.remove", worker.name)
    db.delete(worker)
    db.commit()
