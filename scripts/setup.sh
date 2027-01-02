#!/usr/bin/env bash
# Creates .env with strong secrets. Asks for whatever is not given.
#
#   ./scripts/setup.sh [--address NAME_OR_IP] [--email YOU@EXAMPLE.COM] [--gpu none|nvidia|amd]
#                      [--certificate internal|public]
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo "$*" >&2; exit 1; }
address='' email='' gpu='' certificate=''
while (($#)); do
  case "$1" in
    --address) address="${2:?}"; shift 2 ;;
    --email) email="${2:?}"; shift 2 ;;
    --gpu) gpu="${2:?}"; shift 2 ;;
    --certificate) certificate="${2:?}"; shift 2 ;;
    *) sed -n '2,6s/^# \{0,1\}//p' "$0"; exit 1 ;;
  esac
done

[[ ! -e .env ]] || fail ".env exists already, so nothing was changed. Edit it to change settings."
command -v docker >/dev/null || fail "Docker is not installed. See https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || fail "Docker Compose is missing. See https://docs.docker.com/compose/install/"

ask() { # variable, question, default
  [[ -z "${!1}" ]] || return 0
  if [[ -t 0 ]]; then read -rp "$2 [$3]: " "$1"; fi
  [[ -n "${!1}" ]] || printf -v "$1" '%s' "$3"
}
found=none
if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then found=nvidia
elif [[ -e /dev/kfd ]] || { [[ -e /dev/dxg ]] && command -v rocminfo >/dev/null; }; then found=amd; fi

ask address "Name or IP address people will type in their browser" localhost
ask email "Email address of the first administrator" admin@example.com
ask gpu "GPU in this machine: none, nvidia or amd" "$found"
default=internal
if [[ "$address" == *.* && ! "$address" =~ ^[0-9.]+$ && ! "$address" =~ \.(lan|local|internal|home|corp)$ ]]; then
  default=public
fi
ask certificate "Certificate: public (needs access from the internet) or internal" "$default"

[[ "$address" =~ ^[A-Za-z0-9.-]+$ ]] || fail "'$address' is not a name or IP address. Leave out https:// and the port."
[[ "$email" =~ ^[^@[:space:]]+@[^@[:space:]]+$ ]] || fail "'$email' is not an email address."
case "$gpu" in
  none) variant=cpu files=compose.yml ;;
  nvidia) variant=cuda files=compose.yml:deploy/gpu-nvidia.yml ;;
  amd)
    variant=rocm files=compose.yml:deploy/gpu-amd.yml
    # Linux inside Windows (WSL 2) reaches the GPU in another way.
    if [[ ! -e /dev/kfd && -e /dev/dxg ]]; then files=compose.yml:deploy/gpu-amd-wsl.yml; fi ;;
  *) fail "--gpu must be none, nvidia or amd." ;;
esac
case "$certificate" in
  internal) tls=internal ;;
  public) tls="$email" ;;
  *) fail "--certificate must be internal or public." ;;
esac

secret() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
password="$(secret 10)"
umask 077
cat >.env <<EOF
# Created by scripts/setup.sh. Keep this file private. All settings: .env.example
SITE_ADDRESS=$address
PUBLIC_URL=https://$address
TLS_MODE=$tls
POSTGRES_PASSWORD=$(secret 24)
S3_SECRET_KEY=$(secret 24)
WORKER_TOKEN=$(secret 24)
ADMIN_EMAIL=$email
ADMIN_PASSWORD=$password
WORKER_VARIANT=$variant
COMPOSE_FILE=$files
EOF
if [[ "$gpu" == amd && -e /dev/kfd ]]; then echo "GPU_GROUP=$(stat -c %g /dev/kfd)" >>.env; fi

cat <<EOF

Created .env. Now start VisionForge:

  docker compose up -d --build

Then open https://$address and sign in:

  Email     $email
  Password  $password

Change this password under your name after signing in.
EOF
