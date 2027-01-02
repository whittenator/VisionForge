"""The training job: get the data, train, export, then score on images kept aside."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Any

import onnx

from vf_worker import scoring
from vf_worker.job import Context, JobError
from vf_worker.predictor import METADATA, Predictor

SETTLING_STEPS = 200


class Recipe:
    """A model family member and how to train it."""

    def __init__(self, architecture: str, weights: str, size: int) -> None:
        self.architecture, self.weights, self.size = architecture, weights, size


RECIPES = {
    ("detect", "fast"): Recipe("RFDETRNano", "rf-detr-nano.pth", 384),
    ("detect", "balanced"): Recipe("RFDETRSmall", "rf-detr-small.pth", 512),
    ("detect", "accurate"): Recipe("RFDETRMedium", "rf-detr-medium.pth", 576),
    ("segment", "fast"): Recipe("RFDETRSegNano", "rf-detr-seg-nano.pt", 312),
    ("segment", "balanced"): Recipe("RFDETRSegSmall", "rf-detr-seg-small.pt", 384),
    ("segment", "accurate"): Recipe("RFDETRSegMedium", "rf-detr-seg-medium.pt", 432),
    ("classify", "fast"): Recipe("mobilenetv3_large_100", "mobilenetv3_large_100.pth", 224),
    ("classify", "balanced"): Recipe("resnet50", "resnet50.pth", 224),
    ("classify", "accurate"): Recipe("tf_efficientnetv2_s", "tf_efficientnetv2_s.pth", 300),
}


def describe_model(path: Path, info: dict[str, Any]) -> None:
    """Store everything needed to use the model inside the file itself."""
    model = onnx.load(str(path))
    del model.metadata_props[:]
    onnx.helper.set_model_props(model, {METADATA: json.dumps(info)})
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def run(ctx: Context) -> dict[str, Any]:
    data = ctx.server.dataset()
    task, settings = data["task"], ctx.payload["config"]
    recipe = RECIPES[task, settings["size"]]
    splits = {s: [i for i in data["images"] if i["split"] == s] for s in ("train", "val", "test")}
    for name, rows in splits.items():
        if not rows:
            raise JobError(f"There are no images for the {name} part. Label more images.")
    print(
        f"Training {recipe.architecture} on {len(splits['train'])} images, "
        f"checking on {len(splits['val'])}, scoring on {len(splits['test'])}, "
        f"with the {'GPU' if ctx.gpu else 'processor'}"
    )

    ctx.progress(0.0, "Getting the images")
    total = len(data["images"])
    for n, _ in enumerate(scoring.images(ctx, [i["id"] for i in data["images"]]), 1):
        if n % 20 == 0:
            ctx.progress(0.05 * n / total, f"Getting the images ({n} of {total})")

    onnx_path, weights_path = ctx.folder / "model.onnx", ctx.folder / "model.pt"
    if task == "classify":
        from vf_worker import classify as trainer
    else:
        from vf_worker import detect as trainer  # type: ignore[no-redef]
    trainer.train(ctx, data, splits, recipe, settings, onnx_path, weights_path)

    ctx.progress(0.9, "Scoring on images it has never seen")
    predictor = Predictor(onnx_path, ctx.gpu)
    validation = scoring.measure_on(
        ctx,
        predictor,
        splits["val"],
        lambda f: ctx.progress(0.9 + 0.04 * f, "Finding the best threshold"),
    )
    threshold = validation.best_threshold()
    test = scoring.measure_on(
        ctx, predictor, splits["test"],
        lambda f: ctx.progress(0.94 + 0.04 * f, "Scoring on images it has never seen"),
    )  # fmt: skip
    ctx.progress(0.98, "Saving the model")
    ctx.server.upload("model.onnx", onnx_path)
    ctx.server.upload("model.pt", weights_path)
    return {"architecture": recipe.architecture, "report": test.report(threshold)}


def starting_weights(ctx: Context, recipe: Recipe) -> tuple[Path, bool]:
    """The weights to start from, and whether they come from an earlier model."""
    from vf_worker import weights

    base = ctx.payload.get("model")
    if base and base["architecture"] == recipe.architecture:
        print("Continuing from the earlier model")
        return ctx.server.model(base["id"], "pt"), True
    return weights.fetch(recipe.weights), False


def epochs_for(images: int, batch: int, asked: int | None) -> int:
    """Small datasets need more passes to learn as much."""
    if asked:
        return asked
    steps = max(1, images // batch)
    return min(100, max(20, round(4000 / steps)))


def passes_to_ignore(epochs: int, steps: int) -> int:
    """How many passes at the start may not become the model.

    With few images to check on, a model that has just started can have the best score by chance.
    For finding objects it can even win with 1% certainty for a whole class, and never find it.
    """
    return min(math.ceil(SETTLING_STEPS / steps), epochs // 2)


def reset(folder: Path) -> None:
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
