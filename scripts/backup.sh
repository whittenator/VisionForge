#!/usr/bin/env bash
# Saves the database and all files while VisionForge keeps running.
#
#   ./scripts/backup.sh [FOLDER]    default: ./backups
#   KEEP=7                          how many backups to keep
#
# Each backup is complete. Files that did not change are shared between backups, so they
# take up space once. Copy the folder to another machine: a backup on the same disk does
# not help when that disk fails.
set -euo pipefail
destination="$(realpath -m "${1:-$(dirname "$0")/../backups}")"
cd "$(dirname "$0")/.."
umask 077
mkdir -p "$destination"

new="$destination/.unfinished"
last="$(find "$destination" -mindepth 1 -maxdepth 1 -type d -name '20*' | sort | tail -n 1)"
rm -rf "$new"
mkdir "$new"
if [[ -n "$last" ]]; then cp -al "$last/files" "$new/files"; else mkdir "$new/files"; fi

# The database first: every file it mentions already exists, and is copied after it.
docker compose exec -T postgres pg_dump -U visionforge -Fc visionforge >"$new/database.dump"
docker compose run --rm -T --no-deps --user "$(id -u):$(id -g)" -v "$new/files:/backup" \
  api python -m app.cli backup-files /backup

final="$destination/$(date -u +%Y-%m-%dT%H%M%SZ)"
mv "$new" "$final"
docker compose exec -T api python -m app.cli mark-backup
find "$destination" -mindepth 1 -maxdepth 1 -type d -name '20*' | sort | head -n "-${KEEP:-7}" |
  while read -r old; do rm -rf "$old"; done
echo "Saved $final"
