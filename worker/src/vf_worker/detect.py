"""Training RF-DETR for boxes and outlines."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
from pathlib import Path
from typing import Any
from zipfile import is_zipfile

import torch

from vf_worker import config
from vf_worker.job import Context, JobError
from vf_worker.shapes import area, to_box, to_points
from vf_worker.training import Recipe, describe_model, epochs_for, reset, starting_weights

MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
CPU_BATCH = 4
GPU_BATCH = 16  # what the library aims for, splitting it up to fit the GPU
SETTLING_STEPS = 200
FOLDERS = {"train": "train", "val": "valid", "test": "test"}


def write_dataset(folder: Path, data: dict[str, Any], splits: dict[str, list[Any]]) -> None:
    """Lay the images out the way the training library reads them."""
    reset(folder)
    categories = [
        {"id": n, "name": c["name"], "supercategory": "none"}
        for n, c in enumerate(data["classes"], 1)
    ]
    for split, rows in splits.items():
        target = folder / FOLDERS[split]
        target.mkdir()
        images: list[dict[str, Any]] = []
        annotations: list[dict[str, Any]] = []
        for number, row in enumerate(rows, 1):
            name = f"{number}{Path(row['key']).suffix}"
            (target / name).symlink_to(config.IMAGES / row["id"][:2] / row["id"])
            images.append(
                {"id": number, "file_name": name, "width": row["width"], "height": row["height"]}
            )
            for label in row["labels"]:
                if label["type"] == "point":
                    continue
                points = to_points(label["type"], label["geometry"])
                annotations.append(
                    {
                        "id": len(annotations) + 1,
                        "image_id": number,
                        "category_id": label["class"] + 1,
                        "bbox": to_box(label["type"], label["geometry"]),
                        "area": area(points),
                        "segmentation": [points.reshape(-1).tolist()],
                        "iscrowd": 0,
                    }
                )
        body = {"images": images, "annotations": annotations, "categories": categories}
        (target / "_annotations.coco.json").write_text(json.dumps(body))


def last_checkpoint(folder: Path) -> Path | None:
    """The newest complete checkpoint. A crash while saving leaves half a file behind."""
    found = [
        (int(m.group(1)), p)
        for p in folder.glob("checkpoint_*.ckpt")
        if (m := re.fullmatch(r"checkpoint_(\d+)\.ckpt", p.name)) and is_zipfile(p)
    ]
    return max(found)[1] if found else None


def passes_to_ignore(epochs: int, steps: int) -> int:
    """How many passes at the start may not become the final model.

    The library picks the pass with the best mAP, which only compares scores within a class. A model
    that has just started can win with 1% certainty for a whole class, and would never find it.
    """
    return min(math.ceil(SETTLING_STEPS / steps), epochs // 2)


def _reporter(ctx: Context, epochs: int, output: Path) -> Any:
    from pytorch_lightning import Callback

    class Reporter(Callback):
        def on_train_batch_end(self, trainer: Any, *_: Any) -> None:
            done = (
                trainer.current_epoch
                + (trainer.fit_loop.batch_idx + 1) / trainer.num_training_batches
            )
            message = f"Training, pass {trainer.current_epoch + 1} of up to {epochs}"
            ctx.progress(0.05 + 0.8 * done / epochs, message)

        def on_train_epoch_end(self, trainer: Any, *_: Any) -> None:
            if trainer.sanity_checking:
                return
            values = {k: float(v) for k, v in trainer.callback_metrics.items()}
            row: dict[str, Any] = {"epoch": trainer.current_epoch + 1}
            for name, options in {
                "loss": ("train/loss_epoch", "train/loss"),
                "val_loss": ("val/loss",),
                "score": ("val/segm_mAP_50_95", "val/mAP_50_95"),
            }.items():
                value = next((values[o] for o in options if o in values), None)
                if value is not None and math.isfinite(value):
                    row[name] = round(value, 5)
            ctx.history(row)
            # One full checkpoint is enough to resume. They are large.
            kept = last_checkpoint(output)
            for path in output.glob("checkpoint_*.ckpt"):
                if path != kept:
                    path.unlink(missing_ok=True)

    return Reporter()


def train(
    ctx: Context,
    data: dict[str, Any],
    splits: dict[str, list[Any]],
    recipe: Recipe,
    settings: dict[str, Any],
    onnx_path: Path,
    weights_path: Path,
) -> None:
    import rfdetr
    import rfdetr.training as library

    dataset, output = ctx.folder / "dataset", ctx.folder / "output"
    write_dataset(dataset, data, splits)
    if not all(is_zipfile(p) for p in output.glob("checkpoint_best*.pth")):
        print("The best model so far was damaged by a crash. Starting over.")
        shutil.rmtree(output)
    output.mkdir(exist_ok=True)
    device = "cuda" if ctx.gpu else "cpu"
    start, _ = starting_weights(ctx, recipe)
    size = int(settings.get("resolution") or recipe.size)
    model_class = getattr(rfdetr, recipe.architecture)
    fields = model_class._model_config_class.model_fields
    step = fields["patch_size"].default * fields["num_windows"].default
    size = max(step, round(size / step) * step)
    batch: int | str = settings.get("batch_size") or ("auto" if ctx.gpu else CPU_BATCH)
    batch_size = GPU_BATCH if isinstance(batch, str) else batch
    epochs = epochs_for(len(splits["train"]), batch_size, settings.get("epochs"))
    steps = max(1, len(splits["train"]) // batch_size)
    patience = settings.get("patience") or max(10, math.ceil(300 / steps))
    resume = last_checkpoint(output)
    if resume:
        print(f"Resuming from {resume.name}")
    small = len(splits["train"]) < 64

    model = model_class(
        pretrain_weights=str(start),
        num_classes=len(data["classes"]),
        resolution=size,
        device=device,
    )
    ctx.progress(0.05, "Starting training")
    build = library.build_trainer

    def build_with_reporter(*args: Any, **kwargs: Any) -> Any:
        extra = [*kwargs.pop("extra_callbacks", ()), _reporter(ctx, epochs, output)]
        return build(*args, extra_callbacks=extra, **kwargs)

    library.build_trainer = build_with_reporter
    try:
        model.train(
            dataset_dir=str(dataset),
            output_dir=str(output),
            epochs=epochs,
            batch_size=batch,
            grad_accum_steps=1,
            lr=settings.get("learning_rate") or 1e-4,
            early_stopping=True,
            early_stopping_patience=patience,
            skip_best_epochs=passes_to_ignore(epochs, steps),
            checkpoint_interval=1,
            num_workers=0 if small else min(4, max(1, (os.cpu_count() or 2) // 2)),
            multi_scale=ctx.gpu,
            expanded_scales=ctx.gpu,
            tensorboard=False,
            progress_bar=None,
            run_test=False,
            accelerator="gpu" if ctx.gpu else "cpu",
            devices=1,
            resume=str(resume) if resume else None,
        )
    finally:
        library.build_trainer = build
    best = output / "checkpoint_best_total.pth"
    if not best.exists():
        raise JobError("Training ended without producing a model. See the log for details.")
    del model
    torch.cuda.empty_cache()

    ctx.progress(0.86, "Preparing the model for use")
    exported = rfdetr.RFDETR.from_checkpoint(str(best), device="cpu").export(
        output_dir=str(ctx.folder / "export"), verbose=False
    )
    Path(exported).replace(onnx_path)
    describe_model(
        onnx_path,
        {"task": data["task"], "classes": data["classes"], "size": size, "mean": MEAN, "std": STD},
    )
    best.replace(weights_path)
