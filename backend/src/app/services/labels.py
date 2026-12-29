"""Validating and saving the labels of one image."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Annotation, Image, LabelClass, Project, User, now

# Which label shapes each kind of project uses. Points are kept and exported, not trained on.
ALLOWED = {
    "detect": {"box", "point"},
    "segment": {"polygon", "point"},
    "classify": {"tag"},
}
MAX_LABELS = 5000
MIN_SIZE = 1.0


class LabelError(ValueError):
    pass


class RevisionConflict(Exception):
    pass


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise LabelError("Coordinates must be numbers.")
    return float(value)


def clean_geometry(kind: str, geometry: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Clip a shape to the image. Raises LabelError if nothing usable is left."""

    def x_(v: Any) -> float:
        return round(min(max(_number(v), 0.0), float(width)), 2)

    def y_(v: Any) -> float:
        return round(min(max(_number(v), 0.0), float(height)), 2)

    try:
        if kind == "tag":
            return {}
        if kind == "point":
            return {"x": x_(geometry["x"]), "y": y_(geometry["y"])}
        if kind == "box":
            left, top = x_(geometry["x"]), y_(geometry["y"])
            right = x_(_number(geometry["x"]) + _number(geometry["w"]))
            bottom = y_(_number(geometry["y"]) + _number(geometry["h"]))
            box = {"x": left, "y": top, "w": round(right - left, 2), "h": round(bottom - top, 2)}
            if box["w"] < MIN_SIZE or box["h"] < MIN_SIZE:
                raise LabelError("A box is empty or outside the image.")
            return box
        if kind == "polygon":
            points = [[x_(p[0]), y_(p[1])] for p in geometry["points"]]
            if len(points) < 3 or polygon_area(points) < MIN_SIZE:
                raise LabelError("An outline needs at least three points and some area.")
            return {"points": points}
    except (KeyError, TypeError, IndexError) as exc:
        raise LabelError(f"Incomplete {kind} label.") from exc
    raise LabelError(f"Unknown label type {kind!r}.")


def polygon_area(points: list[list[float]]) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def bounds(kind: str, geometry: dict[str, Any]) -> list[float]:
    """The [x, y, w, h] around a box or outline."""
    if kind == "box":
        return [geometry["x"], geometry["y"], geometry["w"], geometry["h"]]
    xs = [p[0] for p in geometry["points"]]
    ys = [p[1] for p in geometry["points"]]
    return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]


def build(
    db: Session, project: Project, image: Image, items: list[dict[str, Any]], user: User | None
) -> list[Annotation]:
    if len(items) > MAX_LABELS:
        raise LabelError(f"An image can have at most {MAX_LABELS} labels.")
    known = set(db.scalars(select(LabelClass.id).where(LabelClass.project_id == project.id)))
    built = []
    for position, item in enumerate(items):
        kind = item["type"]
        if kind not in ALLOWED[project.task]:
            raise LabelError(f"This project does not use {kind} labels.")
        class_id = uuid.UUID(str(item["class_id"]))
        if class_id not in known:
            raise LabelError("A label uses a class that no longer exists.")
        built.append(
            Annotation(
                class_id=class_id,
                type=kind,
                geometry=clean_geometry(
                    kind, item.get("geometry") or {}, image.width, image.height
                ),
                source=item.get("source", "manual"),
                track=item.get("track") if image.clip_id else None,
                position=position,
                created_by=user.id if user else None,
            )
        )
    if project.task == "classify" and len(built) > 1:
        raise LabelError("An image in this project has exactly one class.")
    return built


def save(
    db: Session,
    project: Project,
    image_id: uuid.UUID,
    items: list[dict[str, Any]],
    revision: int,
    done: bool,
    user: User,
) -> Image:
    """Replace an image's labels, unless someone else saved it in the meantime."""
    image = db.scalar(select(Image).where(Image.id == image_id).with_for_update())
    if image is None or image.deleted_at is not None:
        raise LabelError("This image was deleted.")
    if image.revision != revision:
        raise RevisionConflict
    built = build(db, project, image, items, user)
    if done and project.task == "classify" and not built:
        raise LabelError("Pick a class first.")
    image.annotations = built
    image.revision += 1
    image.from_tracks = False
    image.status = "labeled" if done else ("in_progress" if built else "unlabeled")
    image.review = None if done else image.review
    if done:
        image.review_note = ""
        image.labeled_by, image.labeled_at = user.id, now()
    db.commit()
    return image
