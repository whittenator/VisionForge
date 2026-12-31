"""Videos: storing them in parts, cutting sections, and turning frames into images."""

from __future__ import annotations

import hashlib
import math
import uuid
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.models import Annotation, Clip, Image, Job, Model, Project, User, Video, VideoRun, now
from app.services import images, jobs, labels, tracks

PART_SIZE = 16 * 1024 * 1024
MAX_FRAMES = 3000
MIN_FRAMES = 2
SNIFF = 400
RUN_FILES = ("video.webm", "objects.csv")

Progress = Callable[[float, str], None]


class VideoError(ValueError):
    """Something the person can do something about."""


def looks_like_video(head: bytes) -> bool:
    """Whether a file starts like a video container.

    Playlists are not accepted: they are text that tells the reader to open other files.
    """
    return (
        head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip")  # MP4, MOV
        or head.startswith((b"\x1a\x45\xdf\xa3", b"FLV\x01"))  # MKV, WebM; Flash
        or (head[:4] == b"RIFF" and head[8:12] == b"AVI ")
        or head.startswith((b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3"))  # MPEG
        or head.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11")  # WMV
        or (len(head) > 376 and head[0] == head[188] == head[376] == 0x47)  # TS
        or (len(head) > 388 and head[4] == head[196] == head[388] == 0x47)  # M2TS
    )


# ---------------------------------------------------------------- files


def folder(video: Video) -> str:
    return f"projects/{video.project_id}/videos/{video.id}/"


def part_key(video: Video, number: int) -> str:
    return f"{folder(video)}source/{number:06}"


def overview_key(video: Video, number: int) -> str:
    return f"{folder(video)}overview/{number:06}.jpg"


def clip_folder(clip: Clip) -> str:
    return f"projects/{clip.project_id}/videos/{clip.video_id}/sections/{clip.id}/"


def frame_key(clip: Clip, number: int) -> str:
    return f"{clip_folder(clip)}frames/{number:06}.jpg"


def found_key(clip: Clip, job_id: uuid.UUID) -> str:
    return f"{clip_folder(clip)}found/{job_id}.json"


def run_key(run: VideoRun, name: str) -> str:
    return f"projects/{run.project_id}/videos/{run.video_id}/runs/{run.id}/{name}"


def output_key(db: Session, job: Job, name: str) -> str | None:
    """Where a worker's file for this job belongs, or None if it is not expected."""
    stem, _, suffix = name.partition(".")
    if job.type == "video" and suffix == "jpg" and stem.isdecimal():
        video = db.get(Video, uuid.UUID(job.payload["video_id"]))
        return overview_key(video, int(stem)) if video else None
    if job.type in ("clip", "track"):
        clip = db.get(Clip, uuid.UUID(job.payload["clip_id"]))
        if clip is None:
            return None
        if job.type == "clip" and suffix == "jpg" and stem.isdecimal() and int(stem) < MAX_FRAMES:
            return frame_key(clip, int(stem))
        if job.type == "track" and name == "tracks.json":
            return found_key(clip, job.id)
    if job.type == "video_run" and name in RUN_FILES:
        run = db.scalar(select(VideoRun).where(VideoRun.job_id == job.id))
        return run_key(run, name) if run else None
    return None


# ---------------------------------------------------------------- jobs


def start_upload(db: Session, project: Project, filename: str, size: int, user: User) -> Video:
    """Begin an upload, or find the unfinished one of the same file to continue with."""
    unfinished = db.scalar(
        select(Video)
        .where(
            Video.project_id == project.id,
            Video.filename == filename,
            Video.size_bytes == size,
            Video.received < Video.parts,
            Video.created_by == user.id,
        )
        .limit(1)
    )
    if unfinished is not None:
        return unfinished
    video = Video(
        project_id=project.id,
        filename=filename,
        size_bytes=size,
        parts=math.ceil(size / PART_SIZE),
        created_by=user.id,
    )
    db.add(video)
    db.commit()
    return video


def part_size(video: Video, number: int) -> int:
    return min(PART_SIZE, video.size_bytes - number * PART_SIZE)


def receive_part(db: Session, video_id: uuid.UUID, number: int, data: bytes, user: User) -> Video:
    video = db.scalar(select(Video).where(Video.id == video_id).with_for_update())
    if video is None:
        raise VideoError("This video was deleted.")
    if number < video.received:
        return video  # sent again because the answer got lost
    if number > video.received or number >= video.parts:
        raise VideoError("The parts of the video arrived out of order. Start the upload again.")
    if len(data) != part_size(video, number):
        raise VideoError("A part of the video arrived incomplete.")
    if number == 0 and not looks_like_video(data[:SNIFF]):
        db.delete(video)
        db.commit()
        raise VideoError("This is not a video VisionForge can read. Try MP4, MOV, MKV or AVI.")
    storage.put_bytes(part_key(video, number), data)
    video.received = number + 1
    if video.received == video.parts:
        job = jobs.create(
            db,
            "video",
            f"Look through {video.filename}"[:300],
            {"video_id": str(video.id)},
            project_id=video.project_id,
            user_id=user.id,
        )
        video.job_id = job.id
    db.commit()
    return video


def cut(db: Session, video: Video, start: float, end: float, fps: float, user: User) -> Clip:
    info = video.info
    if info is None:
        raise VideoError("Wait until VisionForge has looked through the video.")
    end = min(end, info["duration"])
    fps = min(fps, info["fps"])
    frames = math.floor((end - start) * fps)
    if frames < MIN_FRAMES:
        raise VideoError("Choose a longer section.")
    if frames > MAX_FRAMES:
        raise VideoError(
            f"This section would have {frames:,} frames. The most is {MAX_FRAMES:,}. "
            "Choose a shorter section or fewer frames per second."
        )
    clip = Clip(
        project_id=video.project_id,
        video_id=video.id,
        start=start,
        end=end,
        fps=fps,
        created_by=user.id,
    )
    db.add(clip)
    db.flush()
    job = jobs.create(
        db,
        "clip",
        f"Cut a section from {video.filename}"[:300],
        {"video_id": str(video.id), "clip_id": str(clip.id)},
        project_id=video.project_id,
        user_id=user.id,
    )
    clip.job_id = job.id
    db.commit()
    return clip


def describe(db: Session, job: Job, payload: dict[str, Any]) -> None:
    """Add what a worker needs for a job about a video."""
    if "clip_id" in payload and (clip := db.get(Clip, uuid.UUID(payload["clip_id"]))):
        payload["clip"] = {
            "start": clip.start,
            "end": clip.end,
            "fps": clip.fps,
            "frames": clip.frames,
        }
    if "video_id" in payload and (video := db.get(Video, uuid.UUID(payload["video_id"]))):
        payload["video"] = {
            "id": str(video.id),
            "parts": video.parts,
            "size": video.size_bytes,
            "info": video.info,
        }


def apply(db: Session, job: Job, result: dict[str, Any]) -> dict[str, Any]:
    """Store the outcome of a finished job. Raises VideoError if something is missing."""
    if job.type == "video":
        video = db.get(Video, uuid.UUID(job.payload["video_id"]))
        if video is None:
            raise VideoError("The video was deleted.")
        fields = ("fps", "duration", "width", "height", "interval", "pictures")
        video.info = {f: result[f] for f in fields}
        return {}
    if job.type in ("clip", "track"):
        clip = db.get(Clip, uuid.UUID(job.payload["clip_id"]))
        if clip is None:
            raise VideoError("The section was deleted.")
        if job.type == "track":
            return {"tracks": int(result["tracks"])}
        stored = sum(1 for _ in storage.list_objects(f"{clip_folder(clip)}frames/"))
        count = int(result["frames"])
        if not MIN_FRAMES <= count <= stored:
            raise VideoError("The video has no readable pictures in this section.")
        clip.frames = count
        return {}
    run = db.scalar(select(VideoRun).where(VideoRun.job_id == job.id))
    if run is None:
        raise VideoError("The video was deleted.")
    run.summary = result
    return {}


def delete(db: Session, video: Video) -> None:
    prefix = folder(video)
    clips = select(Clip.id).where(Clip.video_id == video.id)
    for clip in db.scalars(select(Clip).where(Clip.id.in_(clips))):
        _stop_jobs(db, "clip_id", clip.id)
    _stop_jobs(db, "video_id", video.id)
    db.delete(video)
    db.commit()
    storage.delete_prefix(prefix)


def delete_clip(db: Session, clip: Clip) -> None:
    prefix = clip_folder(clip)
    _stop_jobs(db, "clip_id", clip.id)
    db.delete(clip)
    db.commit()
    storage.delete_prefix(prefix)


def delete_run(db: Session, run: VideoRun) -> None:
    prefix = run_key(run, "")
    job = db.get(Job, run.job_id)
    if job:
        jobs.cancel(db, job)
    db.delete(run)
    db.commit()
    storage.delete_prefix(prefix)


def _stop_jobs(db: Session, name: str, key: uuid.UUID) -> None:
    query = select(Job).where(
        Job.status.in_(("queued", "running")), Job.payload[name].astext == str(key)
    )
    for job in db.scalars(query):
        jobs.cancel(db, job)


def newest_model(db: Session, project_id: uuid.UUID) -> Model | None:
    return db.scalar(
        select(Model)
        .where(Model.project_id == project_id)
        .order_by(Model.created_at.desc())
        .limit(1)
    )


# ---------------------------------------------------------------- frames become images


def clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600:02}h{whole % 3600 // 60:02}m{whole % 60:02}s"


def use_frames(
    db: Session,
    clip: Clip,
    every: int,
    labeled: bool,
    user_id: uuid.UUID | None,
    progress: Progress,
) -> dict[str, Any]:
    """Add every n-th frame to the project's images, with the labels from the tracks.

    Doing it again updates the labels, except on images that someone has changed by hand.
    """
    project = db.get_one(Project, clip.project_id)
    video = db.get_one(Video, clip.video_id)
    existing = {
        i.frame: i
        for i in db.scalars(select(Image).where(Image.clip_id == clip.id))
        if i.frame is not None
    }
    # Also those chosen earlier with another setting, or they would keep outdated labels.
    earlier = (f for f, i in existing.items() if i.from_tracks and i.deleted_at is None)
    wanted = sorted({*range(0, clip.frames, every), *earlier})
    revision = clip.revision
    paths = [(t.number, t.class_id, t.keyframes) for t in clip.tracks]
    stem = PurePosixPath(video.filename).stem[:200]
    added = updated = kept = 0
    for n, frame in enumerate(wanted):
        progress(n / len(wanted), f"Added {n} of {len(wanted)} frames")
        image = existing.get(frame)
        if image is None:
            name = f"{stem}-{clock(clip.start + frame / clip.fps)}-{frame:04}.jpg"
            image = images.store(
                db,
                project,
                name,
                storage.get_bytes(frame_key(clip, frame)),
                # Two frames of a still scene can be the same file, and both count.
                hashlib.sha256(f"{clip.id}/{frame}".encode()).hexdigest(),
                clip_id=clip.id,
                frame=frame,
            )
            added += 1
        else:
            image.deleted_at = None  # brought back after being removed
            if not image.from_tracks and image.status != "unlabeled":
                kept += 1
                continue
            updated += 1
        if labeled:
            image.annotations = [
                Annotation(
                    class_id=class_id,
                    type="box",
                    geometry=labels.clean_geometry("box", box, image.width, image.height),
                    source="manual",
                    track=number,
                    position=position,
                    created_by=user_id,
                )
                for position, (number, class_id, keyframes) in enumerate(paths)
                if (box := tracks.box_at(keyframes, frame))
            ]
            image.revision += 1
            image.status, image.from_tracks = "labeled", True
            image.review, image.review_note = None, ""
            image.labeled_by, image.labeled_at = user_id, now()
        db.commit()
    if labeled:
        clip.finished_revision = revision
        db.commit()
    return {"added": added, "updated": updated, "kept": kept}
