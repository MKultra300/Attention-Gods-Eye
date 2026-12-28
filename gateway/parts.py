"""Brings the parts home that are not in the program itself, and lets nothing in that differs from the list by one byte. Standard library only.

The list is packaging/parts.json. A file is taken by its checksum, not by where it came from. A broken line goes on where it stopped, also
after a restart. Out of an archive come only the files the list names, each to the place we choose, so an archive cannot write anywhere else.
The same bytes stand in gateway/ and in attn/kernel/: the installer brings the programs, the app brings the speech models."""
from __future__ import annotations

import errno
import hashlib
import http.client
import json
import lzma
import os
import platform
import shutil
import ssl
import tarfile
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from urllib.parse import urlsplit

SCHEMA, PLACES = "attn.parts.v1", ("mac-arm64", "linux-x64", "linux-arm64")
TRIES, PAUSES, PIECE = 5, (1, 3, 9, 20), 1 << 18
CERTS = ("/etc/ssl/cert.pem", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/ca-bundle.pem")


class Bad(Exception):
    """In plain words. `again` says whether a later try can help."""

    def __init__(self, text: str, again: bool = False) -> None:
        super().__init__(text)
        self.text, self.again = text, again


class Off(Exception):
    """Called off by the one who asked. What has arrived stays for the next time."""


def place(system: str = "", machine: str = "") -> str:
    """Which build fits this computer."""
    s, m = system or platform.system(), (machine or platform.machine()).lower()
    arm = m in ("arm64", "aarch64")
    if s == "Darwin":
        if not arm:
            raise Bad("This Mac has an Intel processor. The app needs a Mac with an Apple chip (M1 or newer).")
        return "mac-arm64"
    if s == "Linux" and (arm or m in ("x86_64", "amd64")):
        return "linux-arm64" if arm else "linux-x64"
    raise Bad(f"The app runs on Macs with an Apple chip and on 64-bit Linux, not on {s} ({m}). On Windows it can run inside WSL 2.")


def listed(file: Path) -> dict:
    try:
        d = json.loads(Path(file).read_text("utf-8"))
        if d["schema"] == SCHEMA and d["programs"] and d["models"]:
            return d
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise Bad("The list of parts is missing or cannot be read. Install the app again.")


def trust() -> None:
    """A Python that the system did not install may look for the certificates of the internet in the wrong place."""
    p = ssl.get_default_verify_paths()
    if os.environ.get("SSL_CERT_FILE") or p.cafile or p.capath and any(n.endswith(".0") for n in os.listdir(p.capath)):
        return
    for f in CERTS:
        if os.path.exists(f):
            os.environ["SSL_CERT_FILE"] = f
            return


def _size(f: Path) -> int:
    return f.stat().st_size if f.exists() else 0


def same(p: dict, f: Path) -> bool:
    if _size(f) != p["bytes"]:
        return False
    with open(f, "rb") as r:
        return hashlib.file_digest(r, "sha256").hexdigest() == p["sha256"]


def _full(e: OSError) -> Bad:
    return Bad("There is not enough space on this disk.", True) if e.errno in (errno.ENOSPC, errno.EDQUOT) else Bad(f"This disk cannot be written to ({e.strerror or e}).", True)


def _more(p: dict, part: Path, on: Callable[[int, int], Any] | None) -> str:
    """One try. Returns what broke the line, or nothing when it ended by itself."""
    have, host = _size(part), urlsplit(p["url"]).hostname
    q = urllib.request.Request(p["url"], headers={"User-Agent": "media-desk/1.0", "Accept-Encoding": "identity", **({"Range": f"bytes={have}-"} if have else {})})
    try:
        r = urllib.request.urlopen(q, timeout=30)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 416:
            part.unlink()
            return ""
        if e.code in (404, 410):
            raise Bad(f"A part of the app is no longer at its address ({host}). A newer version of the app will know the new one.") from None
        return f"{host} answered {e.code}."
    except (OSError, http.client.HTTPException, urllib.error.URLError):
        return f"{host} cannot be reached. Is this computer connected to the internet?"
    with r:
        went = r.status == 206 and r.headers.get("Content-Range", "").startswith(f"bytes {have}-")
        if have and not went:  # this server begins again
            part.unlink()
            have = 0
        size = r.headers.get("Content-Length", "")
        if size.isdigit() and have + int(size) != p["bytes"]:
            raise Bad(f"The file from {host} differs from the list, so it was not used.")
        try:
            w = open(part, "ab")
        except OSError as e:
            raise _full(e) from None
        with w:
            while have < p["bytes"]:
                try:
                    b = r.read(min(PIECE, p["bytes"] - have))
                except (OSError, http.client.HTTPException):
                    return f"The line to {host} broke."
                if not b:
                    return f"The line to {host} broke."
                try:
                    w.write(b)
                    have += len(b)
                    if on and on(have, p["bytes"]) is False:
                        w.flush()
                        raise Off
                except OSError as e:
                    raise _full(e) from None
    return ""


def fetch(p: dict, to: Path, on: Callable[[int, int], Any] | None = None, pause: Callable[[float], Any] = time.sleep, plain: bool = False) -> Path:
    """The listed file at `to`, or an exception. `on(done, of)` hears how far it is and calls it off by answering False. `plain` allows http, for tests."""
    to, fails = Path(to), 0
    if urlsplit(p["url"]).scheme != "https" and not plain:
        raise Bad("Parts are only fetched from addresses that begin with https.")
    if same(p, to):
        return to
    part = to.with_name(to.name + ".part")
    try:
        to.unlink(missing_ok=True)
        to.parent.mkdir(parents=True, exist_ok=True)
        if _size(part) > p["bytes"]:
            part.unlink()
    except OSError as e:
        raise _full(e) from None
    fresh = not part.exists()
    while True:
        was = _size(part)
        why = _more(p, part, on) if was < p["bytes"] else ""
        if _size(part) == p["bytes"]:
            if same(p, part):
                os.replace(part, to)
                return to
            part.unlink()
            if fresh:
                raise Bad(f"The file from {urlsplit(p['url']).hostname} differs from the list, so it was not used.")
            fresh = True  # what an earlier try left was damaged: once more from the beginning
            continue
        fails = 0 if _size(part) - was >= 1 << 16 else fails + 1
        if fails == TRIES:
            raise Bad(why or "The file did not arrive.", True)
        if fails:
            pause(PAUSES[fails - 1])


def there(p: dict, to: Path) -> bool:
    return all(_size(Path(to) / n) == size for n, size in p["files"].items())


def unpack(archive: Path, files: dict[str, int], to: Path, run: tuple[str, ...] = (), on: Callable[[int, int], Any] | None = None) -> None:
    """All of the listed files, or nothing at all."""
    to, archive = Path(to), Path(archive)
    new, left, done, of = to.with_name(f".new-{to.name}"), dict(files), 0, sum(files.values())

    def take(name: str, src) -> None:
        nonlocal done
        with open(new / name, "xb") as w:
            while b := src.read(PIECE):
                w.write(b)
                done += len(b)
                if on and on(done, of) is False:
                    raise Off
            w.flush()
            os.fsync(w.fileno())
        os.chmod(new / name, 0o755 if name in run else 0o644)
        if _size(new / name) == left[name]:
            del left[name]
    shutil.rmtree(new, ignore_errors=True)
    try:
        new.mkdir(parents=True)
        if ".tar" not in archive.name:
            with open(archive, "rb") as src:
                take(next(iter(files)), src)
        else:
            with tarfile.open(archive, "r|*") as t:
                for m in t:
                    n = PurePosixPath(m.name).name
                    if n in left and m.isreg() and m.size == left[n]:
                        take(n, t.extractfile(m))
                    if not left:
                        break
        if left:
            raise Bad(f"The archive does not hold what the list names: {', '.join(sorted(left))}.")
        shutil.rmtree(to, ignore_errors=True)
        os.replace(new, to)
    except (tarfile.TarError, EOFError, lzma.LZMAError, zlib.error):
        raise Bad(f"The archive is damaged, so nothing of it was used: {', '.join(sorted(left))}.") from None
    except OSError as e:
        raise _full(e) if e.errno else Bad("The archive is damaged, so nothing of it was used.") from None
    finally:
        shutil.rmtree(new, ignore_errors=True)


def get(p: dict, to: Path, on: Callable[[str, int, int], Any] | None = None, run: tuple[str, ...] = (), pause: Callable[[float], Any] = time.sleep, plain: bool = False) -> Path:
    """One part, complete and in its place: fetched, checked, unpacked."""
    to, say = Path(to), on or (lambda step, done, of: None)
    if there(p, to):
        return to
    a = to.parent / f".get-{PurePosixPath(urlsplit(p['url']).path).name}"
    try:
        a.parent.mkdir(parents=True, exist_ok=True)
        need, free = p["bytes"] - _size(a.with_name(a.name + ".part")) - _size(a) + sum(p["files"].values()), shutil.disk_usage(a.parent).free
    except OSError as e:
        raise _full(e) from None
    if free < need + (200 << 20):
        raise Bad(f"This needs {need / 1e9:.1f} GB of free space on the disk; {free / 1e9:.1f} GB are free.", True)
    fetch(p, a, lambda done, of: False if say("fetch", done, of) is False or done == of and say("check", done, of) is False else None, pause, plain)
    unpack(a, p["files"], to, run, lambda done, of: say("unpack", done, of))
    a.unlink(missing_ok=True)
    return to


__all__ = ["Bad", "Off", "PLACES", "TRIES", "fetch", "get", "listed", "place", "same", "there", "trust", "unpack"]
