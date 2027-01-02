# Changelog

## 1.1.0

Video.

- Upload recordings of several hours. Interrupted uploads continue where they stopped
- An overview of the whole recording, to pick the sections worth labeling
- Track objects by labeling a few frames, or automatically with your own model; split, join and end tracks
- Use the frames as training images. Frames of one section are not spread over training and scoring, unless it is the only section
- Run a model on a whole video: a video with the objects marked, counts, a timeline and a table
- Track numbers in COCO exports

Fixed:

- Training that crashed while saving its progress could not continue
- Training on a small project could keep a model from its first pass, which then never found one of the classes, or sorted more images wrong
- AMD GPUs: the worker image could not start PyTorch, and GPUs in Windows (WSL 2) were not supported
- The worker image contained GPL video encoders, which were never used. The license check now looks inside packages too

Upgrade with `./scripts/upgrade.sh`. Remote workers must be upgraded too.

## 1.0.0

The first release.

- Projects for finding objects, outlining objects and sorting whole images
- Image gallery, review, and an annotator with autosave, undo and model suggestions
- Training with RF-DETR and timm in three sizes, with progress, logs, stop, retry and recovery after a crash
- Results in plain words, per-class scores, worst mistakes, and fair comparison between models
- Active learning rounds that choose the most useful images
- Import and export as COCO, YOLO and class folders; models as ONNX
- Remote workers that connect with one command and only make outgoing requests
- Accounts by invitation, four roles, and an activity log
- HTTPS by default; scripts for setup, backup, restore and upgrade

Not included: video, and training on points. AMD GPUs are experimental.
