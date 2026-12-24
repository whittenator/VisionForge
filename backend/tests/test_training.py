"""Snapshots, the job queue, training results and scores."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

import pytest
from tests.conftest import Client, FakeWorker, add_images, label, make_project, report

from app import storage
from app.db import SessionLocal
from app.models import Job, Snapshot, now
from app.services import jobs, snapshots


def _manifest(snapshot_id: str) -> dict:
    with SessionLocal() as db:
        return snapshots.load_manifest(db.get_one(Snapshot, snapshot_id))


def test_snapshot_needs_enough_finished_images(dev: Client) -> None:
    project = make_project(dev)
    for image in add_images(dev, project, 9):
        label(dev, project, image)
    response = dev.post(f"/api/projects/{project['id']}/snapshots")
    assert response.status_code == 409 and "9 are finished" in response.json()["detail"]


def test_snapshot_is_frozen(dev: Client, ready: tuple[dict, list]) -> None:
    project, images = ready
    url = f"/api/projects/{project['id']}/snapshots"
    first = dev.ok("POST", url)
    before = _manifest(first["id"])
    assert len(before["images"]) == 12 and sum(len(i["labels"]) for i in before["images"]) == 12
    assert dev.ok("POST", url)["id"] == first["id"]  # nothing changed, so no new version
    label(dev, project, images[0], None)
    second = dev.ok("POST", url)
    assert second["number"] == 2 and _manifest(first["id"]) == before
    splits = {i["id"]: i["split"] for i in before["images"]}
    assert {i["id"]: i["split"] for i in _manifest(second["id"])["images"]} == splits


def test_unfinished_and_rejected_images_are_left_out(dev: Client, ready: tuple[dict, list]) -> None:
    project, images = ready
    label(dev, project, images[0], done=False)
    body = {"image_ids": [images[1]["id"]], "review": "rejected"}
    dev.ok("POST", f"/api/projects/{project['id']}/images/update", json=body)
    snapshot = dev.ok("POST", f"/api/projects/{project['id']}/snapshots")
    ids = {i["id"] for i in _manifest(snapshot["id"])["images"]}
    assert ids == {i["id"] for i in images[2:]}


def test_splits_are_balanced_per_class(dev: Client) -> None:
    project = make_project(dev, "classify")
    for n, image in enumerate(add_images(dev, project, 40)):
        label(dev, project, image, n % 2)
    snapshot = dev.ok("POST", f"/api/projects/{project['id']}/snapshots")
    counts = Counter(
        (i["split"], i["labels"][0]["class"]) for i in _manifest(snapshot["id"])["images"]
    )
    assert counts == {("train", c): 14 for c in (0, 1)} | {("val", c): 4 for c in (0, 1)} | {
        ("test", c): 2 for c in (0, 1)
    }


def test_training_end_to_end(dev: Client, trained: tuple[dict, dict]) -> None:
    project, run = trained
    assert run["job"]["status"] == "succeeded" and run["history"] == [{"epoch": 1, "loss": 2.0}]
    model = dev.ok("GET", f"/api/models/{run['model_id']}")
    assert model["scores"][0]["primary"] == 0.8 and model["threshold"] == 0.4
    download = dev.get(f"/api/models/{model['id']}/download/onnx")
    assert (
        download.content == b"weights" and "attachment" in download.headers["content-disposition"]
    )
    logs = dev.ok("GET", f"/api/jobs/{run['job']['id']}/logs")
    assert [line["line"] for line in logs] == ["epoch 1"]
    assert dev.ok("GET", f"/api/projects/{project['id']}")["next"]["step"] == "results"


def test_success_without_a_model_is_a_failure(
    dev: Client, ready: tuple[dict, list], worker: FakeWorker
) -> None:
    project, _ = ready
    run = dev.ok("POST", f"/api/projects/{project['id']}/runs", json={})
    worker.finish(worker.claim(), result={"architecture": "x", "report": report()})
    after = dev.ok("GET", f"/api/runs/{run['id']}")
    assert after["job"]["status"] == "failed" and "without a model file" in after["job"]["error"]
    assert after["model_id"] is None


def test_scoring_no_images_is_a_failure(
    dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    _, run = trained
    body = {"snapshot_id": run["snapshot"]["id"]}
    job = dev.ok("POST", f"/api/models/{run['model_id']}/evaluate", json=body)
    worker.finish(worker.claim("light"), result={"report": report(images=0)})
    assert dev.ok("GET", f"/api/jobs/{job['id']}")["status"] == "failed"


def test_failed_training_cleans_up_and_can_be_retried(
    dev: Client, ready: tuple[dict, list], worker: FakeWorker
) -> None:
    project, _ = ready
    run = dev.ok("POST", f"/api/projects/{project['id']}/runs", json={})
    job = worker.claim()
    worker.call(job, "PUT", "files/model.pt", content=b"half")
    worker.finish(job, "failed", error="Out of memory")
    assert dev.ok("GET", f"/api/runs/{run['id']}")["job"]["error"] == "Out of memory"
    assert list(storage.list_objects(f"projects/{project['id']}/models/")) == []
    dev.ok("POST", f"/api/jobs/{job['id']}/retry")
    worker.train(worker.claim())
    assert dev.ok("GET", f"/api/runs/{run['id']}")["job"]["status"] == "succeeded"


def test_cancel_queued_and_running(
    dev: Client, ready: tuple[dict, list], worker: FakeWorker
) -> None:
    project, _ = ready
    url = f"/api/projects/{project['id']}/runs"
    first = dev.ok("POST", url, json={})["job"]["id"]
    assert dev.ok("POST", f"/api/jobs/{first}/cancel")["status"] == "cancelled"
    dev.ok("POST", url, json={})
    job = worker.claim()
    assert worker.call(job, "POST", "update", json={}).json() == {"cancel": False}
    dev.ok("POST", f"/api/jobs/{job['id']}/cancel")
    assert worker.call(job, "POST", "update", json={}).json() == {"cancel": True}
    worker.finish(job, "cancelled")
    assert dev.ok("GET", f"/api/jobs/{job['id']}")["status"] == "cancelled"


def _expire(job_id: str) -> None:
    with SessionLocal() as db:
        db.get_one(Job, job_id).lease_expires_at = now() - timedelta(seconds=1)
        db.commit()
        jobs.sweep(db)


def test_lost_worker_gives_the_job_back(
    dev: Client, ready: tuple[dict, list], worker: FakeWorker
) -> None:
    project, _ = ready
    dev.ok("POST", f"/api/projects/{project['id']}/runs", json={})
    job = worker.claim()
    assert worker.claim() is None
    _expire(job["id"])
    again = worker.claim()
    assert (again["id"], again["attempt"]) == (job["id"], 2)
    # The first holder wakes up late: it must not disturb the second.
    assert worker.call(job, "POST", "update", json={}).status_code == 410
    assert worker.call(job, "POST", "finish", json={"status": "failed"}).status_code == 410
    _expire(job["id"])
    _expire(worker.claim()["id"])
    assert dev.ok("GET", f"/api/jobs/{job['id']}")["status"] == "failed"


def test_two_workers_never_get_the_same_job(
    dev: Client, ready: tuple[dict, list], people: dict
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    project, _ = ready
    for _ in range(4):
        dev.ok("POST", f"/api/projects/{project['id']}/runs", json={})
    fakes = [FakeWorker() for _ in range(8)]
    with ThreadPoolExecutor(8) as pool:
        got = [j["id"] for j in pool.map(lambda w: w.claim("heavy"), fakes) if j]
    assert len(got) == len(set(got)) == 4


def test_worker_only_reaches_its_own_jobs_images(
    dev: Client, ready: tuple[dict, list], worker: FakeWorker
) -> None:
    project, images = ready
    other = add_images(dev, make_project(dev), 1, start=70)[0]
    dev.ok("POST", f"/api/projects/{project['id']}/runs", json={})
    job = worker.claim()
    assert len(worker.call(job, "GET", "dataset").json()["images"]) == 12
    assert worker.call(job, "GET", f"images/{images[0]['id']}").status_code == 200
    assert worker.call(job, "GET", f"images/{other['id']}").status_code == 404
    worker.finish(job, "failed")
    assert worker.call(job, "GET", f"images/{images[0]['id']}").status_code == 410


def test_retraining_scores_the_old_model_on_the_same_images(
    dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    project, run = trained
    for image in add_images(dev, project, 3, start=20):
        label(dev, project, image)
    body = {"base_model_id": run["model_id"]}
    dev.ok("POST", f"/api/projects/{project['id']}/runs", json=body)
    worker.train(worker.claim("heavy"), 0.9)
    job = worker.claim("light")
    assert job["type"] == "evaluate"
    worker.finish(job, result={"report": report(0.7)})
    new, old = dev.ok("GET", f"/api/models?project_id={project['id']}")
    assert (new["scores"][0]["version"], new["scores"][0]["primary"]) == (2, 0.9)
    assert (old["scores"][0]["version"], old["scores"][0]["primary"]) == (2, 0.7)


def test_deleting_a_model_and_run(dev: Client, trained: tuple[dict, dict]) -> None:
    project, run = trained
    dev.ok("DELETE", f"/api/models/{run['model_id']}")
    assert list(storage.list_objects(f"projects/{project['id']}/models/")) == []
    assert dev.ok("GET", f"/api/runs/{run['id']}")["model_id"] is None
    dev.ok("DELETE", f"/api/runs/{run['id']}")
    assert dev.ok("GET", f"/api/projects/{project['id']}/runs") == []


def test_predictions_use_threshold_and_class_names(
    dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    project, run = trained
    cat = project["classes"][0]["id"]
    items = [
        {"type": "box", "class_id": cat, "score": s, "geometry": {"x": 1, "y": 1, "w": 9, "h": 9}}
        for s in (0.9, 0.1)
    ]
    from tests.conftest import picture

    files = {"file": ("x.png", picture(99))}
    job = dev.ok("POST", f"/api/models/{run['model_id']}/predict", files=files)
    claimed = worker.claim("light")
    assert worker.call(claimed, "GET", "input").content == picture(99)
    worker.finish(claimed, result={"items": items, "width": 64, "height": 48})
    result = dev.ok("GET", f"/api/predictions/{job['id']}")
    assert [(i["class_name"], i["score"]) for i in result["items"]] == [("cat", 0.9)]


@pytest.mark.parametrize("kind", ["onnx", "pt"])
def test_worker_can_fetch_the_base_model(
    kind: str, dev: Client, trained: tuple[dict, dict], worker: FakeWorker
) -> None:
    project, run = trained
    dev.ok("POST", f"/api/projects/{project['id']}/runs", json={"base_model_id": run["model_id"]})
    assert worker.call(worker.claim("heavy"), "GET", f"model/{kind}").content == b"weights"
