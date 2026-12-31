"""Following objects from frame to frame.

The method is the one published as ByteTrack: match sure detections to known objects first, then use
the unsure ones to keep objects alive that are partly hidden. Objects are only matched within a class.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

UNSURE = 0.1  # detections below this score are ignored
KEEP_SECONDS = 2.0  # how long an object may be hidden
SAME_OBJECT = 0.8  # overlap at which two detections in one frame are the same thing
REACH = 0.5  # how far around a box to look, for objects that move a lot between frames


def overlap(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Intersection over union of every pair of [x0, y0, x1, y1] boxes."""
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    low = np.maximum(a[:, None, :2], b[None, :, :2])
    high = np.minimum(a[:, None, 2:], b[None, :, 2:])
    shared = np.clip(high - low, 0, None).prod(2)
    size_a, size_b = ((x[:, 2:] - x[:, :2]).prod(1) for x in (a, b))
    return shared / np.maximum(size_a[:, None] + size_b[None] - shared, 1e-9)


def grown(boxes: np.ndarray) -> np.ndarray:
    margin = (boxes[:, 2:] - boxes[:, :2]) * REACH
    return np.hstack([boxes[:, :2] - margin, boxes[:, 2:] + margin])


class Object:
    def __init__(self, number: int, class_id: str, frame: int, box: np.ndarray) -> None:
        self.number = number
        self.class_id = class_id
        self.first = self.last = frame
        self.box = box
        self.speed = np.zeros(4)
        self.seen: list[tuple[int, np.ndarray, float]] = []

    def expected(self, frame: int) -> np.ndarray:
        """Where it should be now. Only the position moves on, the size stays."""
        shift = (self.speed[:2] + self.speed[2:]) / 2 * (frame - self.last)
        return self.box + np.tile(shift, 2)

    def update(self, frame: int, box: np.ndarray, score: float) -> None:
        if self.seen:
            speed = (box - self.box) / (frame - self.last)
            self.speed = speed if len(self.seen) == 1 else 0.5 * self.speed + 0.5 * speed
        self.box, self.last = box, frame
        self.seen.append((frame, box, score))


class Tracker:
    def __init__(self, threshold: float, fps: float) -> None:
        self.threshold = threshold
        self.patience = max(1, round(KEEP_SECONDS * fps))
        self.active: list[Object] = []
        self._count = 0

    def update(self, frame: int, items: list[dict[str, Any]]) -> tuple[list[Object], list[Object]]:
        """Take one frame's detections. Returns the objects in it, and those now gone for good."""
        items = _without_doubles([i for i in items if i["score"] >= UNSURE])
        boxes = np.array([corners(i) for i in items]).reshape(-1, 4)
        sure = [n for n, i in enumerate(items) if i["score"] >= self.threshold]
        unsure = [n for n, i in enumerate(items) if i["score"] < self.threshold]

        waiting = list(self.active)
        found: list[Object] = []
        for candidates, reach, least in (
            (sure, False, 0.2),
            (unsure, False, 0.4),
            (sure, True, 0.1),
        ):
            candidates[:], waiting = self._match(
                frame, waiting, items, boxes, candidates, reach, least, found
            )
        for n in sure:
            self._count += 1
            new = Object(self._count, items[n]["class_id"], frame, boxes[n])
            new.update(frame, boxes[n], items[n]["score"])
            self.active.append(new)
            found.append(new)
        gone = [o for o in self.active if frame - o.last >= self.patience]
        self.active = [o for o in self.active if frame - o.last < self.patience]
        return found, gone

    @staticmethod
    def _match(
        frame: int,
        objects: list[Object],
        items: list[dict[str, Any]],
        boxes: np.ndarray,
        candidates: list[int],
        reach: bool,
        least: float,
        found: list[Object],
    ) -> tuple[list[int], list[Object]]:
        """Pair objects with detections. Returns the detections and objects left over."""
        if not objects or not candidates:
            return candidates, objects
        expected = np.array([o.expected(frame) for o in objects])
        offered = boxes[candidates]
        fit = overlap(grown(expected), grown(offered)) if reach else overlap(expected, offered)
        same = np.array([[o.class_id == items[n]["class_id"] for n in candidates] for o in objects])
        fit = np.where(same & (fit >= least), fit, 0.0)
        taken_objects, taken_items = set(), set()
        for row, column in zip(*linear_sum_assignment(-fit), strict=True):
            if fit[row, column] > 0:
                n = candidates[column]
                objects[row].update(frame, boxes[n], items[n]["score"])
                found.append(objects[row])
                taken_objects.add(row)
                taken_items.add(column)
        return (
            [n for c, n in enumerate(candidates) if c not in taken_items],
            [o for r, o in enumerate(objects) if r not in taken_objects],
        )


def corners(item: dict[str, Any]) -> list[float]:
    shape = item["geometry"]
    if item["type"] == "polygon":
        xs, ys = zip(*shape["points"], strict=True)
        return [min(xs), min(ys), max(xs), max(ys)]
    return [shape["x"], shape["y"], shape["x"] + shape["w"], shape["y"] + shape["h"]]


def _without_doubles(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop the less certain of two answers about the same thing, whatever their classes."""
    items = sorted(items, key=lambda i: -i["score"])
    boxes = np.array([corners(i) for i in items]).reshape(-1, 4)
    fit = overlap(boxes, boxes)
    kept: list[int] = []
    for n in range(len(items)):
        if not kept or fit[n, kept].max() < SAME_OBJECT:
            kept.append(n)
    return [items[n] for n in kept]


def is_real(found: Object, threshold: float) -> bool:
    """Whether it was seen often and clearly enough not to be a glitch."""
    return len(found.seen) >= 3 and max(s for _, _, s in found.seen) >= threshold


def keyframes(found: Object, frames: int) -> list[dict[str, Any]]:
    """The fewest keyframes from which the whole path can be drawn again.

    A person has to correct these, and ten are easier to correct than a thousand.
    """
    times = np.array([f for f, _, _ in found.seen], dtype=float)
    boxes = np.array([b for _, b, _ in found.seen])
    keep = {0, len(times) - 1}
    parts = [(0, len(times) - 1)]
    while parts:
        first, last = parts.pop()
        if last - first < 2:
            continue
        share = ((times[first + 1 : last] - times[first]) / (times[last] - times[first]))[:, None]
        straight = boxes[first] + share * (boxes[last] - boxes[first])
        real = boxes[first + 1 : last]
        # Small mistakes matter more on small objects.
        size = np.minimum(real[:, 2] - real[:, 0], real[:, 3] - real[:, 1])
        off = np.abs(real - straight).max(1) / np.maximum(0.05 * size, 1.5)
        worst = int(off.argmax())
        if off[worst] > 1:
            middle = first + 1 + worst
            keep.add(middle)
            parts += [(first, middle), (middle, last)]
    out: list[dict[str, Any]] = []
    for n in sorted(keep):
        x0, y0, x1, y1 = (round(float(v), 2) for v in boxes[n])
        box = {"x": x0, "y": y0, "w": round(x1 - x0, 2), "h": round(y1 - y0, 2)}
        out.append({"frame": int(times[n]), "box": box, "source": "model"})
    if found.last + 1 < frames:
        out.append({"frame": found.last + 1, "box": None, "source": "model"})
    return out
