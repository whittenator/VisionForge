"""Object storage. Only the API talks to it; browsers and workers never do."""

from __future__ import annotations

import io
import re
from collections.abc import Iterable, Iterator
from functools import lru_cache
from typing import IO, BinaryIO, cast

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from minio import Minio
from minio.deleteobjects import DeleteObject
from minio.error import S3Error

from app.settings import get_settings

CHUNK = 1024 * 1024
PART_SIZE = 16 * CHUNK
FOREVER = "private, max-age=31536000, immutable"


@lru_cache
def client() -> Minio:
    s = get_settings()
    return Minio(
        s.s3_endpoint,
        access_key=s.s3_access_key,
        secret_key=s.s3_secret_key,
        secure=s.s3_secure,
        region="us-east-1",
    )


def _bucket() -> str:
    return get_settings().s3_bucket


def ensure_bucket() -> None:
    if not client().bucket_exists(_bucket()):
        client().make_bucket(_bucket())


def put_bytes(key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    client().put_object(_bucket(), key, io.BytesIO(data), len(data), content_type=content_type)


def put_file(key: str, file: IO[bytes], content_type: str = "application/octet-stream") -> int:
    file.seek(0, io.SEEK_END)
    size = file.tell()
    file.seek(0)
    client().put_object(
        _bucket(), key, cast(BinaryIO, file), size, content_type=content_type, part_size=PART_SIZE
    )
    return size


def get_bytes(key: str) -> bytes:
    response = client().get_object(_bucket(), key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def copy_to(key: str, file: IO[bytes]) -> None:
    response = client().get_object(_bucket(), key)
    try:
        for chunk in response.stream(CHUNK):
            file.write(chunk)
    finally:
        response.close()
        response.release_conn()


def list_objects(prefix: str = "") -> Iterator[tuple[str, int]]:
    for item in client().list_objects(_bucket(), prefix=prefix, recursive=True):
        yield item.object_name, item.size or 0


def delete_keys(keys: Iterable[str]) -> None:
    errors = client().remove_objects(_bucket(), (DeleteObject(k) for k in keys))
    for error in errors:
        raise RuntimeError(f"Could not delete {error.name}: {error.message}")


def delete_prefix(prefix: str) -> None:
    delete_keys([key for key, _ in list_objects(prefix)])


def _range(request: Request) -> tuple[int, int] | None:
    """The part of a file a video player asks for, as (first byte, length or 0 for the rest)."""
    match = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("range", ""))
    if not match:
        return None
    first, last = int(match[1]), match[2]
    if last and int(last) < first:
        return None
    return first, int(last) - first + 1 if last else 0


def stream(
    request: Request, key: str, content_type: str, download_as: str | None = None
) -> StreamingResponse:
    """Send a stored object. Keys never change content, so browsers may cache them."""
    etag = f'"{key}"'
    if request.headers.get("if-none-match") == etag:
        return StreamingResponse(iter(()), status_code=304, headers={"ETag": etag})
    wanted = _range(request)
    try:
        response = client().get_object(_bucket(), key, *(wanted or ()))
    except S3Error as exc:
        if exc.code == "InvalidRange":
            raise HTTPException(416, "The file is shorter than that.") from exc
        if exc.code == "NoSuchKey":
            raise HTTPException(404, "File not found.") from exc
        raise

    def body() -> Iterator[bytes]:
        try:
            yield from response.stream(CHUNK)
        finally:
            response.close()
            response.release_conn()

    headers = {"ETag": etag, "Cache-Control": FOREVER, "X-Content-Type-Options": "nosniff"}
    headers["Accept-Ranges"] = "bytes"
    if wanted and (content_range := response.headers.get("content-range")):
        headers["Content-Range"] = content_range
    if length := response.headers.get("content-length"):
        headers["Content-Length"] = length
    if download_as:
        safe = "".join(
            c if c.isascii() and (c.isalnum() or c in "-_.") else "_" for c in download_as
        )
        headers["Content-Disposition"] = f'attachment; filename="{safe}"'
    status = 206 if "Content-Range" in headers else 200
    return StreamingResponse(body(), status, headers, media_type=content_type)
