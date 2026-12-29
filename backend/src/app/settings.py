"""Application settings, read once from the environment."""

from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote

from pydantic import model_validator
from pydantic_settings import BaseSettings

VERSION = "1.1.0"
MIN_SECRET_LENGTH = 16
WEAK_MARKERS = ("change-me", "changeme", "example", "password", "secret")


class Settings(BaseSettings):
    environment: str = "production"  # production | development | test

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "visionforge"
    postgres_user: str = "visionforge"
    postgres_password: str = ""

    s3_endpoint: str = "storage:8333"
    s3_secure: bool = False
    s3_access_key: str = "visionforge"
    s3_secret_key: str = ""
    s3_bucket: str = "visionforge"

    # Address people and workers use to reach this installation.
    public_url: str = "https://localhost"
    # Where to get the private certificate that workers must trust. Answers 404 if there is none.
    ca_url: str = ""
    # Shared secret of the worker that ships with the server. Empty disables it.
    worker_token: str = ""
    worker_image: str = f"ghcr.io/whittenator/visionforge-worker:{VERSION}"

    admin_email: str = ""
    admin_password: str = ""

    session_hours: int = 168
    invite_hours: int = 72
    max_image_mb: int = 50
    max_archive_gb: int = 20
    max_video_gb: int = 100

    @property
    def database_url(self) -> str:
        user, password = quote(self.postgres_user, safe=""), quote(self.postgres_password, safe="")
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @model_validator(mode="after")
    def _refuse_weak_secrets(self) -> Settings:
        if self.environment != "production":
            return self
        secrets = {
            "POSTGRES_PASSWORD": self.postgres_password,
            "S3_SECRET_KEY": self.s3_secret_key,
        }
        if self.worker_token:
            secrets["WORKER_TOKEN"] = self.worker_token
        weak = [
            name
            for name, value in secrets.items()
            if len(value) < MIN_SECRET_LENGTH or any(m in value.lower() for m in WEAK_MARKERS)
        ]
        if weak:
            raise ValueError(
                f"Refusing to start with missing or weak secrets: {', '.join(weak)}. "
                "Run ./scripts/setup.sh to generate strong ones."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
