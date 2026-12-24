"""Freezing a project's labels so that training is repeatable."""

from __future__ import annotations

import gzip
import hashlib
import json
import uuid
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import storage
from app.models import Image, Project, Snapshot, SnapshotImage, User

MIN_LABELED = 10
SHARES = {"train": 0.7, "val": 0.2, "test": 0.1}


class NotReady(ValueError):
    pass


def _order(image: Image) -> str:
    """A stable shuffle that does not depend on upload order."""
    return hashlib.sha256(image.id.bytes).hexdigest()


def assign_splits(images: list[Image]) -> None:
    """Give new images a split and leave existing ones alone.

    A test image stays a test image forever, so scores of later models stay comparable.
    Each class is spread over the splits, starting with the rarest.
    """
    totals: Counter[str | None] = Counter(i.split for i in images if i.split)
    frequency = Counter(str(a.class_id) for i in images for a in i.annotations)

    def rarest(image: Image) -> str:
        names = {str(a.class_id) for a in image.annotations}
        return min(names, key=lambda n: (frequency[n], n)) if names else ""

    groups: dict[str, list[Image]] = defaultdict(list)
    per_group: dict[str, Counter[str]] = defaultdict(Counter)
    for image in images:
        name = rarest(image)
        if image.split:
            per_group[name][image.split] += 1
        else:
            groups[name].append(image)
    for name in sorted(groups, key=lambda n: (frequency[n], n)):
        have = per_group[name]
        for image in sorted(groups[name], key=_order):
            count = sum(have.values()) + 1
            total = sum(totals.values()) + 1
            # Pick whichever split is furthest behind, in this class first, then overall.
            split = max(
                SHARES,
                key=lambda s: (
                    round(SHARES[s] * count - have[s], 6),
                    round(SHARES[s] * total - totals[s], 6),
                ),
            )
            image.split = split
            have[split] += 1
            totals[split] += 1
    _fill_empty(images, totals)


def _fill_empty(images: list[Image], totals: Counter[str | None]) -> None:
    for split in ("val", "test", "train"):
        if totals[split] == 0:
            donor = max(SHARES, key=lambda s: totals[s])
            image = min((i for i in images if i.split == donor), key=_order)
            image.split = split
            totals[donor] -= 1
            totals[split] += 1


def _manifest(project: Project, images: list[Image]) -> dict[str, Any]:
    index = {c.id: n for n, c in enumerate(project.classes)}
    return {
        "project": project.name,
        "task": project.task,
        "classes": [{"id": str(c.id), "name": c.name} for c in project.classes],
        "images": [
            {
                "id": str(i.id),
                "file": i.filename,
                "key": i.storage_key,
                "width": i.width,
                "height": i.height,
                "split": i.split,
                "labels": [
                    {"type": a.type, "class": index[a.class_id], "geometry": a.geometry}
                    for a in i.annotations
                ],
            }
            for i in images
        ],
    }


def create(db: Session, project: Project, user: User | None, note: str = "") -> Snapshot:
    """Freeze all finished images. Returns the latest snapshot if nothing changed."""
    db.scalar(select(Project.id).where(Project.id == project.id).with_for_update())
    images = list(
        db.scalars(
            select(Image)
            .where(
                Image.project_id == project.id,
                Image.status == "labeled",
                Image.deleted_at.is_(None),
            )
            .options(selectinload(Image.annotations))
            .order_by(Image.id)
        )
    )
    if len(images) < MIN_LABELED:
        raise NotReady(
            f"Label at least {MIN_LABELED} images first. {len(images)} are finished so far."
        )
    used = {a.class_id for i in images for a in i.annotations if a.type != "point"}
    if not used:
        raise NotReady("None of the finished images contain a label.")
    if project.task == "classify" and len(used) < 2:
        raise NotReady("Use at least two classes before training.")
    assign_splits(images)
    if not any(a.type != "point" for i in images if i.split == "train" for a in i.annotations):
        raise NotReady("The training images contain no labels. Label a few more images.")

    body = json.dumps(_manifest(project, images), separators=(",", ":"), sort_keys=True).encode()
    digest = hashlib.sha256(body).hexdigest()
    latest = db.scalar(
        select(Snapshot)
        .where(Snapshot.project_id == project.id)
        .order_by(Snapshot.number.desc())
        .limit(1)
    )
    if latest is not None and latest.content_hash == digest:
        db.commit()
        return latest

    snapshot_id = uuid.uuid4()
    key = f"projects/{project.id}/snapshots/{snapshot_id}.json.gz"
    storage.put_bytes(key, gzip.compress(body, mtime=0), "application/gzip")
    names = {c.id: c.name for c in project.classes}
    counts = {
        "images": len(images),
        "labels": sum(len(i.annotations) for i in images),
        "splits": dict(Counter(i.split for i in images)),
        "classes": dict(Counter(names[a.class_id] for i in images for a in i.annotations)),
    }
    number = (
        db.scalar(select(func.max(Snapshot.number)).where(Snapshot.project_id == project.id)) or 0
    ) + 1
    snapshot = Snapshot(
        id=snapshot_id,
        project_id=project.id,
        number=number,
        content_hash=digest,
        manifest_key=key,
        note=note,
        counts=counts,
        created_by=user.id if user else None,
    )
    db.add(snapshot)
    db.flush()
    db.add_all(SnapshotImage(snapshot_id=snapshot.id, image_id=i.id) for i in images)
    db.commit()
    return snapshot


def load_manifest(snapshot: Snapshot) -> dict[str, Any]:
    return json.loads(gzip.decompress(storage.get_bytes(snapshot.manifest_key)))
