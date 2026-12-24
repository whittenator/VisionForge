"""Pretrained weights: where they come from and what they must hash to.

For a machine without internet access, run `python -m vf_worker.weights` on one
that has it and copy the folder into the worker's data volume.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any

import httpx

from vf_worker import config

_RFDETR = ("https://repo.roboflow.com/rfdetr/", "https://storage.googleapis.com/rfdetr/")
_TIMM = ("https://github.com/huggingface/pytorch-image-models/releases/download/",)

# file name: (sources, path at the source, SHA-256)
FILES = {
    "rf-detr-nano.pth": (
        _RFDETR,
        "nano_coco/checkpoint_best_regular.pth",
        "d8d6b9ee57d4d0ed2b1f305163624712a0532cb7bce0c747317984fc5457440d",
    ),
    "rf-detr-small.pth": (
        _RFDETR,
        "small_coco/checkpoint_best_regular.pth",
        "d81979a9213a2109345158ce9232668df4c1ae52e9b8db3f2ec0a8cbad959b33",
    ),
    "rf-detr-medium.pth": (
        _RFDETR,
        "medium_coco/checkpoint_best_regular.pth",
        "749ff6071828aaffac63e204c4f4135ed3d6cdae4d702e086c360edc3b5768c8",
    ),
    "rf-detr-seg-nano.pt": (
        _RFDETR,
        "rf-detr-seg-n-ft.pth",
        "a44613a4ecd6b5ba61a62002c600b0b6cb7a9da2936a45317ec4b62c635fb99b",
    ),
    "rf-detr-seg-small.pt": (
        _RFDETR,
        "rf-detr-seg-s-ft.pth",
        "6de3da31b2572cac214a1c76cce4a92a13966d56390ac2b3a3de9a8dc2b2bca3",
    ),
    "rf-detr-seg-medium.pt": (
        _RFDETR,
        "rf-detr-seg-m-ft.pth",
        "3ad325094735f431aee9962a8d204d68eb5bfc393d53e7e836e70998fef5ea58",
    ),
    "mobilenetv3_large_100.pth": (
        _TIMM,
        "v0.1-weights/mobilenetv3_large_100_ra-f55367f5.pth",
        "f55367f56f62fa6115a03033835fd60ef3094a1e0fdce6f38a5c97cbab27295f",
    ),
    "resnet50.pth": (
        _TIMM,
        "v0.1-rsb-weights/resnet50_a1_0-14fe96d1.pth",
        "14fe96d1f9fb311a60490082d2077e6e60427dcfe21839ddf934cce948f72b0f",
    ),
    "tf_efficientnetv2_s.pth": (
        _TIMM,
        "v0.1-effv2-weights/tf_efficientnetv2_s-eb54923e.pth",
        "eb54923e44978b92563d63bb0282b61768b1029a334b845fbeead6ea4e731865",
    ),
}


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fetch(name: str) -> Path:
    """Return a verified local copy, downloading it the first time."""
    sources, remote, expected = FILES[name]
    path = config.WEIGHTS / name
    if path.exists():
        if _sha256(path) == expected:
            return path
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    problems = []
    for source in sources:
        partial = path.with_name(name + ".partial")
        print(f"Downloading {name}")
        try:
            with (
                httpx.stream("GET", source + remote, follow_redirects=True, timeout=60) as response,
                partial.open("wb") as file,
            ):
                response.raise_for_status()
                for chunk in response.iter_bytes(1 << 20):
                    file.write(chunk)
        except httpx.HTTPError as exc:
            problems.append(f"{source}: {exc}")
            continue
        if _sha256(partial) == expected:
            return partial.rename(path)
        partial.unlink()
        problems.append(f"{source}: the file is damaged or was changed")
    raise RuntimeError(
        f"Could not download the starting weights {name}. "
        + " ".join(problems)
        + f" You can also place the file in {config.WEIGHTS} by hand."
    )


def load_pinned(path: Path) -> Any:
    """Load a file from FILES. Some use an old format that PyTorch's safe loader refuses.

    That is fine for these files only, because fetch() has checked their hash.
    """
    import torch

    return torch.load(path, map_location="cpu", weights_only=False)


if __name__ == "__main__":
    for wanted in sys.argv[1:] or FILES:
        print(fetch(wanted))
