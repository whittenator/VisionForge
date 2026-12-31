"""Jobs about videos: looking through one, cutting sections, tracking, and running a model."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import shutil
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from vf_worker import config, scoring
from vf_worker.job import Context, JobError
from vf_worker.tracking import Object, Tracker, is_real, keyframes

OVERVIEW_PICTURES = 600
OVERVIEW_WIDTH = 320
RESULT_WIDTH = 1280
TIMELINE_STEPS = 120
UPLOADS = 4
# FFmpeg also reads playlists, which are lists of other files to open. Uploads must not do that.
CONTAINERS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mpeg,mpegvideo,asf,flv"
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
    f"protocol_whitelist;file|format_whitelist;{CONTAINERS}"
)
COLORS = [(36, 191, 251), (250, 165, 96), (128, 222, 74), (113, 113, 248), (249, 121, 232)]  # BGR


# ---------------------------------------------------------------- reading


def fetch(ctx: Context) -> Path:
    """Get the job's video, once. Later jobs about it find it in the cache."""
    if "video" not in ctx.payload:
        raise JobError("The video was deleted.")
    video = ctx.payload["video"]
    folder = config.DATA / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / str(video["id"])
    if path.exists():
        path.touch()
        return path
    if shutil.disk_usage(folder).free < video["size"] + 2 * 1024**3:
        raise JobError("There is not enough free disk space on this worker for the video.")
    partial = path.with_name(f"{path.name}.{os.getpid()}.partial")
    try:
        with partial.open("wb") as file:
            for n in range(video["parts"]):
                file.write(ctx.server.video_part(n))
                ctx.progress(0.3 * (n + 1) / video["parts"], "Getting the video")
        partial.rename(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def open_video(path: Path) -> cv2.VideoCapture:
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    if not capture.isOpened():
        raise JobError("This video cannot be read. Convert it to MP4 (H.264) and add it again.")
    return capture


def _seek(capture: cv2.VideoCapture, seconds: float) -> None:
    """Go to a moment shortly before the given one."""
    for early in (2.0, 20.0):
        target = seconds - early
        if target <= 0:
            break
        capture.set(cv2.CAP_PROP_POS_MSEC, target * 1000)
        if capture.grab() and capture.get(cv2.CAP_PROP_POS_MSEC) / 1000 <= seconds:
            return
    capture.set(cv2.CAP_PROP_POS_FRAMES, 0)


def frames(path: Path, start: float, count: int, fps: float) -> Iterator[tuple[int, np.ndarray]]:
    """Yield `count` pictures at even steps from `start`: at each moment, what the video shows then.

    Goes by the time of each frame, not by its number. In recordings with uneven frame times,
    counting frames would drift further from the right moment the longer the video is.
    """
    capture = open_video(path)
    try:
        if start > 0:
            _seek(capture, start)
        n = 0
        time = 0.0
        shown: Any = None
        while n < count and capture.grab():
            time = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
            # This frame starts at `time`, so every earlier moment still shows the one before.
            while shown is not None and n < count and start + n / fps < time - 1e-3:
                yield n, shown
                n += 1
            ok, picture = capture.retrieve()
            shown = picture if ok else shown
        # The last frame stays on screen for as long as any other.
        end = time + 1 / max(capture.get(cv2.CAP_PROP_FPS), 1)
        while shown is not None and n < count and start + n / fps < end:
            yield n, shown
            n += 1
    finally:
        capture.release()


def to_image(picture: np.ndarray) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB))


def _jpeg(picture: np.ndarray, quality: int) -> bytes:
    ok, data = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise JobError("A picture could not be saved.")
    return data.tobytes()


# ---------------------------------------------------------------- jobs


def look_through(ctx: Context) -> dict[str, Any]:
    """Find out how long a video is, and make an overview of small pictures."""
    path = fetch(ctx)
    capture = open_video(path)
    fps = capture.get(cv2.CAP_PROP_FPS)
    count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
    ok, first = capture.read()
    if not ok:
        raise JobError("This video has no readable pictures. Convert it to MP4 and add it again.")
    if not 1 <= fps <= 240:
        fps = 25.0
    duration = count / fps if count > 1 else _measure(ctx, capture)
    height, width = first.shape[:2]

    interval = max(1.0, duration / OVERVIEW_PICTURES)
    size = (OVERVIEW_WIDTH, max(1, round(height * OVERVIEW_WIDTH / width)))
    pictures = max(1, math.ceil(duration / interval))
    picture = first
    for n in range(pictures):
        if n:
            capture.set(cv2.CAP_PROP_POS_MSEC, n * interval * 1000)
            ok, found = capture.read()
            picture = found if ok else picture  # a damaged spot shows the picture before it
        small = cv2.resize(picture, size, interpolation=cv2.INTER_AREA)
        ctx.server.send(f"{n}.jpg", _jpeg(small, 75))
        ctx.progress(0.3 + 0.7 * n / pictures, "Making an overview")
    capture.release()
    return {
        "fps": round(fps, 3),
        "duration": round(duration, 3),
        "width": width,
        "height": height,
        "interval": interval,
        "pictures": pictures,
    }


def _measure(ctx: Context, capture: cv2.VideoCapture) -> float:
    """For recordings that do not say how long they are: go through all of it."""
    ctx.progress(0.3, "Measuring the length")
    last = 0.0
    while capture.grab():
        last = max(last, capture.get(cv2.CAP_PROP_POS_MSEC) / 1000)
    return max(last, 0.1)


def cut(ctx: Context) -> dict[str, Any]:
    """Turn a section into JPEG pictures."""
    clip = ctx.payload["clip"]
    path = fetch(ctx)
    count = math.floor((clip["end"] - clip["start"]) * clip["fps"])
    done = 0
    with ThreadPoolExecutor(UPLOADS) as pool:
        waiting = []
        for n, picture in frames(path, clip["start"], count, clip["fps"]):
            waiting.append(pool.submit(ctx.server.send, f"{n:06}.jpg", _jpeg(picture, 92)))
            done = n + 1
            if len(waiting) >= 4 * UPLOADS:  # do not collect a whole section in memory
                waiting.pop(0).result()
            if n % 10 == 0:
                ctx.progress(0.3 + 0.7 * n / count, f"Cut {n} of {count} frames")
        for upload in waiting:
            upload.result()
    if done < 2:
        raise JobError("The video has no readable pictures in this section.")
    return {"frames": done}


def track(ctx: Context) -> dict[str, Any]:
    """Follow every object the model finds through a section."""
    predictor = scoring._model(ctx)
    clip, threshold = ctx.payload["clip"], ctx.payload["model"]["threshold"]
    total = clip["frames"]
    tracker = Tracker(threshold, clip["fps"])
    finished: list[Object] = []
    with ThreadPoolExecutor(8) as pool:
        for start in range(0, total, scoring.BATCH):
            numbers = range(start, min(start + scoring.BATCH, total))
            for n, data in zip(numbers, pool.map(ctx.server.frame, numbers), strict=True):
                with Image.open(io.BytesIO(data)) as picture:
                    finished += tracker.update(n, predictor(picture.convert("RGB")))[1]
                ctx.progress(n / total, f"Looked at {n} of {total} frames")
    objects = [o for o in finished + tracker.active if is_real(o, threshold)]
    objects.sort(key=lambda o: (o.first, o.number))
    found = [{"class_id": o.class_id, "keyframes": keyframes(o, total)} for o in objects]
    ctx.server.send("tracks.json", json.dumps(found).encode())
    return {"tracks": len(found)}


def run_model(ctx: Context) -> dict[str, Any]:
    """Run a model over a whole video: a marked video, a table and a summary."""
    predictor = scoring._model(ctx)
    path = fetch(ctx)
    info, threshold = ctx.payload["video"]["info"], ctx.payload["model"]["threshold"]
    names = {c["id"]: c["name"] for c in predictor.classes}
    color = {c["id"]: COLORS[n % len(COLORS)] for n, c in enumerate(predictor.classes)}
    fps = min(ctx.payload["fps"], info["fps"])
    count = max(1, math.floor(info["duration"] * fps))
    scale = min(1.0, RESULT_WIDTH / info["width"])
    # The video format needs even sizes.
    size = (
        max(2, int(info["width"] * scale) // 2 * 2),
        max(2, int(info["height"] * scale) // 2 * 2),
    )
    film, table = ctx.folder / "video.webm", ctx.folder / "objects.csv"
    writer = cv2.VideoWriter(str(film), cv2.VideoWriter.fourcc(*"VP80"), fps, size)
    if not writer.isOpened():
        raise JobError("This worker cannot write videos.")

    tracker = Tracker(threshold, fps)
    objects: Counter[str] = Counter()
    steps = min(TIMELINE_STEPS, count)
    timeline: dict[str, list[int]] = defaultdict(lambda: [0] * steps)
    seen = 0
    with table.open("w", newline="", encoding="utf-8") as file:
        rows = csv.writer(file)
        rows.writerow(("seconds", "object", "class", "score", "x", "y", "width", "height"))
        for n, picture in frames(path, 0, count, fps):
            seen = n + 1
            here, gone = tracker.update(n, predictor(to_image(picture)))
            objects.update(names[o.class_id] for o in gone if is_real(o, threshold))
            present: Counter[str] = Counter()
            canvas = cv2.resize(picture, size, interpolation=cv2.INTER_AREA)
            for o in here:
                x0, y0, x1, y1 = o.box
                score, name = o.seen[-1][2], names[o.class_id]
                present[name] += 1
                cells = (x0, y0, x1 - x0, y1 - y0)
                rows.writerow(
                    (round(n / fps, 3), o.number, name, score, *(round(float(v), 1) for v in cells))
                )
                _draw(canvas, o, name, color[o.class_id], size[0] / picture.shape[1])
            writer.write(canvas)
            step = n * steps // count
            for name, amount in present.items():
                timeline[name][step] = max(timeline[name][step], amount)
            if n % 5 == 0:
                ctx.progress(0.3 + 0.65 * n / count, f"Looked at {n / fps / 60:.1f} minutes")
    writer.release()
    if not seen:
        raise JobError("The video has no readable pictures.")
    objects.update(names[o.class_id] for o in tracker.active if is_real(o, threshold))
    ctx.progress(0.96, "Saving the result")
    ctx.server.upload("video.webm", film)
    ctx.server.upload("objects.csv", table)
    return {
        "objects": dict(objects),
        "timeline": dict(timeline),
        "duration": round(seen / fps, 3),
        "fps": fps,
    }


def _draw(canvas: np.ndarray, o: Object, name: str, color: tuple[int, ...], scale: float) -> None:
    x0, y0, x1, y1 = (int(round(v * scale)) for v in o.box)
    cv2.rectangle(canvas, (x0, y0), (x1, y1), color, 2)
    # OpenCV's font only has these characters.
    text = f"{name.encode('ascii', 'replace').decode()} {o.number}"
    (width, height), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
    top = max(0, y0 - height - 8)
    cv2.rectangle(canvas, (x0, top), (x0 + width + 6, top + height + 8), color, -1)
    cv2.putText(
        canvas, text, (x0 + 3, top + height + 3), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1,
        cv2.LINE_AA,
    )  # fmt: skip
