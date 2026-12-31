"""The process that does the actual work, one job at a time.

It reads jobs as JSON lines on stdin. Everything it prints becomes the job's log,
except lines starting with MARK, which carry progress and results.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any

from vf_worker.client import Client, JobClient, LeaseLost

MARK = "\x1e"


class JobError(Exception):
    """A problem worth explaining to the person who started the job."""


class Context:
    """What a job needs: its input, its folder and a way to report back."""

    def __init__(self, client: Client, job: dict[str, Any], folder: Path, gpu: bool) -> None:
        self.server = JobClient(client, job["id"], job["attempt"])
        self.payload: dict[str, Any] = job["payload"]
        self.folder = folder
        self.gpu = gpu

    def progress(self, fraction: float, message: str = "") -> None:
        emit(progress=round(fraction, 4), message=message)

    def history(self, row: dict[str, Any]) -> None:
        emit(history=row)


def emit(**event: Any) -> None:
    sys.stdout.write(f"\n{MARK}{json.dumps(event)}\n")
    sys.stdout.flush()


def run(ctx: Context, kind: str) -> dict[str, Any]:
    # Imported here so that a prediction does not wait for the training libraries.
    if kind == "train":
        from vf_worker import training

        return training.run(ctx)
    from vf_worker import scoring, video

    handlers = {
        "evaluate": scoring.evaluate,
        "score": scoring.score,
        "embed": scoring.score,
        "predict": scoring.predict,
        "video": video.look_through,
        "clip": video.cut,
        "track": video.track,
        "video_run": video.run_model,
    }
    return handlers[kind](ctx)


def explain(exc: BaseException) -> str:
    text = str(exc)
    if "out of memory" in text.lower():
        return "The GPU ran out of memory. Try a smaller model size, batch size or resolution."
    if isinstance(exc, JobError):
        return text
    return f"{type(exc).__name__}: {text}"


def main() -> None:
    client = Client()
    for line in sys.stdin:
        job = json.loads(line)
        folder = Path(job["folder"])
        folder.mkdir(parents=True, exist_ok=True)
        try:
            emit(result=run(Context(client, job, folder, job["gpu"]), job["type"]))
        except LeaseLost:
            emit(lost=True)
        except Exception as exc:
            if not isinstance(exc, JobError):
                traceback.print_exc(file=sys.stdout)
            emit(error=explain(exc))


if __name__ == "__main__":
    main()
