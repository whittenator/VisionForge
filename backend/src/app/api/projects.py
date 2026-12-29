"""Projects, their classes, snapshots, imports and exports."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app import storage
from app.api.common import get_or_404, get_project, pick
from app.api.jobs import job_out
from app.db import get_db
from app.models import (
    ACTIVE_JOB,
    Annotation,
    Clip,
    Image,
    Job,
    LabelClass,
    Project,
    Snapshot,
    Track,
    User,
)
from app.security import developer, viewer
from app.services import archives, audit, images, jobs, projects, snapshots
from app.settings import get_settings

router = APIRouter(prefix="/api/projects", tags=["projects"])


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=5000)
    task: Literal["detect", "segment", "classify"]
    classes: list[str] = Field(default_factory=list, max_length=500)


class ProjectChange(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)


class ClassBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ClassChange(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


class ExportBody(BaseModel):
    format: Literal["coco", "yolo", "folders"]
    snapshot_id: uuid.UUID | None = None


def class_out(c: LabelClass) -> dict[str, Any]:
    return pick(c, "id", "name", "color")


def project_out(project: Project, counts: dict[str, int]) -> dict[str, Any]:
    return {
        **pick(project, "id", "name", "description", "task", "created_at"),
        "classes": [class_out(c) for c in project.classes],
        "images": counts,
    }


def _check_name(db: Session, name: str, project: Project | None = None) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "Enter a name.")
    clash = db.scalar(select(Project.id).where(func.lower(Project.name) == name.lower()))
    if clash and (project is None or clash != project.id):
        raise HTTPException(409, f"There is already a project called {name}.")
    return name


@router.get("")
def list_projects(db: Session = Depends(get_db), _: User = Depends(viewer)) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(Project).order_by(Project.created_at.desc())))
    counts = projects.image_counts(db, [p.id for p in rows])
    covers = dict(
        db.execute(
            select(Image.project_id, Image.id)
            .where(Image.deleted_at.is_(None))
            .ext(distinct_on(Image.project_id))
            .order_by(Image.project_id, Image.created_at)
        ).all()
    )
    return [{**project_out(p, counts[p.id]), "cover_id": covers.get(p.id)} for p in rows]


@router.post("", status_code=201)
def create_project(
    body: NewProject, db: Session = Depends(get_db), user: User = Depends(developer)
) -> dict[str, Any]:
    project = Project(
        name=_check_name(db, body.name),
        description=body.description.strip(),
        task=body.task,
        created_by=user.id,
    )
    db.add(project)
    db.flush()
    for name in dict.fromkeys(n.strip() for n in body.classes if n.strip()):
        projects.add_class(db, project, name)
    audit.record(db, user, "project.create", project.name)
    db.commit()
    return project_out(project, projects.image_counts(db, [project.id])[project.id])


@router.get("/{project_id}")
def read_project(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    project = get_project(db, project_id)
    counts = projects.image_counts(db, [project.id])[project.id]
    rejected = db.scalar(
        select(func.count()).where(
            Image.project_id == project.id, Image.review == "rejected", Image.deleted_at.is_(None)
        )
    )
    usage = db.execute(
        select(Annotation.class_id, func.count())
        .join(Image, Image.id == Annotation.image_id)
        .where(Image.project_id == project.id, Image.deleted_at.is_(None))
        .group_by(Annotation.class_id)
    ).all()
    return {
        **project_out(project, counts),
        "rejected": rejected,
        "class_usage": {str(c): n for c, n in usage},
        "min_labeled": snapshots.MIN_LABELED,
        "next": projects.next_step(db, project, counts),
    }


@router.patch("/{project_id}")
def change_project(
    project_id: uuid.UUID,
    body: ProjectChange,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, Any]:
    project = get_project(db, project_id)
    if body.name is not None:
        project.name = _check_name(db, body.name, project)
    if body.description is not None:
        project.description = body.description.strip()
    db.commit()
    return project_out(project, projects.image_counts(db, [project.id])[project.id])


@router.delete("/{project_id}", status_code=204)
def delete_project(
    project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(developer)
) -> None:
    project = get_project(db, project_id)
    busy = db.scalar(
        select(Job.id).where(Job.project_id == project.id, Job.status.in_(ACTIVE_JOB)).limit(1)
    )
    if busy:
        raise HTTPException(409, "Stop this project's running jobs first.")
    audit.record(db, user, "project.delete", project.name)
    db.delete(project)
    db.commit()
    storage.delete_prefix(f"projects/{project_id}/")


@router.post("/{project_id}/classes", status_code=201)
def add_class(
    project_id: uuid.UUID,
    body: ClassBody,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, Any]:
    project = get_project(db, project_id)
    try:
        label_class = projects.add_class(db, project, body.name)
    except projects.NameTaken as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return class_out(label_class)


def _get_class(db: Session, project_id: uuid.UUID, class_id: uuid.UUID) -> LabelClass:
    label_class = get_or_404(db, LabelClass, class_id, "Class")
    if label_class.project_id != project_id:
        raise HTTPException(404, "Class not found.")
    return label_class


@router.patch("/{project_id}/classes/{class_id}")
def change_class(
    project_id: uuid.UUID,
    class_id: uuid.UUID,
    body: ClassChange,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> dict[str, Any]:
    label_class = _get_class(db, project_id, class_id)
    if body.name is not None:
        name = body.name.strip()
        taken = db.scalar(
            select(LabelClass.id).where(
                LabelClass.project_id == project_id,
                LabelClass.name == name,
                LabelClass.id != class_id,
            )
        )
        if taken or not name:
            raise HTTPException(
                409, f"There is already a class called {name}." if name else "Enter a name."
            )
        label_class.name = name
    if body.color is not None:
        label_class.color = body.color
    db.commit()
    return class_out(label_class)


@router.delete("/{project_id}/classes/{class_id}", status_code=204)
def delete_class(
    project_id: uuid.UUID,
    class_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> None:
    """Delete a class and every label that uses it."""
    label_class = _get_class(db, project_id, class_id)
    affected = list(
        db.scalars(
            select(Image)
            .join(Annotation, Annotation.image_id == Image.id)
            .where(Annotation.class_id == class_id)
            .distinct()
        )
    )
    project = get_project(db, project_id)
    for image in affected:
        image.revision += 1  # open editors must reload
        if project.task == "classify":
            image.status = "unlabeled"
    tracked = select(Track.clip_id).where(Track.class_id == class_id)
    db.execute(update(Clip).where(Clip.id.in_(tracked)).values(revision=Clip.revision + 1))
    audit.record(db, user, "class.delete", f"{project.name}: {label_class.name}")
    db.delete(label_class)
    db.commit()


# ------------------------------------------------------------ snapshots


def snapshot_out(s: Snapshot) -> dict[str, Any]:
    return pick(s, "id", "number", "note", "counts", "created_at")


@router.get("/{project_id}/snapshots")
def list_snapshots(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> list[dict[str, Any]]:
    query = select(Snapshot).where(Snapshot.project_id == project_id)
    return [snapshot_out(s) for s in db.scalars(query.order_by(Snapshot.number.desc()))]


@router.post("/{project_id}/snapshots", status_code=201)
def create_snapshot(
    project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(developer)
) -> dict[str, Any]:
    try:
        return snapshot_out(snapshots.create(db, get_project(db, project_id), user))
    except snapshots.NotReady as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/{project_id}/snapshots/{snapshot_id}", status_code=204)
def delete_snapshot(
    project_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> None:
    from app.models import Evaluation, Run

    snapshot = get_or_404(db, Snapshot, snapshot_id, "Version")
    if snapshot.project_id != project_id:
        raise HTTPException(404, "Version not found.")
    used = db.scalar(select(Run.id).where(Run.snapshot_id == snapshot.id).limit(1)) or db.scalar(
        select(Evaluation.id).where(Evaluation.snapshot_id == snapshot.id).limit(1)
    )
    if used:
        raise HTTPException(409, "A training run or score uses this version. Delete those first.")
    key = snapshot.manifest_key
    db.delete(snapshot)
    db.commit()
    storage.delete_keys([key])
    images.collect_garbage(db, project_id)


# ------------------------------------------------------- import and export


@router.post("/{project_id}/import", status_code=202)
def import_archive(
    project_id: uuid.UUID,
    file: UploadFile,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    project = get_project(db, project_id)
    limit = get_settings().max_archive_gb
    if (file.size or 0) > limit * 1024**3:
        raise HTTPException(413, f"The archive is larger than {limit} GB.")
    key = f"projects/{project.id}/imports/{uuid.uuid4()}.zip"
    storage.put_file(key, file.file, "application/zip")
    title = f"Import {file.filename or 'archive'}"[:300]
    job = jobs.create(db, "import", title, {"key": key}, project_id=project.id, user_id=user.id)
    db.commit()
    return job_out(job)


@router.post("/{project_id}/export", status_code=202)
def export_archive(
    project_id: uuid.UUID,
    body: ExportBody,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    project = get_project(db, project_id)
    if body.format not in archives.FORMATS[project.task]:
        raise HTTPException(422, f"{body.format} is not available for this kind of project.")
    if body.snapshot_id:
        snapshot = get_or_404(db, Snapshot, body.snapshot_id, "Version")
        if snapshot.project_id != project.id:
            raise HTTPException(404, "Version not found.")
    payload = {
        "format": body.format,
        "snapshot_id": str(body.snapshot_id) if body.snapshot_id else None,
    }
    title = f"Export {project.name}"
    job = jobs.create(db, "export", title, payload, project_id=project.id, user_id=user.id)
    db.commit()
    return job_out(job)


@router.get("/{project_id}/exports/{job_id}")
def download_export(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(developer),
) -> StreamingResponse:
    job = get_or_404(db, Job, job_id, "Export")
    if job.project_id != project_id or job.type != "export" or not job.result:
        raise HTTPException(404, "Export not found.")
    name = f"{get_project(db, project_id).name}-{job.result['format']}.zip"
    return storage.stream(request, job.result["key"], "application/zip", download_as=name)
