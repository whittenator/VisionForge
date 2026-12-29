"""Video on a running installation: upload, track, train, track by model, run on the whole video.

python e2e/video.py https://vision.example.com admin@example.com PASSWORD
"""

from __future__ import annotations

import csv
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from stack import CLASSES, SETTINGS, Stack

FPS, WIDTH, HEIGHT = 25, 640, 360
SCENE = 10  # seconds
SCENES = 9
STEP = 5  # frames kept per second
Box = dict[str, float]


def moving(t: float) -> list[tuple[int, int, Box]]:
    """What is in the video at a moment: (class, number, box).

    In each scene two objects pass each other. They leave far from where the next ones appear.
    """
    scene, at = int(t // SCENE), (t % SCENE) / SCENE
    if at < 0.1 or at > 0.9:
        return []  # nobody there at the start and end of a scene
    share = (at - 0.1) / 0.8
    size = 70 + 8 * (scene % 4)
    left = 10 + share * (WIDTH - size - 20)
    right = WIDTH - size - left
    # Close, but not on top of each other: nothing could tell them apart then.
    top, bottom = 40 + 9 * scene, 40 + 9 * scene + size * 0.8
    return [
        (0, 2 * scene, {"x": left, "y": top, "w": size, "h": size}),
        (1, 2 * scene + 1, {"x": right, "y": bottom, "w": size, "h": size}),
    ]


def film(path: Path) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), FPS, (WIDTH, HEIGHT))
    noise = np.random.default_rng(1).integers(0, 25, (HEIGHT, WIDTH, 3), dtype=np.uint8)
    for n in range(SCENE * SCENES * FPS):
        t = n / FPS
        picture = noise + np.uint8(150 + 7 * int(t // SCENE))
        for kind, _, b in moving(t):
            x, y, s = b["x"], b["y"], b["w"]
            if kind == 0:
                points = [[x, y], [x + s, y], [x + s, y + s], [x, y + s]]
            else:
                points = [[x + s / 2, y], [x + s, y + s], [x, y + s]]
            color = ((30, 30, 200), (200, 60, 30))[kind]
            cv2.fillPoly(picture, [np.round(points).astype(np.int32)], color, cv2.LINE_AA)
        writer.write(picture)
    writer.release()
    # An empty "free" box makes the file large enough to need several parts.
    with path.open("ab") as file:
        file.write((20 * 1024**2).to_bytes(4, "big") + b"free" + bytes(20 * 1024**2 - 8))


def overlap(a: Box, b: Box) -> float:
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    shared = max(w, 0) * max(h, 0)
    return shared / (a["w"] * a["h"] + b["w"] * b["h"] - shared)


def box_at(track: Any, frame: int) -> Box | None:
    before = [k for k in track["keyframes"] if k["frame"] <= frame]
    after = [k for k in track["keyframes"] if k["frame"] > frame]
    if not before or not before[-1]["box"]:
        return None
    a = before[-1]["box"]
    if not after or not after[0]["box"]:
        return a
    part = (frame - before[-1]["frame"]) / (after[0]["frame"] - before[-1]["frame"])
    return {k: a[k] + (after[0]["box"][k] - a[k]) * part for k in a}


def upload(stack: Stack, project: str, path: Path) -> Any:
    data = path.read_bytes()
    body = {"filename": "yard.mp4", "size": len(data)}
    video = stack("POST", f"/api/projects/{project}/videos", json=body)
    assert video["parts"] > 1
    size = video["part_size"]
    stack("PUT", f"/api/videos/{video['id']}/parts/0", content=data[:size])
    # Starting again must go on with the same upload.
    again = stack("POST", f"/api/projects/{project}/videos", json=body)
    assert (again["id"], again["received"]) == (video["id"], 1)
    for n in range(1, video["parts"]):
        part = data[n * size : (n + 1) * size]
        video = stack("PUT", f"/api/videos/{video['id']}/parts/{n}", content=part)
    stack.wait(video["job"]["id"])
    return stack("GET", f"/api/videos/{video['id']}")


def cut(stack: Stack, video: Any, scene: int) -> Any:
    body = {"start": scene * SCENE, "end": (scene + 1) * SCENE, "fps": STEP}
    clip = stack("POST", f"/api/videos/{video['id']}/clips", json=body)
    stack.wait(clip["job"]["id"])
    clip = stack("GET", f"/api/clips/{clip['id']}")
    assert clip["frames"] == SCENE * STEP
    return clip


def truth(clip: Any, frame: int) -> dict[int, tuple[int, Box]]:
    return {n: (kind, box) for kind, n, box in moving(clip["start"] + frame / STEP)}


def check(stack: Stack) -> None:
    say = lambda text: print(f"[video] {text}", flush=True)  # noqa: E731
    body = {"name": f"e2e video {time.time():.0f}", "task": "detect", "classes": CLASSES}
    project = stack("POST", "/api/projects", json=body)
    base, classes = f"/api/projects/{project['id']}", [c["id"] for c in project["classes"]]
    with tempfile.TemporaryDirectory() as folder:
        film(Path(folder) / "yard.mp4")
        video = upload(stack, project["id"], Path(folder) / "yard.mp4")
    assert abs(video["info"]["duration"] - SCENE * SCENES) < 0.1, video["info"]
    assert stack("GET", f"/api/videos/{video['id']}/overview/{video['info']['pictures'] - 1}")
    say("uploaded in parts and looked through")

    # Two corrections per object, everything in between is filled in.
    for scene in range(6):
        clip = cut(stack, video, scene)
        tracks = []
        for kind in range(2):
            seen = [
                (f, b[1])
                for f in range(clip["frames"])
                for b in truth(clip, f).values()
                if b[0] == kind
            ]
            keys = [{"frame": f, "box": b} for f, b in (seen[0], seen[-1])]
            keys.append({"frame": seen[-1][0] + 1, "box": None})
            tracks.append({"number": kind + 1, "class_id": classes[kind], "keyframes": keys})
        body = {"tracks": tracks, "revision": clip["revision"]}
        stack("PUT", f"/api/clips/{clip['id']}/tracks", json=body)
        job = stack("POST", f"/api/clips/{clip['id']}/use", json={"every": 5})
        assert stack.wait(job["id"])["result"]["added"] == 10
    images = stack("GET", f"{base}/images?page_size=200")["items"]
    middle = next(i for i in images if i["filename"].endswith("-0025.jpg"))
    assert [x["track"] for x in stack("GET", f"/api/images/{middle['id']}")["labels"]] == [1, 2]
    say(f"tracked 12 objects by hand, {len(images)} labeled images")

    run = stack("POST", f"{base}/runs", json={"size": "fast", "options": SETTINGS["detect"]})
    stack.wait(run["job"]["id"])
    run = stack("GET", f"/api/runs/{run['id']}")
    score = stack("GET", f"/api/models/{run['model_id']}")["scores"][0]
    say(f"trained, {score['primary_name']} {score['primary']:.2f}")
    assert score["primary"] >= 0.7
    parts: dict[str, set[str]] = {}
    for image in stack("GET", f"{base}/images?page_size=200")["items"]:
        parts.setdefault(image["filename"][5:14], set()).add(image["split"])
    scenes: dict[int, set[str]] = {}
    for moment, used in parts.items():
        scenes.setdefault((int(moment[3:5]) * 60 + int(moment[6:8])) // SCENE, set()).update(used)
    assert len(scenes) == 6 and all(len(s) == 1 for s in scenes.values()), scenes
    assert set.union(*scenes.values()) == {"train", "val", "test"}, scenes

    # The model tracks scenes nobody has labeled.
    for scene in range(6, SCENES):
        clip = cut(stack, video, scene)
        job = stack.wait(stack("POST", f"/api/clips/{clip['id']}/track")["id"])
        found = stack("GET", f"/api/clips/{clip['id']}/found/{job['id']}")
        followed: dict[int, list[int]] = {}
        good = total = 0
        for frame in range(clip["frames"]):
            for number, (kind, real) in truth(clip, frame).items():
                total += 1
                for n, track in enumerate(found):
                    box = box_at(track, frame)
                    if box and track["class_id"] == classes[kind] and overlap(box, real) > 0.5:
                        followed.setdefault(number, []).append(n)
                        good += 1
        say(f"scene {scene}: {len(found)} tracks, right in {good} of {total} places")
        assert good >= 0.9 * total
        assert len(found) == 2 and all(len(set(n)) == 1 for n in followed.values()), followed

    body = {"model_id": run["model_id"], "fps": STEP}
    made = stack("POST", f"/api/videos/{video['id']}/runs", json=body)
    started = time.monotonic()
    summary = stack.wait(made["job"]["id"]) and next(
        r["summary"] for r in stack("GET", f"/api/videos/{video['id']}")["runs"]
    )
    say(f"ran on the whole video in {time.monotonic() - started:.0f} s: {summary['objects']}")
    assert summary["objects"] == {c: SCENES for c in CLASSES}, summary["objects"]
    rows = list(
        csv.DictReader(stack("GET", f"/api/video-runs/{made['id']}/objects").decode().splitlines())
    )
    assert len({r["object"] for r in rows}) >= 2 * SCENES
    url = f"/api/video-runs/{made['id']}/video"
    part = stack.http.get(url, headers={"Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"\x1a\x45\xdf\xa3", "not a WebM video"

    job = stack("POST", f"{base}/export", json={"format": "coco"})
    stack.wait(job["id"])
    assert stack("GET", f"{base}/exports/{job['id']}")
    stack("DELETE", f"/api/videos/{video['id']}")
    assert stack("GET", f"{base}/images")["total"] == len(images)
    stack("DELETE", base)
    print("Video works")


if __name__ == "__main__":
    check(Stack(*sys.argv[1:4]))
