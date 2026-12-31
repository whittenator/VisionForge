"""Storing, listing and deleting project images."""

from __future__ import annotations

import hashlib
import io
import uuid
from typing import Any

from PIL import Image as Picture
from PIL import ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import storage
from app.models import Image, Project, RoundItem, SnapshotImage, now

THUMB_SIZE = 320
KEEP_FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}
READ_FORMATS = ("JPEG", "PNG", "WEBP", "BMP", "TIFF")
ORIENTATION = 0x0112
Picture.MAX_IMAGE_PIXELS = 100_000_000


class BadImage(ValueError):
    pass


class DuplicateImage(ValueError):
    pass


def _prepare(data: bytes) -> tuple[bytes, str, str, Picture.Image]:
    """Return browser-friendly bytes with rotation applied, so labels always line up."""
    try:
        picture = Picture.open(io.BytesIO(data), formats=READ_FORMATS)
        picture.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise BadImage("Not a readable JPEG, PNG, WebP, BMP or TIFF image.") from exc
    except Picture.DecompressionBombError as exc:
        raise BadImage("The image has too many pixels.") from exc
    kind = picture.format or ""
    rotated = picture.getexif().get(ORIENTATION, 1) != 1
    if kind in KEEP_FORMATS and not rotated:
        return data, *KEEP_FORMATS[kind], picture
    upright = ImageOps.exif_transpose(picture)
    lossy = kind == "JPEG"
    if upright.mode not in ("RGB", "L", "RGBA"):
        upright = upright.convert("RGB")
    out = io.BytesIO()
    upright.save(out, "JPEG" if lossy else "PNG", **({"quality": 95} if lossy else {}))
    return out.getvalue(), *KEEP_FORMATS["JPEG" if lossy else "PNG"], upright


def _thumbnail(picture: Picture.Image) -> bytes:
    small = picture.convert("RGB")
    small.thumbnail((THUMB_SIZE, THUMB_SIZE))
    out = io.BytesIO()
    small.save(out, "WEBP", quality=80)
    return out.getvalue()


def add(db: Session, project: Project, filename: str, data: bytes) -> Image:
    """Store an image. Raises DuplicateImage if the project already has it."""
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(Image).where(Image.project_id == project.id, Image.sha256 == digest)
    )
    if existing is not None:
        if existing.deleted_at is None:
            raise DuplicateImage(f"{filename} is already in this project.")
        existing.deleted_at = None  # brought back after being removed
        existing.filename = filename[:500]
        db.commit()
        return existing

    return store(db, project, filename, data, digest)


def store(
    db: Session, project: Project, filename: str, data: bytes, digest: str, **fields: Any
) -> Image:
    """Store an image. `digest` tells it apart from the project's other images."""
    stored, extension, mime, picture = _prepare(data)
    image_id = uuid.uuid4()
    base = f"projects/{project.id}"
    image = Image(
        id=image_id,
        project_id=project.id,
        filename=filename[:500],
        storage_key=f"{base}/images/{image_id}.{extension}",
        thumb_key=f"{base}/thumbs/{image_id}.webp",
        mime_type=mime,
        sha256=digest,
        size_bytes=len(stored),
        width=picture.width,
        height=picture.height,
        **fields,
    )
    storage.put_bytes(image.storage_key, stored, mime)
    storage.put_bytes(image.thumb_key, _thumbnail(picture), "image/webp")
    db.add(image)
    try:
        db.commit()
    except IntegrityError as exc:  # the same file arrived twice at once
        db.rollback()
        storage.delete_keys([image.storage_key, image.thumb_key])
        raise DuplicateImage(f"{filename} is already in this project.") from exc
    return image


def delete(db: Session, images: list[Image]) -> None:
    """Remove images. Files that a snapshot still needs are only hidden."""
    ids = [i.id for i in images]
    frozen = set(db.scalars(select(SnapshotImage.image_id).where(SnapshotImage.image_id.in_(ids))))
    keys: list[str] = []
    for image in images:
        if image.id in frozen:
            image.deleted_at = now()
            for item in db.scalars(select(RoundItem).where(RoundItem.image_id == image.id)):
                db.delete(item)
        else:
            keys += [image.storage_key, image.thumb_key]
            db.delete(image)
    db.commit()
    storage.delete_keys(keys)


def collect_garbage(db: Session, project_id: uuid.UUID) -> None:
    """Delete hidden images that no snapshot needs any more."""
    unused = list(
        db.scalars(
            select(Image).where(
                Image.project_id == project_id,
                Image.deleted_at.is_not(None),
                ~select(SnapshotImage.image_id).where(SnapshotImage.image_id == Image.id).exists(),
            )
        )
    )
    if unused:
        delete(db, unused)
