from __future__ import annotations

import uuid
from typing import Any, TypeVar

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Image, Project

T = TypeVar("T")


def get_or_404(db: Session, table: type[T], key: uuid.UUID, what: str) -> T:
    row = db.get(table, key)
    if row is None:
        raise HTTPException(404, f"{what} not found.")
    return row


def get_image(db: Session, image_id: uuid.UUID) -> Image:
    image = get_or_404(db, Image, image_id, "Image")
    if image.deleted_at is not None:
        raise HTTPException(404, "Image not found.")
    return image


def get_project(db: Session, project_id: uuid.UUID) -> Project:
    return get_or_404(db, Project, project_id, "Project")


def pick(row: Any, *names: str) -> dict[str, Any]:
    return {n: getattr(row, n) for n in names}
