"""Tests run against a real Postgres and a real S3 server. See CONTRIBUTING.md."""

from __future__ import annotations

import io
import os
import random
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

os.environ.setdefault("ENVIRONMENT", "test")
os.environ["S3_BUCKET"] = "visionforge-test"
os.environ["PUBLIC_URL"] = "https://testserver"
os.environ["WORKER_TOKEN"] = "local-worker-token"
os.environ["ADMIN_EMAIL"] = ""

from fastapi.testclient import TestClient
from PIL import Image as Picture
from PIL import ImageDraw
from sqlalchemy import text

from app import security, startup, storage
from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import ROLES, User
from app.services import background

PASSWORD = "correct horse battery"
_HASH = security.hash_password(PASSWORD)


@pytest.fixture(scope="session", autouse=True)
def services() -> None:
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    startup.migrate()
    storage.ensure_bucket()


@pytest.fixture(autouse=True)
def clean(services: None) -> Iterator[None]:
    tables = ", ".join(Base.metadata.tables)
    with engine.begin() as c:
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    startup.seed()
    yield
    storage.delete_prefix("")


class Client(TestClient):
    """A signed-in browser."""

    def __init__(self) -> None:
        super().__init__(app, base_url="https://testserver", headers={"X-Requested-With": "test"})

    def ok(self, method: str, url: str, **kwargs: Any) -> Any:
        response = self.request(method, url, **kwargs)
        assert response.status_code < 300, f"{method} {url}: {response.status_code} {response.text}"
        return response.json() if response.content else None


@pytest.fixture
def anonymous() -> Client:
    return Client()


@pytest.fixture
def people() -> dict[str, Client]:
    """One signed-in client per role."""
    clients = {}
    with SessionLocal() as db:
        for role in ROLES:
            db.add(User(email=f"{role}@example.com", name=role, role=role, password_hash=_HASH))
        db.commit()
    for role in ROLES:
        client = clients[role] = Client()
        client.ok(
            "POST", "/api/auth/login", json={"email": f"{role}@example.com", "password": PASSWORD}
        )
    return clients


@pytest.fixture
def dev(people: dict[str, Client]) -> Client:
    return people["developer"]


def picture(
    seed: int = 0, size: tuple[int, int] = (64, 48), fmt: str = "PNG", **save: Any
) -> bytes:
    rng = random.Random(seed)
    image = Picture.new("RGB", size, tuple(rng.randrange(256) for _ in range(3)))
    ImageDraw.Draw(image).rectangle(
        [5, 5, 25, 25], fill=tuple(rng.randrange(256) for _ in range(3))
    )
    out = io.BytesIO()
    image.save(out, fmt, **save)
    return out.getvalue()


def make_project(
    client: Client, task: str = "detect", classes: tuple[str, ...] = ("cat", "dog")
) -> Any:
    body = {"name": f"P {uuid.uuid4().hex[:8]}", "task": task, "classes": list(classes)}
    return client.ok("POST", "/api/projects", json=body)


def add_images(client: Client, project: Any, count: int, start: int = 0) -> list[Any]:
    url = f"/api/projects/{project['id']}/images"
    return [
        client.ok("POST", url, files={"file": (f"{n:03}.png", picture(n), "image/png")})
        for n in range(start, start + count)
    ]


SHAPES = {
    "detect": ("box", {"x": 5, "y": 5, "w": 20, "h": 20}),
    "segment": ("polygon", {"points": [[5, 5], [25, 5], [25, 25]]}),
    "classify": ("tag", {}),
}


def label(
    client: Client, project: Any, image: Any, which: int | None = 0, done: bool = True
) -> Any:
    """Label an image with one shape of the given class, or none."""
    kind, geometry = SHAPES[project["task"]]
    revision = client.ok("GET", f"/api/images/{image['id']}")["revision"]
    labels = []
    if which is not None:
        class_id = project["classes"][which]["id"]
        labels = [{"type": kind, "class_id": class_id, "geometry": geometry}]
    body = {"labels": labels, "revision": revision, "done": done}
    return client.ok("PUT", f"/api/images/{image['id']}/labels", json=body)


@pytest.fixture
def ready(dev: Client) -> tuple[Any, list[Any]]:
    """A detection project with 12 finished images."""
    project = make_project(dev)
    images = add_images(dev, project, 12)
    for n, image in enumerate(images):
        label(dev, project, image, n % 2)
    return project, images


def run_server_jobs() -> None:
    while background.run_one():
        pass


class FakeWorker:
    """Speaks the worker protocol, without doing any machine learning."""

    def __init__(self, token: str = "local-worker-token", version: str = "1.1.0") -> None:
        self.http = TestClient(app, base_url="https://testserver")
        self.http.headers["Authorization"] = f"Bearer {token}"
        self.version = version
        self.beat()

    def beat(self) -> Any:
        body = {"version": self.version, "hardware": {"gpus": []}, "telemetry": {"cpu": 1}}
        return self.http.post("/api/worker/heartbeat", json=body)

    def claim(self, *lanes: str) -> Any:
        response = self.http.post("/api/worker/claim", json={"lanes": lanes or ("heavy", "light")})
        assert response.status_code in (200, 204), response.text
        return response.json() if response.status_code == 200 else None

    def call(self, job: Any, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"X-Attempt": str(job["attempt"])}
        return self.http.request(
            method, f"/api/worker/jobs/{job['id']}/{path}", headers=headers, **kwargs
        )

    def finish(self, job: Any, status: str = "succeeded", **body: Any) -> Any:
        response = self.call(job, "POST", "finish", json={"status": status, **body})
        assert response.status_code == 204, response.text

    def train(self, job: Any, score: float = 0.8) -> None:
        self.call(
            job,
            "POST",
            "update",
            json={"progress": 0.5, "logs": ["epoch 1"], "history": [{"epoch": 1, "loss": 2.0}]},
        )
        for name in ("model.onnx", "model.pt"):
            assert self.call(job, "PUT", f"files/{name}", content=b"weights").status_code == 204
        self.finish(job, result={"architecture": "test-net", "report": report(score)})


def report(score: float = 0.8, images: int = 2) -> dict[str, Any]:
    metrics = {"primary": score, "primary_name": "mAP50", "images": images, "threshold": 0.4}
    return {"metrics": metrics, "mistakes": []}


@pytest.fixture
def worker() -> FakeWorker:
    return FakeWorker()


@pytest.fixture
def trained(dev: Client, ready: tuple[Any, list[Any]], worker: FakeWorker) -> tuple[Any, Any]:
    """A project with a finished model. Returns (project, run)."""
    project, _ = ready
    run = dev.ok("POST", f"/api/projects/{project['id']}/runs", json={})
    worker.train(worker.claim("heavy"))
    return project, dev.ok("GET", f"/api/runs/{run['id']}")
