"""The one address people open. It passes everything on to the app, except /recovery, which it answers itself. Standard library only.

The recovery page needs no app, no database, no script and no sign-in to be read, and it can always stop publishing. Everything that
could undo or replace something asks for the owner's passphrase. It answers only on this computer, only under its own name, and only
to its own forms.
"""
from __future__ import annotations

import hmac
import html
import http.client
import json
import secrets
import socket
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

from . import stopfile
from .pack import Refused
from .releases import load, owner_card, save, unlock

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade"}
CSP = "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
SAFE = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Cache-Control": "no-store", "Content-Security-Policy": CSP, "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin"}
TRIES, WAIT = 5, 300_000  # wrong passphrases, then a pause
E = html.escape

CSS = """
:root { --paper: #eef3f4; --panel: #fff; --ink: #10243b; --ink-2: #44586c; --line: #c9d5da; --edge: #6f8494; --good: #19733a; --bad: #b3261e; --wait: #8a5a00; --focus: #0b57d0; color-scheme: light dark; }
@media (prefers-color-scheme: dark) { :root { --paper: #0c1b2c; --panel: #13273d; --ink: #e9f1f5; --ink-2: #a9bccb; --line: #2a4058; --edge: #6c8399; --good: #63d186; --bad: #ff8a80; --wait: #f2be3d; --focus: #9cc9ff; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink); font: 1rem/1.5 "B612", system-ui, sans-serif; }
main { max-width: 46rem; margin: 0 auto; padding: 2rem 1rem 4rem; }
h1 { font-size: 1.9rem; line-height: 1.2; margin: 0 0 .5rem; }
h2 { font-size: 1.2rem; margin: 0 0 .4rem; }
p { margin: 0 0 .8rem; max-width: 65ch; }
section { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 1.1rem 1.2rem; margin: 1.2rem 0 0; }
.note { border-left: 6px solid var(--edge); }
.note.good { border-left-color: var(--good); } .note.bad { border-left-color: var(--bad); }
table { border-collapse: collapse; width: 100%; } caption { text-align: left; font-weight: 700; padding: 0 0 .4rem; }
th, td { text-align: left; padding: .45rem .8rem .45rem 0; border-top: 1px solid var(--line); vertical-align: top; font-weight: 400; }
thead th { color: var(--ink-2); border-top: 0; }
.good b { color: var(--good); } .bad b { color: var(--bad); } .wait b { color: var(--wait); }
form { margin: .4rem 0 0; } label { display: block; margin: .7rem 0 .2rem; }
input[type=password], input[type=text] { font: inherit; color: inherit; background: var(--paper); border: 1px solid var(--edge); border-radius: 6px; padding: .5rem .7rem; width: 100%; max-width: 28rem; min-height: 2.75rem; display: block; }
button, .btn { font: inherit; min-height: 2.75rem; padding: .5rem 1rem; border: 1px solid var(--edge); border-radius: 7px; background: var(--panel); color: var(--ink); cursor: pointer; margin: .7rem .5rem 0 0; }
button.stop { background: #b3261e; border-color: #b3261e; color: #fff; font-weight: 700; }
:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.sub { color: var(--ink-2); font-size: .9rem; } code { font-size: .9rem; overflow-wrap: anywhere; }
@media (max-width: 34rem) { th:nth-child(3), td:nth-child(3) { display: none; } }
"""

PARTS = {"app": "The app you see", "data": "Reading sources", "media": "Making videos", "delivery": "Posting"}
PHASE = {"starting": ("wait", "Starting"), "running": ("good", "Running"), "updating": ("wait", "Being updated"), "returning": ("wait", "Going back to the version before"), "restoring": ("wait", "Bringing data back"),
         "trouble": ("bad", "Not running properly"), "stopping": ("wait", "Stopping")}


class Gate(ThreadingHTTPServer):
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 128

    def __init__(self, keeper, port: int, name: str = "The app") -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.keeper, self.name, self.token = keeper, name, secrets.token_urlsafe(32)
        p = self.server_address[1]
        self.hosts = {f"127.0.0.1:{p}", f"localhost:{p}", f"[::1]:{p}"}
        self.note, self.busy, self.guard = ("", "", 0.0), False, threading.Lock()

    def server_bind(self) -> None:
        TCPServer.server_bind(self)  # HTTPServer would ask the network for the name of this computer, which can take many seconds on a Mac
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address) -> None:
        pass  # a page that was closed in the middle of an answer

    def say(self, tone: str, text: str) -> None:
        self.note = (tone, text, time.monotonic())

    def owner(self, phrase: str) -> bool:
        """The owner's passphrase, with a pause after five wrong ones. The count is on disk, so a restart does not reset it."""
        f, now = self.keeper.home / "gateway/tries.json", time.time_ns() // 1_000_000
        with self.guard:
            t = load(f) or {}
            t = t if isinstance(t.get("n"), int) and now - t.get("at", 0) < WAIT else {"n": 0}
            if t["n"] >= TRIES:
                self.say("bad", "Too many wrong passwords. Wait five minutes and try again.")
                return False
            save(f, {"n": t["n"] + 1, "at": now})  # counted before it is checked, so that nothing can be tried in parallel
            card = owner_card(self.keeper.home)
            if unlock(card, phrase):
                f.unlink(missing_ok=True)
                return True
            self.say("bad", "There is no owner on this computer yet." if not card else "That is not the owner’s password." if t["n"] + 1 < TRIES else "That is not the owner’s password. Wait five minutes before the next try.")
            return False

    def later(self, f, *a) -> None:
        """Long work runs beside the page, one thing at a time."""
        def run() -> None:
            try:
                r = f(*a)
                self.say("good" if r.get("ok") else "bad", r.get("text", ""))
            except Refused as e:
                self.say("bad", e.text)
            except Exception as e:
                self.say("bad", f"That did not work ({type(e).__name__}).")
            finally:
                self.busy = False
        with self.guard:
            if self.busy:
                self.say("bad", "Something is already being done. Wait for it to finish.")
                return
            self.busy = True
        self.say("wait", "Working on it. This page shows the result.")
        threading.Thread(target=run, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version, timeout = "HTTP/1.1", "gateway", "", 75

    def log_message(self, *a) -> None:
        pass

    # one request --------------------------------------------------------------------------------------------------
    def _run(self) -> None:
        try:
            if not self.path.startswith("/") or self.path.startswith("//"):
                return self._plain(400, "Only this app can be reached here.")
            if (self.headers.get("Host") or "").lower() not in self.server.hosts:
                return self._plain(403, "This app only answers on this computer’s own address.")
            if self.headers.get("Transfer-Encoding"):
                return self._plain(411, "The size of the request is missing.")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0:
                return self._plain(400, "The size of the request cannot be read.")
            path = urlsplit(self.path).path
            if path == "/recovery" or path.startswith("/recovery/"):
                return self._recovery(path, n)
            self._pass(path, n)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True

    do_GET = do_POST = do_HEAD = _run

    def _send(self, status: int, body: bytes, kind: str, extra: dict | None = None) -> None:
        if status >= 400:
            self.close_connection = True  # an unread body must not be taken for the next request
        self.send_response(status)
        for k, v in {**SAFE, "Content-Type": kind, "Content-Length": str(len(body)), **({"Connection": "close"} if status >= 400 else {}), **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _plain(self, status: int, text: str) -> None:
        self._send(status, text.encode(), "text/plain; charset=utf-8")

    def _json(self, status: int, code: str, text: str, extra: dict | None = None) -> None:
        self._send(status, json.dumps({"error": code, "message": text}, ensure_ascii=False).encode(), "application/json", extra)

    # passing on ------------------------------------------------------------------------------------------------------
    def _pass(self, path: str, n: int) -> None:
        wait = self.server.keeper.closed_for_writes()
        if wait and self.command == "POST":
            return self._json(503, "updating", wait, {"Retry-After": "20"})
        c, r = http.client.HTTPConnection("127.0.0.1", self.server.keeper.app_port, timeout=75), None
        try:
            try:
                c.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
                drop = HOP | {x.strip().lower() for x in (self.headers.get("Connection") or "").split(",")}
                for k, v in self.headers.items():
                    if k.lower() not in drop:
                        c.putheader(k, v)
                c.endheaders()
            except OSError:
                return self._down(path)
            left = n
            try:
                while left:
                    b = self.rfile.read(min(left, 1 << 16))
                    if not b:
                        self.close_connection = True
                        return
                    c.send(b)
                    left -= len(b)
            except OSError:
                self.close_connection = True  # the app has already answered: read what it said
            try:
                r = c.getresponse()
            except (OSError, http.client.HTTPException):
                return self._down(path)
            self.send_response_only(r.status, r.reason)
            size = r.getheader("Content-Length")
            for k, v in r.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            if size is None or left or self.close_connection:
                self.close_connection = True
                self.send_header("Connection", "close")
            self.end_headers()
            while self.command != "HEAD":
                b = r.read1(1 << 16)
                if not b:
                    break
                self.wfile.write(b)
                self.wfile.flush()
            if r.length:  # cut off in the middle: the browser must notice
                self.close_connection = True
        except http.client.HTTPException:
            self.close_connection = True
        finally:
            c.close()

    def _down(self, path: str) -> None:
        text = self.server.keeper.closed_for_writes() or "The app does not answer. It is started again by itself."
        if path.startswith("/api/"):
            return self._json(502, "app_down", text)
        self._send(502, self._html("The app does not answer", f'<h1>The app does not answer</h1><p>{E(text)}</p><p>Nothing is lost. This page tries again every few seconds. You can also open <a href="/recovery">the recovery page</a>, where publishing can be stopped at any time.</p>', refresh=4), "text/html; charset=utf-8")

    # the recovery page ----------------------------------------------------------------------------------------------------
    def _html(self, title: str, body: str, refresh: int = 0) -> bytes:
        r = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
        return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light dark">{r}'
                f'<title>{E(title)} – {E(self.server.name)}</title><link rel="stylesheet" href="/recovery/style.css"></head><body><main>{body}</main></body></html>').encode()

    def _recovery(self, path: str, n: int) -> None:
        if self.command != "POST":
            if path == "/recovery/style.css":
                return self._send(200, CSS.encode(), "text/css; charset=utf-8")
            if path != "/recovery":
                return self._send(303, b"", "text/plain", {"Location": "/recovery"})
            return self._send(200, self._page(), "text/html; charset=utf-8")
        if n > 20_000 or (self.headers.get("Origin") or "").lower() not in {f"http://{h}" for h in self.server.hosts} or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
            return self._plain(403, "This did not come from the recovery page itself.")
        f = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode("utf-8", "replace"), keep_blank_values=True).items()}
        if not hmac.compare_digest(f.get("token", "").encode(), self.server.token.encode()):
            return self._plain(403, "This page is out of date. Open the recovery page again.")
        s, k = self.server, self.server.keeper
        do = f.get("do")
        if do == "stop":
            stopfile.stop(k.home, "install", "the recovery page", "Stopped on the recovery page")
            s.say("good", "Publishing is stopped. Only the owner can allow it again, in the app.")
        elif do in ("restart", "plain", "full"):
            s.later(k.restart) if do == "restart" else s.later(k.safe, do == "plain")
        elif do in ("back", "copy", "restore"):
            if do == "restore" and not owner_card(k.home) or s.owner(f.get("phrase", "")):  # on an empty computer only the backup's own lock counts
                if do == "restore":
                    s.later(k.restore, f.get("folder", "").strip(), f["phrase"])
                else:
                    s.later(k.back if do == "back" else k.back_with_copy, "the recovery page")
        else:
            return self._plain(400, "Unknown button.")
        self._send(303, b"", "text/plain", {"Location": "/recovery"})

    def _form(self, do: str, label: str, fields: str = "", cls: str = "") -> str:
        return f'<form method="post" action="/recovery"><input type="hidden" name="token" value="{self.server.token}"><input type="hidden" name="do" value="{do}">{fields}<button{f" class={cls}" if cls else ""}>{E(label)}</button></form>'

    def _page(self) -> bytes:
        k, s = self.server.keeper, self.server
        v, w = k.view(), k.way_back()
        when = lambda ms: datetime.fromtimestamp(ms / 1000).strftime("%d %B, %H:%M") if ms else ""
        phrase = lambda i: f'<label for="{i}">Owner’s password</label><input id="{i}" type="password" name="phrase" autocomplete="current-password" required>'
        out = [f"<h1>Recovery</h1><p>This page belongs to a small separate program. It works even when {E(s.name)} does not.</p>"]
        tone, text, at = s.note
        if text and (s.busy or time.monotonic() - at < 90):
            out.append(f'<section class="note {tone}" role="status"><p><strong>{E(text)}</strong></p></section>')
        try:
            stops = stopfile.read(k.home)
            one = stops.get("install") or {}
            some = [x for n, x in stops.items() if x["stopped"] and n != "install"]
            if one.get("stopped"):
                say = f'<p class="bad"><b>■ Publishing is stopped</b> since {E(when(one["at"]))}.</p><p>Only the owner can allow it again, in the app.</p>'
            else:
                say = '<p class="good"><b>● Publishing is not stopped</b> as a whole.' + (f" {len(some)} single {'stops are' if len(some) > 1 else 'stop is'} on." if some else "") + " Posts still need a signed permission.</p>"
        except stopfile.Unreadable:
            say = '<p class="bad"><b>■ Nothing is published.</b> The record of the stop cannot be read, so the app holds every post. Press the button to write a new one.</p>'
        out.append(f"<section><h2>Publishing</h2>{say}{self._form('stop', 'Stop all publishing', cls='stop')}<p class='sub'>Works without signing in and without the app. A post that is already on its way to a platform is shown in the app.</p></section>")
        tone, words = PHASE.get(v["phase"], ("wait", v["phase"]))
        rows = []
        for n, p in v["parts"].items():
            t, sign, say = ("good", "●", "Works") if p["ok"] else ("wait", "◔", "Starting") if p["why"] == "starting" else ("bad", "■", p["why"].capitalize() or "Does not work")
            rows.append(f'<tr><th scope="row">{E(PARTS.get(n, n))}</th><td class="{t}"><b>{sign} {E(say)}</b></td><td>{p["restarts"]}</td></tr>')
        out.append(f'<section><h2>What runs</h2><p class="{tone}"><b>{E(words)}.</b> {E(v["text"] or "")}{" Added features are off." if v["safe"] else ""}</p><table><caption class="sr">Parts of the app</caption><thead><tr><th scope="col">Part</th><th scope="col">State</th><th scope="col">Restarts</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
                   f'{self._form("restart", "Start everything again")}{self._form("full", "Switch added features on again") if v["safe"] else self._form("plain", "Start without added features")}</section>')
        r, last = v["release"], v["last"]
        said = f'<p class="sub">Last change, {E(when(last.get("at", 0)))}: {E(last.get("text", ""))}</p>' if last else ""
        if w["ok"]:
            back = f'<p>{E(w["text"])} Authorizations and stops stay as they are.</p>{self._form("back", "Go back to version " + w["version"], phrase("p1"))}'
        elif w.get("copy"):
            back = f'<p>{E(w["text"])}</p>{self._form("copy", "Go back with the copy of " + when(w["copy"]["at"]), phrase("p2"))}'
        else:
            back = f"<p>{E(w['text'])}</p>"
        out.append(f"<section><h2>Version</h2><p>Version <strong>{E(r['version'] or '?')}</strong> is in use.</p>{back}{said}</section>")
        out.append('<section><h2>Bring back a backup</h2><p>For a damaged disk or a new computer. The data that is here now is set aside, not deleted. What comes back is read-only, and publishing stays stopped, until the owner has compared it with the platforms.</p>'
                   + self._form("restore", "Bring this backup back", f'<label for="folder">Backup folder</label><input id="folder" type="text" name="folder" autocomplete="off" spellcheck="false" required>{phrase("p3")}') + "</section>")
        d = r["digest"] or ""
        out.append(f'<section><h2>For someone who helps you</h2><p class="sub"><code>version {E(r["version"] or "?")}, {E(d[:16])}, {E(v["phase"])}; ' + E("; ".join(f"{n}: {'ok' if p['ok'] else p['why']}, {p['restarts']} restarts" for n, p in v["parts"].items())) + f'</code></p><p class="sub">Logs: <code>{E(str(Path(k.home) / "gateway/log"))}</code></p></section><p class="sub"><a href="/">Back to the app</a></p>')
        moving = s.busy or v["phase"] in ("starting", "updating", "returning", "restoring", "stopping")
        return self._html("Recovery", "".join(out), refresh=3 if moving else 0)
