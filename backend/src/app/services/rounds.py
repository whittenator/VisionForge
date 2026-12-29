"""Active learning: choosing which images are most worth labeling."""

from __future__ import annotations

import uuid
from typing import Any

import numpy as np
from sqlalchemy import ColumnElement, Select, String, cast, func, select
from sqlalchemy.orm import Session

from app.models import Image, Job, Model, Prediction, Project, Round, RoundItem, User
from app.services import jobs

STRATEGIES = ("balanced", "uncertain", "diverse")
POOL_FACTOR = 4  # "balanced" picks varied images among this many times the most uncertain ones
MAX_POOL = 20_000


class RoundError(ValueError):
    pass


def _candidates() -> Select[Any]:
    """Unlabeled images that no other round is already asking for."""
    return select(Image).where(
        Image.status == "unlabeled",
        Image.deleted_at.is_(None),
        ~select(RoundItem.image_id).where(RoundItem.image_id == Image.id).exists(),
    )


def to_score(db: Session, project_id: uuid.UUID, model_id: uuid.UUID | None) -> list[uuid.UUID]:
    """Images still missing what the selection needs."""
    query = _candidates().where(Image.project_id == project_id)
    missing: ColumnElement[bool] = Image.embedding.is_(None)
    if model_id is not None:
        missing = missing | ~(
            select(Prediction.image_id)
            .where(Prediction.image_id == Image.id, Prediction.model_id == model_id)
            .exists()
        )
    return list(db.scalars(query.where(missing).with_only_columns(Image.id).order_by(Image.id)))


def create(
    db: Session, project: Project, model: Model | None, strategy: str, count: int, user: User
) -> Round:
    if strategy not in STRATEGIES:
        raise RoundError("Unknown way of choosing images.")
    if model is None:
        strategy = "diverse"  # without a model there is no uncertainty to use
    available = db.scalar(
        select(func.count()).select_from(
            _candidates().where(Image.project_id == project.id).subquery()
        )
    )
    if not available:
        raise RoundError("There are no unlabeled images left to choose from. Add more images.")
    number = (
        db.scalar(select(func.max(Round.number)).where(Round.project_id == project.id)) or 0
    ) + 1
    learning_round = Round(
        project_id=project.id,
        number=number,
        model_id=model.id if model else None,
        strategy=strategy,
        count=count,
        created_by=user.id,
    )
    db.add(learning_round)
    db.flush()
    job = jobs.create(
        db,
        "score" if model else "embed",
        f"Choose images for round {number}",
        {"round_id": str(learning_round.id), "model_id": str(model.id) if model else None},
        project_id=project.id,
        user_id=user.id,
    )
    learning_round.job_id = job.id
    db.commit()
    return learning_round


def farthest_first(vectors: np.ndarray, start: np.ndarray | None, count: int) -> list[int]:
    """Pick points that are each as far as possible from everything picked before."""
    if len(vectors) == 0:
        return []
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit = vectors / np.maximum(norms, 1e-9)
    if start is not None and len(start):
        seen = start / np.maximum(np.linalg.norm(start, axis=1, keepdims=True), 1e-9)
        nearest = np.full(len(unit), np.inf)
        for block in np.array_split(seen, max(1, len(seen) // 1000)):
            nearest = np.minimum(nearest, 1 - (unit @ block.T).max(axis=1))
    else:
        center = unit.mean(axis=0)
        # Begin with the most typical image.
        first = int((unit @ center).argmax())
        nearest = np.full(len(unit), np.inf)
        nearest[first] = np.finfo(float).max
    chosen: list[int] = []
    for _ in range(min(count, len(unit))):
        pick = int(nearest.argmax())
        chosen.append(pick)
        nearest = np.minimum(nearest, 1 - unit @ unit[pick])
        nearest[chosen] = -np.inf
    return chosen


def _vectors(blobs: list[bytes]) -> np.ndarray:
    return (
        np.stack([np.frombuffer(b, dtype=np.float32) for b in blobs]) if blobs else np.empty((0, 1))
    )


def select_images(db: Session, learning_round: Round) -> int:
    """Fill a round once scoring has finished. Returns how many images it got."""
    query = _candidates().where(
        Image.project_id == learning_round.project_id, Image.embedding.is_not(None)
    )
    columns = (Image.id, Image.embedding)
    if learning_round.strategy == "diverse":
        rows = db.execute(
            # A stable random sample keeps very large projects within memory.
            query.with_only_columns(*columns)
            .order_by(func.md5(cast(Image.id, String)))
            .limit(MAX_POOL)
        ).all()
    else:
        factor = POOL_FACTOR if learning_round.strategy == "balanced" else 1
        rows = db.execute(
            query.join(Prediction, Prediction.image_id == Image.id)
            .where(Prediction.model_id == learning_round.model_id)
            .with_only_columns(*columns)
            .order_by(Prediction.uncertainty.desc(), Image.id)
            .limit(learning_round.count * factor)
        ).all()
    if learning_round.strategy == "uncertain":
        picked = list(range(len(rows)))
    else:
        known = db.scalars(
            select(Image.embedding)
            .where(
                Image.project_id == learning_round.project_id,
                Image.status == "labeled",
                Image.embedding.is_not(None),
            )
            .limit(MAX_POOL)
        ).all()
        picked = farthest_first(
            _vectors([r.embedding for r in rows]),
            _vectors([k for k in known if k]) if known else None,
            learning_round.count,
        )
    db.add_all(
        RoundItem(round_id=learning_round.id, image_id=rows[i].id, rank=rank)
        for rank, i in enumerate(picked)
    )
    db.flush()
    return len(picked)


def status(db: Session, learning_round: Round) -> tuple[str, int, int]:
    """Return (state, finished, total) for a round."""
    total, finished = db.execute(
        select(func.count(), func.count().filter(Image.status == "labeled"))
        .select_from(RoundItem)
        .join(Image, Image.id == RoundItem.image_id)
        .where(RoundItem.round_id == learning_round.id)
    ).one()
    if total == 0:
        job = db.get(Job, learning_round.job_id) if learning_round.job_id else None
        if job is None or job.status in ("failed", "cancelled"):
            return "failed", 0, 0
        return ("choosing" if job.status != "succeeded" else "empty"), 0, 0
    return ("ready" if finished == total else "labeling"), finished, total
