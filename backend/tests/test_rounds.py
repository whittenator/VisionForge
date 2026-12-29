from __future__ import annotations

import numpy as np
from tests.conftest import Client, FakeWorker, add_images, label, make_project

from app.services.rounds import farthest_first


def _score(worker: FakeWorker, uncertainty: dict[str, float]) -> dict:
    """Score whatever images the server asks for."""
    job = worker.claim("light")
    rng = np.random.default_rng(0)
    rows = []
    for image_id in job["payload"]["image_ids"]:
        vector = rng.normal(size=8).astype(np.float32).tobytes().hex()
        row = {"image_id": image_id, "embedding": vector}
        if job["type"] == "score":
            row |= {"items": [], "uncertainty": uncertainty.get(image_id, 0.0)}
        rows.append(row)
    assert worker.call(job, "POST", "predictions", json={"rows": rows}).status_code == 204
    worker.finish(job)
    return job


def test_most_uncertain_images_are_chosen(
    dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    project, run = trained
    fresh = [i["id"] for i in add_images(dev, project, 6, start=20)]
    base = f"/api/projects/{project['id']}"
    body = {"model_id": run["model_id"], "strategy": "uncertain", "count": 2}
    first = dev.ok("POST", f"{base}/rounds", json=body)
    assert first["state"] == "choosing"
    job = _score(worker, {fresh[4]: 0.9, fresh[1]: 0.8})
    assert set(job["payload"]["image_ids"]) == set(fresh)  # finished images are not scored
    page = dev.ok("GET", f"{base}/images?round_id={first['id']}")
    assert [i["id"] for i in page["items"]] == [fresh[4], fresh[1]]

    # A second round neither repeats images nor scores them again.
    dev.ok("POST", f"{base}/rounds", json=body)
    assert _score(worker, {})["payload"]["image_ids"] == []
    second = dev.ok("GET", f"{base}/rounds")[0]
    ids = {i["id"] for i in dev.ok("GET", f"{base}/images?round_id={second['id']}")["items"]}
    assert len(ids) == 2 and not ids & {fresh[4], fresh[1]}


def test_finishing_the_images_finishes_the_round(
    dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    project, run = trained
    images = add_images(dev, project, 2, start=20)
    base = f"/api/projects/{project['id']}"
    r = dev.ok("POST", f"{base}/rounds", json={"model_id": run["model_id"], "count": 2})
    _score(worker, {})
    label(dev, project, images[0])
    state = dev.ok("GET", f"/api/rounds/{r['id']}")
    assert (state["state"], state["finished"], state["total"]) == ("labeling", 1, 2)
    assert dev.ok("GET", f"{base}/next-image?round_id={r['id']}")["id"] == images[1]["id"]
    label(dev, project, images[1])
    assert dev.ok("GET", f"/api/rounds/{r['id']}")["state"] == "ready"
    body = {"base_model_id": run["model_id"], "round_id": r["id"]}
    dev.ok("POST", f"{base}/runs", json=body)
    worker.train(worker.claim("heavy"), 0.9)
    after = dev.ok("GET", f"/api/rounds/{r['id']}")
    assert after["new_model_id"] and after["new_model_id"] != run["model_id"]


def test_first_round_works_without_a_model(dev: Client, worker: FakeWorker) -> None:
    project = make_project(dev)
    add_images(dev, project, 5)
    r = dev.ok("POST", f"/api/projects/{project['id']}/rounds", json={"count": 3})
    assert r["strategy"] == "diverse"
    assert _score(worker, {})["type"] == "embed"
    assert dev.ok("GET", f"/api/rounds/{r['id']}")["total"] == 3


def test_nothing_left_to_choose(dev: Client, ready: tuple[dict, list]) -> None:
    project, _ = ready
    assert dev.post(f"/api/projects/{project['id']}/rounds", json={}).status_code == 409


def test_farthest_first_spreads_out() -> None:
    angles = np.array([0, 1, 2, 90, 91, 180, 181]) * np.pi / 180
    points = np.stack([np.cos(angles), np.sin(angles)], axis=1).astype(np.float32)
    assert {i // 3 if i < 3 else (1 if i < 5 else 2) for i in farthest_first(points, None, 3)} == {
        0,
        1,
        2,
    }
    seen = points[:1]
    assert farthest_first(points, seen, 1) == [5]
    assert (
        farthest_first(points, None, 99) != [] and len(set(farthest_first(points, None, 99))) == 7
    )


def test_suggestions_appear_while_labeling(
    dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    project, run = trained
    image = add_images(dev, project, 1, start=20)[0]
    job = dev.ok("POST", f"/api/images/{image['id']}/suggest")
    shape = {"x": 1, "y": 1, "w": 9, "h": 9}
    item = {"type": "box", "class_id": project["classes"][0]["id"], "score": 0.9, "geometry": shape}
    worker.finish(worker.claim("light"), result={"items": [item], "width": 64, "height": 48})
    assert len(dev.ok("GET", f"/api/predictions/{job['id']}")["items"]) == 1
