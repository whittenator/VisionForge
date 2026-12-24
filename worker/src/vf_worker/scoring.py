"""Jobs that run an existing model: scoring, choosing images and single predictions."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image

from vf_worker import measure, weights
from vf_worker.job import Context, JobError
from vf_worker.predictor import Predictor, uncertainty

BATCH = 32
EMBEDDING_SIZE = 128


@lru_cache(maxsize=1)
def _cached_predictor(path: str, gpu: bool) -> Predictor:
    return Predictor(path, gpu)  # type: ignore[arg-type]


def _model(ctx: Context) -> Predictor:
    if "model" not in ctx.payload:
        raise JobError("The model was deleted.")
    return _cached_predictor(str(ctx.server.model(ctx.payload["model"]["id"], "onnx")), ctx.gpu)


def images(ctx: Context, ids: list[str]) -> Iterator[Image.Image]:
    """Load images in order, downloading a few ahead."""
    with ThreadPoolExecutor(8) as pool:
        for start in range(0, len(ids), BATCH):
            for path in list(pool.map(ctx.server.image, ids[start : start + BATCH])):
                with Image.open(path) as image:
                    yield image.convert("RGB")


def measure_on(
    ctx: Context,
    predictor: Predictor,
    rows: list[dict[str, Any]],
    progress: Callable[[float], None],
) -> measure.Objects | measure.Tags:
    """Compare a model's predictions with the labels people made."""
    scores = measure.collector(predictor.task, predictor.classes)
    for n, (row, image) in enumerate(zip(rows, images(ctx, [r["id"] for r in rows]), strict=True)):
        scores.add(row, predictor(image))
        if n % 5 == 0:
            progress(n / len(rows))
    return scores


def _in_model_terms(data: dict[str, Any], predictor: Predictor) -> list[dict[str, Any]]:
    """Express a dataset's labels in the model's classes, which may be older ones."""
    known = {c["id"]: n for n, c in enumerate(predictor.classes)}
    for c in data["classes"]:
        if c["id"] not in known:
            # A class the model never learned: every such object counts as missed.
            known[c["id"]] = len(predictor.classes)
            predictor.classes = [*predictor.classes, c]
    index = [known[c["id"]] for c in data["classes"]]
    return [
        {**image, "labels": [{**x, "class": index[x["class"]]} for x in image["labels"]]}
        for image in data["images"]
    ]


def evaluate(ctx: Context) -> dict[str, Any]:
    data = ctx.server.dataset()
    predictor = _model(ctx)
    original = predictor.classes
    try:
        split = ctx.payload["split"]
        rows = [i for i in _in_model_terms(data, predictor) if i["split"] == split]
        if not rows:
            raise JobError(f"There are no {split} images to score the model on.")
        scores = measure_on(ctx, predictor, rows, lambda f: ctx.progress(f, "Scoring"))
    finally:
        predictor.classes = original
    return {"report": scores.report(ctx.payload["model"]["threshold"])}


@lru_cache(maxsize=1)
def _embedder() -> Callable[[Image.Image], np.ndarray]:
    """Describes what an image looks like as a short list of numbers."""
    import timm
    import torch

    torch.set_grad_enabled(False)
    path = weights.fetch("mobilenetv3_large_100.pth")
    network: Any = timm.create_model("mobilenetv3_large_100")
    network.load_state_dict(weights.load_pinned(path))
    network.eval()
    size = 224
    # Shorten with a fixed random projection, which keeps distances about the same.
    generator = np.random.default_rng(0)
    projection: np.ndarray | None = None

    def embed(image: Image.Image) -> np.ndarray:
        nonlocal projection
        small = image.resize((size, size), Image.Resampling.BILINEAR)
        pixels = np.asarray(small, dtype=np.float32) / 255
        pixels = (pixels - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
        batch = torch.from_numpy(pixels.astype(np.float32).transpose(2, 0, 1)[None])
        features = network.forward_head(network.forward_features(batch), pre_logits=True)[0].numpy()
        if projection is None:
            projection = generator.normal(size=(len(features), EMBEDDING_SIZE)).astype(np.float32)
        vector = features @ projection
        return (vector / max(float(np.linalg.norm(vector)), 1e-9)).astype(np.float32)

    return embed


def score(ctx: Context) -> dict[str, Any]:
    """Describe every unlabeled image, and how unsure the model is about it."""
    ids = ctx.payload["image_ids"]
    predictor = _model(ctx) if ctx.payload.get("model_id") else None
    embed = _embedder() if ids else None
    rows: list[dict[str, Any]] = []
    for n, (image_id, image) in enumerate(zip(ids, images(ctx, ids), strict=True), 1):
        assert embed
        row = {"image_id": image_id, "embedding": embed(image).tobytes().hex()}
        if predictor:
            items = predictor(image)
            threshold = ctx.payload["model"]["threshold"]
            row["uncertainty"] = uncertainty(predictor.task, items, threshold)
            row["items"] = [i for i in items if i["score"] >= min(threshold, 0.3)][:100]
        rows.append(row)
        if len(rows) == BATCH or n == len(ids):
            ctx.server.predictions(rows)
            rows = []
            ctx.progress(n / len(ids), f"Looked at {n} of {len(ids)} images")
    return {}


def predict(ctx: Context) -> dict[str, Any]:
    predictor = _model(ctx)
    if image_id := ctx.payload.get("image_id"):
        image = next(images(ctx, [image_id]))
    else:
        with Image.open(io.BytesIO(ctx.server.input())) as opened:
            image = opened.convert("RGB")
    return {"items": predictor(image)[:100], "width": image.width, "height": image.height}
