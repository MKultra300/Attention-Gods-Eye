"""The app's own small web server: JSON answers, files with ranges, and one live feed per open page. Standard library only."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from ..kernel import events
from ..kernel.errors import AttnError, Denied, Invalid
from ..viral.share import FRAMES
from .door import Ask, Door

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; font-src 'self'; "
       f"frame-src 'self' {' '.join(FRAMES)}; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")  # besides added features: the networks' own players
FRAME_CSP = ("default-src 'none'; script-src 'sha256-{}'; style-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'; sandbox allow-scripts; "
             "frame-ancestors 'self'")  # the page of an added feature: only the one piece of code from the signed package, and nothing that leads anywhere
MOST, MOST_FILE, MOST_FILM = 2 << 20, 256 << 20, 24 << 30
UPLOAD = re.compile(r"/api/w/[A-Za-z0-9_]{1,60}/(upload|film)")
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".ttf": "font/ttf",
         ".mp4": "video/mp4", ".jpg": "image/jpeg", ".png": "image/png", ".srt": "text/plain; charset=utf-8", ".webp": "image/webp"}


class File:
    """An answer that is a file on disk."""

    def __init__(self, path: Path, name: str = "", kind: str = "", download: bool = False, csp: str = CSP) -> None:
        self.path, self.name, self.download, self.csp = Path(path), name or Path(path).name, download, csp
        self.kind = kind or TYPES.get(Path(self.name).suffix, mimetypes.guess_type(self.name)[0] or "application/octet-stream")


class Page:
    """A small page of its own, such as the return from a platform's permission page, or a text to keep when it has a file name."""

    def __init__(self, html: str | bytes, status: int = 200, *, kind: str = "text/html; charset=utf-8", name: str = "", csp: str = CSP) -> None:
        self.html, self.status, self.kind, self.name, self.csp = html, status, kind, name, csp


class Body:
    """The body of an upload, read piece by piece by the step that stores it."""

    def __init__(self, src, size: int, kind: str) -> None:
        self.src, self.size, self.left, self.kind = src, size, size, kind

    def read(self, n: int) -> bytes:
        b = self.src.read(min(n, self.left)) if self.left else b""
        self.left -= len(b)
        return b


class Feed(threading.Thread):
    """Watches the change feed once for all open pages and wakes them. Pages never poll."""

    def __init__(self, core) -> None:
        super().__init__(daemon=True, name="feed")
        self.core, self.cond, self.head, self.on = core, threading.Condition(), 0, True

    def run(self) -> None:
        while self.on:
            try:
                h = events.head(self.core.store.c)
                if h != self.head:
                    with self.cond:
                        self.head = h
                        self.cond.notify_all()
            except Exception:  # a busy database is not a reason to lose the feed
                time.sleep(0.5)
            time.sleep(0.15)
        self.core.store.release_thread()

    def wait(self, cursor: int, s: float) -> None:
        with self.cond:
            if self.head <= cursor:
                self.cond.wait(s)


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "attn", ""
    timeout = 75

    def log_message(self, *a) -> None:
        pass

    # one request ------------------------------------------------------------------------------------
    def _run(self) -> None:
        srv, t, file = self.server, urlsplit(self.path), None
        at = srv.core.clock.now()
        try:
            path = unquote(t.path)
            n = int(self.headers.get("Content-Length") or 0)
            up = self.command == "POST" and UPLOAD.fullmatch(path)
            if self.headers.get("Transfer-Encoding") or n < 0 or n > ({"upload": MOST_FILE, "film": MOST_FILM}[up[1]] if up else MOST):
                self.close_connection = True
                raise Invalid("This request is too large.", "size")
            if up:  # let in first, read afterwards
                file, n = Body(self.rfile, n, (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()), 0
            raw = self.rfile.read(n) if n else b""
            if self.command == "GET" and not path.startswith(("/api/", "/connect/", "/feature/")):
                srv.door.own_name(self.headers.get("Host"))
                return self._web(path)
            body = {}
            if raw:
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    raise Invalid("Send JSON.", "form")
                body = json.loads(raw)
                if not isinstance(body, dict):
                    raise Invalid("Send one JSON object.", "form")
            q = Ask(srv.core, self.command, path, query=dict(parse_qsl(t.query)), body=body, token=self._cookie(), device=(self.headers.get("X-Device") or self.headers.get("User-Agent") or "")[:80], at=at, stream=file)
            out = srv.door.enter(q, host=self.headers.get("Host"), origin=self.headers.get("Origin"), site=self.headers.get("Sec-Fetch-Site"), write_token=self.headers.get("X-Attn-Token"))
            self.close_connection = self.close_connection or bool(file and file.left)
            self._answer(out)
        except AttnError as e:
            self.close_connection = self.close_connection or bool(file and file.left)
            self._json({"error": e.code, "message": str(e), **({"detail": e.detail} if e.detail else {})}, e.status)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as e:
            if isinstance(e, ValueError) and not isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)):
                return self._crash(e)
            self._json({"error": "form", "message": "This request could not be read."}, 400)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True
        except Exception as e:
            self.close_connection = self.close_connection or bool(file and file.left)
            self._crash(e)
        if file and file.left:
            self._drain()

    do_GET = do_POST = _run

    def _drain(self) -> None:
        """The answer is out before the body was read. Take in a little more for a moment, so that the other side gets to read the answer."""
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(0.5)
            end = time.monotonic() + 3
            while time.monotonic() < end and self.connection.recv(1 << 16):
                pass
        except OSError:
            pass

    def _crash(self, e: Exception) -> None:
        ref = hashlib.sha256(f"{time.time()}{e!r}".encode()).hexdigest()[:8]
        print(f"[{ref}] {self.command} {urlsplit(self.path).path}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        self._json({"error": "internal", "message": f"Something went wrong inside the app. Nothing was sent anywhere. Reference {ref}."}, 500)

    def _cookie(self) -> str | None:
        for p in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = p.strip().partition("=")
            if k == "attn":
                return v
        return None

    def _head(self, status: int, kind: str, size: int | None, extra: dict | None = None, csp: str = CSP) -> None:
        self.send_response(status)
        h = {"Content-Type": kind, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": csp,
             "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "camera=(), microphone=(), geolocation=()", **(extra or {})}
        if "sandbox" in csp:
            h.pop("Cross-Origin-Opener-Policy")
            h["X-DNS-Prefetch-Control"] = "off"
        if self.close_connection:
            h["Connection"] = "close"
        if size is not None:
            h["Content-Length"] = str(size)
        for k, v in h.items():
            self.send_header(k, v)
        self.end_headers()

    def _json(self, obj, status: int = 200, extra: dict | None = None) -> None:
        b = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
        self._head(status, "application/json; charset=utf-8", len(b), extra)
        self.wfile.write(b)

    def _answer(self, out) -> None:
        if isinstance(out, File):
            return self._file(out)
        if isinstance(out, Page):
            b = out.html if isinstance(out.html, bytes) else out.html.encode()
            self._head(out.status, out.kind, len(b), {"Content-Disposition": f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", out.name)}"'} if out.name else None, out.csp)
            self.wfile.write(b)
            return None
        if isinstance(out, Live):
            return self._live(out)
        extra = None
        if isinstance(out, dict) and "_cookie" in out:
            v = out.pop("_cookie")
            extra = {"Set-Cookie": f"attn={v}; Path=/; HttpOnly; SameSite=Strict; Max-Age={30 * 86400}" if v else "attn=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"}
        return self._json(out if out is not None else {"ok": True}, 200, extra)

    def _web(self, path: str) -> None:
        p = (WEB / (path.lstrip("/") or "index.html")).resolve()
        if not p.is_relative_to(WEB) or not p.is_file():
            if "." in path.rsplit("/", 1)[-1]:
                return self._json({"error": "not_found", "message": "There is no such file."}, 404)
            p = WEB / "index.html"  # an address inside the app
        tag = f'"{p.stat().st_mtime_ns:x}-{p.stat().st_size:x}"'
        if self.headers.get("If-None-Match") == tag:
            self._head(304, TYPES.get(p.suffix, "application/octet-stream"), 0, {"ETag": tag, "Cache-Control": "no-cache"})
            return None
        b = p.read_bytes()
        self._head(200, TYPES.get(p.suffix, "application/octet-stream"), len(b), {"ETag": tag, "Cache-Control": "no-cache"})
        self.wfile.write(b)
        return None

    def _file(self, f: File) -> None:
        size, a, b, status = f.path.stat().st_size, 0, None, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m[1] or m[2]):
            a, b = (int(m[1]), int(m[2]) if m[2] else size - 1) if m[1] else (max(0, size - int(m[2])), size - 1)
            if a >= size or a > b:
                return self._head(416, f.kind, 0, {"Content-Range": f"bytes */{size}"})
            status = 206
        b = min(size - 1 if b is None else b, size - 1)
        extra = {"Accept-Ranges": "bytes", **({"Content-Range": f"bytes {a}-{b}/{size}"} if status == 206 else {})}
        if f.download:
            plain = re.sub(r"[^A-Za-z0-9._ -]", "_", f.name)  # a name in any script goes along in the standard form beside the plain one
            extra["Content-Disposition"] = f'attachment; filename="{plain}"' + ("" if plain == f.name else f"; filename*=UTF-8''{quote(f.name, safe='')}")
        self._head(status, f.kind, b - a + 1, extra, f.csp)
        with open(f.path, "rb") as h:
            h.seek(a)
            left = b - a + 1
            while left > 0:
                x = h.read(min(256 << 10, left))
                if not x:
                    self.close_connection = True
                    break
                self.wfile.write(x)
                left -= len(x)
        return None

    def _live(self, l: "Live") -> None:
        """Server-sent events. A page that was away continues where it stopped; when that is too long ago it is told to load everything again.
        The greeting names the version, so a page from before an update knows that it is old."""
        from .views import VERSION
        srv, cur = self.server, l.cursor
        last = self.headers.get("Last-Event-ID") or ""
        if last.isdigit():
            cur = int(last)
        self._head(200, "text/event-stream; charset=utf-8", None, {"X-Accel-Buffering": "no", "Connection": "close"})
        self.close_connection = True
        say = lambda ev, data, i=None: self.wfile.write((f"id: {i}\n" if i is not None else "").encode() + f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n".encode())
        say("hello", {"now": srv.core.clock.now(), "version": VERSION}, cur)
        self.wfile.flush()
        beat = time.monotonic()
        while srv.feed.on:
            if srv.core.auth.session(l.token) is None or srv.core.auth.role(l.ws, l.who) is None:
                say("signed_out", {})
                self.wfile.flush()
                return
            r = events.since(srv.core.store.c, l.ws, cur)
            if r["gap"]:
                cur = r["head"]
                say("resync", {"head": cur}, cur)
            for e in r["events"]:
                cur = e["seq"]
                say("change", e, cur)
            if r["events"] or r["gap"] or time.monotonic() - beat > 5:
                if not r["events"]:
                    cur = max(cur, r["head"]) if not r["gap"] else cur
                    say("beat", {"now": srv.core.clock.now(), "head": r["head"]}, cur)
                beat = time.monotonic()
                self.wfile.flush()
            srv.feed.wait(cur, 2.0)


class Live:
    def __init__(self, ws: str, token: str, who: str, cursor: int) -> None:
        self.ws, self.token, self.who, self.cursor = ws, token, who, cursor


class App(ThreadingHTTPServer):
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 64

    def __init__(self, core, port: int = 8729, public: int = 8728, host: str = "127.0.0.1") -> None:
        self.core = core
        super().__init__((host, port), Handler)
        port = self.server_address[1]
        self.door = Door(core, {f"{n}:{p}" for n in ("127.0.0.1", "localhost") for p in {port, public}})
        from . import actions, changes, clips, costs, pen, post, proof, share, updates, views, viral, workflow  # noqa: F401  updates only adds buttons
        views.register(self.door)
        clips.register(self.door)
        post.register(self.door)
        viral.register(self.door)
        share.register(self.door)
        costs.register(self.door)
        pen.register(self.door)
        proof.register(self.door)
        changes.register(self.door)
        workflow.register(self.door)
        actions.register(self.door)
        self.feed, self.open, self.guard = Feed(core), {}, threading.Lock()
        self.feed.start()

    def server_bind(self) -> None:
        TCPServer.server_bind(self)  # HTTPServer would ask the network for the name of this computer, which can take many seconds on a Mac
        self.server_name, self.server_port = self.server_address[:2]

    def process_request_thread(self, request, address) -> None:
        me = threading.current_thread()
        with self.guard:
            self.open[me] = request
        try:
            super().process_request_thread(request, address)
        finally:
            self.core.store.release_thread()
            with self.guard:
                self.open.pop(me, None)

    def handle_error(self, request, address) -> None:
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)):
            super().handle_error(request, address)

    def server_close(self) -> None:
        """Finish what is running, then close. No new question is read, a running answer may still be written, live feeds end."""
        super().server_close()
        self.feed.on = False
        with self.feed.cond:
            self.feed.cond.notify_all()
        for how, wait in ((socket.SHUT_RD, 5), (socket.SHUT_RDWR, 2)):
            with self.guard:
                left = list(self.open.items())
            for _, s in left:
                try:
                    s.shutdown(how)
                except OSError:
                    pass
            end = time.monotonic() + wait
            for t, _ in left:
                t.join(max(0, end - time.monotonic()))
        if self.feed.is_alive():
            self.feed.join(3)


def serve(core, port: int, public: int) -> None:
    """Runs until it is asked to stop, then finishes the answers that are under way."""
    import signal
    app = App(core, port, public)
    core.hand_over()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=app.shutdown, daemon=True).start())
    try:
        app.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        app.server_close()
        core.close()


__all__ = ["App", "Denied", "File", "Live", "Page", "serve", "FRAME_CSP"]
