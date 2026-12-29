#!/usr/bin/env bash
# Looks for known vulnerabilities in everything that ships.
set -euo pipefail
cd "$(dirname "$0")/.."
# CVE-2026-137940: a crash in Pillow's ImageMath, which VisionForge does not use.
# No fixed release exists yet. Remove this once there is one.
for file in backend/requirements.txt worker/requirements.txt worker/requirements-cuda.txt; do
  echo "$file"
  pip-audit --require-hashes --disable-pip -r "$file" --ignore-vuln CVE-2026-137940
done
(cd frontend && npm audit --audit-level=moderate)
