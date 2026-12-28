# VisionForge v1.0: Production Readiness Review

**Date:** 2026-12-24 · **Status:** approved and built, except video, which moved to 1.1. This is the review of the old code; `tasks.md` has what was done
**Supersedes:** `AUDIT.md` and `specs/production-readiness-audit.md`, whose "fixed" claims did not hold up against a real Postgres and object store.

## Verdict

**Not ready to release.** A fresh install following the README cannot start. With the startup faults patched in a throwaway copy, a detection model did train, but labels, evaluation, dataset snapshots and imports gave wrong or no results. The design is sound and most pieces exist, so this is a repair and completion job, not a rewrite.

The common cause: tests use SQLite tables built from the Python models, with storage and the job queue switched off. The real migrations, Postgres, storage and queue were never exercised together.

## Release scope (agreed)

- Self-hosted with Docker Compose, for one team.
- Must work in 1.0: image labeling to training, active learning, remote GPU workers. Video was moved to 1.1.
- No AGPL dependencies, so Ultralytics YOLO must be replaced.

## How this was checked

Evidence tags: **[ran]** reproduced by running it; **[read]** found in code, not reproduced.

Ran on a scratch copy: Compose services, API, Celery worker, frontend, and an agent in its own container, plus the test, lint, type and audit tools. MinIO could not be downloaded, so SeaweedFS stood in for it.

**Not tested:** GPU training, AMD, building the agent images, classification/segmentation/pose training, load or large datasets, TLS, and upgrades of an existing installation.

## A. Blockers: a fresh install does not work

| # | Finding | Evidence |
|---|---|---|
| A1 | `minio/minio` can no longer be pulled from Docker Hub, and the community edition is unmaintained. Compose cannot start. | [ran], web |
| A2 | Postgres exits on first start: the init script needs `vector`, which `postgres:17` lacks. A second start hides this. | [ran] |
| A3 | Migration `0002` adds `jobs` columns that `0001` already created. The API exits on any empty Postgres database. | [ran] |
| A4 | Migrations do not match the models. `assets.meta_data` and columns in `al_runs`, `al_items`, `tracks` and `annotation_schemas` are missing. Listing a dataset's images returns 500. | [ran] |
| A5 | Every upload fails: `presign_put_url` passes an integer where the storage client needs a `timedelta`. | [ran] |
| A6 | Jobs go to queue `default`; the Compose worker listens only on `celery`. Jobs stay "queued" forever. | [ran] |
| A7 | Most job code ignores `POSTGRES_*` and falls back to an empty SQLite file when `DATABASE_URL` is unset, as in `.env.example`. | [ran] |
| A8 | Upload and image links are signed for `minio:9000`, a name browsers cannot resolve. | [read] |
| A9 | The agent installer script is outside the backend image's build context, so its download endpoint cannot find it. | [ran] path check |

## B. Incomplete or wrong features

### Images: label to train
| # | Finding | Evidence |
|---|---|---|
| B1 | Saving labels only sets `in_progress`. Nothing in the UI calls `mark-labeled`, so labeled images never count as labeled. | [ran] API, [read] UI |
| B2 | As a result, evaluation finds 0 samples and still reports "succeeded". | [ran] |
| B3 | With labeled samples, evaluating the PyTorch detector fails: images are saved without a file extension. | [ran] |
| B4 | Evaluating the ONNX detector reports mAP 0.0909 with precision and recall 0. That is a formula artifact (1/11), not a score. | [ran] |
| B5 | Snapshots copy no images or labels, become "latest", and still accept uploads though "locked". | [ran] |
| B6 | COCO import returns 500 (invalid author ID). Import also never uploads the images. | [ran] / [read] |
| B7 | Export contains labels but no images. Four advertised formats need `datumaro`, which is not installed. | [ran] / [read] |
| B8 | Training data: unlabeled images get the first class, rejected labels are used, missing files become empty files, and polygons become empty boxes. | [read] |
| B9 | Training can report success with no saved model. | [read] |
| B10 | No way to cancel, retry or list jobs, or to see logs. Error text is not returned by the jobs API. | [read] |
| B11 | No delete for projects, datasets, images, runs or models. No class editor in the UI. | [read] |

### Video
| # | Finding | Evidence |
|---|---|---|
| B12 | Frame extraction works, but running it twice duplicates every frame. | [ran] |
| B13 | No player, object tracks, interpolation or tracking. A `Track` table exists but is unused. | [read] |

### Active learning
| # | Finding | Evidence |
|---|---|---|
| B14 | "Resolve" fails with 405: the page sends POST, the API expects PUT. | [ran] API |
| B15 | The page never sends a model, so "uncertainty" selection is random. | [read] |
| B16 | "Diverse" ignores stored embeddings, compares file names, and uses the wrong distance rule. | [read] |
| B17 | Already-labeled images are selected again (follows from B1). | [ran] |
| B18 | No scoring button and no label, retrain, compare loop. | [read] |

### Remote GPU workers
| # | Finding | Evidence |
|---|---|---|
| B19 | The install command supplies no queue, database or storage settings. The worker shows **ONLINE** but cannot reach the queue, and its job waits forever. | [ran] |
| B20 | Nothing in the repo publishes the `visionforge/agent` images the installer pulls. | [read] |
| B21 | The UI cannot disable, delete or re-key a worker. A failed setup leaves an orphan entry. | [read] |

### Team administration
| # | Finding | Evidence |
|---|---|---|
| B22 | "Send Invite" is a stub whose message says it is not implemented. | [read] |
| B23 | No role change, member removal, account disable, or password change/reset. | [read] |

## C. Security and operations

| # | Finding | Evidence |
|---|---|---|
| C1 | Anyone who can reach the site can sign up and edit projects in the default workspace, where projects go by default. | [ran] |
| C2 | Any signed-in user can add, change or remove workers, and make the server probe other hosts. | [ran] add/probe, [read] rest |
| C3 | Production mode accepts the example `SECRET_KEY` and storage secret. | [ran] |
| C4 | Tokens still work after logout. Token lifetime settings are ignored. | [ran] / [read] |
| C5 | The sign-in limiter covers all `/auth/*` calls: about 10 page loads in a minute returns 429. Behind a proxy a whole team may share one limit. | [ran] / [read] |
| C6 | Upload confirmation accepts any storage key, so it can point at objects outside the dataset. | [ran] accepted |
| C7 | Database, unauthenticated Redis, storage and monitoring ports are published. No TLS. | [read] |
| C8 | Compose runs the development web server; there is no production Compose file. | [read] |
| C9 | No backup, restore or upgrade procedure. | [read] |
| C10 | Dependencies are not pinned and there is no npm lockfile. npm audit: 10 issues (3 critical, 3 high), some in dev tools only. pip-audit: 7 entries in 4 packages. | [ran] |
| C11 | Ultralytics is AGPL-3.0 and is the default and only detection trainer. The repo has no LICENSE file. | [ran] |

## D. Is the UI simple and easy to use?

**Not yet.** It looks consistent, and the annotator is a good base (shortcuts, undo, suggestions). A new user would struggle:

- **Hard to read.** 31 of 58 text items on the dataset page are below the 4.5:1 contrast minimum, mostly at 2.4:1, including the main menu. [ran]
- **You cannot see your images.** There is no gallery. Active learning lists images by raw ID. [ran]
- **Too many places.** Eight top-level sections named by technical concept, and several overlapping upload and import paths. [ran]
- **Wrong information.** The project page shows 0 assets for a dataset that has images. The "ONLINE" light in the header is hard-coded. [ran] / [read]
- **Expert-first training.** The form opens with framework, split ratios and seed, and defaults to CPU. [ran]
- **No guidance.** Nothing shows the next step. [ran]
- **Dead ends.** Unknown addresses show a blank page, and many errors only reach the browser console. [ran] / [read]

## E. Quality gates

| Check | Result |
|---|---|
| Backend unit, agent, frontend unit tests | Pass, 63% backend coverage, but not against real services |
| Integration, contract and performance tests | 3, 12 and 2 failures; CI never runs them. At least some are outdated tests that do not sign in |
| Ruff (latest version) | 35 errors |
| TypeScript check | 14 errors; not in CI |
| Frontend lint | Skips all TypeScript files, which is most of the app |
| `scripts/lint_all.sh` | Always exits 0, even with errors |

## Definition of done for 1.0

| # | Goal | State |
|---|---|---|
| 1 | On a clean machine, the documented install reaches a working sign-in page | Done, in CI |
| 2 | A browser test on the real stack: create, upload, label, train, score, export | Done, in CI, with accessibility checks on every page |
| 3 | The same for an active learning round and a job on a second worker | Done, in CI. The second worker ran on the same machine, connected by the real install command |
| 4 | No AGPL package in any shipped image | Done, checked in CI |
| 5 | A stranger cannot create an account, and each role can do only what it should | Done. Every route is tested with every role |
| 6 | Backup and restore has been rehearsed | Done, in CI |
| 7 | Someone new to the product completes item 2 without help | **Open.** Needs a person |

Also measured: with 5,000 images and 10 people working without a pause, 95% of page requests took under 0.16 s (4 cores, no GPU).

**Not tested:** real NVIDIA or AMD GPUs, the build of the AMD image, a public certificate from Let's Encrypt, and use on a real project.
