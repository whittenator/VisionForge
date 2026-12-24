from __future__ import annotations

import subprocess
from datetime import timedelta
from pathlib import Path

from tests.conftest import Client, FakeWorker

from app import cli
from app.api.workers import INSTALLER
from app.db import SessionLocal
from app.models import Worker, now


def _add(admin: Client, name: str = "gpu-1") -> tuple[dict, str]:
    worker = admin.ok("POST", "/api/workers", json={"name": name, "gpu": "cuda"})
    return worker, worker["command"].split("VF_TOKEN=")[1].split()[0]


def test_add_connect_disable_remove(
    people: dict[str, Client], dev: Client, ready: tuple[dict, list]
) -> None:
    admin, (project, _) = people["admin"], ready
    worker, token = _add(admin)
    assert not worker["online"]
    remote = FakeWorker(token)
    url = f"/api/workers/{worker['id']}"
    assert next(w for w in dev.ok("GET", "/api/workers") if w["name"] == "gpu-1")["online"]

    dev.ok("POST", f"/api/projects/{project['id']}/runs", json={"worker_id": worker["id"]})
    assert FakeWorker().claim() is None  # reserved for the chosen machine
    admin.ok("PATCH", url, json={"enabled": False})
    assert remote.claim() is None
    admin.ok("PATCH", url, json={"enabled": True})
    assert remote.claim()

    admin.ok("DELETE", url)
    assert remote.beat().status_code == 401
    assert FakeWorker().claim()  # its job goes to another worker


def test_new_token_replaces_the_old_one(people: dict[str, Client]) -> None:
    worker, old = _add(people["admin"])
    command = people["admin"].ok("POST", f"/api/workers/{worker['id']}/new-token")["command"]
    assert FakeWorker(old).beat().status_code == 401
    assert FakeWorker(command.split("VF_TOKEN=")[1].split()[0]).beat().status_code == 200


def test_outdated_worker_is_told_so() -> None:
    old = FakeWorker(version="0.9.0")
    assert old.http.post("/api/worker/claim", json={"lanes": ["heavy"]}).status_code == 426


def test_offline_worker_raises_an_alert(people: dict[str, Client]) -> None:
    FakeWorker()
    alerts = lambda: " ".join(people["admin"].ok("GET", "/api/system")["alerts"])  # noqa: E731
    assert "offline" not in alerts() and "no backup" in alerts()
    with SessionLocal() as db:
        for row in db.query(Worker):
            row.last_seen_at = now() - timedelta(minutes=5)
        db.commit()
    cli.mark_backup()
    assert "This server is offline" in alerts() and "backup" not in alerts()


def test_metrics(anonymous: Client) -> None:
    FakeWorker()
    text = anonymous.get("/metrics").text
    assert 'vf_worker_online{worker="This server"} 1.0' in text and "vf_jobs{" in text


def test_installer_is_valid_and_checks_its_input(anonymous: Client) -> None:
    assert anonymous.get("/api/workers/install.sh").text.startswith("#!/usr/bin/env bash")
    assert subprocess.run(["bash", "-n", INSTALLER]).returncode == 0
    run = subprocess.run(
        ["bash", INSTALLER], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}
    )
    assert run.returncode != 0 and "VF_URL" in run.stderr


def test_backup_and_restore_files(dev: Client, ready: tuple[dict, list], tmp_path: Path) -> None:
    from app import storage

    before = {k: storage.get_bytes(k) for k, _ in storage.list_objects()}
    assert len(before) == 24
    cli.backup_files(str(tmp_path))
    storage.delete_prefix("")
    cli.restore_files(str(tmp_path))
    assert {k: storage.get_bytes(k) for k, _ in storage.list_objects()} == before


def test_migrations_match_the_models() -> None:
    from alembic import command

    from app import startup

    command.check(startup.alembic_config())
