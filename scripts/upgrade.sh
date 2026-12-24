#!/usr/bin/env bash
# Upgrades to the version that is checked out here. Makes a backup first.
#
#   git fetch --tags && git checkout v1.1.0 && ./scripts/upgrade.sh
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose build --pull
./scripts/backup.sh
docker compose up -d --wait --remove-orphans
echo "Upgraded. Remote workers must be upgraded too: get a new install command under Workers."
