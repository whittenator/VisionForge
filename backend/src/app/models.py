"""Database tables."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

ROLES = ("viewer", "annotator", "developer", "admin")
TASKS = ("detect", "segment", "classify")
ACTIVE_JOB = ("queued", "running")
CASCADE = "CASCADE"
SET_NULL = "SET NULL"


def now() -> datetime:
    return datetime.now(UTC)


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=now)


def _time() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True))


def _user() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("users.id", ondelete=SET_NULL))


def _project() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("projects.id", ondelete=CASCADE), index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(16), default="viewer")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()
    last_login_at: Mapped[datetime | None] = _time()


class UserSession(Base):
    """A signed-in browser. Deleting the row signs it out."""

    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete=CASCADE), index=True)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship()


class Invite(Base):
    """One-time link: joins a new person, or resets an existing password."""

    __tablename__ = "invites"
    id: Mapped[uuid.UUID] = _id()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete=CASCADE))
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = _time()


class LoginFailure(Base):
    __tablename__ = "login_failures"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(400), index=True)
    at: Mapped[datetime] = _created()


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _created()
    actor: Mapped[str] = mapped_column(String(320))
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")


class SystemState(Base):
    __tablename__ = "system_state"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    task: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    classes: Mapped[list[LabelClass]] = relationship(
        order_by="LabelClass.position", cascade="all, delete-orphan", passive_deletes=True
    )


class LabelClass(Base):
    __tablename__ = "classes"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    name: Mapped[str] = mapped_column(String(100))
    color: Mapped[str] = mapped_column(String(7))
    position: Mapped[int] = mapped_column(Integer)


class Image(Base):
    __tablename__ = "images"
    __table_args__ = (
        UniqueConstraint("project_id", "sha256"),
        UniqueConstraint("clip_id", "frame"),
        Index("ix_images_listing", "project_id", "status", "created_at"),
    )
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    filename: Mapped[str] = mapped_column(String(500))
    storage_key: Mapped[str] = mapped_column(String(500))
    thumb_key: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(50))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    # unlabeled -> in_progress -> labeled. Only "labeled" images are trained on.
    status: Mapped[str] = mapped_column(String(16), default="unlabeled")
    review: Mapped[str | None] = mapped_column(String(16))  # approved | rejected
    review_note: Mapped[str] = mapped_column(Text, default="")
    split: Mapped[str | None] = mapped_column(String(8))  # train | val | test
    revision: Mapped[int] = mapped_column(Integer, default=0)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    labeled_by: Mapped[uuid.UUID | None] = _user()
    labeled_at: Mapped[datetime | None] = _time()
    created_at: Mapped[datetime] = _created()
    # Set for a frame of a video section: which section, and which of its frames. Not a foreign
    # key: these images must stay together in training even after the section is deleted.
    clip_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    frame: Mapped[int | None] = mapped_column(Integer)
    # The labels come from the section's tracks and nobody has changed them here since.
    from_tracks: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Hidden from the project, but kept because a snapshot still needs the file.
    deleted_at: Mapped[datetime | None] = _time()
    annotations: Mapped[list[Annotation]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="Annotation.position"
    )


class Annotation(Base):
    """One label. Geometry is in pixels of the upright image."""

    __tablename__ = "annotations"
    id: Mapped[uuid.UUID] = _id()
    image_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("images.id", ondelete=CASCADE), index=True
    )
    class_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("classes.id", ondelete=CASCADE), index=True
    )
    type: Mapped[str] = mapped_column(String(16))  # box | polygon | point | tag
    geometry: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual | model | import
    # The number of the object in its video section, if it was tracked.
    track: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


class Video(Base):
    """An uploaded recording, stored in parts. Only workers read inside it."""

    __tablename__ = "videos"
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    filename: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    parts: Mapped[int] = mapped_column(Integer)
    received: Mapped[int] = mapped_column(Integer, default=0)  # parts that have arrived
    # Set once a worker has looked at it: fps, duration, width, height, overview.
    info: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete=SET_NULL))
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


class Clip(Base):
    """A section of a video, cut into still frames. Called "section" in the app."""

    __tablename__ = "clips"
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("videos.id", ondelete=CASCADE), index=True
    )
    start: Mapped[float] = mapped_column(Float)  # seconds into the video
    end: Mapped[float] = mapped_column(Float)
    fps: Mapped[float] = mapped_column(Float)
    frames: Mapped[int] = mapped_column(Integer, default=0)  # 0 until they are cut
    revision: Mapped[int] = mapped_column(Integer, default=0)
    finished_revision: Mapped[int | None] = mapped_column(Integer)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete=SET_NULL))
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    tracks: Mapped[list[Track]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="Track.number"
    )


class Track(Base):
    """One object followed through a section. See services/tracks.py for how to read it."""

    __tablename__ = "tracks"
    __table_args__ = (UniqueConstraint("clip_id", "number", deferrable=True, initially="DEFERRED"),)
    id: Mapped[uuid.UUID] = _id()
    clip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clips.id", ondelete=CASCADE))
    class_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("classes.id", ondelete=CASCADE), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    keyframes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class VideoRun(Base):
    """A model run over a video. The files are stored next to the video."""

    __tablename__ = "video_runs"
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("videos.id", ondelete=CASCADE), index=True
    )
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete=CASCADE), index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete=CASCADE), unique=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created()


class Snapshot(Base):
    """A frozen image list and its labels. The labels live in a stored manifest."""

    __tablename__ = "snapshots"
    __table_args__ = (UniqueConstraint("project_id", "number"),)
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    number: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    manifest_key: Mapped[str] = mapped_column(String(500))
    note: Mapped[str] = mapped_column(Text, default="")
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


class SnapshotImage(Base):
    __tablename__ = "snapshot_images"
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("snapshots.id", ondelete=CASCADE), primary_key=True
    )
    image_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("images.id", ondelete=CASCADE), primary_key=True, index=True
    )


class Worker(Base):
    __tablename__ = "workers"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(100), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    is_local: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[str] = mapped_column(String(32), default="")
    hardware: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    telemetry: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    last_seen_at: Mapped[datetime | None] = _time()
    created_at: Mapped[datetime] = _created()


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_queue", "status", "priority", "created_at"),)
    id: Mapped[uuid.UUID] = _id()
    type: Mapped[str] = mapped_column(String(16))
    # heavy: training. light: scoring and predictions. server: imports and exports.
    lane: Mapped[str] = mapped_column(String(8))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete=CASCADE), index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=0)  # higher runs first
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    # Set when the user chose a machine; empty means any.
    target_worker_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workers.id", ondelete=SET_NULL)
    )
    worker_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workers.id", ondelete=SET_NULL))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_expires_at: Mapped[datetime | None] = _time()
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None] = _time()
    finished_at: Mapped[datetime | None] = _time()


class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete=CASCADE), index=True)
    at: Mapped[datetime] = _created()
    line: Mapped[str] = mapped_column(Text)


class Model(Base):
    __tablename__ = "models"
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    name: Mapped[str] = mapped_column(String(200))
    task: Mapped[str] = mapped_column(String(16))
    architecture: Mapped[str] = mapped_column(String(64))
    classes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    onnx_key: Mapped[str] = mapped_column(String(500))
    weights_key: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    threshold: Mapped[float] = mapped_column(Float, default=0.5)
    created_at: Mapped[datetime] = _created()


class Run(Base):
    """One training run. Its status is its job's status, so they cannot disagree."""

    __tablename__ = "runs"
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    name: Mapped[str] = mapped_column(String(200))
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("snapshots.id", ondelete=CASCADE))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete=CASCADE), unique=True)
    base_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete=SET_NULL)
    )
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("models.id", ondelete=SET_NULL))
    round_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rounds.id", ondelete=SET_NULL))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


class Evaluation(Base):
    __tablename__ = "evaluations"
    __table_args__ = (UniqueConstraint("model_id", "snapshot_id", "split"),)
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete=CASCADE), index=True
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("snapshots.id", ondelete=CASCADE))
    split: Mapped[str] = mapped_column(String(8))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    mistakes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = _created()


class Prediction(Base):
    """What a model sees in an image. Shown as suggestions while labeling."""

    __tablename__ = "predictions"
    image_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("images.id", ondelete=CASCADE), primary_key=True
    )
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete=CASCADE), primary_key=True, index=True
    )
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    uncertainty: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = _created()


class Round(Base):
    """One active learning round: pick images, label them, retrain, compare."""

    __tablename__ = "rounds"
    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _project()
    number: Mapped[int] = mapped_column(Integer)
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("models.id", ondelete=SET_NULL))
    strategy: Mapped[str] = mapped_column(String(16))
    count: Mapped[int] = mapped_column(Integer)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete=SET_NULL))
    created_by: Mapped[uuid.UUID | None] = _user()
    created_at: Mapped[datetime] = _created()


class RoundItem(Base):
    __tablename__ = "round_items"
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rounds.id", ondelete=CASCADE), primary_key=True
    )
    image_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("images.id", ondelete=CASCADE), primary_key=True
    )
    rank: Mapped[int] = mapped_column(Integer)
