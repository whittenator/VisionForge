"""Active learning rounds."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import get_or_404, get_project, pick
from app.api.jobs import job_out
from app.db import get_db
from app.models import Job, Model, Round, Run, User
from app.security import developer, viewer
from app.services import jobs, rounds

router = APIRouter(prefix="/api", tags=["active learning"])


class NewRound(BaseModel):
    model_id: uuid.UUID | None = None
    strategy: Literal["balanced", "uncertain", "diverse"] = "balanced"
    count: int = Field(20, ge=1, le=1000)


def round_out(db: Session, r: Round) -> dict[str, Any]:
    state, finished, total = rounds.status(db, r)
    model = db.get(Model, r.model_id) if r.model_id else None
    run = db.scalar(
        select(Run).where(Run.round_id == r.id).order_by(Run.created_at.desc()).limit(1)
    )
    job = db.get(Job, r.job_id) if r.job_id else None
    return {
        **pick(r, "id", "project_id", "number", "strategy", "count", "created_at"),
        "state": state,
        "finished": finished,
        "total": total,
        "model": {"id": model.id, "name": model.name} if model else None,
        "run_id": run.id if run else None,
        "new_model_id": run.model_id if run else None,
        "job": job_out(job) if job else None,
    }


@router.get("/projects/{project_id}/rounds")
def list_rounds(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> list[dict[str, Any]]:
    query = select(Round).where(Round.project_id == project_id).order_by(Round.number.desc())
    return [round_out(db, r) for r in db.scalars(query)]


@router.post("/projects/{project_id}/rounds", status_code=201)
def start_round(
    project_id: uuid.UUID,
    body: NewRound,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    project = get_project(db, project_id)
    model = get_or_404(db, Model, body.model_id, "Model") if body.model_id else None
    if model and model.project_id != project.id:
        raise HTTPException(404, "Model not found.")
    try:
        created = rounds.create(db, project, model, body.strategy, body.count, user)
    except rounds.RoundError as exc:
        raise HTTPException(409, str(exc)) from exc
    return round_out(db, created)


@router.get("/rounds/{round_id}")
def read_round(
    round_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    return round_out(db, get_or_404(db, Round, round_id, "Round"))


@router.delete("/rounds/{round_id}", status_code=204)
def delete_round(
    round_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(developer)
) -> None:
    """Forget a round. Its images and labels stay."""
    row = get_or_404(db, Round, round_id, "Round")
    if row.job_id and (job := db.get(Job, row.job_id)):
        jobs.cancel(db, job)
    db.delete(row)
    db.commit()
