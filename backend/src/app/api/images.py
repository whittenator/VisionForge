"""Uploading, browsing, labeling and reviewing images."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select, tuple_
from sqlalchemy.orm import Session

from app import storage
from app.api.common import get_image, get_or_404, get_project, pick
from app.db import get_db
from app.models import (
    Annotation,
    Image,
    Model,
    Prediction,
    Project,
    RoundItem,
    User,
)
from app.security import annotator, developer, viewer
from app.services import images, labels
from app.settings import get_settings

router = APIRouter(prefix="/api", tags=["images"])
Status = Literal["unlabeled", "in_progress", "labeled"]
Split = Literal["train", "val", "test"]


class Label(BaseModel):
    type: Literal["box", "polygon", "point", "tag"]
    class_id: uuid.UUID
    geometry: dict[str, Any] = Field(default_factory=dict)
    source: Literal["manual", "model", "import"] = "manual"
    track: int | None = None


class SaveLabels(BaseModel):
    labels: list[Label] = Field(max_length=labels.MAX_LABELS)
    revision: int
    done: bool = False


class Selection(BaseModel):
    image_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)


class BulkChange(Selection):
    split: Split | None = None
    review: Literal["approved", "rejected"] | None = None
    review_note: str = Field("", max_length=2000)


def image_out(image: Image) -> dict[str, Any]:
    return pick(
        image,
        "id", "filename", "width", "height", "status", "review", "review_note", "split", "created_at",
    )  # fmt: skip


@router.post("/projects/{project_id}/images", status_code=201)
def upload_image(
    project_id: uuid.UUID,
    file: UploadFile,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, Any]:
    limit = get_settings().max_image_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Images can be at most {get_settings().max_image_mb} MB.")
    try:
        image = images.add(db, get_project(db, project_id), file.filename or "image", data)
    except images.DuplicateImage as exc:
        raise HTTPException(409, str(exc)) from exc
    except images.BadImage as exc:
        raise HTTPException(422, str(exc)) from exc
    return image_out(image)


def _filtered(
    project_id: uuid.UUID,
    status: str | None,
    review: str | None,
    split: str | None,
    class_id: uuid.UUID | None,
    round_id: uuid.UUID | None,
    search: str,
) -> Select[Any]:
    query = select(Image).where(Image.project_id == project_id, Image.deleted_at.is_(None))
    if status:
        query = query.where(Image.status == status)
    if review == "none":
        query = query.where(Image.review.is_(None), Image.status == "labeled")
    elif review:
        query = query.where(Image.review == review)
    if split:
        query = query.where(Image.split == split)
    if class_id:
        query = query.where(Image.annotations.any(Annotation.class_id == class_id))
    if round_id:
        query = query.join(RoundItem, RoundItem.image_id == Image.id).where(
            RoundItem.round_id == round_id
        )
    if search:
        query = query.where(Image.filename.icontains(search, autoescape=True))
    return query


@router.get("/projects/{project_id}/images")
def list_images(
    project_id: uuid.UUID,
    status: Status | None = None,
    review: Literal["approved", "rejected", "none"] | None = None,
    split: Split | None = None,
    class_id: uuid.UUID | None = None,
    round_id: uuid.UUID | None = None,
    search: str = "",
    page: int = 1,
    page_size: int = 60,
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> dict[str, Any]:
    query = _filtered(project_id, status, review, split, class_id, round_id, search)
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = (RoundItem.rank,) if round_id else (Image.created_at, Image.id)
    rows = db.scalars(query.order_by(*order).offset((page - 1) * page_size).limit(page_size))
    return {"items": [image_out(i) for i in rows], "total": total, "page_size": page_size}


@router.get("/projects/{project_id}/next-image")
def next_image(
    project_id: uuid.UUID,
    after: uuid.UUID | None = None,
    back: bool = False,
    todo: bool = True,
    round_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> dict[str, Any]:
    """The image to label after this one; wraps around so nothing is missed."""
    base = _filtered(project_id, None, None, None, None, round_id, "")
    position = (RoundItem.rank, Image.id) if round_id is not None else (Image.created_at, Image.id)
    if todo:
        base = base.where(Image.status != "labeled")
    left = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    ordered = base.order_by(*(p.desc() if back else p for p in position)).limit(1)
    found = None
    if after is not None:
        current: Any = db.execute(
            _filtered(project_id, None, None, None, None, round_id, "")
            .where(Image.id == after)
            .with_only_columns(*position)
        ).first()
        if current:
            here = tuple_(*position)
            beyond = here < tuple_(*current) if back else here > tuple_(*current)
            found = db.scalar(ordered.where(beyond))
        if found is None and todo:
            found = db.scalar(ordered.where(Image.id != after))
    else:
        found = db.scalar(ordered)
    return {"id": found.id if found else None, "left": left}


def _suggestions(db: Session, project: Project, image: Image) -> dict[str, Any] | None:
    """The newest stored prediction, translated to the project's current classes."""
    row = db.execute(
        select(Prediction, Model)
        .join(Model, Model.id == Prediction.model_id)
        .where(Prediction.image_id == image.id)
        .order_by(Model.created_at.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    prediction, model = row
    return {"model": model.name, "items": usable_items(project, model, prediction.items)}


def usable_items(
    project: Project, model: Model, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    current = {str(c.id) for c in project.classes}
    return [
        {**item, "class_id": item["class_id"]}
        for item in items
        if item["class_id"] in current and item["score"] >= model.threshold
    ]


@router.get("/images/{image_id}")
def read_image(
    image_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    image = get_image(db, image_id)
    project = get_project(db, image.project_id)
    labeler = db.get(User, image.labeled_by) if image.labeled_by else None
    return {
        **image_out(image),
        "project_id": image.project_id,
        "revision": image.revision,
        "labeled_by": labeler.name if labeler else None,
        "labeled_at": image.labeled_at,
        "labels": [
            pick(a, "type", "class_id", "geometry", "source", "track") for a in image.annotations
        ],
        "suggestions": _suggestions(db, project, image) if image.status != "labeled" else None,
    }


@router.put("/images/{image_id}/labels")
def save_labels(
    image_id: uuid.UUID,
    body: SaveLabels,
    db: Session = Depends(get_db),
    user: User = Depends(annotator),
) -> dict[str, Any]:
    image = get_image(db, image_id)
    project = get_project(db, image.project_id)
    items = [item.model_dump() for item in body.labels]
    try:
        image = labels.save(db, project, image_id, items, body.revision, body.done, user)
    except labels.RevisionConflict as exc:
        raise HTTPException(
            409,
            "Someone else changed this image while you had it open. Reload to see their labels.",
        ) from exc
    except labels.LabelError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"revision": image.revision, "status": image.status}


def _selected(db: Session, project_id: uuid.UUID, ids: list[uuid.UUID]) -> list[Image]:
    query = select(Image).where(
        Image.id.in_(ids), Image.project_id == project_id, Image.deleted_at.is_(None)
    )
    return list(db.scalars(query))


@router.post("/projects/{project_id}/images/update")
def update_images(
    project_id: uuid.UUID,
    body: BulkChange,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, int]:
    changed = 0
    for image in _selected(db, project_id, body.image_ids):
        if body.split:
            image.split = body.split
        if body.review:
            if image.status != "labeled":
                continue  # there is nothing to review yet
            image.review = body.review
            image.review_note = body.review_note.strip()
            if body.review == "rejected":
                # Goes back to the labelers and out of training until it is fixed.
                image.status = "in_progress"
                image.revision += 1
        changed += 1
    db.commit()
    return {"changed": changed}


@router.post("/projects/{project_id}/images/delete")
def delete_images(
    project_id: uuid.UUID,
    body: Selection,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, int]:
    rows = _selected(db, project_id, body.image_ids)
    images.delete(db, rows)
    return {"deleted": len(rows)}


def _file(request: Request, db: Session, image_id: uuid.UUID, thumb: bool) -> StreamingResponse:
    # Hidden images stay readable: old versions and results still show them.
    image = get_or_404(db, Image, image_id, "Image")
    key, mime = (image.thumb_key, "image/webp") if thumb else (image.storage_key, image.mime_type)
    db.close()  # do not hold a database connection while the file is sent
    return storage.stream(request, key, mime)


@router.get("/images/{image_id}/file")
def image_file(
    image_id: uuid.UUID, request: Request, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> StreamingResponse:
    return _file(request, db, image_id, thumb=False)


@router.get("/images/{image_id}/thumb")
def image_thumb(
    image_id: uuid.UUID, request: Request, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> StreamingResponse:
    return _file(request, db, image_id, thumb=True)
