"""The only door to the internet for sources: https, listed hosts, size caps, redirects re-checked, errors sorted into retry or stop."""
from __future__ import annotations

import http.client
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from ..kernel.errors import NotFound, Permanent, StaleLease, Transient
from ..kernel.jobs import OFF, stay

AGENT = "media-desk/1.0"
PIECE = 256 << 10
BROKEN = (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def allowed(url: str, hosts: tuple[str, ...], source: str) -> urllib.parse.SplitResult:
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname not in hosts or u.port not in (None, 443) or u.username:
        raise Permanent(f"{u.hostname or 'That address'} is not on this source's list.", f"source:{source}")
    return u


class Fetcher:
    """Asks other computers for files. Between two steps it looks whether the app is being switched off."""

    def __init__(self, timeout: float = 25.0, cap: int = 60 << 20, sleep: Callable[[float], object] = OFF.wait) -> None:
        self.timeout, self.cap, self.sleep = timeout, cap, sleep
        self._open = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context())).open

    def _ask(self, url: str, hosts: tuple[str, ...], source: str, headers: dict | None, patience: float):
        """An open answer, or None when the file does not exist. A server that says how long to wait is obeyed, as long as `patience` seconds allow it."""
        turns = 0
        while turns < 4:
            stay()
            u = allowed(url, hosts, source)
            try:
                return self._open(urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity", **(headers or {})}), timeout=self.timeout)
            except urllib.error.HTTPError as e:
                with e:
                    code, to, wait = e.code, e.headers.get("Location"), e.headers.get("Retry-After", "")
                    past = e.headers.get("Content-Range", "") if code == 416 else ""
                if code in (301, 302, 303, 307, 308) and to:
                    url, turns = urllib.parse.urljoin(url, to), turns + 1
                    continue
                if code == 404:
                    return None
                if code in (429, 503) and re.fullmatch(r"\d{1,4}", wait) and int(wait) <= patience:
                    patience -= max(1, int(wait))
                    self.sleep(max(1, int(wait)))
                    continue
                if past:
                    raise _Past(past) from None
                raise (Transient if code in (408, 425, 429) or code >= 500 else Permanent)(f"{u.hostname} answered {code}.", f"source:{source}", status=code) from None
            except BROKEN as e:
                raise Transient(f"{u.hostname} did not answer ({type(getattr(e, 'reason', e)).__name__}).", f"source:{source}") from None
        raise Permanent("Too many redirects.", f"source:{source}")

    def get(self, url: str, hosts: tuple[str, ...], source: str, cap: int | None = None, headers: dict | None = None, patience: float = 0) -> bytes | None:
        """The body, or None when the file does not exist (404)."""
        r = self._ask(url, hosts, source, headers, patience)
        if r is None:
            return None
        try:
            with r:
                body = r.read((cap or self.cap) + 1)
        except BROKEN as e:
            raise Transient(f"{urllib.parse.urlsplit(url).hostname} did not answer ({type(e).__name__}).", f"source:{source}") from None
        if len(body) > (cap or self.cap):
            raise Permanent("The answer was larger than allowed.", f"source:{source}")
        return body

    def save(self, url: str, hosts: tuple[str, ...], source: str, path: Path, cap: int, on: Callable[[int, int | None], bool | None] | None = None, headers: dict | None = None, patience: float = 60) -> int:
        """Bring a large file home in pieces. What an earlier try left is used, a broken line goes on where it stopped, and nothing larger than `cap` stays.
        `on` hears how much is there, and ends it by answering False."""
        dry = 0
        while True:
            have = got = path.stat().st_size if path.exists() else 0
            try:
                r = self._ask(url, hosts, source, {**(headers or {}), **({"Range": f"bytes={got}-"} if got else {})}, patience)
            except _Past as p:
                if p.total == got:
                    return got
                path.unlink()
                continue
            if r is None:
                raise NotFound("This file does not exist any more.")
            with r:
                m = re.fullmatch(r"bytes (\d+)-\d+/(\d+|\*)", r.headers.get("Content-Range", ""))
                if got and not (r.status == 206 and m and int(m[1]) == got):  # this server begins again
                    path.unlink()
                    got = 0
                size = r.headers.get("Content-Length", "")
                of = int(m[2]) if m and m[2] != "*" else got + int(size) if size.isdigit() else None
                if (of or 0) > cap:
                    path.unlink(missing_ok=True)
                    raise Permanent("This film is larger than this app fetches.", f"source:{source}")
                with path.open("ab") as f:
                    while True:
                        try:
                            b = r.read(PIECE)
                        except BROKEN:
                            break
                        if not b:
                            break
                        f.write(b)
                        got += len(b)
                        stay()
                        if got > cap:
                            break
                        if on and on(got, of) is False:
                            raise StaleLease("Nobody waits for this film any more.")
            if got > cap:
                path.unlink()
                raise Permanent("This film is larger than this app fetches.", f"source:{source}")
            if of is None or got >= of:
                return got
            dry = 0 if got > have else dry + 1
            if dry == 3:
                raise Transient(f"{urllib.parse.urlsplit(url).hostname} stopped in the middle of the film.", f"source:{source}")


class _Past(Exception):
    """The server says that nothing comes after what is here already."""

    def __init__(self, head: str) -> None:
        m = re.fullmatch(r"bytes \*/(\d+)", head)
        self.total = int(m[1]) if m else -1


class Replay:
    """Recorded answers for tests and accelerated runs. A missing address is a 404; an exception is raised as recorded."""

    def __init__(self, pages: dict) -> None:
        self.pages, self.asked = pages, []

    def get(self, url, hosts, source, cap=None, headers=None, patience=0):
        self.asked.append(url)
        allowed(url, hosts, source)
        v = self.pages.get(url)
        if isinstance(v, Exception):
            raise v
        return v() if callable(v) else v

    def save(self, url, hosts, source, path, cap, on=None, headers=None, patience=0):
        b = self.get(url, hosts, source)
        if b is None:
            raise NotFound("This file does not exist any more.")
        if len(b) > cap:
            raise Permanent("This film is larger than this app fetches.", f"source:{source}")
        path.write_bytes(b)
        if on and on(len(b), len(b)) is False:
            raise StaleLease("Nobody waits for this film any more.")
        return len(b)
