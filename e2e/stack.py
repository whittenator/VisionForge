"""Drives a running VisionForge through its whole workflow, with real training.

    python e2e/stack.py https://localhost EMAIL PASSWORD [detect segment classify]

Creates its own projects, checks the results, and removes the projects again.
Needs only httpx and pillow. Set SSL_CERT_FILE to trust a private certificate.
"""

from __future__ import annotations

import io
import random
import sys
import time
from typing import Any

import httpx
from PIL import Image, ImageDraw

CLASSES = ["square", "triangle"]
FAST = {"epochs": 7, "resolution": 192, "batch_size": 4, "learning_rate": 3e-4}
SETTINGS = {
    "detect": FAST,
    "segment": {**FAST, "epochs": 9},
    "classify": {"epochs": 20, "batch_size": 8, "resolution": 128},
}
WAIT = 900


def draw(seed: int, task: str) -> tuple[bytes, list[tuple[int, dict[str, Any]]]]:
    """A picture of squares and triangles, with the right answers."""
    rng = random.Random(seed)
    image = Image.new("RGB", (320, 240), tuple(rng.randint(120, 230) for _ in range(3)))
    canvas = ImageDraw.Draw(image)
    labels = []
    for slot in range(1 if task == "classify" else rng.randint(1, 2)):
        kind, size = rng.randint(0, 1), rng.randint(50, 100)
        x, y = 160 * slot + rng.randint(0, 160 - size), rng.randint(0, 240 - size)
        if kind == 0:
            points = [[x, y], [x + size, y], [x + size, y + size], [x, y + size]]
        else:
            points = [[x + size / 2, y], [x + size, y + size], [x, y + size]]
        canvas.polygon([tuple(p) for p in points], fill=((200, 30, 30), (30, 60, 200))[kind])
        shape = {"detect": {"x": x, "y": y, "w": size, "h": size}, "segment": {"points": points}}
        labels.append((kind, shape.get(task, {})))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), labels


class Stack:
    def __init__(self, url: str, email: str, password: str) -> None:
        self.http = httpx.Client(base_url=url, headers={"X-Requested-With": "e2e"}, timeout=60)
        self("POST", "/api/auth/login", json={"email": email, "password": password})

    def __call__(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.http.request(method, path, **kwargs)
        assert response.is_success, f"{method} {path}: {response.status_code} {response.text[:500]}"
        kind = response.headers.get("content-type", "")
        return response.json() if response.content and "json" in kind else response.content

    def wait(self, job_id: str) -> Any:
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            job = self("GET", f"/api/jobs/{job_id}")
            if job["status"] not in ("queued", "running"):
                if job["status"] != "succeeded":
                    log = "\n".join(x["line"] for x in self("GET", f"/api/jobs/{job_id}/logs"))
                    raise AssertionError(
                        f"{job['title']}: {job['status']} {job['error']}\n{log[-5000:]}"
                    )
                return job
            time.sleep(1)
        raise AssertionError(f"Job {job_id} did not finish in time")


def label(stack: Stack, project: Any, task: str, image_id: str, answers: Any) -> None:
    kind = {"detect": "box", "segment": "polygon", "classify": "tag"}[task]
    ids = [c["id"] for c in project["classes"]]
    labels = [{"type": kind, "class_id": ids[c], "geometry": g} for c, g in answers]
    revision = stack("GET", f"/api/images/{image_id}")["revision"]
    body = {"labels": labels, "revision": revision, "done": True}
    stack("PUT", f"/api/images/{image_id}/labels", json=body)


def check(stack: Stack, task: str, count: int = 60) -> None:
    say = lambda text: print(f"[{task}] {text}", flush=True)  # noqa: E731
    body = {"name": f"e2e {task} {time.time():.0f}", "task": task, "classes": CLASSES}
    project = stack("POST", "/api/projects", json=body)
    base = f"/api/projects/{project['id']}"
    answers = {}
    for seed in range(count + 20):
        data, labels = draw(seed, task)
        image = stack("POST", f"{base}/images", files={"file": (f"{seed}.png", data)})
        answers[image["id"]] = labels
        if seed < count:
            label(stack, project, task, image["id"], labels)
    # Left to chance, so few images can put one odd picture in charge of the whole score.
    ids = list(answers)[:count]
    for split, chosen_ids in (("train", ids[20:]), ("val", ids[:10]), ("test", ids[10:20])):
        body = {"image_ids": chosen_ids, "split": split}
        stack("POST", f"{base}/images/update", json=body)
    say(f"labeled {count} images")

    started = time.monotonic()
    body = {"size": "fast", "options": SETTINGS[task]}
    run = stack("POST", f"{base}/runs", json=body)
    stack.wait(run["job"]["id"])
    run = stack("GET", f"/api/runs/{run['id']}")
    model = stack("GET", f"/api/models/{run['model_id']}")
    score = model["scores"][0]
    say(
        f"trained in {time.monotonic() - started:.0f} s, {score['primary_name']} {score['primary']:.2f}"
    )
    say("score after each pass: " + " ".join(f"{h.get('score', 0):.2f}" for h in run["history"]))
    assert score["primary"] >= 0.7, "The model did not learn"
    assert run["history"] and stack("GET", f"/api/jobs/{run['job']['id']}/logs")
    report = stack("GET", f"/api/evaluations/{score['id']}")
    assert report["metrics"]["images"] == run["snapshot"]["counts"]["splits"]["test"]

    data, expected = draw(9999, task)
    started = time.monotonic()
    job = stack("POST", f"/api/models/{model['id']}/predict", files={"file": ("x.png", data)})
    stack.wait(job["id"])
    result = stack("GET", f"/api/predictions/{job['id']}")
    found = [i["class_name"] for i in result["items"]]
    say(f"predicted in {time.monotonic() - started:.1f} s: {found}")
    wanted = {CLASSES[c] for c, _ in expected}
    assert wanted <= set(found[:1] if task == "classify" else found)
    assert stack("GET", f"/api/models/{model['id']}/download/onnx")

    body = {"model_id": model["id"], "count": 10}
    learning = stack("POST", f"{base}/rounds", json=body)
    stack.wait(learning["job"]["id"])
    chosen = stack("GET", f"{base}/images?round_id={learning['id']}")["items"]
    assert len(chosen) == 10
    if task != "classify":
        suggestion = stack("GET", f"/api/images/{chosen[0]['id']}")["suggestions"]
        assert suggestion["model"] == model["name"]
    for image in chosen:
        label(stack, project, task, image["id"], answers[image["id"]])
    assert stack("GET", f"/api/rounds/{learning['id']}")["state"] == "ready"
    options = {**SETTINGS[task], "epochs": 2}
    body = {
        "size": "fast",
        "options": options,
        "base_model_id": model["id"],
        "round_id": learning["id"],
    }
    run = stack("POST", f"{base}/runs", json=body)
    stack.wait(run["job"]["id"])
    for job in stack("GET", f"/api/jobs?project_id={project['id']}"):
        stack.wait(job["id"])
    new, old = stack("GET", f"/api/models?project_id={project['id']}")
    assert new["scores"][0]["version"] == old["scores"][0]["version"] == 2
    say(
        f"after one round: {old['scores'][0]['primary']:.2f} before, {new['scores'][0]['primary']:.2f} now"
    )

    assert new["scores"][0]["primary"] >= 0.7, "Training further made the model worse"

    fmt = "folders" if task == "classify" else "coco"
    job = stack("POST", f"{base}/export", json={"format": fmt})
    stack.wait(job["id"])
    archive = stack("GET", f"{base}/exports/{job['id']}")
    body = {"name": f"{project['name']} copy", "task": task}
    copy = stack("POST", "/api/projects", json=body)
    files = {"file": ("export.zip", archive)}
    done = stack.wait(stack("POST", f"/api/projects/{copy['id']}/import", files=files)["id"])
    assert done["result"]["images_labeled"] == count + 10, done
    say("exported and imported again")
    for p in (project, copy):
        stack("DELETE", f"/api/projects/{p['id']}")


if __name__ == "__main__":
    target = Stack(*sys.argv[1:4])
    for name in sys.argv[4:] or ["classify", "detect", "segment"]:
        check(target, name)
    print("Everything works")
