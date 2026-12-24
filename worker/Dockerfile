# The worker. VARIANT: cpu, cuda (NVIDIA) or rocm (AMD).
FROM python:3.11-slim

ARG VARIANT=cpu
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

COPY requirements.txt requirements-cuda.txt ./
RUN pip install --no-deps --require-hashes -r requirements.txt

# PyPI has PyTorch for NVIDIA. The other builds come from PyTorch's own index, same version.
RUN set -eu; \
    version() { sed -n "s/^$1==\([^ ]*\).*/\1/p" requirements-cuda.txt; }; \
    case "$VARIANT" in \
      cuda) pip install --no-deps --require-hashes -r requirements-cuda.txt ;; \
      cpu) index=cpu ;; \
      rocm) index=rocm7.2 ;; \
      *) echo "VARIANT must be cpu, cuda or rocm" >&2; exit 1 ;; \
    esac; \
    if [ "$VARIANT" != cuda ]; then \
      pip install --index-url "https://download.pytorch.org/whl/$index" \
        "torch==$(version torch)" "torchvision==$(version torchvision)"; \
      pip install --no-deps "onnxruntime==$(version onnxruntime-gpu)"; \
    fi

COPY src .
RUN python -m compileall -q . \
    && useradd --uid 10001 --create-home worker \
    && install -d -o worker -g worker /var/lib/vf-worker
USER worker
ENV HF_HUB_OFFLINE=1 MPLCONFIGDIR=/tmp/matplotlib

VOLUME /var/lib/vf-worker
# Touched with every heartbeat.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD test -n "$(find /var/lib/vf-worker/alive -mmin -2)"
CMD ["python", "-m", "vf_worker.main"]
