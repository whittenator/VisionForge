from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from vf_worker import measure, shapes
from vf_worker.predictor import uncertainty

CLASSES = [{"id": "a", "name": "cat"}, {"id": "b", "name": "dog"}]


def box(x: float, y: float, w: float = 20, h: float = 20) -> dict[str, Any]:
    return {"x": x, "y": y, "w": w, "h": h}


def square(x: float, y: float, s: float = 20) -> dict[str, Any]:
    return {"points": [[x, y], [x + s, y], [x + s, y + s], [x, y + s]]}


def image(
    *labels: tuple[int, dict[str, Any]], name: str = "i", kind: str = "box"
) -> dict[str, Any]:
    rows = [{"type": kind, "class": c, "geometry": g} for c, g in labels]
    return {"id": name, "file": name, "width": 100, "height": 100, "labels": rows}


def found(
    class_id: str, score: float, geometry: dict[str, Any], kind: str = "box"
) -> dict[str, Any]:
    return {"type": kind, "class_id": class_id, "score": score, "geometry": geometry}


def test_perfect_predictions() -> None:
    for kind, shape in (("box", box), ("polygon", square)):
        scores = measure.Objects("segment" if kind == "polygon" else "detect", CLASSES)
        scores.add(image((0, shape(0, 0)), (1, shape(50, 50)), kind=kind), [
            found("a", 0.9, shape(0, 0), kind), found("b", 0.8, shape(50, 50), kind)
        ])  # fmt: skip
        report = scores.report(0.5)
        m = report["metrics"]
        assert (m["ap50"], m["ap50_95"]) == pytest.approx((1, 1))
        assert (m["precision"], m["recall"], m["f1"]) == (1, 1, 1)
        assert report["mistakes"] == []


def test_counts_and_mistakes() -> None:
    scores = measure.Objects("detect", CLASSES)
    scores.add(
        image((0, box(0, 0)), (1, box(50, 50))),
        [
            found("a", 0.9, box(1, 1)),  # right
            found("a", 0.8, box(0, 0)),  # the same cat twice
            found("a", 0.7, box(50, 50)),  # a dog called a cat, so the dog is missed too
            found("b", 0.2, box(50, 50)),  # right, but below the threshold
        ],
    )
    scores.add(image(name="empty"), [])
    report = scores.report(0.5)
    cat, dog = report["metrics"]["classes"]
    assert (cat["found"], cat["wrong"], cat["missed"]) == (1, 2, 0)
    assert (dog["found"], dog["wrong"], dog["missed"]) == (0, 0, 1)
    mistake = report["mistakes"][0]
    assert (mistake["errors"], mistake["missed"], len(report["mistakes"])) == (3, 1, 1)
    assert [p["ok"] for p in mistake["predictions"]] == [True, False, False]
    assert [x["ok"] for x in mistake["labels"]] == [True, False]


def test_no_predictions_at_all() -> None:
    scores = measure.Objects("detect", CLASSES)
    scores.add(image((0, box(0, 0))), [])
    m = scores.report(0.5)["metrics"]
    assert m["primary"] == 0 and m["missed"] == 1 and m["classes"][1]["ap50"] is None


def test_threshold_separates_right_from_wrong() -> None:
    scores = measure.Objects("detect", CLASSES)
    for n in range(10):
        scores.add(
            image((0, box(0, 0)), name=str(n)),
            [found("a", 0.7 + n / 100, box(0, 0)), found("a", 0.1 + n / 100, box(60, 60))],
        )
    threshold = scores.best_threshold()
    assert 0.2 < threshold <= 0.7
    assert scores.report(threshold)["metrics"]["f1"] == 1


def test_points_are_not_scored() -> None:
    scores = measure.Objects("detect", CLASSES)
    row = image((0, box(0, 0)))
    row["labels"].append({"type": "point", "class": 0, "geometry": {"x": 1, "y": 1}})
    scores.add(row, [found("a", 0.9, box(0, 0))])
    assert scores.report(0.5)["metrics"]["f1"] == 1


def test_tags() -> None:
    scores = measure.Tags(CLASSES)
    tag = lambda c, s: {"type": "tag", "class_id": c, "score": s, "geometry": {}}  # noqa: E731
    for actual, guess in ((0, "a"), (0, "a"), (0, "b"), (1, "b")):
        scores.add(image((actual, {}), kind="tag"), [tag(guess, 0.8)])
    report = scores.report(0)
    assert report["metrics"]["primary"] == 0.75
    assert report["metrics"]["confusion"] == [[2, 1], [0, 1]]
    assert report["mistakes"][0]["predictions"][0]["class_name"] == "dog"


def test_uncertainty() -> None:
    item = lambda s: {"score": s}  # noqa: E731
    assert uncertainty("classify", [item(0.5), item(0.5)], 0) == 1
    assert uncertainty("classify", [item(0.99), item(0.01)], 0) < 0.05
    sure = uncertainty("detect", [item(0.98), item(0.97)], 0.4)
    torn = uncertainty("detect", [item(0.42), item(0.38)], 0.4)
    assert uncertainty("detect", [], 0.4) == 0 < sure < torn


def test_outline_follows_the_mask() -> None:
    mask = np.full((40, 40), -5.0)
    mask[10:30, 10:20] = 5
    points = shapes.outline(mask, 400, 200)
    assert points
    x, y, w, h = shapes.to_box("polygon", {"points": points})
    assert (x, y, w, h) == pytest.approx((100, 50, 100, 100), abs=6)
    assert shapes.outline(np.full((40, 40), -5.0), 400, 200) is None


def test_threshold_leaves_room_below_the_least_sure_correct_answer() -> None:
    scores = measure.Objects("detect", CLASSES)
    scores.add(image((0, box(0, 0))), [found("a", 0.9, box(0, 0))])
    assert scores.best_threshold() == 0.45
    # A wrong answer below it moves the line halfway between the two.
    scores.add(image(), [found("a", 0.5, box(60, 60))])
    assert scores.best_threshold() == 0.7
