"""The VisionForge API."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram

from app import startup
from app.api import (
    auth,
    images,
    jobs,
    models,
    projects,
    rounds,
    system,
    training,
    users,
    videos,
    worker_api,
    workers,
)
from app.services.background import Background
from app.settings import VERSION, get_settings

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
)
log = structlog.get_logger()

requests_total = Counter("vf_http_requests_total", "HTTP requests", ["method", "path", "status"])
request_seconds = Histogram("vf_http_request_duration_seconds", "HTTP latency", ["method", "path"])


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await run_in_threadpool(startup.prepare)
    background = Background()
    background.start()
    yield
    await run_in_threadpool(background.stop)


docs = get_settings().environment != "production"
app = FastAPI(
    title="VisionForge",
    version=VERSION,
    lifespan=lifespan,
    docs_url="/api/docs" if docs else None,
    openapi_url="/api/openapi.json" if docs else None,
    redoc_url=None,
)

for module in (
    auth, users, projects, images, videos, training, models, rounds, jobs, workers, worker_api, system,
):  # fmt: skip
    app.include_router(module.router)


def _loggable(request: Request) -> str:
    # Whoever can read the log must not be able to use someone's invitation.
    if request.url.path.startswith("/api/auth/links/"):
        return "/api/auth/links/{token}"
    return request.url.path


@app.middleware("http")
async def observe(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request_id = uuid.uuid4().hex[:12]
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("request failed", method=request.method, path=_loggable(request))
        response = JSONResponse(
            {"detail": f"Something went wrong on the server. Reference: {request_id}"},
            status_code=500,
        )
    elapsed = time.perf_counter() - started
    path = getattr(request.scope.get("route"), "path", "unmatched")
    requests_total.labels(request.method, path, response.status_code).inc()
    request_seconds.labels(request.method, path).observe(elapsed)
    quiet = path in ("/api/health", "/metrics", "/api/worker/claim", "/api/worker/heartbeat")
    if not quiet or response.status_code >= 400:
        log.info(
            "request",
            method=request.method,
            path=_loggable(request),
            status=response.status_code,
            ms=round(elapsed * 1000, 1),
        )
    response.headers["X-Request-ID"] = request_id
    return response
