#!/usr/bin/env bash
# Runs the backend tests against a temporary Postgres and file storage. Passes options to pytest.
set -euo pipefail
cd "$(dirname "$0")/../backend"
version() { sed -n "s#^ *image: \($1:.*\)#\1#p" ../compose.yml; }
stop() { docker rm -fv vf-test-db vf-test-s3 >/dev/null 2>&1 || true; }
trap stop EXIT
stop
export ENVIRONMENT=test POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55433 POSTGRES_PASSWORD=testpw
export S3_ENDPOINT=127.0.0.1:58334 S3_SECRET_KEY=testpw
docker run -d --name vf-test-db -p 127.0.0.1:55433:5432 -e POSTGRES_USER=visionforge \
  -e POSTGRES_PASSWORD=testpw "$(version postgres)" >/dev/null
docker run -d --name vf-test-s3 -p 127.0.0.1:58334:8333 -e AWS_ACCESS_KEY_ID=visionforge \
  -e AWS_SECRET_ACCESS_KEY=testpw "$(version chrislusf/seaweedfs)" \
  server -dir=/data -ip.bind=0.0.0.0 -s3 -master.volumeSizeLimitMB=100 -volume.max=0 >/dev/null
for _ in $(seq 60); do
  if docker exec vf-test-db pg_isready -q -h 127.0.0.1 -U visionforge &&
    curl -fs --noproxy '*' http://127.0.0.1:58334/healthz >/dev/null; then ready=1; break; fi
  sleep 1
done
[[ -n "${ready:-}" ]] || { echo "Postgres or storage did not start" >&2; exit 1; }
python -m pytest "$@"
