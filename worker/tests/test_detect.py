"""Continuing after a crash, and choosing the final model."""

from __future__ import annotations

from pathlib import Path

import torch

from vf_worker.detect import last_checkpoint
from vf_worker.training import passes_to_ignore


def test_a_half_written_checkpoint_is_skipped(tmp_path: Path) -> None:
    for number in (1, 9, 10):
        torch.save({"epoch": number}, tmp_path / f"checkpoint_{number}.ckpt")
    newest = tmp_path / "checkpoint_10.ckpt"
    assert last_checkpoint(tmp_path) == newest
    newest.write_bytes(newest.read_bytes()[:-200])
    assert last_checkpoint(tmp_path) == tmp_path / "checkpoint_9.ckpt"


def test_a_model_that_has_just_started_is_never_chosen() -> None:
    assert passes_to_ignore(epochs=100, steps=10) == 20
    assert passes_to_ignore(epochs=20, steps=1000) == 1  # one pass over many images teaches enough
    assert passes_to_ignore(epochs=7, steps=10) == 3  # must leave some to choose from
    assert passes_to_ignore(epochs=1, steps=10) == 0
