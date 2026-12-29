"""A small HTTP client for outside writes: one allowed host, no redirects, hard timeouts, and failures that say whether anything may have arrived."""
from __future__ import annotations

import errno
import http.client
import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from ..kernel.errors import Invalid


class NoAnswer(Exception):
    """The request may or may not have arrived."""


class NotSent(NoAnswer):
    """No connection came about, so nothing can have arrived. Trying again is safe."""


class Reply:
    def __init__(self, status: int, headers, body: bytes) -> None:
        self.status, self.headers, self.body = status, headers, body

    def json(self) -> dict:
        try:
            return json.loads(self.body or b"{}")
        except ValueError:
            return {}

    def reason(self) -> str:
        """The platform's own error code, for example quotaExceeded."""
        e = self.json().get("error", {})
        if isinstance(e, str):
            return e
        return (e.get("errors") or [{}])[0].get("reason") or e.get("status") or f"http_{self.status}"


def _never_left(e, why, body) -> bool:
    """Only what broke while the connection was being made. A small body leaves in one piece, so a wait before that is a wait for the connection."""
    if not isinstance(e, urllib.error.URLError):
        return False
    return isinstance(why, (socket.gaierror, ConnectionRefusedError, ssl.SSLCertVerificationError)) or getattr(why, "errno", None) in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN) \
        or isinstance(why, TimeoutError) and len(body or b"") < 65_536 or str(why).startswith("Tunnel connection failed")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Http:
    def __init__(self, base: str, timeout: float = 30.0) -> None:
        self.base, self.timeout = base.rstrip("/"), timeout
        u = urlsplit(self.base)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
            raise Invalid("Only encrypted connections may carry an account’s keys.")
        self.host = u.netloc
        hs = [_Stay(), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE")))]
        if u.hostname in ("127.0.0.1", "localhost"):
            hs.append(urllib.request.ProxyHandler({}))
        self.open = urllib.request.build_opener(*hs)

    def __call__(self, method: str, url: str, headers: dict | None = None, body=None, timeout: float | None = None) -> Reply:
        if url.startswith("/"):
            url = self.base + url
        if urlsplit(url).netloc != self.host:
            raise Invalid("The platform sent an address outside its own site. Nothing was sent there.", "foreign_host")
        if isinstance(body, dict):
            body, headers = json.dumps(body).encode(), {"Content-Type": "application/json; charset=UTF-8", **(headers or {})}
        q = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": "media-desk/1.0", **(headers or {})})
        try:
            with self.open.open(q, timeout=timeout or self.timeout) as r:
                return Reply(r.status, r.headers, r.read(4 << 20))
        except urllib.error.HTTPError as e:
            return Reply(e.code, e.headers, e.read(1 << 20))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, http.client.HTTPException, OSError) as e:
            why = getattr(e, "reason", e)
            raise (NotSent if _never_left(e, why, body) else NoAnswer)(f"No answer from {urlsplit(url).hostname}: {type(why).__name__}") from None
