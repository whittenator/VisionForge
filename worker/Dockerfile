# The worker. VARIANT: cpu, cuda (NVIDIA) or rocm (AMD).
FROM python:3.11-slim

ARG VARIANT=cpu
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

COPY requirements.txt requirements-cuda.txt ./
# "av" brings GPL video encoders along. supervision asks for it, but only for functions that are
# not used here. Removed in the same step, so that no layer of the image contains it.
RUN pip install --no-deps --require-hashes -r requirements.txt && pip uninstall -y av

# PyPI has PyTorch for NVIDIA. The other builds come from PyTorch's own index.
# For AMD that index is behind, so these are the newest versions that exist as a pair.
RUN set -eu; \
    other() { \
      pip install --index-url "https://download.pytorch.org/whl/$1" "torch==$2" "torchvision==$3"; \
      pip install --no-deps onnxruntime==1.32.0; \
    }; \
    case "$VARIANT" in \
      cuda) pip install --no-deps --require-hashes -r requirements-cuda.txt ;; \
      cpu) other cpu 2.16.0 0.29.1 ;; \
      rocm) other rocm7.14 2.15.0 0.29.1 ;; \
      *) echo "VARIANT must be cpu, cuda or rocm" >&2; exit 1 ;; \
    esac
# PyTorch for AMD needs a library that this small system leaves out. In WSL 2, AMD's runtime also
# looks for librocdxg.so, but its package only has librocdxg.so.1. After the large downloads, so
# that a change here does not repeat them.
RUN set -eu; if [ "$VARIANT" = rocm ]; then \
      apt-get update && apt-get install -y --no-install-recommends libatomic1 \
      && rm -rf /var/lib/apt/lists/*; \
      cd /usr/local/lib/python3.11/site-packages/_rocm_sdk_core/lib; \
      test -e librocdxg.so.1; ln -sf librocdxg.so.1 librocdxg.so; \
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
