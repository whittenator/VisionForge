#!/usr/bin/env bash
# Every static check. Fails if any of them does.
set -euo pipefail
cd "$(dirname "$0")/.."
for part in backend worker; do
  (cd "$part" && ruff check . && black --check -q . && mypy src)
done
ruff check e2e && black --check -q -l 100 e2e
(cd frontend && npm run -s lint && npx tsc)
shellcheck scripts/*.sh backend/src/app/install-worker.sh
echo "All checks passed"
