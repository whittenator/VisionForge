"""Geometry shared by prediction and scoring. Everything is in image pixels."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np


def to_points(kind: str, geometry: dict[str, Any]) -> np.ndarray:
    if kind == "polygon":
        return np.asarray(geometry["points"], dtype=np.float64)
    x, y, w, h = (geometry[k] for k in ("x", "y", "w", "h"))
    return np.asarray([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], dtype=np.float64)


def to_box(kind: str, geometry: dict[str, Any]) -> list[float]:
    """The enclosing box as x, y, width, height."""
    points = to_points(kind, geometry)
    low, high = points.min(axis=0), points.max(axis=0)
    return [float(v) for v in (*low, *(high - low))]


def area(points: np.ndarray) -> float:
    x, y = points[:, 0], points[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)


def outline(mask: np.ndarray, width: int, height: int) -> list[list[float]] | None:
    """Turn a small mask of scores (positive = inside) into one outline in image pixels."""
    # Enlarging the scores first gives a smooth edge instead of steps.
    side = min(4 * max(mask.shape), 512)
    large = cv2.resize(mask.astype(np.float32), (side, side), interpolation=cv2.INTER_LINEAR)
    found, _ = cv2.findContours(
        (large > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )
    if not found:
        return None
    contour = max(found, key=cv2.contourArea)
    contour = cv2.approxPolyDP(contour, 0.75, True).reshape(-1, 2).astype(np.float64)
    if len(contour) < 3:
        return None
    # The middle of pixel i sits at i + 0.5.
    points = (contour + 0.5) * (width / side, height / side)
    if area(points) < 1:
        return None
    return [[round(float(x), 2), round(float(y), 2)] for x, y in points]
