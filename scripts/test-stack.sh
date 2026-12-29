#!/usr/bin/env bash
# Tests the running installation: training, video, a second worker, a crash, backup and restore.
# It restores a backup over the installation, so never run it on one that is in use.
#
#   ./scripts/test-stack.sh [detect segment classify]
set -euo pipefail
cd "$(dirname "$0")/.."
get() { sed -n "s/^$1=//p" .env; }
url="$(get PUBLIC_URL)" email="$(get ADMIN_EMAIL)" password="$(get ADMIN_PASSWORD)"
[[ "$email" == *@example.com ]] || { echo "Only for test installations (admin …@example.com)" >&2; exit 1; }
work="$(mktemp -d)"
clean() { docker rm -f visionforge-worker >/dev/null 2>&1 || true; docker volume rm -f visionforge-worker >/dev/null; rm -rf "$work"; }
trap clean EXIT

docker compose exec -T web cat /data/caddy/pki/authorities/local/root.crt >"$work/ca.pem"
export SSL_CERT_FILE="$work/ca.pem"
run() { python e2e/"$1".py "$url" "$email" "$password" "${@:2}"; }

run stack "$@"
run video
run recovery "$work"

run restore make
./scripts/backup.sh "$work/backups"
./scripts/backup.sh "$work/backups" # the second one builds on the first
run restore damage
./scripts/restore.sh "$(find "$work/backups" -mindepth 1 -maxdepth 1 -name '20*' | sort | tail -n 1)" --yes
run restore check
echo "The installation passed every check"
