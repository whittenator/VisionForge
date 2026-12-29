"""Saving what a worker produced. Runs in the same transaction that ends the job."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import storage
from app.models import Evaluation, Image, Job, Model, Prediction, Project, Round, Snapshot, now
from app.services import jobs, rounds, snapshots, videos

MODEL_FILES = ("model.onnx", "model.pt")


class BadResult(ValueError):
    """The worker reported success without delivering the result."""


def model_key(job: Job, name: str) -> str:
    return f"projects/{job.project_id}/models/{job.id}/{name}"


def _save_evaluation(
    db: Session,
    job: Job,
    model_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    split: str,
    report: dict[str, Any],
) -> None:
    if not report or not report.get("metrics", {}).get("images"):
        raise BadResult("The model was not scored on any images.")
    values = {
        "id": uuid.uuid4(),
        "project_id": job.project_id,
        "model_id": model_id,
        "snapshot_id": snapshot_id,
        "split": split,
        "metrics": report["metrics"],
        "mistakes": report.get("mistakes", []),
        "created_at": now(),
    }
    query = insert(Evaluation).values(**values)
    db.execute(
        query.on_conflict_do_update(
            index_elements=["model_id", "snapshot_id", "split"],
            set_={k: values[k] for k in ("metrics", "mistakes", "created_at")},
        )
    )


def queue_evaluation(
    db: Session,
    project_id: uuid.UUID,
    model: Model,
    snapshot: Snapshot,
    split: str = "test",
    user_id: uuid.UUID | None = None,
) -> Job:
    return jobs.create(
        db,
        "evaluate",
        f"Score {model.name} on version {snapshot.number}",
        {"model_id": str(model.id), "snapshot_id": str(snapshot.id), "split": split},
        project_id=project_id,
        user_id=user_id,
    )


def _finish_training(db: Session, job: Job, result: dict[str, Any]) -> dict[str, Any]:
    run = jobs.run_for(db, job)
    if run is None:
        raise BadResult("The training run no longer exists.")
    prefix = model_key(job, "")
    stored = dict(storage.list_objects(prefix))
    keys = [model_key(job, name) for name in MODEL_FILES]
    if missing := [k for k in keys if not stored.get(k)]:
        raise BadResult(f"Training ended without a model file ({missing[0].rsplit('/', 1)[-1]}).")
    snapshot = db.get(Snapshot, run.snapshot_id)
    project = db.get(Project, run.project_id)
    if snapshot is None or project is None:
        raise BadResult("The training data no longer exists.")
    model = Model(
        project_id=run.project_id,
        name=run.name,
        task=project.task,
        architecture=result["architecture"],
        classes=snapshots.load_manifest(snapshot)["classes"],
        onnx_key=keys[0],
        weights_key=keys[1],
        size_bytes=stored[keys[0]],
        threshold=result["report"]["metrics"].get("threshold", 0.5),
    )
    db.add(model)
    db.flush()
    run.model_id = model.id
    _save_evaluation(db, job, model.id, snapshot.id, "test", result["report"])
    if run.base_model_id and (base := db.get(Model, run.base_model_id)):
        # Score the old model on the same test images, so the two can be compared.
        queue_evaluation(db, run.project_id, base, snapshot)
    return {"model_id": str(model.id)}


def _finish_round(db: Session, job: Job) -> dict[str, Any]:
    learning_round = db.get(Round, uuid.UUID(job.payload["round_id"]))
    if learning_round is None:
        raise BadResult("The round no longer exists.")
    return {"images": rounds.select_images(db, learning_round)}


def apply(db: Session, job: Job, result: dict[str, Any]) -> dict[str, Any]:
    """Store a finished job's output and return what to keep on the job itself."""
    if job.type == "train":
        return _finish_training(db, job, result)
    if job.type == "evaluate":
        payload = job.payload
        model_id, snapshot_id = uuid.UUID(payload["model_id"]), uuid.UUID(payload["snapshot_id"])
        _save_evaluation(db, job, model_id, snapshot_id, payload["split"], result["report"])
        return {}
    if job.type in ("score", "embed"):
        return _finish_round(db, job)
    if job.type == "predict":
        return {"items": result["items"], "width": result["width"], "height": result["height"]}
    if job.type in ("video", "clip", "track", "video_run"):
        try:
            return videos.apply(db, job, result)
        except videos.VideoError as exc:
            raise BadResult(str(exc)) from exc
    raise BadResult(f"Unexpected job type {job.type}.")


def save_predictions(db: Session, job: Job, rows: list[dict[str, Any]]) -> None:
    """Store a batch of scores while a scoring job is still running."""
    ids = [uuid.UUID(str(r["image_id"])) for r in rows]
    found = {
        i.id: i
        for i in db.scalars(
            select(Image).where(Image.id.in_(ids), Image.project_id == job.project_id)
        )
    }
    model_id = job.payload.get("model_id")
    for image_id, row in zip(ids, rows, strict=True):
        image = found.get(image_id)
        if image is None:
            continue  # deleted while scoring
        if row.get("embedding"):
            image.embedding = bytes.fromhex(row["embedding"])
        if model_id and row.get("items") is not None:
            values = {
                "image_id": image_id,
                "model_id": uuid.UUID(model_id),
                "items": row["items"],
                "uncertainty": row["uncertainty"],
                "created_at": now(),
            }
            db.execute(
                insert(Prediction)
                .values(**values)
                .on_conflict_do_update(index_elements=["image_id", "model_id"], set_=values)
            )
