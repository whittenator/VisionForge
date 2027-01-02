# Third-party software

What VisionForge 1.1.0 ships, and under which licenses. CI checks the Python packages with `scripts/licenses.py` and blocks AGPL and GPL.

## Programs in containers of their own

| Program | License |
|---|---|
| [PostgreSQL](https://www.postgresql.org/about/licence/) | PostgreSQL License |
| [SeaweedFS](https://github.com/seaweedfs/seaweedfs) | Apache-2.0 |
| [Caddy](https://github.com/caddyserver/caddy) | Apache-2.0 |
| [Prometheus](https://github.com/prometheus/prometheus) (optional) | Apache-2.0 |

The base images also contain an operating system (Debian or Alpine) whose tools have their own licenses, including the GPL. VisionForge does not link to them.

## Starting weights for training

Downloaded by the worker from their publishers, and checked by checksum. Not included in the images.

| Weights | Trained on | License |
|---|---|---|
| RF-DETR and RF-DETR Seg: Nano, Small, Medium | COCO | Apache-2.0 |
| MobileNetV3 Large, ResNet-50, EfficientNetV2-S from timm | ImageNet | Apache-2.0 |

COCO and ImageNet have terms of their own for the images. Whether those matter for a model trained on them is a legal question that these licenses do not answer.

## Web app

| Package | License |
|---|---|
| React, React Router, TanStack Query, Tailwind CSS | MIT |
| Lucide icons | ISC |

## API server

| Package | Version | License |
|---|---|---|
| alembic | 1.20.1 | MIT |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| argon2-cffi | 25.1.0 | MIT |
| argon2-cffi-bindings | 26.2.0 | MIT |
| bcrypt | 5.1.0 | Apache-2.0 |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| fastapi | 0.168.4 | MIT |
| h11 | 0.16.0 | MIT License |
| httptools | 0.9.0 | MIT |
| idna | 3.22 | BSD-3-Clause |
| Mako | 1.4.3 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| minio | 7.2.20 | Apache Software License |
| numpy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| opentelemetry-api | 1.46.2 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pillow | 13.0.0 | MIT-CMU |
| pip | 24.0 | MIT License |
| prometheus_client | 0.27.0 | Apache-2.0 AND BSD-2-Clause |
| psycopg | 3.3.11 | LGPL-3.0-only |
| psycopg-binary | 3.3.11 | LGPL-3.0-only |
| pycparser | 3.12 | BSD-3-Clause |
| pycryptodome | 4.8.0 | BSD-2-Clause AND Unlicense AND MIT |
| pydantic | 2.14.4 | MIT |
| pydantic-settings | 2.16.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| python-multipart | 0.0.37 | Apache-2.0 |
| PyYAML | 6.0.5 | MIT License |
| setuptools | 79.0.1 | MIT |
| SQLAlchemy | 2.1.10 | MIT |
| starlette | 1.11.2 | BSD-3-Clause |
| structlog | 26.1.0 | MIT OR Apache-2.0 |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| urllib3 | 2.8.1 | MIT |
| uvicorn | 0.58.0 | BSD-3-Clause |
| uvloop | 0.24.0 | Apache Software License; MIT License |
| watchfiles | 1.3.0 | MIT License |
| websockets | 17.4 | BSD-3-Clause |
| wheel | 0.46.3 | MIT |

## Worker

`opencv-python-headless` contains FFmpeg libraries under the LGPL-2.1, for reading and writing video. The NVIDIA image also contains the CUDA libraries, under the [NVIDIA CUDA EULA](https://docs.nvidia.com/cuda/eula/). The AMD image contains AMD's ROCm libraries, under the MIT, NCSA, BSD, Apache-2.0 and LGPL licenses. Their parts under the GPL, a debugger and CHOLMOD, are removed when the image is built.

| Package | Version | License |
|---|---|---|
| accelerate | 1.16.0 | Apache Software License |
| aiohappyeyeballs | 2.7.1 | Python Software Foundation License |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aiosignal | 1.4.0 | Apache Software License |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| attrs | 26.1.0 | MIT |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) |
| charset-normalizer | 3.5.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| contourpy | 1.3.3 | BSD License |
| cycler | 0.12.1 | BSD License |
| defusedxml | 0.7.1 | Python Software Foundation License |
| faster-coco-eval | 1.8.1 | Apache-2.0 |
| filelock | 4.7.0 | MIT |
| filetype | 1.2.0 | MIT License |
| flatbuffers | 26.12.11 | Apache 2.0 |
| fonttools | 4.69.1 | MIT |
| frozenlist | 1.8.0 | Apache-2.0 |
| fsspec | 2026.9.0 | BSD-3-Clause |
| h11 | 0.16.0 | MIT License |
| hf-xet | 1.8.2 | Apache-2.0 |
| hotcoco | 1.6.2 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.18.2 | BSD-3-Clause |
| httpx | 0.29.0 | BSD-3-Clause |
| httpx2 | 2.18.2 | BSD-3-Clause |
| huggingface_hub | 2.8.0 | Apache Software License |
| idna | 3.22 | BSD-3-Clause |
| Jinja2 | 3.1.6 | BSD License |
| kernels | 0.19.3 | Apache-2.0 |
| kiwisolver | 1.5.1 | BSD License |
| lightning-utilities | 0.15.3 | Apache-2.0 |
| markdown-it-py | 4.4.0 | MIT License |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| matplotlib | 3.11.2 | Python Software Foundation License |
| mdurl | 0.1.2 | MIT License |
| ml_dtypes | 0.7.0 | Apache-2.0 |
| mpmath | 1.3.0 | BSD License |
| multidict | 7.3.0 | Apache-2.0 |
| networkx | 3.6.1 | BSD-3-Clause |
| numpy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| nvidia-ml-py | 13.620.70 | BSD License |
| onnx | 1.24.0 | Apache-2.0 |
| onnxruntime | 1.32.0 | MIT License |
| opencv-python-headless | 5.1.0.95 | Apache Software License |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| peft | 0.22.0 | Apache Software License |
| pillow | 13.0.0 | MIT-CMU |
| pillow-avif-plugin | 1.6.0 | MIT License |
| pip | 24.0 | MIT License |
| propcache | 0.5.4 | Apache-2.0 |
| protobuf | 7.37.1 | BSD-3-Clause |
| psutil | 7.2.2 | BSD-3-Clause |
| pyarrow | 27.0.0 | Apache-2.0 |
| pycocotools | 2.0.11 | FreeBSD |
| pydantic | 2.14.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| pyDeprecate | 0.16.0 | Apache-2.0 |
| Pygments | 2.21.1 | BSD-2-Clause |
| pyparsing | 3.3.4 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| pytorch-lightning | 2.6.6 | Apache Software License |
| PyYAML | 6.0.5 | MIT License |
| regex | 2026.12.23 | Apache-2.0 AND CNRI-Python |
| requests | 2.34.2 | Apache Software License |
| requests-toolbelt | 1.0.0 | Apache Software License |
| rfdetr | 1.14.0 | Apache Software License |
| rich | 15.0.0 | MIT License |
| roboflow | 1.7.5 | Apache Software License |
| safetensors | 0.8.0 | Apache Software License |
| scipy | 1.17.1 | BSD License |
| setuptools | 84.2.1 | MIT |
| shellingham | 1.5.4 | ISC License (ISCL) |
| simplejpeg | 1.10.1 | MIT |
| six | 1.17.0 | MIT License |
| supervision | 0.34.2 | MIT |
| sympy | 1.14.0 | BSD License |
| timm | 1.0.32 | Apache Software License |
| tokenizers | 0.23.3 | Apache Software License |
| tomlkit | 0.15.3 | MIT |
| torch | 2.16.0+cpu | Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib |
| torch-hungarian | 0.4.0 | Apache-2.0 |
| torchmetrics | 1.9.0 | Apache Software License |
| torchvision | 0.29.1+cpu | BSD |
| tqdm | 4.70.2 | MPL-2.0 AND MIT |
| transformers | 5.27.1 | Apache 2.0 License |
| truststore | 0.10.5 | MIT |
| typer | 0.25.1 | MIT |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| tzdata | 2026.6 | Apache-2.0 |
| ultrafast-pycocotools | 0.1.20 | BSD License |
| urllib3 | 2.8.1 | MIT |
| vernier | 0.6.3 | MIT License; Apache Software License |
| wheel | 0.46.3 | MIT |
| yarl | 1.25.1 | Apache-2.0 |
