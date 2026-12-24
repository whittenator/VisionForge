"""What must be true before the API takes requests."""

from __future__ import annotations

import time
from pathlib import Path

import structlog
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text

from app import security, storage
from app.api.worker_api import ensure_local_worker
from app.db import SessionLocal, engine
from app.models import User
from app.settings import get_settings

log = structlog.get_logger()
MIGRATION_LOCK = 815_001
ATTEMPTS = 30


def alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    return config


def migrate() -> None:
    """Upgrade the database, one process at a time."""
    with engine.connect() as connection:
        connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": MIGRATION_LOCK})
        connection.commit()
        try:
            command.upgrade(alembic_config(), "head")
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": MIGRATION_LOCK})
            connection.commit()


def _wait_for(name: str, check) -> None:  # type: ignore[no-untyped-def]
    for attempt in range(1, ATTEMPTS + 1):
        try:
            check()
            return
        except Exception as exc:
            if attempt == ATTEMPTS:
                raise
            log.warning("waiting", service=name, attempt=attempt, error=str(exc)[:200])
            time.sleep(1)


def _ping() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def seed() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        if settings.worker_token:
            ensure_local_worker(db, security.hash_token(settings.worker_token))
        if db.scalar(select(User.id).limit(1)) is None and settings.admin_email:
            security.check_password_rules(settings.admin_password)
            db.add(
                User(
                    email=settings.admin_email.strip().lower(),
                    name="Administrator",
                    role="admin",
                    password_hash=security.hash_password(settings.admin_password),
                )
            )
            log.info("created the first administrator", email=settings.admin_email)
        db.commit()


def prepare() -> None:
    _wait_for("database", _ping)
    migrate()
    _wait_for("storage", storage.ensure_bucket)
    seed()
