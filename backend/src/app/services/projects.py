"""Project-level helpers: classes, counts and the suggested next step."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ACTIVE_JOB, Image, Job, LabelClass, Model, Project, Run
from app.services.snapshots import MIN_LABELED

COLORS = (
    "#f59e0b", "#38bdf8", "#4ade80", "#f472b6", "#a78bfa", "#fb7185",
    "#2dd4bf", "#facc15", "#818cf8", "#fb923c", "#34d399", "#e879f9",
)  # fmt: skip


class NameTaken(ValueError):
    pass


def add_class(db: Session, project: Project, name: str) -> LabelClass:
    name = name.strip()[:100] or "unnamed"
    if any(c.name == name for c in project.classes):
        raise NameTaken(f"There is already a class called {name}.")
    position = max((c.position for c in project.classes), default=-1) + 1
    label_class = LabelClass(
        project_id=project.id, name=name, position=position, color=COLORS[position % len(COLORS)]
    )
    project.classes.append(label_class)
    db.flush()
    return label_class


def image_counts(db: Session, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    rows = db.execute(
        select(Image.project_id, Image.status, func.count())
        .where(Image.project_id.in_(project_ids), Image.deleted_at.is_(None))
        .group_by(Image.project_id, Image.status)
    )
    counts = {p: {"total": 0, "unlabeled": 0, "in_progress": 0, "labeled": 0} for p in project_ids}
    for project_id, status, number in rows:
        counts[project_id][status] = number
        counts[project_id]["total"] += number
    return counts


def next_step(db: Session, project: Project, counts: dict[str, int]) -> dict[str, Any]:
    """The one thing worth doing next, shown at the top of the project."""
    training = db.scalar(
        select(Run.id)
        .join(Job, Job.id == Run.job_id)
        .where(Run.project_id == project.id, Job.status.in_(ACTIVE_JOB))
        .limit(1)
    )
    has_model = db.scalar(select(Model.id).where(Model.project_id == project.id).limit(1))
    if counts["total"] == 0:
        return {"step": "add", "text": "Add images to get started."}
    if not project.classes:
        return {"step": "classes", "text": "Name the things you want the model to recognize."}
    if training:
        return {"step": "training", "text": "A model is training.", "run_id": str(training)}
    if counts["labeled"] < MIN_LABELED:
        left = MIN_LABELED - counts["labeled"]
        if counts["total"] < MIN_LABELED:
            return {
                "step": "add",
                "text": f"Add more images. Training needs at least {MIN_LABELED} labeled images.",
            }
        return {"step": "label", "text": f"Label {left} more to train your first model."}
    if not has_model:
        return {"step": "train", "text": "You have enough labels to train your first model."}
    if counts["labeled"] < counts["total"]:
        return {
            "step": "improve",
            "text": "Improve your model by labeling the images it finds hardest.",
        }
    return {"step": "results", "text": "See how well your model does, or add more images."}
