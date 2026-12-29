"""Training runs."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.api.common import get_or_404, get_project, pick
from app.api.jobs import job_out
from app.db import get_db
from app.models import ACTIVE_JOB, Job, Model, Round, Run, Snapshot, User, Worker
from app.security import developer, viewer
from app.services import jobs, results, snapshots

router = APIRouter(prefix="/api", tags=["training"])


class TrainOptions(BaseModel):
    """Left empty, each value is chosen by the worker to suit the model and machine."""

    epochs: int | None = Field(None, ge=1, le=1000)
    batch_size: int | None = Field(None, ge=1, le=256)
    learning_rate: float | None = Field(None, gt=0, le=1)
    resolution: int | None = Field(None, ge=96, le=1536)
    patience: int | None = Field(None, ge=0, le=1000)


class NewRun(BaseModel):
    name: str = Field("", max_length=200)
    size: Literal["fast", "balanced", "accurate"] = "balanced"
    options: TrainOptions = Field(default_factory=lambda: TrainOptions.model_validate({}))
    worker_id: uuid.UUID | None = None
    snapshot_id: uuid.UUID | None = None
    base_model_id: uuid.UUID | None = None
    round_id: uuid.UUID | None = None


def run_out(run: Run, job: Job, snapshot: Snapshot) -> dict[str, Any]:
    return {
        **pick(
            run, "id", "project_id", "name", "config", "model_id", "base_model_id", "created_at"
        ),
        "history": run.history,
        "job": job_out(job),
        "snapshot": {"id": snapshot.id, "number": snapshot.number, "counts": snapshot.counts},
    }


@router.get("/projects/{project_id}/runs")
def list_runs(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Run, Job, Snapshot)
        .join(Job, Job.id == Run.job_id)
        .join(Snapshot, Snapshot.id == Run.snapshot_id)
        .where(Run.project_id == project_id)
        .order_by(Run.created_at.desc())
    )
    return [run_out(*row) for row in rows]


@router.post("/projects/{project_id}/runs", status_code=201)
def start_run(
    project_id: uuid.UUID,
    body: NewRun,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    project = get_project(db, project_id)
    if body.worker_id:
        worker = get_or_404(db, Worker, body.worker_id, "Worker")
        if not worker.enabled:
            raise HTTPException(409, f"{worker.name} is switched off.")
    if body.base_model_id:
        base = get_or_404(db, Model, body.base_model_id, "Model")
        if base.project_id != project.id:
            raise HTTPException(404, "Model not found.")
    if body.round_id and get_or_404(db, Round, body.round_id, "Round").project_id != project.id:
        raise HTTPException(404, "Round not found.")
    if body.snapshot_id:
        snapshot = get_or_404(db, Snapshot, body.snapshot_id, "Version")
        if snapshot.project_id != project.id:
            raise HTTPException(404, "Version not found.")
    else:
        try:
            snapshot = snapshots.create(db, project, user)
        except snapshots.NotReady as exc:
            raise HTTPException(409, str(exc)) from exc
    count = db.scalar(select(func.count()).where(Run.project_id == project.id)) or 0
    name = body.name.strip() or f"Model {count + 1}"
    config = {"size": body.size, **body.options.model_dump(exclude_none=True)}
    job = jobs.create(
        db,
        "train",
        f"Train {name}",
        {
            "snapshot_id": str(snapshot.id),
            "config": config,
            "base_model_id": str(body.base_model_id) if body.base_model_id else None,
        },
        project_id=project.id,
        user_id=user.id,
        worker_id=body.worker_id,
    )
    run = Run(
        project_id=project.id,
        name=name,
        snapshot_id=snapshot.id,
        job_id=job.id,
        base_model_id=body.base_model_id,
        round_id=body.round_id,
        config=config,
        created_by=user.id,
    )
    db.add(run)
    db.commit()
    return run_out(run, job, snapshot)


@router.get("/runs/{run_id}")
def read_run(
    run_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    run = get_or_404(db, Run, run_id, "Training run")
    job, snapshot = db.get_one(Job, run.job_id), db.get_one(Snapshot, run.snapshot_id)
    worker = db.get(Worker, job.worker_id) if job.worker_id else None
    return {**run_out(run, job, snapshot), "worker": worker.name if worker else None}


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(
    run_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(developer)
) -> None:
    """Delete a run and its log. A model it produced is kept."""
    run = get_or_404(db, Run, run_id, "Training run")
    job = db.get_one(Job, run.job_id)
    if job.status in ACTIVE_JOB:
        raise HTTPException(409, "Stop this training run first.")
    prefix = results.model_key(job, "") if run.model_id is None else ""
    db.delete(job)  # removes the run as well
    db.commit()
    if prefix:
        storage.delete_prefix(prefix)
