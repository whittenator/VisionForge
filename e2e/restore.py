"""Checks a backup from both sides. See scripts/test-stack.sh.

python e2e/restore.py URL EMAIL PASSWORD make|damage|check
"""

from __future__ import annotations

import sys

from stack import CLASSES, Stack, draw, label

NAME = "Backup test"


def make(stack: Stack) -> None:
    body = {"name": NAME, "task": "detect", "classes": CLASSES}
    project = stack("POST", "/api/projects", json=body)
    for seed in range(3):
        data, labels = draw(seed, "detect")
        path = f"/api/projects/{project['id']}/images"
        image = stack("POST", path, files={"file": (f"{seed}.png", data)})
        label(stack, project, "detect", image["id"], labels)


def damage(stack: Stack) -> None:
    assert stack("GET", "/api/system")["last_backup"], "The backup was not recorded"
    for project in stack("GET", "/api/projects"):
        stack("DELETE", f"/api/projects/{project['id']}")
    stack("POST", "/api/projects", json={"name": "Not in the backup", "task": "detect"})


def check(stack: Stack) -> None:
    projects = {p["name"]: p for p in stack("GET", "/api/projects")}
    assert NAME in projects and "Not in the backup" not in projects, list(projects)
    base = f"/api/projects/{projects[NAME]['id']}"
    images = stack("GET", f"{base}/images")["items"]
    assert len(images) == 3
    for image in images:
        data, labels = draw(int(image["filename"].split(".")[0]), "detect")
        assert stack("GET", f"/api/images/{image['id']}/file") == data
        assert len(stack("GET", f"/api/images/{image['id']}")["labels"]) == len(labels)
    stack("DELETE", base)
    print("Everything in the backup is back", flush=True)


if __name__ == "__main__":
    {"make": make, "damage": damage, "check": check}[sys.argv[4]](Stack(*sys.argv[1:4]))
