#!/usr/bin/env bash
# Connects this machine to VisionForge as a worker.
# The worker only makes outgoing requests, so no port has to be opened.
#
#   VF_URL     address of the VisionForge server (required)
#   VF_TOKEN   this worker's token (required)
#   VF_GPU     cuda, rocm or cpu (default: cuda)
#   VF_IMAGE   worker image without the -cuda/-rocm/-cpu ending
#   VF_CA_FILE certificate file to trust, if the server uses a private one
set -euo pipefail

: "${VF_URL:?Set VF_URL to the address of your VisionForge server}"
: "${VF_TOKEN:?Set VF_TOKEN to the token shown when you added the worker}"
VF_GPU="${VF_GPU:-cuda}"
VF_IMAGE="${VF_IMAGE:-ghcr.io/whittenator/visionforge-worker:1.1.0}"

command -v docker >/dev/null || { echo "Docker is not installed. See https://docs.docker.com/engine/install/" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is not running, or this user may not use it. Try again with sudo." >&2; exit 1; }

options=()
case "$VF_GPU" in
  cuda) options+=(--gpus all) ;;
  rocm)
    if [[ -e /dev/kfd ]]; then
      options+=(--device /dev/kfd --device /dev/dri --group-add "$(stat -c %g /dev/kfd)")
    elif [[ -e /dev/dxg ]]; then # Linux inside Windows (WSL 2)
      options+=(--device /dev/dxg -v /usr/lib/wsl/lib/libdxcore.so:/usr/lib/libdxcore.so:ro)
    else
      echo "No AMD GPU was found. Check that its driver is installed." >&2; exit 1
    fi ;;
  cpu) ;;
  *) echo "VF_GPU must be cuda, rocm or cpu, not '$VF_GPU'" >&2; exit 1 ;;
esac
if [[ -n "${VF_CA_FILE:-}" ]]; then
  options+=(-v "$(realpath "$VF_CA_FILE"):/etc/vf-ca.pem:ro" -e VF_CA_FILE=/etc/vf-ca.pem)
fi

image="${VF_IMAGE}-${VF_GPU}"
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
docker rm -f visionforge-worker >/dev/null 2>&1 || true
export VF_URL VF_TOKEN
docker run -d --name visionforge-worker --restart unless-stopped --shm-size 2g \
  -e VF_URL -e VF_TOKEN -v visionforge-worker:/var/lib/vf-worker \
  ${options[@]+"${options[@]}"} "$image" >/dev/null

echo "The worker is running. It should show as online in VisionForge within a minute."
echo "To see what it is doing: docker logs -f visionforge-worker"
