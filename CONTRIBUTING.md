# Contributing

## The parts

| Folder | What | Main tools |
|---|---|---|
| `backend/` | The API, the job queue and the database | FastAPI, SQLAlchemy, Alembic, Postgres |
| `worker/` | Training, prediction and scoring | RF-DETR, timm, PyTorch, ONNX Runtime |
| `frontend/` | The web app | React, TypeScript, Vite, Tailwind |
| `e2e/` | Tests of a whole running installation | httpx |
| `deploy/`, `scripts/` | Everything around the containers | Caddy, Bash |

Some rules that shape the design:

- **Workers know only the API.** They ask for jobs (`backend/src/app/api/worker_api.py`) and send results. Nothing connects to them.
- **Jobs are database rows.** A worker leases one and keeps renewing the lease. If it stops, someone else gets the job (`services/jobs.py`). Imports and exports run inside the API.
- **Training uses frozen versions.** Labels change all the time, so each run gets a snapshot (`services/snapshots.py`).
- **Models always run as ONNX,** including for scoring, so the score is for the file people download.
- **Files go through the API.** The storage is never reachable from outside.
- **No AGPL or GPL packages.** `scripts/licenses.py` checks this in CI.

## Set up

You need Linux or WSL, Docker, Python 3.11 and Node 24.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
npm ci --prefix frontend
```

To work on the web app or the API, start the whole system once and run the part you are changing yourself:

```bash
./scripts/setup.sh --address localhost --email admin@example.com --gpu none
docker compose up -d --build
VF_API=https://localhost npm run dev --prefix frontend     # http://localhost:5173
docker compose up -d --build api                           # after changing the API
```

## Tests

| Command | Tests |
|---|---|
| `./scripts/lint.sh` | Style, types and shell scripts |
| `./scripts/test-backend.sh` | The backend, on a real Postgres and storage that it starts itself |
| `npm test --prefix frontend` | Web app logic |
| `cd worker && pytest` | Worker logic. Needs `worker/requirements.txt` and PyTorch |
| `./scripts/test-stack.sh` | A running installation: training, a second worker, a crash, backup and restore. **Deletes its data** |
| `cd frontend && E2E_URL=https://localhost E2E_PASSWORD=… npm run e2e` | The web app in a real browser, with accessibility checks |
| `./scripts/audit.sh` | Known vulnerabilities |

CI runs all of them. For `test-stack.sh`, set up with `--address 172.17.0.1 --email admin@example.com` so that the second worker can reach the server, and set `WORKER_IMAGE=visionforge-worker:1.0.0` in `.env`.

## Common changes

**The database.** Change `models.py`, then create a migration and read it before committing:

```bash
cd backend/src && python -m app.cli makemigration "add something"
```

A test fails if the models and migrations differ.

**Dependencies.** Edit a `requirements*.in` file and run `./scripts/lock.sh`. Everything is pinned with checksums.

**An API route.** Every route needs a role. A test fails for a route that allows someone it should not, so add new ones to the list in `backend/tests/test_access.py`.

**The interface.** Use the components in `frontend/src/components/ui.tsx`. Write for someone who does not know machine learning. Keep the number of options low.

## Pull requests

Branch from `main`, keep the change focused, add a test, and update `CHANGELOG.md` and the docs. For interface changes, attach a screenshot.

## Releasing

1. Set the version in `backend/src/app/settings.py`, `worker/src/vf_worker/__init__.py`, `compose.yml`, `.env.example`, `backend/src/app/install-worker.sh`, the two `pyproject.toml` files and `frontend/package.json`.
2. Update `CHANGELOG.md`, and `THIRD_PARTY.md` if dependencies changed.
3. Push a tag such as `v1.0.0`. CI tests it, publishes the images and drafts a release.
4. Install it on a clean machine, then publish the draft.
