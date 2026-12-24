"""Settings, all from environment variables."""

from __future__ import annotations

import os
from pathlib import Path

URL = os.environ.get("VF_URL", "http://localhost:8000").rstrip("/")
TOKEN = os.environ.get("VF_TOKEN", "")
CA_FILE = os.environ.get("VF_CA_FILE", "")
DATA = Path(os.environ.get("VF_DATA", "/var/lib/vf-worker"))
IMAGE_CACHE_GB = float(os.environ.get("VF_IMAGE_CACHE_GB", "50"))

JOBS = DATA / "jobs"
IMAGES = DATA / "images"
WEIGHTS = DATA / "weights"
