"""The supervisor and its processes, against a pretend server."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from vf_worker import client as client_module
from vf_worker import config, hardware, main, weights
from vf_worker.client import Client, JobClient, LeaseLost, Rejected


class Server:
    """Answers like the VisionForge API and remembers what it was told."""

    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []
        self.finished: list[dict[str, Any]] = []
        self.cancel = False
        self.update_status = 200
        self.http = httpx.Client(transport=httpx.MockTransport(self.answer), base_url="http://test")

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/update"):
            self.updates.append(json.loads(request.content))
            return httpx.Response(self.update_status, json={"cancel": self.cancel})
        if request.url.path.endswith("/finish"):
            self.finished.append(json.loads(request.content))
            return httpx.Response(204)
        return httpx.Response(404, json={"detail": "nothing here"})


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Server:
    monkeypatch.setattr(main, "UPDATE_SECONDS", 0.1)
    return Server()


def run_job(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: str
) -> main.Lane:
    """Run a job whose child process executes the given code instead of a real job."""
    package = tmp_path / "fake" / "vf_worker"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("")
    header = "import json,sys,time,os\nemit=lambda **e: print(chr(30)+json.dumps(e),flush=True)\n"
    (package / "job.py").write_text(header + "job=json.loads(sys.stdin.readline())\n" + code)
    monkeypatch.setenv("PYTHONPATH", str(package.parent))
    monkeypatch.chdir(package.parent)
    worker = main.Worker(Client(server.http))
    lane = worker.heavy
    config.JOBS.mkdir(parents=True, exist_ok=True)
    (config.JOBS / "j").mkdir(exist_ok=True)
    lane.work({"id": "j", "type": "train", "attempt": 1, "payload": {}})
    return lane


def test_success(server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code = "print('hello')\nemit(progress=.5, message='half')\nemit(history={'epoch':1})\nemit(result={'x':1})"
    run_job(server, monkeypatch, tmp_path, code)
    assert server.finished == [{"status": "succeeded", "result": {"x": 1}}]
    assert "hello" in [line for u in server.updates for line in u["logs"]]
    assert any(u.get("progress") == 0.5 for u in server.updates)
    assert [h for u in server.updates for h in u["history"]] == [{"epoch": 1}]
    assert not (config.JOBS / "j").exists()


def test_failure_keeps_the_folder_to_resume(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_job(server, monkeypatch, tmp_path, "emit(error='no luck')")
    assert server.finished == [{"status": "failed", "error": "no luck"}]
    assert (config.JOBS / "j").exists()


@pytest.mark.parametrize(
    ("code", "expected"),
    [("os.kill(os.getpid(), 9)", "ran out of memory"), ("sys.exit(3)", "code 3")],
)
def test_crashes_are_explained(
    code: str, expected: str, server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_job(server, monkeypatch, tmp_path, code)
    assert expected in server.finished[0]["error"]


def test_cancel_kills_the_job_and_its_helpers(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pids = tmp_path / "pids"
    code = f"""
import subprocess
helper = subprocess.Popen(["sleep", "60"])
open({str(pids)!r}, "w").write(str(helper.pid))
print("started", flush=True)
time.sleep(60)
"""
    started = time.monotonic()
    threading.Timer(1.0, lambda: setattr(server, "cancel", True)).start()
    run_job(server, monkeypatch, tmp_path, code)
    assert time.monotonic() - started < 10
    assert server.finished == [{"status": "cancelled"}]
    state = Path(f"/proc/{pids.read_text()}/stat")
    assert not state.exists() or state.read_text().split()[2] == "Z"


def test_lost_lease_stops_the_job_quietly(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server.update_status = 410
    lane = run_job(server, monkeypatch, tmp_path, "time.sleep(60)")
    assert server.finished == [] and lane.process is None


def test_short_outage_loses_no_log_lines(
    server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server.update_status = 503
    threading.Timer(0.6, lambda: setattr(server, "update_status", 200)).start()
    run_job(
        server,
        monkeypatch,
        tmp_path,
        "print('early', flush=True)\ntime.sleep(1.5)\nemit(result={})",
    )
    assert "early" in server.updates[-1]["logs"] or any(
        "early" in u["logs"] for u in server.updates[1:]
    )
    assert server.finished[0]["status"] == "succeeded"


def test_requests_retry_while_the_server_restarts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module.time, "sleep", lambda _: None)
    answers = iter([502, 503, 200])
    transport = httpx.MockTransport(lambda _: httpx.Response(next(answers), json={}))
    client = Client(httpx.Client(transport=transport, base_url="http://test"))
    assert client.request("GET", "/x", patience=60).status_code == 200


def test_refusals_are_not_retried(server: Server) -> None:
    with pytest.raises(Rejected, match="nothing here"):
        Client(server.http).request("GET", "/x", patience=60)
    transport = httpx.MockTransport(lambda _: httpx.Response(410))
    client = Client(httpx.Client(transport=transport, base_url="http://test"))
    with pytest.raises(LeaseLost):
        JobClient(client, "j", 1).dataset()


def test_images_are_downloaded_once() -> None:
    calls = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers["X-Attempt"])
        return httpx.Response(200, content=b"data")

    client = Client(httpx.Client(transport=httpx.MockTransport(answer), base_url="http://test"))
    job = JobClient(client, "j", 2)
    assert job.image("abcd").read_bytes() == job.image("abcd").read_bytes() == b"data"
    assert calls == ["2"]


def test_cache_drops_the_oldest_images(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "IMAGE_CACHE_GB", 2500 / 1024**3)
    config.IMAGES.mkdir()
    for n in range(4):
        path = config.IMAGES / str(n)
        path.write_bytes(b"x" * 1000)
        os.utime(path, (n, n))
    main.clean_up()
    assert sorted(p.name for p in config.IMAGES.iterdir()) == ["2", "3"]


def test_damaged_weights_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=b"evil"))
    http = httpx.Client(transport=transport)
    monkeypatch.setattr(weights.httpx, "stream", lambda m, u, **_: http.stream(m, u))
    with pytest.raises(RuntimeError, match="damaged or was changed"):
        weights.fetch("resnet50.pth")
    assert list(config.WEIGHTS.iterdir()) == []


def test_amd_gpus_are_read_from_the_driver(tmp_path: Path) -> None:
    device = tmp_path / "card0" / "device"
    device.mkdir(parents=True)
    values = {
        "vendor": "0x1002",
        "product_name": "MI300X",
        "mem_info_vram_total": "1000",
        "mem_info_vram_used": "10",
        "gpu_busy_percent": "42",
    }
    for name, value in values.items():
        (device / name).write_text(value + "\n")
    expected = [{"name": "MI300X", "memory": 1000, "memory_used": 10, "busy": 42}]
    assert hardware._amd(tmp_path) == expected


def test_gpus_in_wsl_are_read_from_the_training_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "torch.py").write_text(
        "print('a warning')\n"
        "class One: name = 'RX 9070 XT'; total_memory = 1000\n"
        "class cuda:\n"
        "    is_available = staticmethod(lambda: True)\n"
        "    device_count = staticmethod(lambda: 1)\n"
        "    get_device_properties = staticmethod(lambda i: One)\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(hardware, "gpus", lambda: [])
    monkeypatch.setattr(hardware, "WSL_DEVICE", tmp_path / "dxg")
    assert hardware.describe()["gpus"] == []
    (tmp_path / "dxg").touch()
    found = hardware.describe()
    assert found["gpus"] == [{"name": "RX 9070 XT", "memory": 1000}]
    assert found["gpu_ready"]
    (tmp_path / "torch.py").write_text("raise ImportError('broken')")
    broken = hardware.describe()
    assert broken["gpus"] and not broken["gpu_ready"]  # shown as a problem in the app


def test_telemetry_works_on_this_machine() -> None:
    assert hardware.telemetry()["memory_used"] > 0
