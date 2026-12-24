"""Receiving large files from the field, a piece at a time.

A file arrives as one or more PUT requests, each carrying the next bytes and
the offset they start at. The bytes go straight to disk as they arrive, into
`<name>.part`, and the file takes its real name when the sender says it is
complete (or when the job is finished). If the connection drops, whatever
arrived stays, and the sender asks where to carry on.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import anyio

PART = ".part"


class UploadError(Exception):
    def __init__(self, status: int, detail: str, offset: int | None = None):
        super().__init__(detail)
        self.status, self.detail, self.offset = status, detail, offset


def part_of(target: Path) -> Path:
    return target.with_name(target.name + PART)


def stored(target: Path) -> tuple[int, bool]:
    """(bytes on disk, whether the file is complete)."""
    if target.is_file():
        return target.stat().st_size, True
    part = part_of(target)
    if part.is_file():
        return part.stat().st_size, False
    return 0, False


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(4 * 1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def list_files(job_dir: Path) -> list[dict]:
    files = []
    if not job_dir.is_dir():
        return files
    for path in sorted(job_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(job_dir).as_posix()
        done = not rel.endswith(PART)
        files.append({"path": rel if done else rel[:-len(PART)], "size": path.stat().st_size, "complete": done})
    return files


def promote_parts(job_dir: Path) -> list[str]:
    """Give unfinished uploads their real names. Called when the field says the job is finished."""
    renamed = []
    for part in sorted(job_dir.rglob("*" + PART)):
        if part.is_file():
            final = part.with_name(part.name[:-len(PART)])
            os.replace(part, final)
            renamed.append(final.relative_to(job_dir).as_posix())
    return renamed


def remove(job_dir: Path, target: Path) -> bool:
    found = False
    for path in (target, part_of(target)):
        if path.is_file():
            path.unlink()
            found = True
    folder = target.parent
    while found and folder != job_dir and folder.is_relative_to(job_dir):
        try:
            folder.rmdir()                    # only succeeds when the folder is empty
        except OSError:
            break
        folder = folder.parent
    return found


class Uploads:
    def __init__(self, data_dir: Path, min_free_bytes: int, max_file_bytes: int):
        self.data_dir = data_dir
        self.min_free = min_free_bytes
        self.max_file = max_file_bytes
        # Which request may write each file. A newer request for the same file takes over from an
        # older one: after a dropped connection the old request can sit for minutes before the
        # computer notices, and the phone must not have to wait for that.
        self._writer: dict[str, object] = {}

    def _room_for(self, incoming: int) -> None:
        free = shutil.disk_usage(self.data_dir).free
        if free - incoming < self.min_free:
            raise UploadError(507, "The office computer is almost out of disk space, so nothing more can be "
                                   "uploaded. Ask the office to free some space, then try again.")

    async def receive(self, stream, target: Path, offset: int, *, complete: bool = False,
                      sha256: str | None = None, length: int | None = None) -> dict:
        key = str(target)
        token = object()
        self._writer[key] = token
        try:
            return await self._receive(stream, target, key, token, offset, complete, sha256, length)
        finally:
            if self._writer.get(key) is token:
                del self._writer[key]

    async def _receive(self, stream, target, key, token, offset, complete, sha256, length) -> dict:
        if target.is_dir():
            raise UploadError(409, f"A folder named {target.name} is already there, so a file cannot take that name.")
        size, done = stored(target)
        if offset != size:
            raise UploadError(409, f"The server has {size} bytes of this file. Carry on from there.", size)
        if length and size + length > self.max_file:
            raise UploadError(413, "This file is larger than the server accepts.", size)
        self._room_for(length or 0)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except (FileExistsError, NotADirectoryError):
            raise UploadError(409, "A file is in the way of the folder this upload belongs in.", size) from None

        part = part_of(target)
        hasher = hashlib.sha256() if offset == 0 else None     # whole file in one request: hash as it arrives
        written = 0
        out = None
        try:
            async for chunk in stream:
                if not chunk:
                    continue
                if self._writer.get(key) is not token:
                    raise UploadError(409, "Another upload of this file has taken over.", None)
                if out is None:
                    if done:                   # more bytes for a file that was already closed: open it again
                        os.replace(target, part)
                        done = False
                    out = open(part, "ab")
                if size + written + len(chunk) > self.max_file:
                    raise UploadError(413, "This file is larger than the server accepts.", size + written)
                out.write(chunk)
                written += len(chunk)
                if hasher:
                    hasher.update(chunk)
        finally:
            if out is not None:
                out.flush()
                os.fsync(out.fileno())
                out.close()

        total = size + written
        if not complete:
            return {"offset": total, "complete": done}
        if not done and not part.exists():
            part.touch()                                        # an empty file is still a file
        digest = None
        if sha256:
            path = target if done else part
            digest = hasher.hexdigest() if hasher else await anyio.to_thread.run_sync(file_sha256, path)
            if self._writer.get(key) is not token:
                raise UploadError(409, "Another upload of this file has taken over.", None)
            if digest != sha256.lower():
                path.unlink(missing_ok=True)
                raise UploadError(422, "The file did not arrive intact: its checksum is different from the one "
                                       "sent with it. It has been removed. Upload it again from the start.", 0)
        if not done:
            os.replace(part, target)
        return {"offset": total, "complete": True, "sha256": digest}
