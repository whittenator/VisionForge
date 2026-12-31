# VisionForge: notes for AI assistants

A self-hosted web app for one team: label images, train a model, see its mistakes, improve it. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. It has the structure, the design rules and all commands.

## Before you finish a change

```bash
./scripts/lint.sh
./scripts/test-backend.sh                # backend changes
npm test --prefix frontend               # web app changes
(cd worker && pytest)                    # worker changes
```

Changes that touch training, workers, Compose or the scripts also need `./scripts/test-stack.sh` on a test installation.

## Where things are

- `backend/src/app/api/*.py`: one file per topic. Routes check the role and input, then call `services/`.
- `backend/src/app/services/`: the logic. `jobs.py` is the queue, `snapshots.py` freezes training data, `archives.py` imports and exports, `rounds.py` is active learning, `videos.py` and `tracks.py` are video.
- `backend/src/app/models.py`: all tables. Project → images (with labels as JSON), videos → clips ("sections" in the app) → tracks, classes, snapshots, runs, models, evaluations, rounds. Jobs and workers stand alone.
- `worker/src/vf_worker/main.py`: asks for jobs. `job.py` runs each in a child process. `training.py`, `scoring.py`, `predictor.py`, `video.py` and `tracking.py` do the work.
- How boxes between keyframes are filled in is written twice, in `services/tracks.py` and `frontend/src/lib/tracks.ts`, with the same test cases. Change both.
- `frontend/src/pages/`: one file per page. `lib/queries.ts` loads data, `lib/editor.ts` is the annotator's logic without React, `components/ui.tsx` has the shared parts.

## Conventions

- Python 3.11, type hints, absolute imports, lines up to 100 characters.
- Comments say why, not what. Prefer less code.
- Times are UTC and timezone-aware. Keys are UUIDs.
- Changes to the server from the web app go through `useChange`, reads through React Query. Never call `fetch` directly.
- State-changing requests need the `X-Requested-With` header. Sessions are HttpOnly cookies.
- Text people see: short, plain, no jargon. Errors say what to do next.
- Colors come from the tokens in `styles.css`. Text needs a contrast of at least 4.5 to 1. The browser tests check this.

## Do not

- Add AGPL or GPL packages, including Ultralytics.
- Give workers access to the database or storage, or publish more ports than 80 and 443.
- Unpickle files that came from somewhere else. Load weights with `weights_only=True`, or check their SHA-256 first (`weights.py`).
- Edit `requirements*.txt` by hand. Use `./scripts/lock.sh`.
- Skip or weaken a test to make it pass.
