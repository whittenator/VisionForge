#!/usr/bin/env bash
# Pins every Python dependency, with checksums. Run after changing a requirements*.in file,
# or with --upgrade to move to the newest versions. Needs Python 3.11 and pip-tools on Linux.
set -euo pipefail
cd "$(dirname "$0")/.."
compile() { pip-compile --quiet --strip-extras --generate-hashes --allow-unsafe "$@"; }

(cd backend && compile "$@" -o requirements.txt requirements.in &&
  compile "$@" -o requirements-dev.txt requirements-dev.in)

# The GPU packages go in a file of their own, because the other images use other builds.
cd worker
all="$(mktemp)"
trap 'rm -f "$all"' EXIT
compile "$@" --no-annotate --no-header -o "$all" requirements.in requirements-cuda.in
python - "$all" <<'PYTHON'
import re
import sys
from pathlib import Path

rows = re.split(r"\n(?=[a-z0-9])", Path(sys.argv[1]).read_text())
rows = [re.sub(r"\n#.*", "", r).strip() for r in rows if "==" in r and not r.startswith("#")]
gpu = re.compile(r"(torch|torchvision|triton|onnxruntime-gpu|cuda-[a-z-]+|nvidia-(?!ml-py)[a-z0-9-]+)==")
for name, wanted in (("requirements.txt", False), ("requirements-cuda.txt", True)):
    chosen = [r for r in rows if bool(gpu.match(r)) == wanted]
    Path(name).write_text("# Made by scripts/lock.sh. Do not edit.\n" + "\n".join(chosen) + "\n")
PYTHON
