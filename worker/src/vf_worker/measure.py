"""Scores that say how good a model is, and where it goes wrong."""

from __future__ import annotations

import contextlib
import io
from typing import Any

import numpy as np
from pycocotools import mask as rle
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval

from vf_worker.shapes import area, to_box, to_points

MATCH = 0.5  # how much two shapes must overlap to count as the same object
MAX_MISTAKES = 50


def _wanted(image: dict[str, Any]) -> list[dict[str, Any]]:
    return [x for x in image["labels"] if x["type"] != "point"]


def _encode(item: dict[str, Any], image: dict[str, Any]) -> Any:
    points = to_points(item["type"], item["geometry"]).reshape(-1).tolist()
    return rle.merge(rle.frPyObjects([points], image["height"], image["width"]))


def _overlap(found: list[Any], wanted: list[Any], task: str, image: dict[str, Any]) -> np.ndarray:
    if not found or not wanted:
        return np.zeros((len(found), len(wanted)))
    shapes: list[Any]
    if task == "segment":
        shapes = [[_encode(i, image) for i in group] for group in (found, wanted)]
    else:
        shapes = [
            np.asarray([to_box(i["type"], i["geometry"]) for i in group])
            for group in (found, wanted)
        ]
    return np.asarray(rle.iou(shapes[0], shapes[1], [0] * len(wanted)))


def match(overlap: np.ndarray, found: list[int], wanted: list[int]) -> list[int]:
    """Pair predictions, best first, with labels of the same class. -1 means no partner."""
    taken: set[int] = set()
    pairs = []
    for row, class_index in enumerate(found):
        options = [
            (overlap[row, col], col)
            for col, other in enumerate(wanted)
            if other == class_index and col not in taken and overlap[row, col] >= MATCH
        ]
        best = max(options, default=(0, -1))[1]
        if best >= 0:
            taken.add(best)
        pairs.append(best)
    return pairs


def _ratio(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def _summary(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision, recall = _ratio(tp, tp + fp), _ratio(tp, tp + fn)
    return {
        "precision": precision,
        "recall": recall,
        "f1": _ratio(2 * precision * recall, precision + recall),
    }


class Objects:
    """Collects predictions on labeled images, for boxes and outlines."""

    def __init__(self, task: str, classes: list[dict[str, str]]) -> None:
        self.task = task
        self.classes = classes
        self.index = {c["id"]: n for n, c in enumerate(classes)}
        self.images: list[tuple[dict[str, Any], list[dict[str, Any]], np.ndarray]] = []

    def add(self, image: dict[str, Any], items: list[dict[str, Any]]) -> None:
        self.images.append((image, items, _overlap(items, _wanted(image), self.task, image)))

    def _matches(self) -> list[tuple[float, bool]]:
        """Each prediction's score, and whether it was right."""
        out = []
        for image, items, overlap in self.images:
            pairs = match(
                overlap,
                [self.index[i["class_id"]] for i in items],
                [x["class"] for x in _wanted(image)],
            )
            out += [(i["score"], p >= 0) for i, p in zip(items, pairs, strict=True)]
        return sorted(out, reverse=True)

    def best_threshold(self) -> float:
        """The score above which predictions strike the best balance of right and complete."""
        total = sum(len(_wanted(i)) for i, _, _ in self.images)
        rows = self._matches()
        if not total or not rows:
            return 0.5
        scores = np.asarray([s for s, _ in rows])
        right = np.cumsum([ok for _, ok in rows])
        f1 = 2 * right / (np.arange(1, len(rows) + 1) + total)
        best = f1.max()
        if best <= 0:
            return 0.5
        # Many thresholds can be equally good, down to the first score that makes it worse.
        # The middle one is the safest choice.
        good = np.flatnonzero(f1 >= best - 0.005)
        below = scores[good[-1] + 1] if good[-1] + 1 < len(scores) else 0.0
        return float(np.clip(round((scores[good[0]] + below) / 2, 2), 0.1, 0.9))

    def _average_precision(self) -> COCOeval:
        coco = COCO()
        boxes: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        for number, (image, items, _) in enumerate(self.images, 1):
            for x in _wanted(image):
                points = to_points(x["type"], x["geometry"])
                row = {
                    "id": len(boxes) + 1,
                    "image_id": number,
                    "category_id": x["class"] + 1,
                    "bbox": to_box(x["type"], x["geometry"]),
                    "area": area(points),
                    "iscrowd": 0,
                }
                if self.task == "segment":
                    row["segmentation"] = _encode(x, image)
                boxes.append(row)
            for item in items:
                row = {
                    "image_id": number,
                    "category_id": self.index[item["class_id"]] + 1,
                    "score": item["score"],
                }
                if self.task == "segment":
                    row["segmentation"] = _encode(item, image)
                else:
                    row["bbox"] = to_box(item["type"], item["geometry"])
                results.append(row)
        coco.dataset = {
            "info": {},
            "images": [
                {"id": n, "width": i["width"], "height": i["height"]}
                for n, (i, _, _) in enumerate(self.images, 1)
            ],
            "annotations": boxes,
            "categories": [{"id": n, "name": c["name"]} for n, c in enumerate(self.classes, 1)],
        }
        with contextlib.redirect_stdout(io.StringIO()):
            coco.createIndex()
            found = coco.loadRes(results) if results else COCO()
            if not results:
                found.dataset = {**coco.dataset, "annotations": []}
                found.createIndex()
            scorer = COCOeval(coco, found, "segm" if self.task == "segment" else "bbox")
            scorer.evaluate()
            scorer.accumulate()
        return scorer

    def report(self, threshold: float) -> dict[str, Any]:
        table = self._average_precision().eval["precision"]
        # Axes: overlap, recall, class, size, count. -1 marks classes without labels.
        ap = table[:, :, :, 0, 2]

        def average(values: np.ndarray) -> float | None:
            valid = values[values > -1]
            return float(valid.mean()) if valid.size else None

        counts = np.zeros((len(self.classes), 3), dtype=int)  # right, wrong, missed
        mistakes = []
        for image, all_items, all_overlap in self.images:
            rows = [n for n, i in enumerate(all_items) if i["score"] >= threshold]
            items, wanted = [all_items[n] for n in rows], _wanted(image)
            found = [self.index[i["class_id"]] for i in items]
            pairs = match(all_overlap[rows], found, [x["class"] for x in wanted])
            matched = set(pairs)
            for class_index, partner in zip(found, pairs, strict=True):
                counts[class_index, 0 if partner >= 0 else 1] += 1
            for n, x in enumerate(wanted):
                counts[x["class"], 2] += n not in matched
            errors = pairs.count(-1) + len(wanted) - len(matched - {-1})
            if errors:
                mistakes.append(
                    {
                        "image_id": image["id"],
                        "file": image["file"],
                        "width": image["width"],
                        "height": image["height"],
                        "errors": errors,
                        "missed": len(wanted) - len(matched - {-1}),
                        "labels": [
                            {
                                "type": x["type"],
                                "geometry": x["geometry"],
                                "class_name": self.classes[x["class"]]["name"],
                                "ok": n in matched,
                            }
                            for n, x in enumerate(wanted)
                        ],
                        "predictions": [
                            {**i, "class_name": self.classes[c]["name"], "ok": p >= 0}
                            for i, c, p in zip(items, found, pairs, strict=True)
                        ],
                    }
                )
        mistakes.sort(key=lambda m: (-m["errors"], m["file"]))
        per_class = []
        for n, c in enumerate(self.classes):
            tp, fp, fn = (int(v) for v in counts[n])
            per_class.append(
                {
                    "name": c["name"],
                    "labels": tp + fn,
                    "found": tp,
                    "missed": fn,
                    "wrong": fp,
                    "ap50": average(ap[0, :, n]),
                    **_summary(tp, fp, fn),
                }
            )
        ap50 = average(ap[0]) or 0.0
        tp, fp, fn = (int(v) for v in counts.sum(axis=0))
        metrics = {
            "primary": ap50,
            "primary_name": "mAP50",
            "ap50": ap50,
            "ap50_95": average(ap) or 0.0,
            "images": len(self.images),
            "labels": tp + fn,
            "found": tp,
            "missed": fn,
            "wrong": fp,
            "threshold": threshold,
            **_summary(tp, fp, fn),
            "classes": per_class,
        }
        return {"metrics": metrics, "mistakes": mistakes[:MAX_MISTAKES]}


class Tags:
    """The same for classification."""

    def __init__(self, classes: list[dict[str, str]]) -> None:
        self.classes = classes
        self.index = {c["id"]: n for n, c in enumerate(classes)}
        self.table = np.zeros((len(classes), len(classes)), dtype=int)  # [actual, predicted]
        self.mistakes: list[dict[str, Any]] = []
        self.images = 0

    def add(self, image: dict[str, Any], items: list[dict[str, Any]]) -> None:
        actual, best = image["labels"][0]["class"], items[0]
        predicted = self.index[best["class_id"]]
        self.table[actual, predicted] += 1
        self.images += 1
        if actual != predicted:
            names = [self.classes[i]["name"] for i in (actual, predicted)]
            self.mistakes.append(
                {
                    "image_id": image["id"],
                    "file": image["file"],
                    "width": image["width"],
                    "height": image["height"],
                    "errors": 1,
                    "missed": 0,
                    "labels": [
                        {"type": "tag", "geometry": {}, "class_name": names[0], "ok": False}
                    ],
                    "predictions": [{**best, "class_name": names[1], "ok": False}],
                }
            )

    def best_threshold(self) -> float:
        return 0.0  # the most likely class always wins

    def report(self, threshold: float) -> dict[str, Any]:
        per_class: list[dict[str, Any]] = []
        for n, c in enumerate(self.classes):
            tp = int(self.table[n, n])
            fp, fn = int(self.table[:, n].sum()) - tp, int(self.table[n].sum()) - tp
            per_class.append(
                {
                    "name": c["name"],
                    "labels": tp + fn,
                    "found": tp,
                    "missed": fn,
                    "wrong": fp,
                    "ap50": None,
                    **_summary(tp, fp, fn),
                }
            )
        used = [c for c in per_class if c["labels"]]
        right = int(np.trace(self.table))
        accuracy = _ratio(right, self.images)
        metrics = {
            "primary": accuracy,
            "primary_name": "Accuracy",
            "accuracy": accuracy,
            "images": self.images,
            "labels": self.images,
            "found": right,
            "missed": self.images - right,
            "wrong": self.images - right,
            "threshold": threshold,
            **{
                k: _ratio(sum(c[k] for c in used), len(used)) for k in ("precision", "recall", "f1")
            },
            "classes": per_class,
            "confusion": self.table.tolist(),
        }
        # The most confident mistakes tell the most.
        self.mistakes.sort(key=lambda m: -m["predictions"][0]["score"])
        return {"metrics": metrics, "mistakes": self.mistakes[:MAX_MISTAKES]}


def collector(task: str, classes: list[dict[str, str]]) -> Objects | Tags:
    return Tags(classes) if task == "classify" else Objects(task, classes)
