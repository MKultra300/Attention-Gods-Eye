"""Single-user local review host. Loopback only. No network API clients."""

import argparse
import json
import os
import re
import threading
import webbrowser
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from pathlib import Path
import mimetypes
from control import Desk, ROOT, LANG, MARKETS, CHANNELS, digest, now, media_hash
import proof
import worker
import discovery


def load_editions():
    pinned = json.loads((ROOT / "evidence/media.json").read_text())
    return {
        code: dict(
            json.loads((ROOT / f"media/{code}.json").read_text()),
            lang=code,
            language=label,
            market=MARKETS[code],
            hash=pinned[code],
        )
        for code, label in LANG.items()
    }


def observe(base, space):
    try:
        return worker.state(base / (space + "-worker.sqlite"))
    except Exception:
        return dict(health="unavailable", items=[], slots=0, gaps=None)


def run_renders(desk, finished):
    while not finished.is_set():
        try:
            if (
                desk.renders.state("studio")["available"]
                or desk.renders.state("lab")["available"]
            ):
                if desk.renders.tick():
                    continue
        except Exception:
            pass
        finished.wait(2)


def run_audits(desk, finished):
    while not finished.is_set():
        for w in ("studio", "lab"):
            try:
                with desk.connect() as db:
                    db.execute("BEGIN")
                    if not db.execute(
                        "SELECT 1 FROM edits WHERE space=? AND status='Recalled'", (w,)
                    ).fetchone():
                        desk.audit.tick(w)
            except Exception:
                # Never share error payloads with the UI. The next tick retries
                # coordination errors, while invalid media fails inside the queue.
                continue
        finished.wait(1.5)


def supervise(base, finished):
    while not finished.is_set():
        for w in ["studio", "lab"]:
            try:
                worker.tick(base / (w + "-worker.sqlite"))
            except Exception:
                pass  # read-side heartbeat reports loss, no dispatch capability
        finished.wait(30)


def host(desk, port):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Attention"

        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def send(self, body, status=200, mime="application/json", headers=None):
            data = (
                body
                if isinstance(body, bytes)
                else json.dumps(body, allow_nan=False).encode()
            )
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def dispatch_local(self, post):
            address = "127.0.0.1:" + str(self.server.server_port)
            if self.headers.get("Host") != address:
                raise PermissionError("Use the trusted local address")
            url = urlsplit(self.path)
            path = url.path
            c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            key = "eye" + str(self.server.server_port)
            token = c[key].value if key in c else ""
            if post:
                if (
                    self.headers.get("Origin") != "http://" + address
                    or self.headers.get("Content-Type") != "application/json"
                    or self.headers.get("X-Attention") != "local"
                ):
                    raise PermissionError("Same-origin JSON required")
                n = int(self.headers.get("Content-Length", 0))
                if not 0 < n <= 8192:
                    raise ValueError("Request too large")
                data = json.loads(self.rfile.read(n))
                if not isinstance(data, dict):
                    raise ValueError("Invalid request")
                if path in ("/login", "/desktop"):
                    t = (
                        desk.claim_ticket(data["ticket"])
                        if path == "/desktop"
                        else desk.login(data["space"], data["role"], data["key"])
                    )
                    return self.send(
                        {},
                        headers={
                            "Set-Cookie": f"{key}={t}; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800"
                        },
                    )
                if path == "/logout":
                    with desk.connect() as db:
                        db.execute(
                            "DELETE FROM sessions WHERE hash=?",
                            (digest(token.encode()),),
                        )
                    return self.send(
                        {},
                        headers={
                            "Set-Cookie": f"{key}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
                        },
                    )
                if path == "/action":
                    return self.send(desk.act(token, data))
            if not post:
                if path == "/favicon.ico":
                    return self.send(b"", 204)
                if path == "/health":
                    return self.send(dict(scope="local", publishing=False))
                public = {
                    "/": "index.html",
                    "/recover": "recover.html",
                    "/style.css": "style.css",
                    "/app.js": "app.js",
                    "/map.js": "map.js",
                    "/inter.woff2": "inter.woff2",
                    "/land.json": "land.json",
                    "/icons.svg": "icons.svg",
                    "/recovery.js": "recovery.js",
                }
                if path in public:
                    f = ROOT / "web" / public[path]
                    return self.send(
                        f.read_bytes(),
                        mime=mimetypes.guess_type(f)[0] or "application/octet-stream",
                    )
            s = desk.read(token)
            space = s["space"]
            if post:
                if path == "/rehearse":
                    if "trial" not in s["allowed"]:
                        raise PermissionError("Operator required")
                    if not hasattr(os, "uname") or os.uname().sysname != "Linux":
                        raise ValueError("Requires the Linux rehearsal host")
                    from release import rehearse

                    if not self.server.checking.acquire(False):
                        return self.send({"error": "Already checking"}, 409)
                    try:
                        return self.send(rehearse())
                    finally:
                        self.server.checking.release()
                if path == "/checks":
                    if "trial" not in s["allowed"]:
                        raise PermissionError("Operator required")
                    if not self.server.checking.acquire(False):
                        return self.send({"error": "Already checking"}, 409)
                    try:
                        results = dict(proof.check(), binding=proof.binding(s))
                        self.server.smoke[space] = results
                        return self.send(results)
                    finally:
                        self.server.checking.release()
            else:
                if path == "/snapshot":
                    if "backup" not in s["allowed"]:
                        raise PermissionError("Operator required")
                    return self.send(desk.recover(space))
                if path == "/state":
                    return self.send(
                        dict(
                            **s,
                            rehearsal=bool(
                                os.uname().sysname == "Linux"
                                and os.access("/usr/bin/openssl", os.X_OK)
                            )
                            if hasattr(os, "uname")
                            else False,
                            binding=proof.binding(s),
                            time=now(),
                            observation=observe(desk.base, space),
                        )
                    )
                if path == "/catalog":
                    return self.send(
                        dict(
                            editions=load_editions(),
                            channels=CHANNELS,
                            story=json.loads(
                                (ROOT / "evidence/story.json").read_text()
                            ),
                            checks=proof.inventory(),
                            routes=proof.routes(),
                            integrity=proof.integrity(),
                            replay=discovery.demo(),
                        )
                    )
                if path == "/proof":
                    return self.send(
                        proof.report(
                            s, observe(desk.base, space), self.server.smoke.get(space)
                        ),
                        headers={
                            "Content-Disposition": 'attachment; filename="attention-proof.json"'
                        },
                    )
                if path == "/replay":
                    q = {
                        k: v[0]
                        for k, v in parse_qs(url.query).items()
                        if k in ("window", "platform", "market", "category", "language")
                    }
                    return self.send(discovery.demo(**q))
                if path == "/integrity":
                    return self.send(proof.integrity())
                if path == "/benchmark":
                    p = ROOT / "media/benchmark.json"
                    return self.send(json.loads(p.read_text()) if p.exists() else {})
                if path.startswith("/preview/"):
                    code = path.removeprefix("/preview/").removesuffix(".mp4")
                    if (
                        code not in LANG
                        or s["edits"].get(code, {}).get("status") == "Recalled"
                        or media_hash(code) != self.server.pins[code]
                    ):
                        raise PermissionError("Preview blocked")
                    return self.send(
                        desk.renders.get(space, code),
                        mime="video/mp4",
                        headers={
                            "Content-Disposition": f'attachment; filename="review-{code}.mp4"'
                        },
                    )
                m = re.fullmatch(r"/media/(en|ko|vi|ja|hi)\.(mp4|jpg|vtt|json)", path)
                if m:
                    code = m[1]
                    if s["edits"].get(code, {}).get("status") == "Recalled":
                        raise PermissionError("Shared story frozen")
                    f = ROOT / path[1:]
                    data = f.read_bytes()
                    if (
                        media_hash(code) != self.server.pins[code]
                        or digest(data) != self.server.assets[path]
                    ):
                        raise PermissionError("File mismatch. Isolate this package.")
                    extra = {"Accept-Ranges": "bytes"}
                    if url.query == "download":
                        extra["Content-Disposition"] = (
                            f'attachment; filename="Dallas-{code}.{m[2]}"'
                        )
                    status = 200
                    if "Range" in self.headers:
                        numbers = re.fullmatch(
                            r"bytes=(\d+)-(\d*)", self.headers["Range"]
                        )
                        if not numbers:
                            return self.send({}, 416)
                        start = int(numbers[1])
                        end = min(int(numbers[2] or len(data) - 1), len(data) - 1)
                        if start > end:
                            return self.send({}, 416)
                        extra["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
                        data = data[start : end + 1]
                        status = 206
                    return self.send(
                        data,
                        status,
                        mimetypes.guess_type(f)[0] or "application/octet-stream",
                        extra,
                    )
            return self.send({"error": "Unknown route"}, 404)

        def route(self, post):
            try:
                self.dispatch_local(post)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except PermissionError as e:
                self.send(
                    {"error": str(e) if not e.filename else "Permission denied"}, 403
                )
            except FileNotFoundError:
                self.send({"error": "No local file or snapshot available."}, 404)
            except (
                KeyError,
                TypeError,
                AttributeError,
                OverflowError,
                UnicodeError,
                json.JSONDecodeError,
            ):
                self.send({"error": "Invalid request"}, 400)
            except ValueError as e:
                self.send({"error": str(e)[:180]}, 409)
            except Exception:
                self.send({"error": "Unavailable. Keep held and use recovery."}, 503)

        def do_POST(self):
            self.route(True)

        def do_GET(self):
            self.route(False)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.checking = threading.Lock()
    server.smoke = {}
    server.pins = json.loads((ROOT / "evidence/media.json").read_text())
    server.assets = {
        f"/media/{k}.{ext}": digest((ROOT / f"media/{k}.{ext}").read_bytes())
        for k in LANG
        for ext in ("jpg", "json", "vtt", "mp4")
        if (ROOT / f"media/{k}.{ext}").is_file()
    }
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / ".runtime")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--open", action="store_true", help="Open local sign-in screen")
    opts = parser.parse_args()
    os.umask(0o077)
    desk = Desk(opts.data)
    server = host(desk, opts.port)
    done = threading.Event()
    threading.Thread(target=run_renders, args=(desk, done), daemon=True).start()
    threading.Thread(target=run_audits, args=(desk, done), daemon=True).start()
    threading.Thread(target=supervise, args=(desk.base, done), daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    print(
        f"ATTENTION • local review at {address}. Role keys in {desk.base}.", flush=True
    )
    if opts.open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        done.set()
        server.server_close()


if __name__ == "__main__":
    main()
