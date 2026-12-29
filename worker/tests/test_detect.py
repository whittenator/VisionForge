"""Continuing after a crash."""

from __future__ import annotations

from pathlib import Path

import torch

from vf_worker.detect import last_checkpoint


def test_a_half_written_checkpoint_is_skipped(tmp_path: Path) -> None:
    for number in (1, 9, 10):
        torch.save({"epoch": number}, tmp_path / f"checkpoint_{number}.ckpt")
    newest = tmp_path / "checkpoint_10.ckpt"
    assert last_checkpoint(tmp_path) == newest
    newest.write_bytes(newest.read_bytes()[:-200])
    assert last_checkpoint(tmp_path) == tmp_path / "checkpoint_9.ckpt"
