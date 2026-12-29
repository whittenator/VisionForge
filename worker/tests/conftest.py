from __future__ import annotations

from pathlib import Path

import pytest

from vf_worker import config


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name, folder in (("JOBS", "jobs"), ("IMAGES", "images"), ("WEIGHTS", "weights")):
        monkeypatch.setattr(config, name, tmp_path / folder)
    monkeypatch.setattr(config, "DATA", tmp_path)
    return tmp_path
