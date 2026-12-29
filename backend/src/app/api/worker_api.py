"""What workers call. Each request carries the worker's own token.

A worker can only reach the data of jobs it currently holds.
"""

from __future__ import annotations

import tempfile
import uuid
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.api.common import get_or_404
from app.db import get_db
from app.models import Clip, Image, Job, Model, Snapshot, Video, Worker, now
from app.security import current_worker
from app.services import jobs, results, rounds, snapshots, videos
from app.settings import VERSION

log = structlog.get_logger()
router = APIRouter(prefix="/api/worker", tags=["worker protocol"])
MAX_UPLOAD = 8 * 1024**3


class Heartbeat(BaseModel):
    version: str = Field(max_length=32)
    hardware: dict[str, Any] = Field(default_factory=dict)
    telemetry: dict[str, Any] = Field(default_factory=dict)


class Claim(BaseModel):
    lanes: list[Literal["heavy", "light"]] = Field(min_length=1)


class Update(BaseModel):
    progress: float | None = None
    message: str | None = None
    logs: list[str] = Field(default_factory=list, max_length=500)
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=100)


class Predictions(BaseModel):
    rows: list[dict[str, Any]] = Field(max_length=500)


class Finish(BaseModel):
    status: Literal["succeeded", "failed", "cancelled"]
    result: dict[str, Any] = Field(default_factory=dict)
    error: str = ""


def held_job(
    job_id: uuid.UUID,
    x_attempt: int = Header(),
    db: Session = Depends(get_db),
    worker: Worker = Depends(current_worker),
) -> Job:
    try:
        return jobs.leased(db, job_id, worker, x_attempt)
    except jobs.LeaseLost as exc:
        raise HTTPException(410, "This job is no longer assigned to this worker.") from exc


@router.post("/heartbeat")
def heartbeat(
    body: Heartbeat, db: Session = Depends(get_db), worker: Worker = Depends(current_worker)
) -> dict[str, Any]:
    worker.version, worker.hardware, worker.telemetry = body.version, body.hardware, body.telemetry
    worker.last_seen_at = now()
    db.commit()
    return {"enabled": worker.enabled, "server_version": VERSION}


@router.post("/claim")
def claim(
    body: Claim,
    db: Session = Depends(get_db),
    worker: Worker = Depends(current_worker),
) -> Any:
    if not worker.enabled:
        return Response(status_code=204)
    if worker.version.split(".")[:2] != VERSION.split(".")[:2]:
        raise HTTPException(426, f"This worker is out of date. The server runs version {VERSION}.")
    job = jobs.claim(db, list(body.lanes), worker)
    if job is None:
        return Response(status_code=204)
    return {
        "id": job.id,
        "type": job.type,
        "attempt": job.attempts,
        "payload": _describe(db, job),
    }


def _describe(db: Session, job: Job) -> dict[str, Any]:
    """Everything a worker needs to start, looked up when the job is handed out."""
    payload = dict(job.payload)
    if model_id := payload.get("model_id") or payload.get("base_model_id"):
        model = db.get(Model, uuid.UUID(model_id))
        if model:
            payload["model"] = {
                "id": str(model.id),
                "task": model.task,
                "architecture": model.architecture,
                "classes": model.classes,
                "threshold": model.threshold,
            }
    if job.type in ("score", "embed") and job.project_id:
        target = uuid.UUID(model_id) if model_id else None
        payload["image_ids"] = [str(i) for i in rounds.to_score(db, job.project_id, target)]
    videos.describe(db, job, payload)
    return payload


@router.post("/jobs/{job_id}/update")
def update(
    body: Update, db: Session = Depends(get_db), job: Job = Depends(held_job)
) -> dict[str, bool]:
    jobs.renew(job, body.progress, body.message)
    jobs.add_logs(db, job, body.logs)
    if body.history and (run := jobs.run_for(db, job)):
        merged = {h["epoch"]: h for h in [*run.history, *body.history]}
        run.history = [merged[e] for e in sorted(merged)]
    db.commit()
    return {"cancel": job.cancel_requested}


@router.get("/jobs/{job_id}/dataset")
def dataset(
    request: Request, db: Session = Depends(get_db), job: Job = Depends(held_job)
) -> dict[str, Any]:
    if "snapshot_id" not in job.payload:
        raise HTTPException(404, "This job has no dataset.")
    snapshot = get_or_404(db, Snapshot, uuid.UUID(job.payload["snapshot_id"]), "Version")
    return snapshots.load_manifest(snapshot)


@router.get("/jobs/{job_id}/images/{image_id}")
def image(
    image_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    job: Job = Depends(held_job),
) -> StreamingResponse:
    row = get_or_404(db, Image, image_id, "Image")
    if row.project_id != job.project_id:
        raise HTTPException(404, "Image not found.")
    key, mime = row.storage_key, row.mime_type
    db.close()
    return storage.stream(request, key, mime)


@router.get("/jobs/{job_id}/video/{part}")
def video_part(
    part: int, request: Request, db: Session = Depends(get_db), job: Job = Depends(held_job)
) -> StreamingResponse:
    """One part of the job's video. Each can be fetched again on its own."""
    if "video_id" not in job.payload:
        raise HTTPException(404, "This job has no video.")
    video = get_or_404(db, Video, uuid.UUID(job.payload["video_id"]), "Video")
    key = videos.part_key(video, part)
    db.close()
    return storage.stream(request, key, "application/octet-stream")


@router.get("/jobs/{job_id}/frames/{number}")
def frame(
    number: int, request: Request, db: Session = Depends(get_db), job: Job = Depends(held_job)
) -> StreamingResponse:
    if "clip_id" not in job.payload:
        raise HTTPException(404, "This job has no frames.")
    clip = get_or_404(db, Clip, uuid.UUID(job.payload["clip_id"]), "Section")
    key = videos.frame_key(clip, number)
    db.close()
    return storage.stream(request, key, "image/jpeg")


@router.get("/jobs/{job_id}/input")
def job_input(
    request: Request, db: Session = Depends(get_db), job: Job = Depends(held_job)
) -> StreamingResponse:
    key = job.payload.get("key")
    if not key:
        raise HTTPException(404, "This job has no input file.")
    db.close()
    return storage.stream(request, key, "application/octet-stream")


@router.get("/jobs/{job_id}/model/{kind}")
def model_file(
    kind: Literal["onnx", "pt"],
    request: Request,
    db: Session = Depends(get_db),
    job: Job = Depends(held_job),
) -> StreamingResponse:
    model_id = job.payload.get("model_id") or job.payload.get("base_model_id")
    if not model_id:
        raise HTTPException(404, "This job uses no model.")
    model = get_or_404(db, Model, uuid.UUID(model_id), "Model")
    key = model.onnx_key if kind == "onnx" else model.weights_key
    db.close()
    return storage.stream(request, key, "application/octet-stream")


@router.put("/jobs/{job_id}/files/{name}", status_code=204)
async def upload(
    job_id: uuid.UUID,
    name: str,
    request: Request,
    x_attempt: int = Header(),
    authorization: str = Header(""),
    db: Session = Depends(get_db),
) -> None:
    def key_for_holder() -> str:
        job = held_job(job_id, x_attempt, db, current_worker(authorization, db))
        if job.type == "train" and name in results.MODEL_FILES:
            key: str | None = results.model_key(job, name)
        else:
            key = videos.output_key(db, job, name)
        if key is None:
            raise HTTPException(409, "This job does not produce this file.")
        db.rollback()  # release the row lock while the file arrives
        return key

    key = await run_in_threadpool(key_for_holder)
    size = 0
    with tempfile.TemporaryFile() as file:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_UPLOAD:
                raise HTTPException(413, "The file is too large.")
            await run_in_threadpool(file.write, chunk)
        await run_in_threadpool(storage.put_file, key, file)


@router.post("/jobs/{job_id}/predictions", status_code=204)
def predictions(
    body: Predictions, db: Session = Depends(get_db), job: Job = Depends(held_job)
) -> None:
    results.save_predictions(db, job, body.rows)
    jobs.renew(job)
    db.commit()


@router.post("/jobs/{job_id}/finish", status_code=204)
def finish(
    body: Finish,
    db: Session = Depends(get_db),
    job: Job = Depends(held_job),
    worker: Worker = Depends(current_worker),
) -> None:
    job_id, attempt = job.id, job.attempts
    if body.status == "succeeded":
        try:
            kept = results.apply(db, job, body.result)
            jobs.finish(db, job, "succeeded", result=kept)
            db.commit()
            return
        except Exception as exc:
            db.rollback()
            log.exception("could not save a job's result", job_id=str(job_id))
            job = jobs.leased(db, job_id, worker, attempt)
            reason = (
                str(exc) if isinstance(exc, results.BadResult) else f"{type(exc).__name__}: {exc}"
            )
            jobs.finish(db, job, "failed", error=f"The result could not be saved. {reason}")
    else:
        jobs.finish(db, job, body.status, error=body.error)
    prefix = results.model_key(job, "") if job.type == "train" else ""
    db.commit()
    if prefix:
        storage.delete_prefix(prefix)


def ensure_local_worker(db: Session, token_hash: str) -> None:
    worker = db.scalar(select(Worker).where(Worker.is_local))
    if worker is None:
        db.add(Worker(name="This server", token_hash=token_hash, is_local=True))
    else:
        worker.token_hash = token_hash
