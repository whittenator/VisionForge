"""The supervisor: asks the server for work and looks after the processes doing it."""

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from vf_worker import VERSION, config, hardware
from vf_worker.client import Client, JobClient, LeaseLost, Rejected
from vf_worker.job import MARK

HEARTBEAT_SECONDS = 10
UPDATE_SECONDS = 2
IDLE_SECONDS = 300
KEEP_FAILED_DAYS = 7
POLL_SECONDS = {"heavy": 3.0, "light": 1.0}


def say(text: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), text, flush=True)


class Process:
    """A child process that runs jobs, with its output turned into events."""

    def __init__(self) -> None:
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._child = subprocess.Popen(
            [sys.executable, "-u", "-m", "vf_worker.job"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,  # so its own helpers can be stopped with it
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self._child.stdout
        for line in self._child.stdout:
            line = line.rstrip()
            if line.startswith(MARK):
                self.events.put(json.loads(line[1:]))
            elif line:
                self.events.put({"log": line.rsplit("\r", 1)[-1]})
        self.events.put({"exit": self._child.wait()})

    @property
    def alive(self) -> bool:
        return self._child.poll() is None

    def start(self, job: dict[str, Any]) -> None:
        assert self._child.stdin
        self._child.stdin.write(json.dumps(job) + "\n")
        self._child.stdin.flush()

    def kill(self) -> None:
        try:
            os.killpg(self._child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self._child.wait()


class Lane(threading.Thread):
    """Runs one job at a time. Training and quick jobs have a lane each."""

    def __init__(self, name: str, client: Client, worker: Worker) -> None:
        super().__init__(name=name, daemon=True)
        self.client = client
        self.worker = worker
        self.busy = False
        self.process: Process | None = None
        self.last_used = time.monotonic()

    def run(self) -> None:
        while not self.worker.stopping.is_set():
            pause = POLL_SECONDS[self.name]
            try:
                response = self.client.request("POST", "/claim", json={"lanes": [self.name]})
                if response.status_code == 200:
                    self.busy = True
                    self.work(response.json())
                    pause = 0
            except Rejected as exc:
                say(f"The server refused a request: {exc}")
                pause = 30
            except httpx.TransportError:
                pause = 5  # the heartbeat reports connection trouble
            except Exception as exc:
                say(f"Unexpected problem: {type(exc).__name__}: {exc}")
                self.close()
                pause = 5
            finally:
                self.busy = False
            idle = time.monotonic() - self.last_used
            if self.process and (idle > IDLE_SECONDS or self.worker.heavy.busy):
                self.close()
            self.worker.stopping.wait(pause)
        self.close()

    def close(self) -> None:
        if self.process:
            self.process.kill()
            self.process = None

    def work(self, job: dict[str, Any]) -> None:
        say(f"Started {job['type']} {job['id']}")
        folder = config.JOBS / job["id"]
        if self.process is None or not self.process.alive:
            self.process = Process()
        # Leave the GPU to the training job when one is running.
        gpu = self.worker.gpu_ready and (self.name == "heavy" or not self.worker.heavy.busy)
        self.process.start({**job, "folder": str(folder), "gpu": gpu})
        server = JobClient(self.client, job["id"], job["attempt"])
        try:
            outcome, detail = self.follow(server)
        except LeaseLost:
            outcome, detail = "lost", None
        except BaseException:
            self.close()  # never leave a job running that nobody watches
            raise
        if outcome in ("lost", "cancelled", "stopping", "crashed") or self.name == "heavy":
            self.close()
        self.last_used = time.monotonic()
        say(f"Ended {job['type']} {job['id']}: {outcome}")
        try:
            if outcome == "succeeded":
                server.finish("succeeded", result=detail)
            elif outcome in ("failed", "crashed"):
                server.finish("failed", error=detail)
            elif outcome == "cancelled":
                server.finish("cancelled")
        except LeaseLost:
            say(f"{job['id']} had already been given to another worker")
        # Failed or interrupted training stays on disk, so it can continue from there.
        if outcome in ("succeeded", "cancelled") or job["type"] != "train":
            shutil.rmtree(folder, ignore_errors=True)

    def follow(self, server: JobClient) -> tuple[str, Any]:
        """Forward a job's output to the server until it ends."""
        assert self.process
        pending: dict[str, Any] = {"logs": [], "history": []}
        last_line = ""
        end: tuple[str, Any] | None = None
        while True:
            wait_until = time.monotonic() + UPDATE_SECONDS
            while end is None and len(pending["logs"]) < 400:
                if self.worker.stopping.is_set():
                    return "stopping", None
                try:
                    left = wait_until - time.monotonic()
                    event = self.process.events.get(timeout=max(0.01, min(left, 0.5)))
                except queue.Empty:
                    if time.monotonic() >= wait_until:
                        break
                    continue
                if "log" in event:
                    pending["logs"].append(event["log"])
                    last_line = event["log"]
                elif "progress" in event:
                    pending |= event
                elif "history" in event:
                    pending["history"].append(event["history"])
                elif "result" in event:
                    end = ("succeeded", event["result"])
                elif "error" in event:
                    end = ("failed", event["error"])
                elif "lost" in event:
                    end = ("lost", None)
                elif "exit" in event:
                    end = ("crashed", _crash(event["exit"], last_line))
                if time.monotonic() >= wait_until:
                    break
            try:
                if server.update(**pending):
                    return "cancelled", None
                pending = {"logs": [], "history": []}
            except (httpx.TransportError, Rejected) as exc:
                if isinstance(exc, Rejected) and exc.status < 500:
                    raise
                # Keep working through a short outage and send it all later.
                pending["logs"] = pending["logs"][-300:]
                pending["history"] = pending["history"][-100:]
            if end:
                return end


def _crash(code: int, last_line: str) -> str:
    if code == -signal.SIGKILL:
        return "The job was killed, most likely because this machine ran out of memory."
    return f"The job stopped unexpectedly (code {code}). {last_line}"


class Worker:
    def __init__(self, client: Client | None = None) -> None:
        self.client = client or Client()
        self.stopping = threading.Event()
        self.gpu_ready = False
        self.heavy = Lane("heavy", self.client, self)
        self.light = Lane("light", self.client, self)

    def run(self) -> None:
        say(f"VisionForge worker {VERSION} for {config.URL}")
        config.DATA.mkdir(parents=True, exist_ok=True)
        info = hardware.describe()
        self.gpu_ready = info["gpu_ready"]
        if info["gpus"] and not self.gpu_ready:
            say("A GPU was found but cannot be used. Check that this image matches it.")
        connected = started = False
        while not self.stopping.is_set():
            body = {"version": VERSION, "hardware": info, "telemetry": hardware.telemetry()}
            try:
                self.client.request("POST", "/heartbeat", json=body)
                if not connected:
                    say("Connected")
                connected = True
                if not started:
                    started = True
                    self.heavy.start()
                    self.light.start()
            except (httpx.TransportError, Rejected) as exc:
                connected = False
                say(f"Cannot reach the server: {exc}")
            (config.DATA / "alive").touch()
            if not self.heavy.busy and not self.light.busy:
                clean_up()
            self.stopping.wait(HEARTBEAT_SECONDS)
        for lane in (self.heavy, self.light):
            if lane.is_alive():
                lane.join(timeout=8)

    def stop(self, *_: object) -> None:
        say("Stopping")
        self.stopping.set()


def clean_up(now: float | None = None) -> None:
    """Drop the least recently used files over the limit, and old job folders."""
    now = now or time.time()
    if config.JOBS.exists():
        for folder in config.JOBS.iterdir():
            if folder.stat().st_mtime < now - KEEP_FAILED_DAYS * 86400:
                shutil.rmtree(folder, ignore_errors=True)
    files: list[tuple[float, int, Path]] = []
    for root in (config.IMAGES, config.DATA / "models", config.DATA / "videos"):
        for path in root.rglob("*") if root.exists() else ():
            if path.is_file():
                stat = path.stat()
                files.append((stat.st_mtime, stat.st_size, path))
    excess = sum(size for _, size, _ in files) - config.IMAGE_CACHE_GB * 1024**3
    for _, size, path in sorted(files):
        if excess <= 0:
            break
        path.unlink(missing_ok=True)
        excess -= size


def main() -> None:
    if not config.TOKEN:
        sys.exit("Set VF_TOKEN to this worker's token.")
    worker = Worker()
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    worker.run()


if __name__ == "__main__":
    main()
