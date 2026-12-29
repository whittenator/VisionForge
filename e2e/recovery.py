"""Connects a second worker, and checks that training survives a crash of the first.

    python e2e/recovery.py URL EMAIL PASSWORD FOLDER

Runs on the server itself, because it stops and starts containers. See scripts/test-stack.sh.
"""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

from stack import CLASSES, FAST, SETTINGS, Stack, draw, label


def until(what: str, check: Callable[[], Any], seconds: float = 300) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            print(what, flush=True)
            return result
        time.sleep(1)
    raise AssertionError(f"Not in time: {what}")


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], check=True, capture_output=True)


def project_with_labels(stack: Stack, task: str, count: int = 24) -> Any:
    body = {"name": f"recovery {task} {time.time():.0f}", "task": task, "classes": CLASSES}
    project = stack("POST", "/api/projects", json=body)
    for seed in range(count):
        data, labels = draw(seed, task)
        path = f"/api/projects/{project['id']}/images"
        image = stack("POST", path, files={"file": (f"{seed}.png", data)})
        label(stack, project, task, image["id"], labels)
    return project


def second_worker(stack: Stack, folder: str) -> None:
    created = stack(
        "POST", "/api/workers", json={"name": f"second {time.time():.0f}", "gpu": "cpu"}
    )
    path = f"/api/workers/{created['id']}"
    subprocess.run(["bash", "-c", created["command"]], cwd=folder, check=True)
    until("The second worker is online", lambda: online(stack, created["id"]), 120)
    project = project_with_labels(stack, "classify")
    body = {"size": "fast", "options": SETTINGS["classify"], "worker_id": created["id"]}
    run = stack("POST", f"/api/projects/{project['id']}/runs", json=body)
    stack.wait(run["job"]["id"])
    assert stack("GET", f"/api/runs/{run['id']}")["worker"] == created["name"]
    print("It trained a model", flush=True)
    stack("DELETE", path)
    logs = ["docker", "logs", "--tail", "20", "visionforge-worker"]
    until(
        "Once removed, it is locked out",
        lambda: b"Cannot reach the server"
        in subprocess.run(logs, check=False, capture_output=True).stdout,
        60,
    )
    stack("DELETE", f"/api/projects/{project['id']}")


def online(stack: Stack, worker_id: str) -> bool:
    return any(w["online"] for w in stack("GET", "/api/workers") if w["id"] == worker_id)


def crash(stack: Stack) -> None:
    project = project_with_labels(stack, "detect")
    body = {"size": "fast", "options": {**FAST, "epochs": 100, "patience": 100}}
    run = stack("POST", f"/api/projects/{project['id']}/runs", json=body)
    job = f"/api/jobs/{run['job']['id']}"

    def passes() -> int:
        return len(stack("GET", f"/api/runs/{run['id']}")["history"])

    def log() -> str:
        rows, after = [], 0
        while more := stack("GET", f"{job}/logs?after={after}"):
            rows += [r["line"] for r in more]
            after = more[-1]["id"]
        return "\n".join(rows)

    def status() -> str:
        return str(stack("GET", job)["status"])

    until("Training has finished two passes", lambda: passes() >= 2)
    compose("kill", "worker")
    before = passes()
    until("The lost worker's job is waiting again", lambda: status() == "queued", 150)
    compose("up", "-d", "worker")
    until("Training continued where it was", lambda: "Resuming from" in log())
    until("It is further than before the crash", lambda: passes() > before)
    history = [h["epoch"] for h in stack("GET", f"/api/runs/{run['id']}")["history"]]
    assert history == sorted(set(history)), history

    stack("POST", f"{job}/cancel")
    until("It can be stopped", lambda: status() == "cancelled", 60)
    stack("POST", f"{job}/retry")
    until("It can be started again", lambda: status() == "running", 60)
    stack("POST", f"{job}/cancel")
    until("And stopped again", lambda: status() == "cancelled", 60)
    stack("DELETE", f"/api/projects/{project['id']}")


if __name__ == "__main__":
    target = Stack(*sys.argv[1:4])
    second_worker(target, sys.argv[4])
    crash(target)
