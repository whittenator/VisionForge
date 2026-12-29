"""Tracks: where one object is in every frame of a video section.

A track is a list of keyframes, {"frame": 12, "box": {x, y, w, h}}, in order. Between two of them
the box moves in a straight line. After the last one it stays where it is. A keyframe without a box
means the object is gone from that frame on, until a later keyframe has a box again.
`frontend/src/lib/tracks.ts` follows the same rules.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.models import Clip, Project, Track
from app.services import labels

MAX_TRACKS = 2000
MAX_KEYFRAMES = 200_000

Box = dict[str, float]


def box_at(keyframes: list[dict[str, Any]], frame: int) -> Box | None:
    before = after = None
    for key in keyframes:
        if key["frame"] > frame:
            after = key
            break
        before = key
    if before is None or before["box"] is None:
        return None
    start: Box = before["box"]
    if after is None or after["box"] is None:
        return start
    part = (frame - before["frame"]) / (after["frame"] - before["frame"])
    return {k: round(start[k] + (after["box"][k] - start[k]) * part, 2) for k in start}


def build(
    project: Project, clip: Clip, size: tuple[int, int], items: list[dict[str, Any]]
) -> list[Track]:
    """Check tracks that came from outside. Raises LabelError with a reason."""
    if project.task != "detect":
        raise labels.LabelError('Tracking works in projects of the kind "Find objects".')
    if len(items) > MAX_TRACKS or sum(len(i["keyframes"]) for i in items) > MAX_KEYFRAMES:
        raise labels.LabelError("There are too many tracks in this section.")
    known = {c.id for c in project.classes}
    built, numbers = [], set()
    for item in items:
        class_id = uuid.UUID(str(item["class_id"]))
        if class_id not in known:
            raise labels.LabelError("A track uses a class that no longer exists.")
        if item["number"] in numbers:
            raise labels.LabelError("Two tracks have the same number.")
        numbers.add(item["number"])
        built.append(
            Track(
                class_id=class_id,
                number=item["number"],
                keyframes=_keyframes(item["keyframes"], clip.frames, size),
            )
        )
    return built


def _keyframes(
    items: list[dict[str, Any]], frames: int, size: tuple[int, int]
) -> list[dict[str, Any]]:
    clean: list[dict[str, Any]] = []
    last = -1
    for item in items:
        if not last < item["frame"] < frames:
            raise labels.LabelError("The frames of a track are out of order or out of range.")
        last = item["frame"]
        box = item["box"]
        source = "model" if item.get("source") == "model" else "manual"
        clean.append(
            {
                "frame": last,
                "box": labels.clean_geometry("box", box, *size) if box else None,
                "source": source,
            }
        )
    if not clean or clean[0]["box"] is None:
        raise labels.LabelError("A track must start with a box.")
    return clean
