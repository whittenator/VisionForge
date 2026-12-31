"""Videos: uploading in parts, sections, tracks, and frames that become images."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import pytest
from tests.conftest import (
    Client,
    FakeWorker,
    add_images,
    label,
    make_project,
    picture,
    run_server_jobs,
)

from app import storage
from app.db import SessionLocal
from app.models import Snapshot
from app.services import snapshots, videos
from app.services.tracks import box_at

MP4 = b"\x00\x00\x00\x20ftypisom" + b"x" * 500
INFO = {"fps": 25.0, "duration": 100.0, "width": 64, "height": 48, "interval": 1.0, "pictures": 2}


def box(x: float, y: float = 5, w: float = 10, h: float = 10) -> dict[str, float]:
    return {"x": x, "y": y, "w": w, "h": h}


def key(frame: int, where: dict[str, float] | None) -> dict[str, Any]:
    return {"frame": frame, "box": where}


def upload(dev: Client, project: Any, data: bytes = MP4, name: str = "gate.mp4") -> Any:
    body = {"filename": name, "size": len(data)}
    video = dev.ok("POST", f"/api/projects/{project['id']}/videos", json=body)
    for n in range(video["received"], video["parts"]):
        part = data[n * video["part_size"] : (n + 1) * video["part_size"]]
        video = dev.ok("PUT", f"/api/videos/{video['id']}/parts/{n}", content=part)
    return video


def add_video(dev: Client, worker: FakeWorker, project: Any) -> Any:
    video = upload(dev, project)
    job = worker.claim("light")
    assert job["type"] == "video" and job["payload"]["video"]["parts"] == 1
    for n in range(2):
        worker.call(job, "PUT", f"files/{n}.jpg", content=picture(n, fmt="JPEG"))
    worker.finish(job, result=INFO)
    return dev.ok("GET", f"/api/videos/{video['id']}")


def add_clip(
    dev: Client, worker: FakeWorker, video: Any, frames: int = 10, start: float = 10
) -> Any:
    body = {"start": start, "end": start + frames / 5, "fps": 5}
    clip = dev.ok("POST", f"/api/videos/{video['id']}/clips", json=body)
    job = worker.claim("light")
    assert job["type"] == "clip" and job["payload"]["clip"]["start"] == start
    for n in range(frames):
        data = picture(7, fmt="JPEG")  # a still scene: every frame is the same file
        assert worker.call(job, "PUT", f"files/{n:06}.jpg", content=data).status_code == 204
    worker.finish(job, result={"frames": frames})
    return dev.ok("GET", f"/api/clips/{clip['id']}")


def save_tracks(dev: Client, clip: Any, *tracks: Any) -> Any:
    revision = dev.ok("GET", f"/api/clips/{clip['id']}")["revision"]
    body = {"tracks": list(tracks), "revision": revision}
    return dev.request("PUT", f"/api/clips/{clip['id']}/tracks", json=body)


def use(dev: Client, clip: Any, **body: Any) -> Any:
    job = dev.ok("POST", f"/api/clips/{clip['id']}/use", json=body)
    run_server_jobs()
    done = dev.ok("GET", f"/api/jobs/{job['id']}")
    assert done["status"] == "succeeded", done
    return done["result"]


@pytest.fixture
def project(dev: Client) -> Any:
    return make_project(dev)


@pytest.fixture
def clip(dev: Client, worker: FakeWorker, project: Any) -> Any:
    return add_clip(dev, worker, add_video(dev, worker, project))


# ---------------------------------------------------------------- uploading


def test_upload_continues_where_it_stopped(
    dev: Client, project: Any, worker: FakeWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(videos, "PART_SIZE", 400)
    data = MP4 + bytes(range(256)) * 3
    start = {"filename": "gate.mp4", "size": len(data)}
    video = dev.ok("POST", f"/api/projects/{project['id']}/videos", json=start)
    assert video["parts"] == 4
    part = f"/api/videos/{video['id']}/parts"
    dev.ok("PUT", f"{part}/0", content=data[:400])
    assert dev.put(f"{part}/2", content=data[800:1200]).status_code == 422  # skips one
    assert dev.put(f"{part}/1", content=data[400:500]).status_code == 422  # cut off
    dev.ok("PUT", f"{part}/0", content=data[:400])  # sent twice
    done = upload(dev, project, data)
    assert done["id"] == video["id"] and done["received"] == 4
    job = worker.claim("light")
    parts = [worker.call(job, "GET", f"video/{n}").content for n in range(4)]
    assert b"".join(parts) == data
    assert upload(dev, project, data)["id"] != video["id"]  # a finished one is not reused


@pytest.mark.parametrize(
    "data",
    [
        b"#EXTM3U\n#EXTINF:10,\nfile:///etc/passwd\n" * 20,
        b"ffconcat version 1.0\nfile /etc/passwd\n" * 20,
        b"PK\x03\x04" + b"x" * 500,
    ],
)
def test_files_that_are_not_videos_are_refused(dev: Client, project: Any, data: bytes) -> None:
    body = {"filename": "a.mp4", "size": len(data)}
    video = dev.ok("POST", f"/api/projects/{project['id']}/videos", json=body)
    response = dev.put(f"/api/videos/{video['id']}/parts/0", content=data)
    assert response.status_code == 422 and "not a video" in response.json()["detail"]
    assert dev.ok("GET", f"/api/projects/{project['id']}/videos") == []


def test_common_containers_are_recognized() -> None:
    ts = (b"G" + b"x" * 187) * 3
    starts = [MP4, b"\x1aE\xdf\xa3" + b"x" * 400, b"RIFF1234AVI LIST" + b"x" * 400, ts]
    assert all(videos.looks_like_video(s[: videos.SNIFF]) for s in starts)


def test_too_large_a_video_is_refused_at_once(dev: Client, project: Any) -> None:
    body = {"filename": "a.mp4", "size": 101 * 1024**3}
    assert dev.post(f"/api/projects/{project['id']}/videos", json=body).status_code == 413


def test_a_full_disk_is_noticed_before_the_upload(
    dev: Client, project: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.videos.KEEP_FREE", 1 << 60)
    body = {"filename": "a.mp4", "size": 1000}
    response = dev.post(f"/api/projects/{project['id']}/videos", json=body)
    assert response.status_code == 507 and "disk space" in response.json()["detail"]


# ---------------------------------------------------------------- sections


def test_sections_have_sensible_limits(dev: Client, worker: FakeWorker, project: Any) -> None:
    video = add_video(dev, worker, project)
    url = f"/api/videos/{video['id']}/clips"
    assert "longer" in dev.post(url, json={"start": 5, "end": 5.1, "fps": 5}).json()["detail"]
    many = dev.post(url, json={"start": 0, "end": 100, "fps": 60})
    assert many.status_code == 201 and many.json()["fps"] == 25  # no more than the video has
    video["info"]["duration"] = 100
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(videos, "MAX_FRAMES", 100)
        too_many = dev.post(url, json={"start": 0, "end": 50, "fps": 5})
    assert too_many.status_code == 422 and "250 frames" in too_many.json()["detail"]


def test_a_section_without_its_frames_is_a_failure(
    dev: Client, worker: FakeWorker, project: Any
) -> None:
    video = add_video(dev, worker, project)
    body = {"start": 0, "end": 2, "fps": 5}
    clip = dev.ok("POST", f"/api/videos/{video['id']}/clips", json=body)
    worker.finish(worker.claim("light"), result={"frames": 10})
    after = dev.ok("GET", f"/api/clips/{clip['id']}")
    assert after["frames"] == 0 and after["job"]["status"] == "failed"
    assert "no readable pictures" in after["job"]["error"]


def test_workers_can_only_store_what_the_job_makes(
    dev: Client, worker: FakeWorker, project: Any
) -> None:
    upload(dev, project)
    job = worker.claim("light")
    for name in ("model.onnx", "video.webm", "1.png", "..jpg", "-1.jpg"):
        assert worker.call(job, "PUT", f"files/{name}", content=b"x").status_code == 409, name


# ---------------------------------------------------------------- tracks


def test_boxes_between_keyframes() -> None:
    keys = [key(2, box(0)), key(6, box(40, w=30)), key(8, None), key(10, box(5)), key(11, box(9))]
    expected = {
        0: None, 2: box(0), 3: box(10, w=15), 6: box(40, w=30), 7: box(40, w=30), 8: None,
        9: None, 10: box(5), 11: box(9), 500: box(9),
    }  # fmt: skip
    assert {f: box_at(keys, f) for f in expected} == expected


def test_tracks_are_saved_and_protected(dev: Client, clip: Any, project: Any) -> None:
    cat = project["classes"][0]["id"]
    track = {"number": 1, "class_id": cat, "keyframes": [key(0, box(0)), key(8, box(40))]}
    assert save_tracks(dev, clip, track).json() == {"revision": 1}
    assert save_tracks(dev, clip, track).json() == {"revision": 2}  # same number again
    url = f"/api/clips/{clip['id']}/tracks"
    assert dev.put(url, json={"tracks": [], "revision": 1}).status_code == 409
    saved = dev.ok("GET", f"/api/clips/{clip['id']}")["tracks"]
    assert [k["frame"] for k in saved[0]["keyframes"]] == [0, 8]
    for wrong in (
        {**track, "keyframes": [key(3, box(0)), key(3, box(1))]},
        {**track, "keyframes": [key(0, box(0)), key(10, box(1))]},  # past the end
        {**track, "keyframes": [key(0, None)]},
        {**track, "keyframes": [key(0, box(100))]},  # outside the picture
        {**track, "class_id": clip["id"]},
    ):
        assert save_tracks(dev, clip, wrong).status_code == 422, wrong
    assert save_tracks(dev, clip, track, track).status_code == 422
    assert dev.ok("GET", f"/api/clips/{clip['id']}")["revision"] == 2


def test_automatic_tracking(dev: Client, trained: tuple[Any, Any], worker: FakeWorker) -> None:
    project, run = trained
    clip = add_clip(dev, worker, add_video(dev, worker, project))
    assert clip["can_track"]
    job = dev.ok("POST", f"/api/clips/{clip['id']}/track")
    held = worker.claim("light")
    assert held["payload"]["model"]["id"] == run["model_id"]
    assert held["payload"]["clip"]["frames"] == 10
    assert worker.call(held, "GET", "frames/3").content == picture(7, fmt="JPEG")
    found = [
        {"class_id": project["classes"][0]["id"], "keyframes": [key(0, box(0))]},
        {"class_id": clip["id"], "keyframes": [key(0, box(0))]},  # a class deleted since
    ]
    worker.call(held, "PUT", "files/tracks.json", content=json.dumps(found).encode())
    worker.finish(held, result={"tracks": 2})
    assert dev.ok("GET", f"/api/clips/{clip['id']}/found/{job['id']}") == found[:1]


def test_tracking_needs_a_model(dev: Client, clip: Any) -> None:
    response = dev.post(f"/api/clips/{clip['id']}/track")
    assert response.status_code == 409 and "Train a model first" in response.json()["detail"]


# ---------------------------------------------------------------- frames become images


def test_deleting_a_class_deletes_its_tracks(dev: Client, clip: Any, project: Any) -> None:
    cat, dog = (c["id"] for c in project["classes"])
    save_tracks(
        dev,
        clip,
        {"number": 1, "class_id": cat, "keyframes": [key(0, box(0))]},
        {"number": 2, "class_id": dog, "keyframes": [key(0, box(0))]},
    )
    dev.ok("DELETE", f"/api/projects/{project['id']}/classes/{cat}")
    after = dev.ok("GET", f"/api/clips/{clip['id']}")
    assert [t["number"] for t in after["tracks"]] == [2]
    assert after["revision"] == 2, "an open editor must notice"


def _images(dev: Client, project: Any) -> list[Any]:
    rows = dev.ok("GET", f"/api/projects/{project['id']}/images?page_size=200")["items"]
    return [dev.ok("GET", f"/api/images/{r['id']}") for r in rows]


def test_frames_become_labeled_images(dev: Client, clip: Any, project: Any) -> None:
    cat = project["classes"][0]["id"]
    keys = [key(2, box(0)), key(6, box(40)), key(8, None)]
    save_tracks(dev, clip, {"number": 4, "class_id": cat, "keyframes": keys})
    assert use(dev, clip, every=2) == {"added": 5, "updated": 0, "kept": 0}
    images = _images(dev, project)
    assert [len(i["labels"]) for i in images] == [0, 1, 1, 1, 0]
    assert images[2]["labels"][0]["geometry"] == box(20)
    assert {i["status"] for i in images} == {"labeled"}
    assert images[0]["filename"] == "gate-00h00m10s-0000.jpg"

    # Someone corrects one image, then the tracks change. The correction stays.
    label(dev, project, images[2], 1)
    moved = [key(0, box(3)), key(9, box(3))]
    save_tracks(dev, clip, {"number": 4, "class_id": cat, "keyframes": moved})
    assert use(dev, clip, every=5) == {"added": 1, "updated": 4, "kept": 0}
    after = {i["filename"][-8:-4]: i for i in _images(dev, project)}
    assert set(after) == {"0000", "0002", "0004", "0005", "0006", "0008"}
    assert after["0004"]["labels"][0]["class_id"] == project["classes"][1]["id"]
    assert after["0008"]["labels"][0]["geometry"] == box(3)
    assert use(dev, clip, every=2)["kept"] == 1
    clip = dev.ok("GET", f"/api/clips/{clip['id']}")
    assert clip["finished_revision"] == clip["revision"] and clip["images"] == 6


def test_unlabeled_frames_for_any_project(dev: Client, worker: FakeWorker) -> None:
    project = make_project(dev, "classify")
    clip = add_clip(dev, worker, add_video(dev, worker, project))
    url = f"/api/clips/{clip['id']}/use"
    assert dev.post(url, json={"labeled": True}).status_code == 422
    assert use(dev, clip, every=3, labeled=False)["added"] == 4
    assert {i["status"] for i in _images(dev, project)} == {"unlabeled"}


def _splits(project_id: str, dev: Client) -> list[Any]:
    snapshot = dev.ok("POST", f"/api/projects/{project_id}/snapshots")
    with SessionLocal() as db:
        return snapshots.load_manifest(db.get_one(Snapshot, snapshot["id"]))["images"]


def test_a_section_stays_in_one_part_of_the_data(
    dev: Client, worker: FakeWorker, project: Any
) -> None:
    video = add_video(dev, worker, project)
    for n in range(4):
        clip = add_clip(dev, worker, video, start=10 * n)
        use(dev, clip, every=1)
        if n == 0:  # its images still belong together
            dev.ok("DELETE", f"/api/clips/{clip['id']}")
    for image in add_images(dev, project, 10):
        label(dev, project, image)
    items = _splits(project["id"], dev)
    by_clip: dict[str, set[str]] = {}
    for i in items:
        if "clip" in i:
            by_clip.setdefault(i["clip"], set()).add(i["split"])
    assert len(by_clip) == 4 and all(len(s) == 1 for s in by_clip.values())
    assert {i["split"] for i in items} == {"train", "val", "test"}


def test_a_single_section_is_cut_by_time(dev: Client, clip: Any, project: Any) -> None:
    cat = project["classes"][0]["id"]
    save_tracks(dev, clip, {"number": 1, "class_id": cat, "keyframes": [key(0, box(0))]})
    use(dev, clip, every=2)
    use(dev, clip, every=1)
    items = sorted(_splits(project["id"], dev), key=lambda i: i["frame"])
    order = [i["split"] for i in items]
    assert set(order) == {"train", "val", "test"} and order.count("train") == 7
    changes = sum(a != b for a, b in zip(order, order[1:], strict=False))
    assert changes == 2  # three blocks, not a mix


def test_export_names_the_tracks(dev: Client, clip: Any, project: Any) -> None:
    cat, dog = (c["id"] for c in project["classes"])
    save_tracks(
        dev,
        clip,
        {"number": 7, "class_id": cat, "keyframes": [key(0, box(0))]},
        {"number": 9, "class_id": dog, "keyframes": [key(5, box(30))]},
    )
    use(dev, clip, every=1)
    base = f"/api/projects/{project['id']}"
    job = dev.ok("POST", f"{base}/export", json={"format": "coco"})
    run_server_jobs()
    data = dev.get(f"{base}/exports/{job['id']}").content
    coco = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("annotations.json"))
    assert [i["frame_index"] for i in coco["images"]] == list(range(10))
    assert {i["video_id"] for i in coco["images"]} == {1}
    assert [a["track_id"] for a in coco["annotations"]].count(1) == 10
    assert {(a["track_id"], a["category_id"]) for a in coco["annotations"]} == {(1, 1), (2, 2)}


# ---------------------------------------------------------------- running a model


def test_running_a_model_on_a_video(
    dev: Client, trained: tuple[Any, Any], worker: FakeWorker
) -> None:
    project, run = trained
    video = add_video(dev, worker, project)
    body = {"model_id": run["model_id"], "fps": 5}
    made = dev.ok("POST", f"/api/videos/{video['id']}/runs", json=body)
    job = worker.claim("heavy")
    assert job["type"] == "video_run" and job["payload"]["video"]["info"]["duration"] == 100
    worker.call(job, "PUT", "files/video.webm", content=b"0123456789")
    worker.call(job, "PUT", "files/objects.csv", content=b"time,track\n")
    worker.finish(job, result={"objects": {"cat": 3}})
    shown = dev.ok("GET", f"/api/videos/{video['id']}")["runs"][0]
    assert shown["summary"] == {"objects": {"cat": 3}} and shown["model"]

    url = f"/api/video-runs/{made['id']}/video"
    part = dev.get(url, headers={"Range": "bytes=2-4"})
    assert (part.status_code, part.content) == (206, b"234")
    assert part.headers["content-range"] == "bytes 2-4/10"
    assert dev.get(url, headers={"Range": "bytes=7-"}).content == b"789"
    assert dev.get(url).content == b"0123456789"
    assert dev.get(url, headers={"Range": "bytes=99-"}).status_code == 416
    csv = dev.get(f"/api/video-runs/{made['id']}/objects")
    assert "gate-objects.csv" in csv.headers["content-disposition"]


# ---------------------------------------------------------------- deleting


def test_deleting_a_video_keeps_the_images_made_from_it(
    dev: Client, worker: FakeWorker, clip: Any, project: Any
) -> None:
    use(dev, clip, every=5)
    dev.ok("POST", f"/api/videos/{clip['video_id']}/clips", json={"start": 0, "end": 5, "fps": 1})
    job = worker.claim("light")
    dev.ok("DELETE", f"/api/videos/{clip['video_id']}")
    assert dev.get(f"/api/clips/{clip['id']}").status_code == 404
    assert worker.call(job, "PUT", "files/0.jpg", content=b"x").status_code == 409
    assert worker.call(job, "POST", "update", json={}).json() == {"cancel": True}
    prefix = f"projects/{project['id']}/"
    assert not [k for k, _ in storage.list_objects(prefix) if "/videos/" in k]
    for image in _images(dev, project):
        assert dev.get(f"/api/images/{image['id']}/file").status_code == 200
