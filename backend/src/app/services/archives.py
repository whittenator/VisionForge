"""Importing and exporting labeled images as zip files."""

from __future__ import annotations

import json
import tempfile
import uuid
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import IO, Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import storage
from app.models import Image, LabelClass, Project, Snapshot, now
from app.services import images, labels, projects, snapshots
from app.settings import get_settings

FORMATS = {"detect": ("coco", "yolo"), "segment": ("coco", "yolo"), "classify": ("folders",)}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
SPLIT_FOLDERS = {
    "train": "train",
    "val": "val",
    "valid": "val",
    "validation": "val",
    "test": "test",
}
MAX_TEXT_BYTES = 1024**3
MAX_WARNINGS = 50

Progress = Callable[[float, str], None]


class ArchiveError(ValueError):
    pass


@dataclass
class Entry:
    """One image inside an archive, with class names instead of IDs."""

    path: str
    labels: list[dict[str, Any]] = field(default_factory=list)
    labeled: bool = True
    split: str | None = None


# ---------------------------------------------------------------- export


def current_manifest(db: Session, project: Project) -> dict[str, Any]:
    finished = db.scalars(
        select(Image)
        .where(
            Image.project_id == project.id, Image.status == "labeled", Image.deleted_at.is_(None)
        )
        .options(selectinload(Image.annotations))
        .order_by(Image.created_at, Image.id)
    )
    return snapshots._manifest(project, list(finished))


def _unique_names(items: list[dict[str, Any]]) -> dict[str, str]:
    seen: Counter[str] = Counter()
    names = {}
    for image in items:
        suffix = PurePosixPath(image["key"]).suffix
        stem = PurePosixPath(image["file"].replace("\\", "/")).stem or "image"
        # Compared without the ending, because YOLO label files are named after the stem.
        seen[stem.lower()] += 1
        if seen[stem.lower()] > 1:
            stem = f"{stem}-{image['id'][:8]}"
        names[image["id"]] = f"{stem}{suffix}"
    return names


def _folder(class_name: str) -> str:
    name = class_name.replace("/", "_").replace("\\", "_")
    return name.replace(".", "_") if name in (".", "..") else name


def _coco(manifest: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    clips: dict[str, int] = {}
    tracks: dict[tuple[str, int], int] = {}
    has_points = any(x["type"] == "point" for i in manifest["images"] for x in i["labels"])
    for number, image in enumerate(manifest["images"], 1):
        items.append(
            {
                "id": number,
                "file_name": names[image["id"]],
                "width": image["width"],
                "height": image["height"],
                "split": image["split"],
            }
        )
        clip = image.get("clip")
        if clip:
            # Named as in the COCO-style video datasets.
            video_id = clips.setdefault(clip, len(clips) + 1)
            items[-1] |= {"video_id": video_id, "frame_index": image["frame"]}
        for label in image["labels"]:
            shape = label["geometry"]
            row: dict[str, Any] = {
                "id": len(annotations) + 1,
                "image_id": number,
                "category_id": label["class"] + 1,
                "iscrowd": 0,
            }
            if clip and "track" in label:
                row["track_id"] = tracks.setdefault((clip, label["track"]), len(tracks) + 1)
            if label["type"] == "point":
                row |= {
                    "keypoints": [shape["x"], shape["y"], 2],
                    "num_keypoints": 1,
                    "bbox": [shape["x"], shape["y"], 0, 0],
                    "area": 0,
                }
            else:
                box = labels.bounds(label["type"], shape)
                row |= {"bbox": box, "area": box[2] * box[3], "segmentation": []}
                if label["type"] == "polygon":
                    row["segmentation"] = [[v for point in shape["points"] for v in point]]
                    row["area"] = labels.polygon_area(shape["points"])
            annotations.append(row)
    categories = []
    for number, c in enumerate(manifest["classes"], 1):
        category = {"id": number, "name": c["name"], "supercategory": "none"}
        if has_points:
            category |= {"keypoints": ["point"], "skeleton": []}
        categories.append(category)
    return {"images": items, "annotations": annotations, "categories": categories}


def _yolo_lines(image: dict[str, Any]) -> str:
    width, height = image["width"], image["height"]
    lines = []
    for label in image["labels"]:
        if label["type"] == "box":
            x, y, w, h = labels.bounds("box", label["geometry"])
            values = [(x + w / 2) / width, (y + h / 2) / height, w / width, h / height]
        elif label["type"] == "polygon":
            values = [
                v for px, py in label["geometry"]["points"] for v in (px / width, py / height)
            ]
        else:
            continue  # YOLO has no way to write a single point
        lines.append(" ".join([str(label["class"]), *(f"{v:.6f}" for v in values)]))
    return "\n".join(lines)


def export(
    db: Session, project: Project, fmt: str, snapshot: Snapshot | None, key: str, progress: Progress
) -> dict[str, Any]:
    if fmt not in FORMATS[project.task]:
        raise ArchiveError(f"{fmt} is not available for this kind of project.")
    manifest = snapshots.load_manifest(snapshot) if snapshot else current_manifest(db, project)
    items = manifest["images"]
    if not items:
        raise ArchiveError("There are no finished images to export yet.")
    names = _unique_names(items)
    with tempfile.TemporaryFile() as file:
        with zipfile.ZipFile(file, "w", zipfile.ZIP_STORED, allowZip64=True) as archive:
            for n, image in enumerate(items):
                name = names[image["id"]]
                split = image["split"] or "train"
                if fmt == "coco":
                    path = f"images/{name}"
                elif fmt == "yolo":
                    path = f"images/{split}/{name}"
                    label_path = f"labels/{split}/{PurePosixPath(name).stem}.txt"
                    archive.writestr(label_path, _yolo_lines(image))
                else:
                    class_name = manifest["classes"][image["labels"][0]["class"]]["name"]
                    path = f"{split}/{_folder(class_name)}/{name}"
                archive.writestr(path, storage.get_bytes(image["key"]))
                progress((n + 1) / len(items) * 0.95, f"Packed {n + 1} of {len(items)} images")
            if fmt == "coco":
                archive.writestr("annotations.json", json.dumps(_coco(manifest, names)))
            if fmt == "yolo":
                used = {i["split"] or "train" for i in items}
                config = {
                    "path": ".",
                    "names": {n: c["name"] for n, c in enumerate(manifest["classes"])},
                    **{s: f"images/{s}" for s in ("train", "val", "test") if s in used},
                }
                archive.writestr("data.yaml", yaml.safe_dump(config, sort_keys=False))
        size = storage.put_file(key, file, "application/zip")
    return {"key": key, "size_bytes": size, "images": len(items), "format": fmt}


# ---------------------------------------------------------------- import


def _text(archive: zipfile.ZipFile, path: str) -> str:
    if archive.getinfo(path).file_size > MAX_TEXT_BYTES:
        raise ArchiveError(f"{path} is too large.")
    return archive.read(path).decode("utf-8-sig", errors="replace")


def _split_of(path: str) -> str | None:
    for part in PurePosixPath(path).parts[:-1]:
        if part.lower() in SPLIT_FOLDERS:
            return SPLIT_FOLDERS[part.lower()]
    return None


def _read_coco(
    archive: zipfile.ZipFile, files: list[str], pictures: list[str], warn: Callable[[str], None]
) -> Iterator[Entry]:
    by_name: dict[str, list[str]] = defaultdict(list)
    for picture in pictures:
        by_name[PurePosixPath(picture).name].append(picture)
    for source in files:
        data = json.loads(_text(archive, source))
        folder = str(PurePosixPath(source).parent)
        categories = {c["id"]: str(c["name"]) for c in data.get("categories", [])}
        grouped: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for row in data.get("annotations", []):
            grouped[row["image_id"]].append(row)
        for image in data.get("images", []):
            name = str(image["file_name"]).replace("\\", "/")
            matches = by_name.get(PurePosixPath(name).name, [])
            # Prefer the exact path, then one beside the label file.
            path: str | None = next(
                (p for p in matches if p.endswith(name) and p.startswith(folder)), None
            )
            path = path or next((p for p in matches if p.endswith(name)), None)
            path = path or (matches[0] if matches else None)
            if path is None:
                warn(f"{name} is listed but missing from the archive.")
                continue
            found = []
            for row in grouped[image["id"]]:
                class_name = categories.get(row["category_id"])
                if class_name is None:
                    warn(f"{name} uses an undefined category.")
                    continue
                if row.get("num_keypoints") == 1 and len(row.get("keypoints", [])) == 3:
                    x, y, _ = row["keypoints"]
                    found.append(
                        {"type": "point", "class": class_name, "geometry": {"x": x, "y": y}}
                    )
                    continue
                shape = row.get("segmentation")
                if isinstance(shape, list) and shape and len(shape[0]) >= 6:
                    if len(shape) > 1:
                        warn(f"{name}: an outline in several parts was split into separate labels.")
                    for part in shape:
                        points = [[part[i], part[i + 1]] for i in range(0, len(part) - 1, 2)]
                        label = {
                            "type": "polygon",
                            "class": class_name,
                            "geometry": {"points": points},
                        }
                        found.append(label)
                elif "bbox" in row:
                    if shape:
                        warn(f"{name}: a pixel mask was read as a box; outlines are supported.")
                    x, y, w, h = row["bbox"]
                    box = {"x": x, "y": y, "w": w, "h": h}
                    found.append({"type": "box", "class": class_name, "geometry": box})
            yield Entry(path, found, split=image.get("split") or _split_of(path))


def _yolo_names(archive: zipfile.ZipFile, paths: list[str]) -> list[str]:
    for path in paths:
        if PurePosixPath(path).suffix in (".yaml", ".yml"):
            config = yaml.safe_load(_text(archive, path))
            names = config.get("names") if isinstance(config, dict) else None
            if isinstance(names, dict):
                return [str(names[k]) for k in sorted(names, key=int)]
            if isinstance(names, list):
                return [str(n) for n in names]
    for path in paths:
        if PurePosixPath(path).name in ("classes.txt", "obj.names"):
            return [line.strip() for line in _text(archive, path).splitlines() if line.strip()]
    raise ArchiveError("No class names found. Include data.yaml or classes.txt.")


def _read_yolo(
    archive: zipfile.ZipFile, paths: list[str], pictures: list[str], warn: Callable[[str], None]
) -> Iterator[Entry]:
    names = _yolo_names(archive, paths)
    texts = {p for p in paths if p.endswith(".txt")}
    for path in pictures:
        plain = PurePosixPath(path).with_suffix(".txt")
        parts = ["labels" if p == "images" else p for p in plain.parts]
        label_path = str(PurePosixPath(*parts))
        if label_path not in texts:
            label_path = str(plain)
        if label_path not in texts:
            yield Entry(path, labeled=False, split=_split_of(path))
            continue
        found = []
        for line in _text(archive, label_path).splitlines():
            if not line.strip():
                continue
            try:
                number, *values = (float(v) for v in line.split())
                class_name = names[int(number)]
            except (ValueError, IndexError):
                warn(f"{label_path}: could not read the line {line[:60]!r}.")
                continue
            if len(values) in (4, 5):
                cx, cy, w, h = values[:4]
                box = {"x": cx - w / 2, "y": cy - h / 2, "w": w, "h": h}
                found.append(
                    {"type": "box", "class": class_name, "geometry": box, "relative": True}
                )
            elif len(values) >= 6 and len(values) % 2 == 0:
                points = [[values[i], values[i + 1]] for i in range(0, len(values), 2)]
                found.append(
                    {
                        "type": "polygon",
                        "class": class_name,
                        "geometry": {"points": points},
                        "relative": True,
                    }
                )
            else:
                warn(f"{label_path}: unexpected number of values.")
        yield Entry(path, found, split=_split_of(path))


def _read_folders(pictures: list[str]) -> Iterator[Entry]:
    for path in pictures:
        folder = PurePosixPath(path).parent.name
        if not folder or folder.lower() in SPLIT_FOLDERS:
            yield Entry(path, labeled=False, split=_split_of(path))
        else:
            tag = {"type": "tag", "class": folder, "geometry": {}}
            yield Entry(path, [tag], split=_split_of(path))


def _entries(
    archive: zipfile.ZipFile, task: str, warn: Callable[[str], None]
) -> tuple[str, list[Entry]]:
    """Work out the format from the archive's contents."""
    paths = [
        i.filename
        for i in archive.infolist()
        if not i.is_dir()
        and "__MACOSX" not in i.filename
        and not i.filename.split("/")[-1].startswith(".")
    ]
    pictures = [p for p in paths if PurePosixPath(p).suffix.lower() in IMAGE_SUFFIXES]
    if not pictures:
        raise ArchiveError("The archive contains no images.")
    if task == "classify":
        return "folders", list(_read_folders(pictures))
    coco = [
        p
        for p in paths
        if p.endswith(".json")
        and '"annotations"' in _text(archive, p)
        and '"images"' in _text(archive, p)
    ]
    if coco:
        return "coco", list(_read_coco(archive, coco, pictures, warn))
    if any(
        p.endswith((".yaml", ".yml")) or p.endswith(("classes.txt", "obj.names")) for p in paths
    ):
        return "yolo", list(_read_yolo(archive, paths, pictures, warn))
    return "images", [Entry(p, labeled=False) for p in pictures]


def _fit(label: dict[str, Any], task: str, image: Image) -> dict[str, Any] | None:
    """Convert a label to pixels and to the shape this project uses, if possible."""
    kind, shape = label["type"], label["geometry"]
    if label.get("relative"):
        if kind == "box":
            shape = {
                "x": shape["x"] * image.width,
                "y": shape["y"] * image.height,
                "w": shape["w"] * image.width,
                "h": shape["h"] * image.height,
            }
        else:
            shape = {"points": [[x * image.width, y * image.height] for x, y in shape["points"]]}
    if kind == "polygon" and task == "detect":
        x, y, w, h = labels.bounds("polygon", shape)
        kind, shape = "box", {"x": x, "y": y, "w": w, "h": h}
    if kind not in labels.ALLOWED[task]:
        return None
    return {
        "type": kind,
        "geometry": labels.clean_geometry(kind, shape, image.width, image.height),
    }


def import_zip(
    db: Session, project: Project, file: IO[bytes], user_id: uuid.UUID | None, progress: Progress
) -> dict[str, Any]:
    warnings: list[str] = []

    def warn(text: str) -> None:
        if len(warnings) < MAX_WARNINGS and text not in warnings:
            warnings.append(text)

    try:
        archive = zipfile.ZipFile(file)
    except zipfile.BadZipFile as exc:
        raise ArchiveError("This is not a valid zip file.") from exc
    try:
        fmt, entries = _entries(archive, project.task, warn)
    except (KeyError, TypeError, json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ArchiveError(f"The label file could not be understood ({exc}).") from exc

    classes: dict[str, LabelClass] = {c.name: c for c in project.classes}
    limit = get_settings().max_image_mb * 1024 * 1024
    added = labeled = duplicates = 0
    for n, entry in enumerate(entries):
        progress(n / len(entries), f"Imported {n} of {len(entries)} images")
        name = PurePosixPath(entry.path).name
        if archive.getinfo(entry.path).file_size > limit:
            warn(f"{name} is larger than {get_settings().max_image_mb} MB and was skipped.")
            continue
        try:
            image = images.add(db, project, name, archive.read(entry.path))
        except images.DuplicateImage:
            duplicates += 1
            continue
        except images.BadImage as exc:
            warn(f"{name}: {exc}")
            continue
        added += 1
        if entry.split:
            image.split = entry.split
        if entry.labeled:
            built = []
            for label in entry.labels:
                try:
                    fitted = _fit(label, project.task, image)
                except labels.LabelError as exc:
                    warn(f"{name}: {exc}")
                    continue
                if fitted is None:
                    warn(f"{name}: {label['type']} labels do not fit this kind of project.")
                    continue
                if label["class"] not in classes:
                    classes[label["class"]] = projects.add_class(db, project, label["class"])
                built.append({**fitted, "class_id": classes[label["class"]].id, "source": "import"})
            image.annotations = labels.build(db, project, image, built, None)
            # Labels were present but none could be used: leave it for a person to finish.
            if built or not entry.labels:
                image.status, image.labeled_by, image.labeled_at = "labeled", user_id, now()
                labeled += 1
        db.commit()
    return {
        "format": fmt,
        "images_added": added,
        "images_labeled": labeled,
        "duplicates_skipped": duplicates,
        "warnings": warnings,
    }
