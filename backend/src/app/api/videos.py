"""Videos: uploading, sections, tracks and running a model over a recording."""

from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.api.common import get_or_404, get_project, pick
from app.api.jobs import job_out
from app.db import get_db
from app.models import Clip, Image, Job, Model, Track, User, Video, VideoRun
from app.security import annotator, developer, viewer
from app.services import audit, jobs, labels, tracks, videos
from app.settings import get_settings

router = APIRouter(prefix="/api", tags=["videos"])
KEEP_FREE = 5 * 1024**3  # what the server itself needs to go on working


class NewVideo(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    size: int = Field(gt=0)


class NewClip(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    fps: float = Field(gt=0, le=60)


class Box(BaseModel):
    x: float
    y: float
    w: float
    h: float


class Keyframe(BaseModel):
    frame: int = Field(ge=0)
    box: Box | None
    source: Literal["manual", "model"] = "manual"


class TrackBody(BaseModel):
    number: int = Field(ge=1, le=1_000_000)
    class_id: uuid.UUID
    keyframes: list[Keyframe] = Field(min_length=1)


class SaveTracks(BaseModel):
    tracks: list[TrackBody] = Field(max_length=tracks.MAX_TRACKS)
    revision: int


class UseFrames(BaseModel):
    every: int = Field(1, ge=1)
    labeled: bool = True


class NewRun(BaseModel):
    model_id: uuid.UUID
    fps: float = Field(5, gt=0, le=60)


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(422, str(exc))


def _job(db: Session, job_id: uuid.UUID | None) -> dict[str, Any] | None:
    job = db.get(Job, job_id) if job_id else None
    return job_out(job) if job else None


def video_out(db: Session, video: Video) -> dict[str, Any]:
    return {
        **pick(video, "id", "project_id", "filename", "size_bytes", "parts", "received"),
        **pick(video, "info", "created_at"),
        "part_size": videos.PART_SIZE,
        "job": _job(db, video.job_id),
    }


def clip_out(db: Session, clip: Clip) -> dict[str, Any]:
    return {
        **pick(clip, "id", "project_id", "video_id", "start", "end", "fps", "frames", "revision"),
        **pick(clip, "finished_revision", "created_at"),
        "job": _job(db, clip.job_id),
    }


# ---------------------------------------------------------------- videos


@router.get("/projects/{project_id}/videos")
def list_videos(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> list[dict[str, Any]]:
    counts = {
        key: count
        for key, count in db.execute(
            select(Clip.video_id, func.count())
            .where(Clip.project_id == project_id)
            .group_by(Clip.video_id)
        )
    }
    query = select(Video).where(Video.project_id == project_id).order_by(Video.created_at.desc())
    return [{**video_out(db, v), "sections": counts.get(v.id, 0)} for v in db.scalars(query)]


@router.post("/projects/{project_id}/videos", status_code=201)
def start_video(
    project_id: uuid.UUID,
    body: NewVideo,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    limit = get_settings().max_video_gb
    if body.size > limit * 1024**3:
        raise HTTPException(413, f"Videos can be at most {limit} GB.")
    if body.size > shutil.disk_usage(tempfile.gettempdir()).free - KEEP_FREE:
        raise HTTPException(
            507, "There is not enough free disk space on the server for this video."
        )
    project = get_project(db, project_id)
    return video_out(db, videos.start_upload(db, project, body.filename, body.size, user))


@router.put("/videos/{video_id}/parts/{number}")
async def upload_part(
    video_id: uuid.UUID,
    number: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    db.close()  # do not hold a connection while a slow upload arrives
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > videos.PART_SIZE:
            raise HTTPException(413, "This part is too large.")

    def store() -> dict[str, Any]:
        try:
            video = videos.receive_part(db, video_id, number, bytes(data), user)
        except videos.VideoError as exc:
            raise _bad(exc) from exc
        return video_out(db, video)

    return await run_in_threadpool(store)


@router.get("/videos/{video_id}")
def read_video(
    video_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    video = get_or_404(db, Video, video_id, "Video")
    clips = db.scalars(select(Clip).where(Clip.video_id == video.id).order_by(Clip.start, Clip.id))
    tracked = {
        key: count
        for key, count in db.execute(
            select(Track.clip_id, func.count())
            .join(Clip, Clip.id == Track.clip_id)
            .where(Clip.video_id == video.id)
            .group_by(Track.clip_id)
        )
    }
    runs = db.execute(
        select(VideoRun, Model.name)
        .join(Model, Model.id == VideoRun.model_id)
        .where(VideoRun.video_id == video.id)
        .order_by(VideoRun.created_at.desc())
    )
    return {
        **video_out(db, video),
        "clips": [{**clip_out(db, c), "tracks": tracked.get(c.id, 0)} for c in clips],
        "runs": [
            {**pick(r, "id", "summary", "created_at"), "model": name, "job": _job(db, r.job_id)}
            for r, name in runs
        ],
    }


@router.delete("/videos/{video_id}", status_code=204)
def delete_video(
    video_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(developer)
) -> None:
    video = get_or_404(db, Video, video_id, "Video")
    audit.record(db, user, "video.delete", video.filename)
    videos.delete(db, video)


@router.get("/videos/{video_id}/overview/{number}")
def overview_picture(
    video_id: uuid.UUID,
    number: int,
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> StreamingResponse:
    key = videos.overview_key(get_or_404(db, Video, video_id, "Video"), number)
    db.close()
    return storage.stream(request, key, "image/jpeg")


# ---------------------------------------------------------------- sections


@router.post("/videos/{video_id}/clips", status_code=201)
def cut_clip(
    video_id: uuid.UUID,
    body: NewClip,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    video = get_or_404(db, Video, video_id, "Video")
    try:
        return clip_out(db, videos.cut(db, video, body.start, body.end, body.fps, user))
    except videos.VideoError as exc:
        raise _bad(exc) from exc


@router.get("/clips/{clip_id}")
def read_clip(
    clip_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(viewer)
) -> dict[str, Any]:
    clip = get_or_404(db, Clip, clip_id, "Section")
    video = get_or_404(db, Video, clip.video_id, "Video")
    return {
        **clip_out(db, clip),
        "filename": video.filename,
        "width": (video.info or {}).get("width", 0),
        "height": (video.info or {}).get("height", 0),
        "tracks": [pick(t, "number", "class_id", "keyframes") for t in clip.tracks],
        "images": db.scalar(
            select(func.count()).where(Image.clip_id == clip.id, Image.deleted_at.is_(None))
        ),
        "can_track": videos.newest_model(db, clip.project_id) is not None,
    }


@router.delete("/clips/{clip_id}", status_code=204)
def delete_clip(
    clip_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(developer)
) -> None:
    videos.delete_clip(db, get_or_404(db, Clip, clip_id, "Section"))


@router.get("/clips/{clip_id}/frames/{number}")
def clip_frame(
    clip_id: uuid.UUID,
    number: int,
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> StreamingResponse:
    key = videos.frame_key(get_or_404(db, Clip, clip_id, "Section"), number)
    db.close()
    return storage.stream(request, key, "image/jpeg")


@router.put("/clips/{clip_id}/tracks")
def save_tracks(
    clip_id: uuid.UUID,
    body: SaveTracks,
    db: Session = Depends(get_db),
    _: User = Depends(annotator),
) -> dict[str, int]:
    clip = db.scalar(select(Clip).where(Clip.id == clip_id).with_for_update())
    if clip is None:
        raise HTTPException(404, "Section not found.")
    if clip.revision != body.revision:
        raise HTTPException(
            409,
            "Someone else changed this section while you had it open. Reload to see their tracks.",
        )
    info = get_or_404(db, Video, clip.video_id, "Video").info or {}
    size = (info.get("width", 0), info.get("height", 0))
    try:
        items = [t.model_dump() for t in body.tracks]
        clip.tracks = tracks.build(get_project(db, clip.project_id), clip, size, items)
    except labels.LabelError as exc:
        raise _bad(exc) from exc
    clip.revision += 1
    db.commit()
    return {"revision": clip.revision}


@router.post("/clips/{clip_id}/track", status_code=202)
def track_clip(
    clip_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(annotator)
) -> dict[str, Any]:
    """Let the project's newest model follow the objects in a section."""
    clip = get_or_404(db, Clip, clip_id, "Section")
    if get_project(db, clip.project_id).task != "detect" or not clip.frames:
        raise HTTPException(409, "There is nothing to track here.")
    model = videos.newest_model(db, clip.project_id)
    if model is None:
        raise HTTPException(409, "Train a model first. It can then track objects by itself.")
    payload = {"clip_id": str(clip.id), "model_id": str(model.id)}
    title = f"Track objects with {model.name}"
    job = jobs.create(db, "track", title, payload, project_id=clip.project_id, user_id=user.id)
    db.commit()
    return job_out(job)


@router.get("/clips/{clip_id}/found/{job_id}")
def found_tracks(
    clip_id: uuid.UUID,
    job_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(annotator),
) -> list[dict[str, Any]]:
    """What automatic tracking found, for the editor to add."""
    clip = get_or_404(db, Clip, clip_id, "Section")
    job = get_or_404(db, Job, job_id, "Result")
    if job.type != "track" or job.payload["clip_id"] != str(clip.id) or job.status != "succeeded":
        raise HTTPException(404, "Result not found.")
    current = {str(c.id) for c in get_project(db, clip.project_id).classes}
    items = json.loads(storage.get_bytes(videos.found_key(clip, job.id)))
    return [t for t in items if t["class_id"] in current]


@router.post("/clips/{clip_id}/use", status_code=202)
def use_frames(
    clip_id: uuid.UUID,
    body: UseFrames,
    db: Session = Depends(get_db),
    user: User = Depends(annotator),
) -> dict[str, Any]:
    """Turn frames into images of the project."""
    clip = get_or_404(db, Clip, clip_id, "Section")
    if not clip.frames:
        raise HTTPException(409, "Wait until the section is ready.")
    if body.labeled and get_project(db, clip.project_id).task != "detect":
        raise HTTPException(422, "Tracks are only used in projects that find objects.")
    payload = {"clip_id": str(clip.id), **body.model_dump()}
    job = jobs.create(
        db,
        "frames",
        "Add frames to the images",
        payload,
        project_id=clip.project_id,
        user_id=user.id,
    )
    db.commit()
    return job_out(job)


# ---------------------------------------------------------------- running a model


@router.post("/videos/{video_id}/runs", status_code=202)
def run_model(
    video_id: uuid.UUID,
    body: NewRun,
    db: Session = Depends(get_db),
    user: User = Depends(developer),
) -> dict[str, Any]:
    video = get_or_404(db, Video, video_id, "Video")
    model = get_or_404(db, Model, body.model_id, "Model")
    if model.project_id != video.project_id:
        raise HTTPException(404, "Model not found.")
    if model.task == "classify":
        raise HTTPException(422, "Models that sort whole images cannot run on a video yet.")
    if video.info is None:
        raise HTTPException(409, "Wait until VisionForge has looked through the video.")
    payload = {"video_id": str(video.id), "model_id": str(model.id), "fps": body.fps}
    job = jobs.create(
        db,
        "video_run",
        f"Run {model.name} on {video.filename}"[:300],
        payload,
        project_id=video.project_id,
        user_id=user.id,
    )
    run = VideoRun(project_id=video.project_id, video_id=video.id, model_id=model.id, job_id=job.id)
    db.add(run)
    db.commit()
    return {"id": run.id, "job": job_out(job)}


@router.get("/video-runs/{run_id}/{kind}")
def run_file(
    run_id: uuid.UUID,
    kind: Literal["video", "objects"],
    request: Request,
    download: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> StreamingResponse:
    run = get_or_404(db, VideoRun, run_id, "Result")
    file, mime = {
        "video": ("video.webm", "video/webm"),
        "objects": ("objects.csv", "text/csv"),
    }[kind]
    key = videos.run_key(run, file)
    stem = get_or_404(db, Video, run.video_id, "Video").filename.rsplit(".", 1)[0]
    db.close()
    name = f"{stem}-{file}" if download or kind == "objects" else None
    return storage.stream(request, key, mime, download_as=name)


@router.delete("/video-runs/{run_id}", status_code=204)
def delete_run(
    run_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(developer)
) -> None:
    videos.delete_run(db, get_or_404(db, VideoRun, run_id, "Result"))
