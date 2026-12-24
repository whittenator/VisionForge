#!/usr/bin/env bash
# Replaces everything in this installation with a backup.
#
#   ./scripts/restore.sh backups/2026-01-31T020000Z [--yes]
#
# On a new machine, run ./scripts/setup.sh first. Its new secrets are fine.
set -euo pipefail
[[ $# -ge 1 && -f "$1/database.dump" && -d "$1/files" ]] || { sed -n '2,6s/^# \{0,1\}//p' "$0" >&2; exit 1; }
backup="$(realpath "$1")"
cd "$(dirname "$0")/.."

if [[ "${2:-}" != --yes ]]; then
  echo "This deletes everything now in this installation and restores $backup"
  read -rp "Type 'restore' to continue: " answer
  [[ "$answer" == restore ]] || { echo "Nothing was changed."; exit 1; }
fi

docker compose up -d --wait postgres storage
docker compose stop web worker api
db() { docker compose exec -T postgres "$@"; }
# Restored next to the old database, so that a damaged backup changes nothing.
db dropdb -U visionforge --if-exists --force visionforge_restore
db createdb -U visionforge visionforge_restore
db pg_restore -U visionforge -d visionforge_restore --no-owner --exit-on-error <"$backup/database.dump"
docker compose run --rm -T --no-deps --user "$(id -u):$(id -g)" -v "$backup/files:/backup:ro" \
  api python -m app.cli restore-files /backup
db dropdb -U visionforge --if-exists --force visionforge
db psql -q -U visionforge -d postgres -c 'ALTER DATABASE visionforge_restore RENAME TO visionforge'
docker compose up -d --wait
echo "Restored. Everyone signs in with the accounts from the backup."
