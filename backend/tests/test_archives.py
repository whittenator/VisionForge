"""Export then import must lose nothing."""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from tests.conftest import Client, add_images, label, make_project, picture, run_server_jobs

from app.services import archives


def _export(dev: Client, project: dict, fmt: str) -> bytes:
    base = f"/api/projects/{project['id']}"
    job = dev.ok("POST", f"{base}/export", json={"format": fmt})
    run_server_jobs()
    done = dev.ok("GET", f"/api/jobs/{job['id']}")
    assert done["status"] == "succeeded", done
    return dev.get(f"{base}/exports/{job['id']}").content


def _import(dev: Client, project: dict, data: bytes) -> dict:
    url = f"/api/projects/{project['id']}/import"
    job = dev.ok("POST", url, files={"file": ("a.zip", data)})
    run_server_jobs()
    return dev.ok("GET", f"/api/jobs/{job['id']}")


def _zip(files: dict[str, bytes | str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


def _numbers(shape: dict) -> list[float]:
    return [v for point in shape.get("points", [list(shape.values())]) for v in point]


def _contents(dev: Client, project: dict) -> dict:
    """Everything that matters about a project's images, by file name."""
    names = {c["id"]: c["name"] for c in dev.ok("GET", f"/api/projects/{project['id']}")["classes"]}
    out = {}
    for row in dev.ok("GET", f"/api/projects/{project['id']}/images?page_size=200")["items"]:
        image = dev.ok("GET", f"/api/images/{row['id']}")
        labels = [(x["type"], names[x["class_id"]], x["geometry"]) for x in image["labels"]]
        out[row["filename"]] = (row["status"], row["split"], labels)
    return out


@pytest.mark.parametrize(
    ("task", "fmt"),
    [
        ("detect", "coco"),
        ("detect", "yolo"),
        ("segment", "coco"),
        ("segment", "yolo"),
        ("classify", "folders"),
    ],
)
def test_round_trip(dev: Client, task: str, fmt: str) -> None:
    source = make_project(dev, task)
    images = add_images(dev, source, 12)
    for n, image in enumerate(images):
        label(dev, source, image, None if n == 3 and task != "classify" else n % 2)
    dev.ok("POST", f"/api/projects/{source['id']}/snapshots")  # gives every image a split
    target = make_project(dev, task, ())
    done = _import(dev, target, _export(dev, source, fmt))
    assert done["status"] == "succeeded" and done["result"]["warnings"] == [], done
    assert done["result"]["images_labeled"] == 12

    before, after = _contents(dev, source), _contents(dev, target)
    assert before.keys() == after.keys()
    for name in before:
        assert before[name][:2] == after[name][:2]
        for (kind, class_name, shape), (kind2, class2, shape2) in zip(
            before[name][2], after[name][2], strict=True
        ):
            assert (kind, class_name) == (kind2, class2)
            assert _numbers(shape) == pytest.approx(_numbers(shape2), abs=0.02)


def test_points_survive_coco(dev: Client) -> None:
    source = make_project(dev)
    image = add_images(dev, source, 1)[0]
    item = {"type": "point", "class_id": source["classes"][1]["id"], "geometry": {"x": 3, "y": 4}}
    body = {"labels": [item], "revision": 0, "done": True}
    dev.ok("PUT", f"/api/images/{image['id']}/labels", json=body)
    target = make_project(dev, "detect", ())
    _import(dev, target, _export(dev, source, "coco"))
    assert _contents(dev, target)["000.png"][2] == [("point", "dog", {"x": 3, "y": 4})]


def test_export_contains_the_images(dev: Client, ready: tuple[dict, list]) -> None:
    project, _ = ready
    with zipfile.ZipFile(io.BytesIO(_export(dev, project, "coco"))) as archive:
        assert archive.read("images/005.png") == picture(5)
        assert len(json.loads(archive.read("annotations.json"))["annotations"]) == 12


def test_roboflow_style_coco_folders(dev: Client) -> None:
    def coco(x: int) -> str:
        return json.dumps(
            {
                "images": [{"id": 0, "file_name": "a.png", "width": 64, "height": 48}],
                "annotations": [{"id": 0, "image_id": 0, "category_id": 7, "bbox": [x, 1, 9, 9]}],
                "categories": [{"id": 7, "name": "bird"}],
            }
        )

    data = _zip(
        {
            "train/_annotations.coco.json": coco(1),
            "train/a.png": picture(1),
            "valid/_annotations.coco.json": coco(2),
            "valid/a.png": picture(2),
        }
    )
    project = make_project(dev, "detect", ())
    assert _import(dev, project, data)["result"]["images_labeled"] == 2
    base = f"/api/projects/{project['id']}/images"
    for split, x in (("train", 1), ("val", 2)):
        row = dev.ok("GET", f"{base}?split={split}")["items"][0]
        assert dev.ok("GET", f"/api/images/{row['id']}")["labels"][0]["geometry"]["x"] == x


def test_plain_images_need_no_labels(dev: Client) -> None:
    project = make_project(dev)
    done = _import(
        dev, project, _zip({"x/a.png": picture(1), "b.png": picture(2), "readme.txt": "hi"})
    )
    assert done["result"]["images_added"] == 2 and done["result"]["images_labeled"] == 0


def test_problems_are_reported_not_hidden(dev: Client) -> None:
    project = make_project(dev, "detect", ("cat",))
    labels = "0 0.5 0.5 0.2 0.2\n9 0.5 0.5 0.2 0.2\nrubbish\n"
    files = {
        "classes.txt": "cat\n",
        "images/a.png": picture(1),
        "labels/a.txt": labels,
        "images/bad.png": b"nope",
        "labels/bad.txt": "",
        "images/c.png": picture(3),
    }
    result = _import(dev, project, _zip(files))["result"]
    assert (result["images_added"], result["images_labeled"]) == (2, 1)
    assert len(result["warnings"]) == 3


@pytest.mark.parametrize(
    "data",
    [
        b"not a zip",
        _zip({"readme.txt": "x"}),
        _zip({"a.png": b"x", "x.json": '{"images": 3, "annotations": []}'}),
    ],
)
def test_unusable_archives_fail_with_a_reason(dev: Client, data: bytes) -> None:
    done = _import(dev, make_project(dev), data)
    assert done["status"] == "failed" and done["error"]


def test_images_that_differ_only_by_ending_keep_their_own_labels() -> None:
    items = [
        {"id": f"{n}2345678", "file": f, "key": f"x{f[-4:]}"}
        for n, f in enumerate(("a.jpg", "a.png"))
    ]
    names = archives._unique_names(items)
    assert len({name.split(".")[0] for name in names.values()}) == 2


@pytest.mark.parametrize("name", [".", "..", "a/b", "..\\x"])
def test_class_folders_stay_inside_the_archive(name: str) -> None:
    folder = archives._folder(name)
    assert folder not in (".", "..") and not set("/\\") & set(folder)
