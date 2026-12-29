"""Trained models: scores, predictions, downloads."""

from __future__ import annotations

import io
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from PIL import Image as Picture
from PIL import UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.api.common import get_image, get_or_404, get_project, pick
from app.api.images import usable_items
from app.api.jobs import job_out
from app.db import get_db
from app.models import Evaluation, Job, Model, Project, Snapshot, User, VideoRun
from app.security import annotator, developer, viewer
from app.services import audit, jobs, results, videos
from app.settings import get_settings

router = APIRouter(prefix="/api", tags=["models"])


class ModelChange(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    threshold: float | None = Field(None, ge=0.01, le=0.99)


class EvaluateBody(BaseModel):
    snapshot_id: uuid.UUID
    split: Literal["train", "val", "test"] = "test"


def model_out(model: Model) -> dict[str, Any]:
    fields = (
        "id", "project_id", "name", "task", "architecture", "classes", "size_bytes",
        "threshold", "created_at",
    )  # fmt: skip
    return pick(model, *fields)


def _scores(db: Session, model_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    rows = db.execute(
        select(Evaluation, Snapshot.number)
        .join(Snapshot, Snapshot.id == Evaluation.snapshot_id)
        .where(Evaluation.model_id.in_(model_ids))
        .order_by(Snapshot.number.desc())
    )
    out: dict[uuid.UUID, list[dict[str, Any]]] = {i: [] for i in model_ids}
    for e, number in rows:
        summary = {k: e.metrics.get(k) for k in ("primary", "primary_name", "images")}
        out[e.model_id].append(
            {**pick(e, "id", "snapshot_id", "split", "created_at"), "version": number, **summary}
        )
    return out


@router.get("/models")
def list_models(
    project_id: uuid.UUID | None = None, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> list[dict[str, Any]]:
    query = select(Model, Project.name).join(Project, Project.id == Model.project_id)
    if project_id:
        query = query.where(Model.project_id == project_id)
    rows = db.execute(query.order_by(Model.created_at.desc())).all()
    scores = _scores(db, [m.id for m, _name in rows])
    return [{**model_out(m), "project": name, "scores": scores[m.id]} for m, name in rows]


@router.get("/models/{model_id}")
def read_model(
    model_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    model = get_or_404(db, Model, model_id, "Model")
    return {
        **model_out(model),
        "project": get_project(db, model.project_id).name,
        "scores": _scores(db, [model.id])[model.id],
    }


@router.patch("/models/{model_id}")
def change_model(
    model_id: uuid.UUID,
    body: ModelChange,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, Any]:
    model = get_or_404(db, Model, model_id, "Model")
    if body.name is not None:
        model.name = body.name.strip() or model.name
    if body.threshold is not None:
        model.threshold = body.threshold
    db.commit()
    return model_out(model)


@router.delete("/models/{model_id}", status_code=204)
def delete_model(
    model_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(developer)
) -> None:
    model = get_or_404(db, Model, model_id, "Model")
    if jobs.is_busy_with_model(db, model):
        raise HTTPException(409, "A running job uses this model. Stop it first.")
    keys = [model.onnx_key, model.weights_key]
    for run in db.scalars(select(VideoRun).where(VideoRun.model_id == model.id)):
        keys += [videos.run_key(run, name) for name in videos.RUN_FILES]
    audit.record(db, user, "model.delete", model.name)
    db.delete(model)
    db.commit()
    storage.delete_keys(keys)


@router.get("/models/{model_id}/download/{kind}")
def download_model(
    model_id: uuid.UUID,
    kind: Literal["onnx", "pt"],
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> StreamingResponse:
    model = get_or_404(db, Model, model_id, "Model")
    key = model.onnx_key if kind == "onnx" else model.weights_key
    name = f"{model.name}.{kind}"
    db.close()
    return storage.stream(request, key, "application/octet-stream", download_as=name)


# ------------------------------------------------------------ scoring


@router.get("/evaluations/{evaluation_id}")
def read_evaluation(
    evaluation_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    row = get_or_404(db, Evaluation, evaluation_id, "Score")
    fields = (
        "id",
        "project_id",
        "model_id",
        "snapshot_id",
        "split",
        "metrics",
        "mistakes",
        "created_at",
    )
    return pick(row, *fields)


@router.post("/models/{model_id}/evaluate", status_code=202)
def evaluate_model(
    model_id: uuid.UUID,
    body: EvaluateBody,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    model = get_or_404(db, Model, model_id, "Model")
    snapshot = get_or_404(db, Snapshot, body.snapshot_id, "Version")
    if snapshot.project_id != model.project_id:
        raise HTTPException(404, "Version not found.")
    job = results.queue_evaluation(db, model.project_id, model, snapshot, body.split, user.id)
    db.commit()
    return job_out(job)


# ------------------------------------------------------------ predicting


def _predict_job(db: Session, model: Model, user: User, payload: dict[str, Any]) -> dict[str, Any]:
    payload = {"model_id": str(model.id), **payload}
    title = f"Predict with {model.name}"
    job = jobs.create(db, "predict", title, payload, project_id=model.project_id, user_id=user.id)
    db.commit()
    return job_out(job)


@router.post("/models/{model_id}/predict", status_code=202)
def predict_upload(
    model_id: uuid.UUID,
    file: UploadFile,
    db: Session = Depends(get_db),
    user: User = Depends(annotator),
) -> dict[str, Any]:
    """Try a model on a picture that is not part of the project."""
    model = get_or_404(db, Model, model_id, "Model")
    limit = get_settings().max_image_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Images can be at most {get_settings().max_image_mb} MB.")
    try:
        with Picture.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as picture:
            picture.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise HTTPException(422, "Use a JPEG, PNG or WebP image.") from exc
    key = f"projects/{model.project_id}/predict/{uuid.uuid4()}"
    storage.put_bytes(key, data)
    return _predict_job(db, model, user, {"key": key})


@router.post("/images/{image_id}/suggest", status_code=202)
def suggest(
    image_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(annotator)
) -> dict[str, Any]:
    """Ask the project's newest model to label an image."""
    image = get_image(db, image_id)
    model = db.scalar(
        select(Model)
        .where(Model.project_id == image.project_id)
        .order_by(Model.created_at.desc())
        .limit(1)
    )
    if model is None:
        raise HTTPException(409, "Train a model first. It can then suggest labels.")
    return _predict_job(db, model, user, {"image_id": str(image.id)})


@router.get("/predictions/{job_id}")
def read_prediction(
    job_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(annotator)
) -> dict[str, Any]:
    job = get_or_404(db, Job, job_id, "Prediction")
    if job.type != "predict" or job.project_id is None:
        raise HTTPException(404, "Prediction not found.")
    out: dict[str, Any] = {"status": job.status, "error": job.error, "items": []}
    model = db.get(Model, uuid.UUID(job.payload["model_id"]))
    if job.status == "succeeded" and job.result and model:
        names = {c["id"]: c["name"] for c in model.classes}
        items = [i for i in job.result["items"] if i["score"] >= model.threshold]
        if "image_id" in job.payload:
            items = usable_items(get_project(db, job.project_id), model, items)
        out["items"] = [{**i, "class_name": names.get(i["class_id"], "?")} for i in items]
        out |= {"width": job.result["width"], "height": job.result["height"], "model": model.name}
    return out
