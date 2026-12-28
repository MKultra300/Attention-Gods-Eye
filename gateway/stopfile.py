"""The stop record that lives outside the database. Standard library only.

Both the app and the recovery service write it. The higher epoch wins. If it cannot be read, publishing is stopped.
attn/kernel/stopfile.py is a byte-identical copy so that neither side depends on the other's code.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


class Unreadable(Exception):
    pass


def _sum(scopes: dict) -> str:
    return hashlib.sha256(json.dumps(scopes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def path(home) -> Path:
    return Path(home) / "stop.json"


def read(home) -> dict:
    """{scope: {epoch, stopped, at, by, reason}} or Unreadable."""
    try:
        d = json.loads(path(home).read_text("utf-8"))
        if d["schema"] != "attn.stop.v1" or d["sum"] != _sum(d["scopes"]):
            raise ValueError("checksum")
        for s in d["scopes"].values():
            if not isinstance(s["epoch"], int) or not isinstance(s["stopped"], bool):
                raise ValueError("shape")
        return d["scopes"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unreadable(f"The stop record cannot be read ({type(e).__name__}).") from None


@contextmanager
def _locked(home):
    fd = os.open(Path(home) / "stop.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _write(home, scopes: dict) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".stop-", dir=str(home))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"schema": "attn.stop.v1", "scopes": scopes, "sum": _sum(scopes)}, fh, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path(home))
    d = os.open(home, os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def create(home) -> None:
    with _locked(home):
        if not path(home).exists():
            _write(home, {})


def put(home, scope: str, epoch: int, stopped: bool, by: str, reason: str, at: int) -> dict:
    """Record a state. A lower epoch never replaces a higher one. A damaged file is rebuilt with a stop on everything."""
    with _locked(home):
        try:
            scopes = read(home)
        except Unreadable:
            scopes = {"install": {"epoch": max(epoch, 1), "stopped": True, "at": at, "by": "system", "reason": "stop record was damaged"}}
        cur = scopes.get(scope)
        if cur is None or epoch > cur["epoch"]:
            scopes[scope] = {"epoch": epoch, "stopped": stopped, "at": at, "by": by, "reason": reason[:200]}
        _write(home, scopes)
        return scopes[scope]


def stop(home, scope: str, by: str, reason: str = "") -> dict:
    """Stop without the app. The next epoch is taken under the lock."""
    with _locked(home):
        try:
            scopes = read(home)
        except Unreadable:
            scopes = {}
        now = time.time_ns() // 1_000_000
        epoch = scopes.get(scope, {"epoch": 0})["epoch"] + 1
        scopes[scope] = {"epoch": epoch, "stopped": True, "at": now, "by": by, "reason": reason[:200]}
        _write(home, scopes)
        return scopes[scope]
