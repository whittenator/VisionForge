"""Reading videos and following objects."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from vf_worker import config, scoring, tracking, video
from vf_worker.job import JobError

SIZE = (320, 240)


def write_video(path: Path, seconds: float, fps: float = 25) -> Path:
    """A video in which the color of the picture tells the time: 10 levels of gray a second."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, SIZE)
    for n in range(round(seconds * fps)):
        writer.write(np.full((SIZE[1], SIZE[0], 3), min(250, int(n / fps * 10)), np.uint8))
    writer.release()
    return path


class Server:
    """Holds one video and collects what a job sends."""

    def __init__(self, path: Path) -> None:
        self.data, self.files = path.read_bytes(), dict[str, bytes]()
        self.asked = 0

    def video_part(self, number: int) -> bytes:
        self.asked += 1
        half = len(self.data) // 2
        return self.data[:half] if number == 0 else self.data[half:]

    def send(self, name: str, data: bytes) -> None:
        self.files[name] = data

    def upload(self, name: str, path: Path) -> None:
        self.files[name] = path.read_bytes()

    def frame(self, number: int) -> bytes:
        return self.files[f"{number:06}.jpg"]


def context(server: Server, folder: Path, **payload: Any) -> Any:
    about = {"id": "v", "parts": 2, "size": len(server.data)}
    about["info"] = {"fps": 25, "duration": 10, "width": 320, "height": 240}
    return SimpleNamespace(
        payload={"video": about, "model": {"threshold": 0.5}, **payload},
        server=server,
        folder=folder,
        progress=lambda *_: None,
    )


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    return tmp_path


def level(data: bytes | np.ndarray) -> float:
    if isinstance(data, bytes):
        data = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return float(data.mean())


def test_overview(data: Path) -> None:
    server = Server(write_video(data / "a.mp4", 10))
    info = video.look_through(context(server, data))
    assert info == {
        "fps": 25, "duration": 10, "width": 320, "height": 240, "interval": 1, "pictures": 10,
    }  # fmt: skip
    assert [round(level(server.files[f"{n}.jpg"]) / 10) for n in range(10)] == list(range(10))


def test_sections_come_from_the_right_moment(data: Path) -> None:
    server = Server(write_video(data / "a.mp4", 20))
    capture = cv2.VideoCapture(str(data / "a.mp4"))
    real = [level(capture.read()[1]) for _ in range(500)]
    ctx = context(server, data, clip={"start": 12.0, "end": 14.0, "fps": 5})
    assert video.cut(ctx) == {"frames": 10}
    shown = [level(server.files[f"{n:06}.jpg"]) for n in range(10)]
    assert shown == pytest.approx([real[300 + 5 * n] for n in range(10)], abs=0.5)
    video.cut(ctx)
    assert server.asked == 2, "the second job uses the video that is already here"


def test_the_last_moment_of_a_video(data: Path) -> None:
    server = Server(write_video(data / "a.mp4", 3))
    ctx = context(server, data, clip={"start": 2.0, "end": 3.0, "fps": 25})
    assert video.cut(ctx) == {"frames": 25}


def test_a_section_with_nothing_in_it(data: Path) -> None:
    server = Server(write_video(data / "a.mp4", 3))
    with pytest.raises(JobError, match="no readable pictures"):
        video.cut(context(server, data, clip={"start": 50.0, "end": 60.0, "fps": 5}))


def test_uneven_frame_times(monkeypatch: pytest.MonkeyPatch) -> None:
    """A camera that sends nothing while nothing moves: between frames, the last one counts."""
    times = [0.0, 0.1, 0.2, 5.0, 5.1, 9.0]

    class Capture:
        at = -1

        def grab(self) -> bool:
            self.at += 1
            return self.at < len(times)

        def get(self, what: int) -> float:
            return 25 if what == cv2.CAP_PROP_FPS else times[min(self.at, 5)] * 1000

        def retrieve(self) -> tuple[bool, int]:
            return True, self.at

        def release(self) -> None: ...

    monkeypatch.setattr(video, "open_video", lambda _: Capture())
    shown = [p for _, p in video.frames(Path("x"), 0, 100, 1)]
    assert shown == [0, 2, 2, 2, 2, 3, 4, 4, 4, 5]


@pytest.mark.parametrize(
    "content", [b"\x00\x00\x00\x20ftypisom" + b"x" * 999, b"#EXTM3U\nfile:///x"]
)
def test_unreadable_videos_get_a_clear_message(data: Path, content: bytes) -> None:
    (data / "bad").write_bytes(content)
    with pytest.raises(JobError, match="Convert it to MP4"):
        video.look_through(context(Server(data / "bad"), data))


def test_playlists_cannot_open_other_files(data: Path) -> None:
    write_video(data / "secret.mp4", 2)
    (data / "list").write_text("ffconcat version 1.0\nfile secret.mp4\n")
    with pytest.raises(JobError, match="cannot be read"):
        video.open_video(data / "list")
    video.open_video(data / "secret.mp4").release()


# ---------------------------------------------------------------- tracking


def item(x: float, y: float = 50, score: float = 0.9, class_id: str = "car") -> dict[str, Any]:
    box = {"x": x, "y": y, "w": 40, "h": 30}
    return {"type": "box", "class_id": class_id, "score": score, "geometry": box}


def follow(frames: list[list[dict[str, Any]]], fps: float = 5) -> list[tracking.Object]:
    tracker = tracking.Tracker(0.5, fps)
    gone: list[tracking.Object] = []
    for n, items in enumerate(frames):
        gone += tracker.update(n, items)[1]
    return [o for o in gone + tracker.active if tracking.is_real(o, 0.5)]


def lefts(o: tracking.Object) -> list[int]:
    return [round(b[0]) for _, b, _ in o.seen]


def test_two_objects_that_pass_each_other_keep_their_numbers() -> None:
    frames = [[item(10 * n, 50), item(200 - 10 * n, 62)] for n in range(20)]
    objects = follow(frames)
    assert len(objects) == 2
    assert sorted(map(lefts, objects)) == sorted(
        [[10 * n for n in range(20)], [200 - 10 * n for n in range(20)]]
    )


def test_hidden_and_unsure_objects_are_followed() -> None:
    frames = [[item(8 * n, score=0.9 if n < 5 or n > 12 else 0.2)] for n in range(20)]
    frames[8] = frames[9] = []
    objects = follow(frames)
    assert len(objects) == 1 and len(objects[0].seen) == 18


def test_a_fast_object_whose_boxes_do_not_touch() -> None:
    assert len(follow([[item(55 * n)] for n in range(6)])) == 1


def test_an_object_that_comes_back_much_later_is_a_new_one() -> None:
    assert len(follow([[item(50)]] * 5 + [[]] * 20 + [[item(50)]] * 5)) == 2


def test_glitches_doubles_and_classes() -> None:
    frames = [[item(50), item(51, score=0.6, class_id="van")] for _ in range(10)]
    frames[4].append(item(250))
    objects = follow(frames)
    assert [o.class_id for o in objects] == ["car"]
    apart = follow(
        [[item(50 if n % 2 else 52, class_id="car" if n < 5 else "van")] for n in range(10)]
    )
    assert {o.class_id for o in apart} == {"car", "van"}


def test_keyframes_describe_the_path_with_few_points() -> None:
    noise = np.random.default_rng(0).normal(0, 0.4, 100)
    path = [5 * min(n, 60) + noise[n] for n in range(100)]  # drives, then stops
    (o,) = follow([[item(x)] for x in path] + [[]] * 30)
    keys = tracking.keyframes(o, 130)
    assert len(keys) <= 6 and keys[-1] == {"frame": 100, "box": None, "source": "model"}
    drawn = np.interp(
        range(100), [k["frame"] for k in keys[:-1]], [k["box"]["x"] for k in keys[:-1]]
    )
    assert np.abs(drawn - path).max() <= 1.6


class Moving:
    """Finds one object that moves with the brightness of the picture."""

    classes = [{"id": "car", "name": "Größe car"}]

    def __call__(self, image: Any) -> list[dict[str, Any]]:
        return [item(float(np.asarray(image).mean()))]


def test_tracking_a_section(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring, "_model", lambda _: Moving())
    server = Server(write_video(data / "a.mp4", 10))
    clip = {"start": 0.0, "end": 10.0, "fps": 5, "frames": 50}
    video.cut(context(server, data, clip=clip))
    assert video.track(context(server, data, clip=clip)) == {"tracks": 1}
    (found,) = json.loads(server.files["tracks.json"])
    assert found["class_id"] == "car" and found["keyframes"][-1]["frame"] == 49
    assert found["keyframes"][-1]["box"]["x"] == pytest.approx(
        level(server.files["000049.jpg"]), abs=2
    )


def test_running_a_model_on_a_video(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring, "_model", lambda _: Moving())
    server = Server(write_video(data / "a.mp4", 10))
    summary = video.run_model(context(server, data, fps=5))
    assert summary["objects"] == {"Größe car": 1} and summary["duration"] == 10
    assert summary["timeline"] == {"Größe car": [1] * 50}
    rows = list(csv.DictReader(server.files["objects.csv"].decode().splitlines()))
    assert len(rows) == 50 and rows[-1]["seconds"] == "9.8" and rows[-1]["object"] == "1"
    (data / "out.webm").write_bytes(server.files["video.webm"])
    result = cv2.VideoCapture(str(data / "out.webm"))
    assert sum(1 for _ in iter(result.grab, False)) == 50
