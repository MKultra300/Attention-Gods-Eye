"""One stable way to turn data into bytes, name it by its digest, and put it on disk without half-written files."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex
from typing import Any


def stable(obj: Any) -> bytes:
    """The same data always gives the same bytes: sorted keys, no spaces, UTF-8, and no NaN."""
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def digest(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def digest_of(obj: Any) -> str:
    return digest(stable(obj))


def file_digest(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path: Path, data: bytes, mode: int = 0o644) -> None:
    """Write beside the target, flush to disk, then swap. A crash leaves the old file or the new one, never a part."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{token_hex(6)}.part")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        os.fchmod(fd, mode)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
        os.close(fd)
        fd = -1
        part.replace(path)
    finally:
        if fd >= 0:
            os.close(fd)
        part.unlink(missing_ok=True)


@contextmanager
def turn(path: Path):
    """One program at a time. The others wait here until it is done, or until it has died."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def save_json(path: Path, obj: Any, mode: int = 0o644) -> None:
    save(path, json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=1, sort_keys=True).encode() + b"\n", mode)


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_bytes())
