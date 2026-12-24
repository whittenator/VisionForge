from __future__ import annotations

import io

import pytest
from PIL import Image as Picture
from tests.conftest import Client, add_images, label, make_project, picture

from app import storage


def test_upload_and_read_back(dev: Client) -> None:
    project = make_project(dev)
    data = picture(1)
    url = f"/api/projects/{project['id']}/images"
    image = dev.ok("POST", url, files={"file": ("a b.png", data)})
    assert (image["width"], image["height"], image["status"]) == (64, 48, "unlabeled")
    full = dev.get(f"/api/images/{image['id']}/file")
    assert full.content == data and full.headers["content-type"] == "image/png"
    again = dev.get(
        f"/api/images/{image['id']}/file", headers={"If-None-Match": full.headers["etag"]}
    )
    assert again.status_code == 304
    assert (
        Picture.open(io.BytesIO(dev.get(f"/api/images/{image['id']}/thumb").content)).format
        == "WEBP"
    )


def test_duplicates_and_junk_are_refused(dev: Client) -> None:
    project = make_project(dev)
    url = f"/api/projects/{project['id']}/images"
    dev.ok("POST", url, files={"file": ("a.png", picture(1))})
    assert dev.post(url, files={"file": ("b.png", picture(1))}).status_code == 409
    for junk in (
        b"",
        b"not an image",
        picture(2)[:60],
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
    ):
        assert dev.post(url, files={"file": ("x.png", junk)}).status_code == 422


def test_rotated_photos_are_stored_upright(dev: Client) -> None:
    project = make_project(dev)
    exif = Picture.Exif()
    exif[0x0112] = 6  # turned by 90 degrees
    data = picture(1, fmt="JPEG", exif=exif)
    image = dev.ok("POST", f"/api/projects/{project['id']}/images", files={"file": ("p.jpg", data)})
    assert (image["width"], image["height"]) == (48, 64)
    stored = Picture.open(io.BytesIO(dev.get(f"/api/images/{image['id']}/file").content))
    assert stored.size == (48, 64) and stored.getexif().get(0x0112, 1) == 1


def test_tiff_becomes_browser_friendly(dev: Client) -> None:
    project = make_project(dev)
    data = picture(1, fmt="TIFF")
    image = dev.ok("POST", f"/api/projects/{project['id']}/images", files={"file": ("p.tif", data)})
    assert dev.get(f"/api/images/{image['id']}/file").headers["content-type"] == "image/png"


def test_labeling_changes_status(dev: Client) -> None:
    project = make_project(dev)
    image = add_images(dev, project, 1)[0]
    assert label(dev, project, image, done=False)["status"] == "in_progress"
    assert label(dev, project, image)["status"] == "labeled"
    assert label(dev, project, image, None)["status"] == "labeled"  # "nothing here" counts
    assert label(dev, project, image, None, done=False)["status"] == "unlabeled"


def test_two_people_cannot_overwrite_each_other(dev: Client) -> None:
    project = make_project(dev)
    image = add_images(dev, project, 1)[0]
    body = {"labels": [], "revision": 0, "done": True}
    dev.ok("PUT", f"/api/images/{image['id']}/labels", json=body)
    assert dev.put(f"/api/images/{image['id']}/labels", json=body).status_code == 409


@pytest.mark.parametrize(
    ("task", "kind", "geometry"),
    [
        ("detect", "box", {"x": 100, "y": 100, "w": 5, "h": 5}),  # outside
        ("detect", "box", {"x": 1, "y": 1, "w": 0, "h": 5}),
        ("detect", "box", {"x": 1, "y": "1", "w": 3, "h": 5}),
        ("detect", "box", {"x": 1}),
        ("detect", "polygon", {"points": [[0, 0], [9, 0], [9, 9]]}),
        ("segment", "polygon", {"points": [[0, 0], [9, 9]]}),
        ("segment", "polygon", {"points": [[0, 0], [5, 5], [9, 9]]}),
        ("classify", "box", {"x": 1, "y": 1, "w": 5, "h": 5}),
    ],
)
def test_bad_labels_are_refused(
    dev: Client, task: str, kind: str, geometry: dict[str, object]
) -> None:
    project = make_project(dev, task)
    image = add_images(dev, project, 1)[0]
    item = {"type": kind, "class_id": project["classes"][0]["id"], "geometry": geometry}
    body = {"labels": [item], "revision": 0, "done": True}
    assert dev.put(f"/api/images/{image['id']}/labels", json=body).status_code == 422
    assert dev.ok("GET", f"/api/images/{image['id']}")["status"] == "unlabeled"


def test_boxes_are_clipped_to_the_image(dev: Client) -> None:
    project = make_project(dev)
    image = add_images(dev, project, 1)[0]
    box = {"x": -10, "y": 40, "w": 30, "h": 30}
    item = {"type": "box", "class_id": project["classes"][0]["id"], "geometry": box}
    body = {"labels": [item], "revision": 0, "done": True}
    dev.ok("PUT", f"/api/images/{image['id']}/labels", json=body)
    saved = dev.ok("GET", f"/api/images/{image['id']}")["labels"][0]["geometry"]
    assert saved == {"x": 0, "y": 40, "w": 20, "h": 8}


def test_classes_from_another_project_are_refused(dev: Client) -> None:
    project, other = make_project(dev), make_project(dev)
    image = add_images(dev, project, 1)[0]
    item = {
        "type": "box",
        "class_id": other["classes"][0]["id"],
        "geometry": {"x": 1, "y": 1, "w": 9, "h": 9},
    }
    body = {"labels": [item], "revision": 0}
    assert dev.put(f"/api/images/{image['id']}/labels", json=body).status_code == 422


def test_filters_and_next_image(dev: Client) -> None:
    project = make_project(dev)
    images = add_images(dev, project, 4)
    ids = [i["id"] for i in images]
    label(dev, project, images[1])
    base = f"/api/projects/{project['id']}"
    count = lambda q: dev.ok("GET", f"{base}/images?{q}")["total"]  # noqa: E731
    assert count("") == 4 and count("status=labeled") == 1 and count("search=003") == 1
    assert count(f"class_id={project['classes'][0]['id']}") == 1 and count("review=none") == 1
    after = lambda q: dev.ok("GET", f"{base}/next-image?{q}")  # noqa: E731
    assert after("") == {"id": ids[0], "left": 3}
    assert after(f"after={ids[0]}")["id"] == ids[2]  # skips the finished one
    assert after(f"after={ids[3]}")["id"] == ids[0]  # wraps around
    assert after(f"after={ids[2]}&todo=false&back=true")["id"] == ids[1]
    assert after(f"after={ids[3]}&todo=false")["id"] is None
    # A single image left must not be offered again from itself.
    for n in (0, 2):
        label(dev, project, images[n])
    assert after(f"after={ids[3]}")["id"] is None


def test_review_sends_images_back(dev: Client) -> None:
    project = make_project(dev)
    done, todo = add_images(dev, project, 2)
    label(dev, project, done)
    url = f"/api/projects/{project['id']}/images/update"
    body = {"image_ids": [done["id"], todo["id"]], "review": "rejected", "review_note": "too loose"}
    assert dev.ok("POST", url, json=body) == {"changed": 1}
    image = dev.ok("GET", f"/api/images/{done['id']}")
    assert (image["status"], image["review"], image["review_note"]) == (
        "in_progress",
        "rejected",
        "too loose",
    )
    label(dev, project, done)
    assert dev.ok("GET", f"/api/images/{done['id']}")["review"] is None


def test_deleting_images_removes_files_unless_frozen(dev: Client, ready: tuple[dict, list]) -> None:
    project, images = ready
    base = f"/api/projects/{project['id']}"
    snapshot = dev.ok("POST", f"{base}/snapshots")
    extra = add_images(dev, project, 1, start=50)[0]

    def files() -> int:
        return len(list(storage.list_objects(f"projects/{project['id']}/images/")))

    assert files() == 13
    dev.ok("POST", f"{base}/images/delete", json={"image_ids": [extra["id"], images[0]["id"]]})
    assert files() == 12  # the frozen one is kept
    assert dev.ok("GET", f"{base}/images")["total"] == 11
    assert dev.get(f"/api/images/{images[0]['id']}/file").status_code == 200
    dev.ok("DELETE", f"{base}/snapshots/{snapshot['id']}")
    assert files() == 11


def test_uploading_a_deleted_image_brings_it_back(dev: Client, ready: tuple[dict, list]) -> None:
    project, images = ready
    base = f"/api/projects/{project['id']}"
    dev.ok("POST", f"{base}/snapshots")
    dev.ok("POST", f"{base}/images/delete", json={"image_ids": [images[0]["id"]]})
    back = dev.ok("POST", f"{base}/images", files={"file": ("again.png", picture(0))})
    assert back["id"] == images[0]["id"]


def test_deleting_a_class_removes_its_labels(dev: Client) -> None:
    project = make_project(dev)
    image = add_images(dev, project, 1)[0]
    label(dev, project, image)
    base = f"/api/projects/{project['id']}/classes"
    dev.ok("DELETE", f"{base}/{project['classes'][0]['id']}")
    after = dev.ok("GET", f"/api/images/{image['id']}")
    assert after["labels"] == [] and after["revision"] == 2


def test_class_names_are_unique(dev: Client) -> None:
    project = make_project(dev)
    base = f"/api/projects/{project['id']}/classes"
    assert dev.post(base, json={"name": "cat"}).status_code == 409
    renamed = dev.ok("PATCH", f"{base}/{project['classes'][0]['id']}", json={"name": "kitten"})
    assert renamed["name"] == "kitten"
    assert (
        dev.patch(f"{base}/{project['classes'][1]['id']}", json={"name": "kitten"}).status_code
        == 409
    )


def test_deleting_a_project_removes_everything(dev: Client, ready: tuple[dict, list]) -> None:
    project, _ = ready
    dev.ok("POST", f"/api/projects/{project['id']}/snapshots")
    dev.ok("DELETE", f"/api/projects/{project['id']}")
    assert dev.get(f"/api/projects/{project['id']}").status_code == 404
    assert list(storage.list_objects(f"projects/{project['id']}/")) == []


def test_project_names_are_unique(dev: Client) -> None:
    body = {"name": "Same", "task": "detect"}
    dev.ok("POST", "/api/projects", json=body)
    assert dev.post("/api/projects", json={**body, "name": "same "}).status_code == 409
