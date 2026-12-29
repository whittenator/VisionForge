# VisionForge v1.0: Plan

Findings (A1, B1, ...) refer to `spec.md`. Work items are in `tasks.md`.

## Order of work

| Phase | Goal | Size | Depends on |
|---|---|---|---|
| 1. Make it run | Clean install works, proven by a test on real services | M | none |
| 2. Correct core loop | Labels, versions, training, scores and imports can be trusted | L | 1 |
| 3. Replace YOLO | No AGPL code; boxes, masks and keypoints train on RF-DETR | L | 1, 2 |
| 4. Secure and operable | Invite-only access, roles, TLS, backups | M | 1 |
| 5. Simplify the UI | A new user gets from images to a model without help | L | 2 |
| 6. Remote GPU workers | One command connects a second machine | L | 1, 3, 4 |
| 7. Active learning | Model picks images, user labels, model improves | M | 2, 3, 5 |
| 8. Video | Label an object once and track it through a clip | L | 2, 3, 5 |
| 9. Release | Release candidate, rehearsal, docs, 1.0 | M | all |

Sizes are relative (M medium, L large), not durations. Phase 4 can run alongside 2 and 3. Every phase ends with its browser or stack test running in CI.

**If the date matters more than scope:** phases 1 to 5 plus 9 make a usable image-only 1.0. Video is the largest new feature and the best candidate to move to 1.1.

## Decided

RF-DETR replaces YOLO, SeaweedFS replaces MinIO, workers connect only through the API, video moves to 1.1, and there is no older installation to upgrade.

## What was built differently from this plan

With no installation to upgrade and workers using only the API, much of the old structure had no purpose left. It was rebuilt instead of repaired:

| Planned | Built | Why |
|---|---|---|
| Keep Celery and Redis | Jobs are rows in Postgres | Workers no longer talk to a queue. Two fewer systems to run and secure |
| Short-lived storage links for workers and browsers | Files go through the API | The storage never needs an address of its own |
| Grafana dashboards | Problems shown in the app; optional Prometheus | Grafana is AGPL |
| Postgres with pgvector | Plain Postgres | Image vectors are compared in memory during a round |
| Workspaces, datasets and versions | One set of images per project, with automatic versions | One team does not need the extra levels |
| Large RF-DETR sizes | Nano, Small and Medium | Three clear choices |
| Keypoint training | Points can be labeled and exported | It is a preview in RF-DETR. Moved to 1.1 |
| Separate Compose files for production | One Compose file, always production | Fewer ways to get it wrong |

## The decisions in detail

### 1. Storage: replace MinIO with SeaweedFS
Apache-2.0, S3-compatible, and it handled upload, download and signed links in this review with the existing client. Garage is AGPL; RustFS is newer. Browser uploads (CORS) still need testing. Pin the version and keep any S3 service usable through settings.

### 2. Models: RF-DETR for boxes, masks and keypoints; timm for classification
Its own license table lists as Apache-2.0: Nano to Large detection, all segmentation sizes, and keypoints (marked **preview**). Never install `rfdetr[plus]`, whose models carry a different license. Existing YOLO models will not carry over and must be retrained.

- Prove it first with a spike: train, resume, ONNX export and memory use on a real GPU.
- Drop keypoint *training* from 1.0 if the preview proves unstable; keep keypoint labeling.
- Check the license of each timm weight offered; they vary.

### 3. Remote workers: talk only to the VisionForge API
The worker asks the API for work over HTTPS, gets short-lived links for data and models, and reports progress. It never holds database, queue or storage credentials.

The alternative, sending those credentials to each worker, is less work but exposes the database and queue to every GPU machine. Not recommended.

### 4. Access: invite-only
The first administrator comes from setup. Everyone else joins by a link the administrator copies, so no mail server is needed. The default workspace follows normal roles.

### 5. Dataset versions: one editable draft plus frozen snapshots
Uploads and labels go to the draft. A snapshot freezes the image list and labels without duplicating image files. Training always uses a snapshot, created automatically.

### 6. Video tracking: interpolation first, then automatic
Keyframes with interpolation work without a GPU. Automatic tracking uses the project's own detector with ByteTrack (Roboflow `trackers`, Apache-2.0). SAM 2 (Apache-2.0 repository) is a candidate for after 1.0.

## Target UI

Four sections: **Projects, Models, Workers, Settings** (administrators only). Inside a project:

`Images -> Label -> Train -> Results`

- One **Add data** button takes images, video or a labeled archive.
- **Images** is a thumbnail gallery filtered by label status, class and split.
- **Label** opens the next unlabeled image. "Done" marks it labeled and moves on.
- **Train** asks for speed or accuracy and where to run. The rest is under Advanced.
- **Results** shows the score in plain words, the worst mistakes, and "Improve this model", which starts active learning.
- Each step shows the next action. Text meets 4.5:1 contrast, and names replace IDs everywhere.

## Risks

| Risk | Response |
|---|---|
| RF-DETR is heavier than small YOLO models, especially on CPU | Phase 3 spike before removing YOLO; state GPU needs in the docs |
| Pretrained weights need internet access | Cache in storage; support a manual offline download |
| Someone already runs an older database | Confirm first; if so, add a tested upgrade path |
| Worker redesign takes longer than expected | Local GPU training on the main server is unaffected |

## References

- [MinIO images removed (Grafana Mimir)](https://github.com/grafana/mimir/pull/16576), [Milvus issue](https://github.com/milvus-io/milvus/issues/53430)
- [RF-DETR README and license table](https://github.com/roboflow/rf-detr)
- [Roboflow trackers](https://github.com/roboflow/trackers), [SAM 2](https://github.com/facebookresearch/sam2), [SeaweedFS](https://github.com/seaweedfs/seaweedfs)
