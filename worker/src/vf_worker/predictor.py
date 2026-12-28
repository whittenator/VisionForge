"""Running a trained model. Every model is an ONNX file that describes itself."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime
from PIL import Image

from vf_worker.shapes import outline

METADATA = "visionforge"
LOWEST_SCORE = 0.05
MAX_ITEMS = 300


def _session(path: Path, gpu: bool) -> onnxruntime.InferenceSession:
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    providers = ["CPUExecutionProvider"]
    if gpu and "CUDAExecutionProvider" in onnxruntime.get_available_providers():
        onnxruntime.preload_dlls()
        providers.insert(0, "CUDAExecutionProvider")
    session = onnxruntime.InferenceSession(str(path), options, providers=providers)
    if gpu and session.get_providers()[0] == "CPUExecutionProvider":
        print("The GPU is not available for predictions, using the processor instead")
    return session


class Predictor:
    def __init__(self, path: Path, gpu: bool = False) -> None:
        self.session = _session(path, gpu)
        info = json.loads(self.session.get_modelmeta().custom_metadata_map[METADATA])
        self.task: str = info["task"]
        self.classes: list[dict[str, str]] = info["classes"]
        self.size: int = info["size"]
        self.mean = np.asarray(info["mean"], dtype=np.float32)
        self.std = np.asarray(info["std"], dtype=np.float32)

    def _prepare(self, image: Image.Image) -> np.ndarray:
        # Smoothed while shrinking, exactly as in training. RFDETR.predict() does not do this
        # by default, so its scores differ slightly from these on large images.
        small = image.convert("RGB").resize((self.size, self.size), Image.Resampling.BILINEAR)
        pixels = (np.asarray(small, dtype=np.float32) / 255 - self.mean) / self.std
        return pixels.transpose(2, 0, 1)[None]

    def __call__(self, image: Image.Image) -> list[dict[str, Any]]:
        """Return everything found, most certain first."""
        outputs = self.session.run(None, {"input": self._prepare(image)})
        if self.task == "classify":
            return self._tags(outputs[0][0])
        named = dict(zip([o.name for o in self.session.get_outputs()], outputs, strict=True))
        masks = named["masks"][0] if self.task == "segment" else None
        return self._shapes(named["dets"][0], named["labels"][0], masks, *image.size)

    def _tags(self, logits: np.ndarray) -> list[dict[str, Any]]:
        exp = np.exp(logits - logits.max())
        scores = exp / exp.sum()
        return [
            {
                "type": "tag",
                "class_id": self.classes[i]["id"],
                "score": _score(scores[i]),
                "geometry": {},
            }
            for i in np.argsort(-scores)[:5]
        ]

    def _shapes(
        self,
        boxes: np.ndarray,
        logits: np.ndarray,
        masks: np.ndarray | None,
        width: int,
        height: int,
    ) -> list[dict[str, Any]]:
        # The last column means "no object" and is not used by this architecture.
        scores = 1 / (1 + np.exp(-logits[:, : len(self.classes)].astype(np.float64)))
        order = np.argsort(-scores, axis=None)[:MAX_ITEMS]
        items = []
        for query, class_index in zip(*np.unravel_index(order, scores.shape), strict=True):
            score = float(scores[query, class_index])
            if score < LOWEST_SCORE:
                break
            geometry: dict[str, Any]
            if masks is not None:
                points = outline(masks[query], width, height)
                if points is None:
                    continue
                kind, geometry = "polygon", {"points": points}
            else:
                cx, cy, w, h = (float(v) for v in boxes[query])
                x0, x1 = (min(max(v, 0.0), 1.0) * width for v in (cx - w / 2, cx + w / 2))
                y0, y1 = (min(max(v, 0.0), 1.0) * height for v in (cy - h / 2, cy + h / 2))
                if x1 - x0 < 1 or y1 - y0 < 1:
                    continue
                kind = "box"
                corners = {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}
                geometry = {k: round(v, 2) for k, v in corners.items()}
            class_id = self.classes[class_index]["id"]
            items.append(
                {"type": kind, "class_id": class_id, "score": _score(score), "geometry": geometry}
            )
        return items


def _score(value: float) -> float:
    return round(float(value), 4)


def uncertainty(task: str, items: list[dict[str, Any]], threshold: float) -> float:
    """How unsure the model is about an image, from 0 (sure) to 1 (guessing)."""
    scores = [i["score"] for i in items]
    if task == "classify":
        if len(scores) < 2:
            return 0.0
        return round(1 - (scores[0] - scores[1]), 4)
    # A detection right at the threshold could go either way. Average the three closest calls,
    # so that one doubtful speck does not outrank an image full of them.
    doubts = [s / threshold if s < threshold else (1 - s) / (1 - threshold) for s in scores]
    top = sorted(doubts, reverse=True)[:3]
    return round(sum(top) / 3, 4)
