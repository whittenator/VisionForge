"""Talking to the VisionForge server."""

from __future__ import annotations

import ssl
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from vf_worker import config

PATIENCE = 600  # keep trying this long when the server cannot be reached


class LeaseLost(Exception):
    """The job was stopped or given to another worker."""


class Rejected(Exception):
    """The server understood the request and said no."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status


def _new_http() -> httpx.Client:
    verify: ssl.SSLContext | bool = True
    if config.CA_FILE:
        verify = ssl.create_default_context(cafile=config.CA_FILE)
    return httpx.Client(
        base_url=f"{config.URL}/api/worker",
        headers={"Authorization": f"Bearer {config.TOKEN}"},
        timeout=httpx.Timeout(60, connect=10),
        limits=httpx.Limits(max_connections=20),
        verify=verify,
    )


class Client:
    def __init__(self, http: httpx.Client | None = None) -> None:
        self._http = http or _new_http()

    def request(
        self, method: str, path: str, *, patience: float = 0, **kwargs: Any
    ) -> httpx.Response:
        """Send a request, retrying while the server is unreachable or restarting."""
        deadline = time.monotonic() + patience
        pause = 1.0
        while True:
            try:
                response = self._http.request(method, path, **kwargs)
                if response.status_code < 500:
                    break
                problem: Exception = Rejected(response.status_code, response.text[:300])
            except httpx.TransportError as exc:
                problem = exc
            if time.monotonic() + pause > deadline:
                raise problem
            time.sleep(pause)
            pause = min(pause * 2, 30)
        if response.status_code == 410:
            raise LeaseLost
        if response.status_code >= 400:
            try:
                detail = str(response.json()["detail"])
            except Exception:
                detail = response.text[:300]
            raise Rejected(response.status_code, detail)
        return response


class JobClient:
    """Requests about one job this worker holds."""

    def __init__(self, client: Client, job_id: str, attempt: int) -> None:
        self._client = client
        self._base = f"/jobs/{job_id}"
        self._headers = {"X-Attempt": str(attempt)}

    def _send(
        self, method: str, path: str, patience: float = PATIENCE, **kwargs: Any
    ) -> httpx.Response:
        url = f"{self._base}/{path}"
        return self._client.request(method, url, patience=patience, headers=self._headers, **kwargs)

    def update(self, **body: Any) -> bool:
        """Report progress. Returns True if the job should stop."""
        return bool(self._send("POST", "update", patience=0, json=body).json()["cancel"])

    def finish(self, status: str, **body: Any) -> None:
        self._send("POST", "finish", json={"status": status, **body})

    def dataset(self) -> dict[str, Any]:
        return self._send("GET", "dataset").json()

    def predictions(self, rows: list[dict[str, Any]]) -> None:
        self._send("POST", "predictions", json={"rows": rows})

    def input(self) -> bytes:
        return self._send("GET", "input").content

    def video_part(self, number: int) -> bytes:
        return self._send("GET", f"video/{number}").content

    def frame(self, number: int) -> bytes:
        return self._send("GET", f"frames/{number}").content

    def send(self, name: str, data: bytes) -> None:
        """Store a small file of this job."""
        self._send("PUT", f"files/{name}", content=data)

    def image(self, image_id: str) -> Path:
        """Download an image once and keep it. Images never change on the server."""
        path = config.IMAGES / image_id[:2] / image_id
        if path.exists():
            path.touch()
            return path
        self._save(path, self._send("GET", f"images/{image_id}").content)
        return path

    def model(self, model_id: str, kind: str) -> Path:
        path = config.DATA / "models" / f"{model_id}.{kind}"
        if not path.exists():
            self._save(path, self._send("GET", f"model/{kind}").content)
        path.touch()
        return path

    @staticmethod
    def _save(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{path.name}.{threading.get_ident()}.partial")
        partial.write_bytes(data)
        partial.rename(path)

    def upload(self, name: str, path: Path) -> None:
        for attempt in range(5):
            try:
                with path.open("rb") as file:
                    self._send("PUT", f"files/{name}", patience=0, content=file, timeout=600)
                return
            except (httpx.TransportError, Rejected) as exc:
                if attempt == 4 or (isinstance(exc, Rejected) and exc.status < 500):
                    raise
                time.sleep(5 * 2**attempt)
