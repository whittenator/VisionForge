# VisionForge

Label images, train a model, see where it goes wrong, and improve it. On your own server, for your own team.

![Results of a trained model](docs/images/results.png)

- **Three tasks:** find objects (boxes), outline objects (masks), and sort whole images.
- **Fast labeling:** keyboard-first, autosave, undo, and suggestions from your own model.
- **Training without expertise:** choose fast, balanced or accurate. Everything else has a sensible default.
- **Video:** track objects through a recording by labeling a few frames, or let your model do it. Run a model on hours of video to find and count things.
- **Results in plain words:** what it finds, what it misses, and the images it gets most wrong.
- **Active learning:** it picks the images that will help the model most.
- **More GPUs when you need them:** connect another machine with one command. No ports to open.
- **No lock-in:** COCO and YOLO import and export, and standard ONNX models.

## Install

You need a Linux server with [Docker](https://docs.docker.com/engine/install/), 4 processor cores, 16 GB of memory and 50 GB of free disk. A GPU is optional, but training without one is slow.

```bash
git clone https://github.com/whittenator/VisionForge.git && cd VisionForge
./scripts/setup.sh
docker compose up -d --build
```

The setup script asks a few questions and prints the address and your password. The first build downloads several gigabytes.

## Documentation

| | |
|---|---|
| [Using VisionForge](docs/guide.md) | From images to a model, step by step |
| [Installing](docs/install.md) | Certificates, GPUs, settings, no internet |
| [Workers](docs/workers.md) | Adding GPU machines |
| [Running it](docs/operations.md) | Backups, upgrades, monitoring, problems |
| [Contributing](CONTRIBUTING.md) | How the code is organized and tested |

## How it fits together

```
Browser ──HTTPS──▶ web (Caddy) ──▶ api (FastAPI) ──▶ postgres
                       ▲               └───────────▶ storage (SeaweedFS)
Workers ───HTTPS───────┘
```

Workers ask the API for jobs and send back results. They never see the database or the storage, and nothing connects to them.

Models: [RF-DETR](https://github.com/roboflow/rf-detr) for objects and [timm](https://github.com/huggingface/pytorch-image-models) for whole images, both Apache-2.0. No part of VisionForge depends on AGPL software. See [THIRD_PARTY.md](THIRD_PARTY.md).

Not included yet: training on points, and tracking outlines in video.

## License

[Apache-2.0](LICENSE). The software it uses is listed in [THIRD_PARTY.md](THIRD_PARTY.md).
