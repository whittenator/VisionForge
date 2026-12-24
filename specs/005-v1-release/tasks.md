# VisionForge v1.0: Tasks

Nothing here has been started. IDs in brackets refer to `spec.md`.

## Phase 1: Make it run
- [ ] T101 Replace MinIO with pinned SeaweedFS in Compose; test browser uploads [A1]
- [ ] T102 Use a pinned `pgvector/pgvector:pg17` image [A2]
- [ ] T103 Repair migration 0002; add one that brings the schema in line with the models [A3, A4]
- [ ] T104 Fix upload signing; add a public storage address setting [A5, A8]
- [ ] T105 One queue configuration shared by API and worker [A6]
- [ ] T106 All jobs use the shared database session; remove the SQLite fallback [A7]
- [ ] T107 Ship the agent installer inside the backend image [A9]
- [ ] T108 CI: migrate an empty Postgres and fail if models and schema differ
- [ ] T109 CI: start the Compose stack and run upload, label, train
- [ ] T110 Make `lint_all.sh` fail on errors; lint TypeScript; add a type check; fix what they find
- [ ] T111 Repair the integration, contract and performance tests and run them in CI
- [ ] T112 Pin Python and image versions; commit the npm lockfile [C10]

**Done when:** a clean clone starts with the documented commands and T109 passes.

## Phase 2: Correct core loop
- [ ] T201 "Done" in the annotator marks an image labeled, including "nothing here" [B1]
- [ ] T202 Draft and snapshot versions; enforce the lock everywhere [B5]
- [ ] T203 Correct training data: skip unlabeled and rejected, fail on missing files, real masks and keypoints, store image size at upload [B8]
- [ ] T204 Fix evaluation; use a standard COCO metric; zero samples is an error [B2, B3, B4]
- [ ] T205 Real ONNX detection results; test that ONNX and PyTorch agree [B4]
- [ ] T206 A job without its output fails, and says why [B9]
- [ ] T207 Job list, logs, errors, cancel, retry; keep run and job status in step [B10]
- [ ] T208 Import and export images with labels for COCO and YOLO; remove or finish other formats [B6, B7]
- [ ] T209 Delete with confirmation for all main objects; class editor [B11]
- [ ] T210 Validate storage keys on upload confirmation [C6]

**Done when:** a small known dataset gives a known score, and export then import loses nothing.

## Phase 3: Replace YOLO
- [ ] T301 Spike: RF-DETR train, resume, ONNX export, memory and speed on a GPU
- [ ] T302 RF-DETR trainer for boxes and masks; keypoints if stable
- [ ] T303 Move prediction, suggestions, evaluation and scoring to the new models
- [ ] T304 Remove Ultralytics from code, images, UI, settings and docs [C11]
- [ ] T305 CI license check that blocks AGPL and GPL additions
- [ ] T306 Choose and add a LICENSE; list third-party licenses, including weights

**Done when:** the full loop passes with no AGPL package in any image.

## Phase 4: Secure and operable
- [ ] T401 Close public sign-up; invite links; roles apply in every workspace [C1, B22]
- [ ] T402 Change role, remove, disable, reset password [B23]
- [ ] T403 Administrator-only worker management and cache clearing [C2]
- [ ] T404 Setup script generates secrets; production refuses example values [C3]
- [ ] T405 Real logout, token revocation, working lifetime settings [C4]
- [ ] T406 Limit only sign-in and similar calls, per user and address, in Redis; trust the proxy correctly [C5]
- [ ] T407 `compose.prod.yml`: TLS proxy, built frontend, only HTTPS published, Redis password [C7, C8]
- [ ] T408 Backup, restore and upgrade scripts, tested in CI [C9]
- [ ] T409 Update vulnerable packages; scan in CI [C10]
- [ ] T410 Audit log for administrator actions; alerts for failed jobs, full disk and offline workers
- [ ] T411 Permission test for every endpoint and role

**Done when:** T411 passes and a backup restores on a second machine.

## Phase 5: Simplify the UI
- [ ] T501 Readable colors and sizes; automated accessibility check
- [ ] T502 New navigation and project workspace from `plan.md`
- [ ] T503 Image gallery with thumbnails, filters and bulk actions
- [ ] T504 One "Add data" flow; remove the duplicate pages
- [ ] T505 Annotator: zoom, pan, fit to window, autosave, "Done and next"; split the large component
- [ ] T506 Simple training form with Advanced section; sensible device default
- [ ] T507 Results page: score, charts, worst mistakes, next step
- [ ] T508 Consistent loading, empty, error and "not found" screens; real status light
- [ ] T509 Correct counts; names instead of IDs
- [ ] T510 Watch someone new use it, then fix what stops them

**Done when:** a new user goes from images to a trained model without help.

## Phase 6: Remote GPU workers
- [ ] T601 Worker API: claim job, renew claim, progress, finish, with short-lived data links
- [ ] T602 Agent pulls work from the API; remove direct database, queue and storage use [B19]
- [ ] T603 "Online" means able to run a job; return jobs from lost workers to the queue
- [ ] T604 Build and publish versioned agent images; check version compatibility [B20]
- [ ] T605 Disable, remove, re-key and view logs in the UI; no orphans; reserve workers safely [B21]
- [ ] T606 Test on real NVIDIA hardware. Mark AMD experimental unless tested

**Done when:** a job runs on a second machine, and unplugging it mid-job recovers cleanly.

## Phase 7: Active learning
- [ ] T701 Fix Resolve; finishing an image resolves it automatically [B14]
- [ ] T702 Choose a model; score all images in the background, per model [B15]
- [ ] T703 Correct diversity selection using stored embeddings [B16]
- [ ] T704 Label queue with thumbnails and model suggestions, excluding labeled images [B17]
- [ ] T705 "Retrain and compare" on the same test images [B18]

**Done when:** one full round runs from the UI and shows before and after scores.

## Phase 8: Video
- [ ] T801 Upload with progress; extraction with preview, clear interval, no duplicates [B12]
- [ ] T802 Tracks data model: object ID, keyframes, visibility
- [ ] T803 Player with timeline and frame stepping
- [ ] T804 Keyframes with interpolation; split, merge and end tracks [B13]
- [ ] T805 Automatic tracking with the project's detector, then correction
- [ ] T806 Keep frames of one clip in the same split; export track IDs

**Done when:** an object labeled in one frame is tracked, corrected, and used in training.

## Phase 9: Release
- [ ] T901 Install, upgrade, backup, worker and user guides; correct README and CLAUDE.md
- [ ] T902 Load test with an agreed dataset size and team size
- [ ] T903 Security review of the release candidate
- [ ] T904 Tagged builds, changelog, release candidate used on a real project
- [ ] T905 Check every "Definition of done" item in `spec.md`, then tag 1.0
