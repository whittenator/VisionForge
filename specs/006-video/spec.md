# VisionForge 1.1: video

**Date:** 2026-12-29 · **Status:** in progress. Continues phase 8 of `specs/005-v1-release/tasks.md`.

## Decided by the owner
- Label objects in video to train better models, **and** run a trained model on a video.
- Follow objects by labeling a few frames and filling in between, or with the project's own model. No extra AI model.
- Object tracking for boxes ("Find objects") only. Other projects can use single frames.
- Typical videos are long recordings: 30 minutes to several hours.

## How it works for people
1. **Add a video.** Large uploads continue where they stopped if the connection drops.
2. **Pick a section.** An overview of the whole recording shows where something happens. Choose start, end and how many frames per second to keep.
3. **Track objects.** Draw a box, move to a later frame, correct it. Boxes in between are filled in. Or let the model track, then correct it.
4. **Use the frames.** Finishing a section turns frames into normal images with labels, ready for training, review and active learning.
5. **Run a model on a video.** The result is a video with the objects marked, a count per class, a timeline and a spreadsheet file.

## Design

**Still frames instead of video playback.** Browsers cannot play many camera formats and cannot jump to an exact frame. The worker cuts a section into JPEG images, and the player shows those. Labels always belong to exactly one picture. A section has at most 3,000 frames.

**Workers decode, the API does not.** Reading a video file someone uploaded is the riskiest step, and workers have no access to the database or storage. The API only checks that the file starts like a video. Playlists are refused, because they can point to other files.

**Files are stored in parts of 16 MB.** This makes uploads resumable and lets workers retry one part.

**Tracks are keyframes.** Between two keyframes a box moves in a straight line. After the last one it stays, until a keyframe that says the object is gone. Results from a model are reduced to the few keyframes that describe them, so they are easy to correct.

**One section stays in one part of the data.** Neighboring frames look alike, so spreading them over training and test images would make scores look better than they are. If there is only one section, it is cut by time.

**No new packages.** OpenCV in the worker reads the common formats and writes VP8 (WebM), both under the LGPL. The tracker is our own, after the published ByteTrack method, because the ready-made package needs a second, conflicting copy of OpenCV.

## Not in 1.1
- Tracking outlines, SAM 2, live camera streams, sound
- Running a "Sort whole images" model on a video
- Importing tracks from other tools

## Done when
| # | Goal |
|---|---|
| 1 | A large upload continues after an interruption |
| 2 | Sections come from the right moment, also in files with uneven frame times |
| 3 | An object labeled in two frames is tracked in between, corrected, and used in training |
| 4 | The model tracks objects by itself, and keeps apart two objects that pass each other |
| 5 | A model runs on a whole video, and the result plays in the browser |
| 6 | Frames of one section never end up in both training and test images, unless it is the only one |
| 7 | All of this works on the real stack in CI, with accessibility checks |
| 8 | An existing 1.0 installation upgrades without losing data |
