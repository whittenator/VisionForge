"""Training an image classifier with timm."""

from __future__ import annotations

import copy
import math
import os
import random
from pathlib import Path
from typing import Any

import timm
import torch
from PIL import Image
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision.transforms import v2

from vf_worker import config
from vf_worker.job import Context, JobError
from vf_worker.training import (
    Recipe,
    describe_model,
    epochs_for,
    passes_to_ignore,
    starting_weights,
)
from vf_worker.weights import load_pinned

BATCH = 32
MAX_CLASS_WEIGHT = 5.0


class Pictures(Dataset):  # type: ignore[type-arg]
    def __init__(self, rows: list[dict[str, Any]], transform: Any) -> None:
        self.rows, self.transform = rows, transform

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> tuple[torch.Tensor, int]:
        row = self.rows[index]
        with Image.open(config.IMAGES / row["id"][:2] / row["id"]) as image:
            return self.transform(image.convert("RGB")), row["labels"][0]["class"]


def _transforms(size: int, mean: Any, std: Any) -> tuple[Any, Any]:
    end = [v2.PILToTensor(), v2.ToDtype(torch.float32, scale=True), v2.Normalize(mean, std)]
    training = v2.Compose(
        [
            v2.RandomResizedCrop(size, scale=(0.6, 1.0), ratio=(0.8, 1.25)),
            v2.RandomHorizontalFlip(),
            v2.RandomRotation(10),
            v2.ColorJitter(0.2, 0.2, 0.2, 0.02),
            *end,
        ]
    )
    # Must match Predictor._prepare.
    plain = v2.Compose([v2.Resize((size, size), interpolation=v2.InterpolationMode.BILINEAR), *end])
    return training, plain


def _load_start(network: nn.Module, path: Path, own: bool) -> None:
    if own:
        state = torch.load(path, map_location="cpu", weights_only=True)["state_dict"]
    else:
        state = load_pinned(path)
    target = network.state_dict()
    # The last layer only fits if the classes are the same.
    usable = {k: v for k, v in state.items() if k in target and v.shape == target[k].shape}
    if len(usable) < 0.9 * len(target):
        raise JobError("The starting weights do not fit this model.")
    network.load_state_dict(usable, strict=False)


def _train_mode(network: nn.Module) -> None:
    network.train()
    # Batch statistics from a few small batches are too noisy to use. Relearning them made models
    # that were right in training and wrong afterwards, so the ones from ImageNet are kept.
    for module in network.modules():
        if isinstance(module, nn.modules.batchnorm._BatchNorm):
            module.eval()


@torch.no_grad()
def _validate(network: nn.Module, loader: Any, device: str, classes: int) -> tuple[float, float]:
    """Return the average recall over classes, and the loss."""
    network.eval()
    right, count = torch.zeros(classes), torch.zeros(classes)
    loss = 0.0
    for images, targets in loader:
        logits = network(images.to(device)).float().cpu()
        loss += float(nn.functional.cross_entropy(logits, targets, reduction="sum"))
        count += torch.bincount(targets, minlength=classes)
        right += torch.bincount(targets[logits.argmax(1) == targets], minlength=classes)
    present = count > 0
    return float((right[present] / count[present]).mean()), loss / float(count.sum())


def train(
    ctx: Context,
    data: dict[str, Any],
    splits: dict[str, list[Any]],
    recipe: Recipe,
    settings: dict[str, Any],
    onnx_path: Path,
    weights_path: Path,
) -> None:
    device = "cuda" if ctx.gpu else "cpu"
    random.seed(0)
    torch.manual_seed(0)
    classes = len(data["classes"])
    start, own = starting_weights(ctx, recipe)
    network: Any = timm.create_model(recipe.architecture, num_classes=classes)
    _load_start(network, start, own)
    network.to(device)
    size = int(settings.get("resolution") or recipe.size) // 32 * 32 or 32
    if not settings.get("resolution"):
        size = recipe.size
    mean, std = network.default_cfg["mean"], network.default_cfg["std"]
    training, plain = _transforms(size, mean, std)
    batch = min(settings.get("batch_size") or BATCH, len(splits["train"]))
    epochs = epochs_for(len(splits["train"]), batch, settings.get("epochs"))
    patience = settings.get("patience") or 10
    small = len(splits["train"]) < 200
    workers = 0 if small else min(4, max(1, (os.cpu_count() or 2) // 2))
    loader = DataLoader(
        Pictures(splits["train"], training), batch, shuffle=True, num_workers=workers,
        drop_last=len(splits["train"]) > batch, persistent_workers=workers > 0,
    )  # fmt: skip
    check = DataLoader(Pictures(splits["val"], plain), batch, num_workers=workers)

    amounts = torch.zeros(classes)
    for row in splits["train"]:
        amounts[row["labels"][0]["class"]] += 1
    # Rare classes count for more, within reason.
    balance = (amounts.max() / amounts.clamp(min=1)).sqrt().clamp(max=MAX_CLASS_WEIGHT)
    criterion = nn.CrossEntropyLoss(weight=balance.to(device), label_smoothing=0.05)
    rate = settings.get("learning_rate") or 3e-4
    # The last layer starts from nothing, so it has to learn faster than the rest.
    head = {id(p) for p in network.get_classifier().parameters()}
    groups = [
        {"params": [p for p in network.parameters() if id(p) not in head], "lr": rate},
        {"params": [p for p in network.parameters() if id(p) in head], "lr": rate * 10},
    ]
    optimizer = torch.optim.AdamW(groups, weight_decay=0.02)
    steps = len(loader) * epochs
    ignore = passes_to_ignore(epochs, len(loader))
    warmup = min(len(loader) * 2, steps // 5 + 1)

    def schedule(step: int) -> float:
        if step < warmup:
            return (step + 1) / warmup
        return 0.01 + 0.99 * 0.5 * (
            1 + math.cos(math.pi * (step - warmup) / max(1, steps - warmup))
        )

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, schedule)
    scaler = torch.amp.GradScaler(device, enabled=ctx.gpu)
    best: dict[str, Any] = {"score": -1.0, "loss": math.inf, "epoch": 0, "state": None}
    first = 0
    resume_path = ctx.folder / "last.pt"
    if resume_path.exists():
        saved = torch.load(resume_path, map_location="cpu", weights_only=True)
        network.load_state_dict(saved["network"])
        optimizer.load_state_dict(saved["optimizer"])
        scheduler.load_state_dict(saved["scheduler"])
        scaler.load_state_dict(saved["scaler"])
        best, first = saved["best"], saved["epoch"]
        print(f"Resuming after pass {first}")

    for epoch in range(first, epochs):
        if epoch - best["epoch"] >= patience and best["state"]:
            print(f"No improvement for {patience} passes, stopping early")
            break
        _train_mode(network)
        total = 0.0
        for n, (images, targets) in enumerate(loader):
            images, targets = images.to(device), targets.to(device)
            with torch.autocast(device, enabled=ctx.gpu):
                loss = criterion(network(images), targets)
            if not torch.isfinite(loss):
                raise JobError("Training became unstable. Try a lower learning rate.")
            optimizer.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            nn.utils.clip_grad_norm_(network.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            total += float(loss)
            done = (epoch + (n + 1) / len(loader)) / epochs
            ctx.progress(0.05 + 0.8 * done, f"Training, pass {epoch + 1} of up to {epochs}")
        score, val_loss = _validate(network, check, device, classes)
        row = {
            "epoch": epoch + 1,
            "loss": total / len(loader),
            "val_loss": val_loss,
            "score": score,
        }
        ctx.history({k: round(v, 5) for k, v in row.items()})
        print(f"Pass {epoch + 1}: loss {row['loss']:.4f}, correct on check images {score:.1%}")
        if epoch >= ignore and (score, -val_loss) > (best["score"], -best["loss"]):
            state = {k: v.cpu().clone() for k, v in network.state_dict().items()}
            best = {"score": score, "loss": val_loss, "epoch": epoch + 1, "state": state}
        partial = resume_path.with_suffix(".partial")
        torch.save(
            {
                "network": network.state_dict(),
                "optimizer": optimizer.state_dict(),
                "scheduler": scheduler.state_dict(),
                "scaler": scaler.state_dict(),
                "best": best,
                "epoch": epoch + 1,
            },
            partial,
        )
        partial.replace(resume_path)

    ctx.progress(0.86, "Preparing the model for use")
    network = copy.deepcopy(network).cpu().eval()
    network.load_state_dict(best["state"])
    info = {"task": "classify", "classes": data["classes"], "size": size, "mean": mean, "std": std}
    torch.save(
        {"architecture": recipe.architecture, "state_dict": best["state"], **info}, weights_path
    )
    torch.onnx.export(
        network,
        (torch.zeros(1, 3, size, size),),
        str(onnx_path),
        input_names=["input"],
        output_names=["scores"],
        opset_version=17,
        dynamo=False,
    )
    describe_model(onnx_path, info)
