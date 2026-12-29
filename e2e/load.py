"""Measures how a team of people labeling at once is served.

    python e2e/load.py URL EMAIL PASSWORD [IMAGES] [PEOPLE] [SECONDS]

Fills a project, then lets everyone browse, open images and save labels without a pause,
which is far busier than real people are. Removes the project again.
"""

from __future__ import annotations

import io
import random
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from PIL import Image
from stack import Stack

SLOW_MS = {"save labels": 500, "open image": 500, "gallery": 1000, "project": 1000}


def photo(seed: int) -> bytes:
    """About the size and detail of a compressed camera picture."""
    noise = Image.frombytes("RGB", (160, 120), random.Random(seed).randbytes(160 * 120 * 3))
    out = io.BytesIO()
    noise.resize((1920, 1440)).save(out, "JPEG", quality=85)
    return out.getvalue()


def main(url: str, email: str, password: str, images: int, people: int, seconds: int) -> None:
    owner = Stack(url, email, password)
    body = {"name": f"load {time.time():.0f}", "task": "detect", "classes": ["a", "b"]}
    project = owner("POST", "/api/projects", json=body)
    base, classes = f"/api/projects/{project['id']}", [c["id"] for c in project["classes"]]
    times: dict[str, list[float]] = defaultdict(list)

    def timed(name: str, *args: str, **kwargs: object) -> object:
        start = time.perf_counter()
        result = person_call(*args, **kwargs)
        times[name].append((time.perf_counter() - start) * 1000)
        return result

    stacks = [Stack(url, email, password) for _ in range(people)]

    def person_call(index: str, method: str, path: str, **kwargs: object) -> object:
        return stacks[int(index)](method, path, **kwargs)

    # Different bytes, so that nothing is skipped as a duplicate.
    pictures = [photo(n) for n in range(20)]

    def add(n: int) -> str:
        data = pictures[n % 20] + n.to_bytes(4, "big")
        files = {"file": (f"{n:05}.jpg", data)}
        return timed("upload", str(n % people), "POST", f"{base}/images", files=files)["id"]  # type: ignore[index]

    started = time.monotonic()
    with ThreadPoolExecutor(people) as pool:
        ids = list(pool.map(add, range(images)))
    size = sum(map(len, pictures)) / 20 / 1e6
    print(f"{images} images of {size:.1f} MB in {time.monotonic() - started:.0f} s", flush=True)

    end = time.monotonic() + seconds

    def work(person: int) -> None:
        me, rng = str(person), random.Random(person)
        mine = ids[person::people]
        while time.monotonic() < end:
            image = rng.choice(mine)
            timed("project", me, "GET", base)
            timed(
                "gallery", me, "GET", f"{base}/images?page={rng.randint(1, max(1, images // 60))}"
            )
            opened = timed("open image", me, "GET", f"/api/images/{image}")
            timed("picture", me, "GET", f"/api/images/{image}/file")
            for _ in range(10):
                timed("thumbnail", me, "GET", f"/api/images/{rng.choice(ids)}/thumb")
            labels = [
                {
                    "type": "box",
                    "class_id": rng.choice(classes),
                    "geometry": {"x": 10 * n, "y": 10, "w": 50, "h": 50},
                }
                for n in range(20)
            ]
            change = {"labels": labels, "revision": opened["revision"], "done": True}  # type: ignore[index]
            timed("save labels", me, "PUT", f"/api/images/{image}/labels", json=change)

    with ThreadPoolExecutor(people) as pool:
        list(pool.map(work, range(people)))

    print(f"{people} people at once for {seconds} s, times in ms")
    slow = []
    for name, values in times.items():
        p95 = statistics.quantiles(values, n=20)[-1]
        print(
            f"  {name:12} {len(values):6} requests  middle {statistics.median(values):6.0f}  95% under {p95:6.0f}"
        )
        if p95 > SLOW_MS.get(name, float("inf")):
            slow.append(name)
    owner("DELETE", base)
    if slow:
        sys.exit(f"Too slow: {', '.join(slow)}")


if __name__ == "__main__":
    numbers = [int(n) for n in sys.argv[4:]] + [2000, 10, 30][len(sys.argv[4:]) :]
    main(*sys.argv[1:4], *numbers)
