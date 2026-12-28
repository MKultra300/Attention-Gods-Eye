"""One address for everything. The recovery page answers when the app does not, and nobody but the person at this computer can use it."""
from __future__ import annotations

import hashlib
import http.client
import http.server
import json
import os
import re
import socketserver
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from gateway import __main__ as program
from gateway import stopfile, tell
from gateway.web import Gate
from tests import receiver

NAME = b'NAME = "Test Desk"\n'


class Upstream(http.server.BaseHTTPRequestHandler):
    """Stands where the app would be and shows what arrives there."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a) -> None:
        pass

    def do_GET(self) -> None:
        self.server.seen.append((self.command, self.path, dict(self.headers)))
        if self.path == "/feed":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for i in range(3):
                self.wfile.write(f"data: {i}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.4)
            self.close_connection = True
            return
        body = b"0123456789" if self.path != "/big" else bytes(3 << 20)
        r = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
        if r:
            a, b = int(r[1]), int(r[2])
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{b}/10")
            body = body[a:b + 1]
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "attn=1; HttpOnly")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        b = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.seen.append((self.command, self.path, dict(self.headers)))
        out = json.dumps({"got": len(b), "sha": hashlib.sha256(b).hexdigest()}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class Fake:
    """A supervisor without programs, to test the page alone."""

    def __init__(self, home: Path, app_port: int) -> None:
        self.home, self.app_port, self.public = home, app_port, 0
        self.busy, self.calls, self.back_ok = "", [], True
        self.v = {"phase": "running", "text": "", "last": None, "safe": False, "at": 1, "release": {"version": "1.0.1", "digest": "a" * 64, "previous": "1.0.0", "previous_digest": "b" * 64},
                  "parts": {"app": {"pid": 5, "ok": True, "restarts": 0, "since": 1, "why": ""}, "data": {"pid": None, "ok": False, "restarts": 4, "since": 1, "why": "ended <b>badly</b>"}}}

    def view(self) -> dict:
        return self.v

    def closed_for_writes(self) -> str:
        return self.busy

    def way_back(self) -> dict:
        return {"ok": self.back_ok, "version": "1.0.0", "digest": "b" * 64, "text": "Version 1.0.0 starts again.", "code": "" if self.back_ok else "data", "copy": None if self.back_ok else {"at": 1_798_000_000_000}}

    def __getattr__(self, name: str):
        if name in ("back", "restart", "safe", "back_with_copy", "restore"):
            return lambda *a: self.calls.append((name, *a)) or {"ok": True, "text": "done"}
        raise AttributeError(name)


class GateCase(unittest.TestCase):
    def setUp(self) -> None:
        t = tempfile.TemporaryDirectory(prefix="attn-gate-")
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)
        stopfile.create(self.home)
        (self.home / "gateway").mkdir()
        salt = os.urandom(16)
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        pub = Ed25519PrivateKey.from_private_bytes(hashlib.scrypt(b"the owner phrase", salt=salt, n=2 ** 10, r=8, p=1, dklen=32)).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        (self.home / "gateway/owner.json").write_text(json.dumps({"install": "in_1", "public": pub.hex(), "salt": salt.hex(), "n": 2 ** 10}))
        self.up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        self.up.daemon_threads, self.up.seen = True, []
        self.addCleanup(self.up.server_close)
        self.addCleanup(self.up.shutdown)
        threading.Thread(target=self.up.serve_forever, args=(0.05,), daemon=True).start()
        self.keeper = Fake(self.home, self.up.server_address[1])
        self.gate = self.serve()

    def serve(self) -> Gate:
        g = Gate(self.keeper, 0, name="Test Desk")
        self.addCleanup(g.server_close)
        self.addCleanup(g.shutdown)
        threading.Thread(target=g.serve_forever, args=(0.05,), daemon=True).start()
        self.port = g.server_address[1]
        return g

    def ask(self, method: str, path: str, body: bytes | None = None, raw: bool = False, **h):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        h = {"Host": f"127.0.0.1:{self.port}", **{k.replace("_", "-"): v for k, v in h.items()}}
        if body is not None:
            h["Content-Length"] = str(len(body))
        for k, v in h.items():
            if v is not None:
                c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        return r if raw else (r.status, r.read(), r)

    def form(self, do: str, token: str | None = "", origin: str | None = "", **kw):
        from urllib.parse import urlencode
        if token == "":
            token = re.search(rb'name="token" value="([^"]+)"', self.ask("GET", "/recovery")[1])[1].decode()
        o = f"http://127.0.0.1:{self.port}" if origin == "" else origin
        b = urlencode({**({"token": token} if token else {}), "do": do, **kw}).encode()
        return self.ask("POST", "/recovery", b, Content_Type="application/x-www-form-urlencoded", Origin=o)


class Through(GateCase):
    def test_a_request_passes_unchanged(self):
        s, b, r = self.ask("GET", "/x?a=1", Cookie="attn=2", X_Attn_Token="t", Connection="keep-alive", Proxy_Authorization="secret")
        self.assertEqual((s, b, r.getheader("Set-Cookie"), r.getheader("Content-Security-Policy")), (200, b"0123456789", "attn=1; HttpOnly", "default-src 'none'"))
        m, p, h = self.up.seen[-1]
        self.assertEqual((m, p, h["Host"], h["Cookie"], h["X-Attn-Token"]), ("GET", "/x?a=1", f"127.0.0.1:{self.port}", "attn=2", "t"))
        self.assertNotIn("Proxy-Authorization", h)

    def test_a_part_of_a_video(self):
        s, b, r = self.ask("GET", "/v.mp4", Range="bytes=2-4")
        self.assertEqual((s, b, r.getheader("Content-Range")), (206, b"234", "bytes 2-4/10"))

    def test_large_answers_and_large_uploads(self):
        self.assertEqual(len(self.ask("GET", "/big")[1]), 3 << 20)
        b = os.urandom(5 << 20)
        self.assertEqual(json.loads(self.ask("POST", "/up", b)[1]), {"got": len(b), "sha": hashlib.sha256(b).hexdigest()})

    def test_the_live_feed_arrives_as_it_is_written(self):
        t = time.monotonic()
        r = self.ask("GET", "/feed", raw=True)
        self.assertEqual(r.readline(), b"data: 0\n")
        self.assertLess(time.monotonic() - t, 0.35)
        self.assertTrue(r.read().endswith(b"data: 2\n\n"))

    def test_only_this_app_can_be_reached(self):
        self.assertEqual(self.ask("GET", "http://example.org/")[0], 400)
        self.assertEqual(self.ask("CONNECT", "example.org:443")[0], 501)
        self.assertEqual(self.ask("GET", "/x", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/x", Transfer_Encoding="chunked")[0], 411)
        self.assertEqual(self.up.seen, [])

    def test_the_address_answers_without_the_app(self):
        self.up.shutdown()
        self.up.server_close()
        s, b, _ = self.ask("GET", "/")
        self.assertEqual((s, b'href="/recovery"' in b), (502, True))
        s, b, _ = self.ask("GET", "/api/w/x/state")
        self.assertEqual((s, json.loads(b)["error"]), (502, "app_down"))

    def test_changes_wait_while_the_version_changes(self):
        self.keeper.busy = "The app is being updated."
        s, b, _ = self.ask("POST", "/api/w/x/do/y", b"{}")
        self.assertEqual((s, json.loads(b)["error"], self.up.seen), (503, "updating", []))
        self.assertEqual(self.ask("GET", "/x")[0], 200)


class Recovery(GateCase):
    def test_the_page_stands_alone(self):
        self.up.shutdown()
        self.up.server_close()
        s, b, r = self.ask("GET", "/recovery")
        self.assertEqual(s, 200)
        self.assertNotIn(b"<script", b)
        self.assertNotIn(b"style=", b)
        self.assertIn(b"ended &lt;b&gt;badly&lt;/b&gt;", b)
        self.assertIn(b"Test Desk", b)
        csp = r.getheader("Content-Security-Policy")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(self.ask("GET", "/recovery/style.css")[0], 200)

    def test_stop_without_the_app_and_without_signing_in(self):
        self.up.shutdown()
        self.up.server_close()
        t = time.monotonic()
        self.assertEqual(self.form("stop")[0], 303)
        self.assertLess(time.monotonic() - t, 2)
        s = stopfile.read(self.home)["install"]
        self.assertEqual((s["stopped"], s["epoch"]), (True, 1))
        self.assertIn(b"Publishing is stopped", self.ask("GET", "/recovery")[1])

    def test_an_unreadable_stop_record_is_shown_as_stopped(self):
        (self.home / "stop.json").write_text("{")
        self.assertIn(b"cannot be read", self.ask("GET", "/recovery")[1])

    def test_other_pages_cannot_press_the_buttons(self):
        for kw in (dict(token=None), dict(token="x" * 43), dict(origin="http://evil.example"), dict(origin=None), dict(origin="null")):
            self.assertEqual(self.form("stop", **kw)[0], 403, kw)
        self.assertEqual(self.ask("GET", "/recovery", Host="evil.example")[0], 403)
        self.assertEqual(stopfile.read(self.home), {})

    def test_going_back_needs_the_owner(self):
        self.assertEqual(self.form("back", phrase="wrong phrase")[0], 303)
        self.assertEqual(self.keeper.calls, [])
        self.assertIn(b"not the owner", self.ask("GET", "/recovery")[1])
        self.form("back", phrase="the owner phrase")
        self.settle(lambda: self.keeper.calls)
        self.assertEqual(self.keeper.calls, [("back", "the recovery page")])

    def settle(self, f) -> None:
        end = time.monotonic() + 3
        while not f() and time.monotonic() < end:
            time.sleep(0.02)

    def test_five_wrong_tries_and_the_wait_survives_a_restart(self):
        for _ in range(5):
            self.form("back", phrase="wrong phrase")
        self.serve()
        self.form("back", phrase="the owner phrase")
        time.sleep(0.1)
        self.assertEqual(self.keeper.calls, [])
        self.assertIn(b"five minutes", self.ask("GET", "/recovery")[1])

    def test_restart_and_safe_start_work_from_the_recovery_page(self):
        for do, call in (("restart", ("restart",)), ("plain", ("safe", True)), ("full", ("safe", False))):
            self.keeper.calls.clear()
            self.form(do)
            self.settle(lambda: self.keeper.calls)
            self.assertEqual(self.keeper.calls, [call])
        self.assertEqual(self.form("format the disk")[0], 400)

    def test_a_copy_is_offered_only_when_the_old_version_cannot_read_the_data(self):
        self.assertNotIn(b'value="copy"', self.ask("GET", "/recovery")[1])
        self.keeper.back_ok = False
        self.assertIn(b'value="copy"', self.ask("GET", "/recovery")[1])
        self.form("copy", phrase="the owner phrase")
        self.settle(lambda: self.keeper.calls)
        self.assertEqual(self.keeper.calls, [("back_with_copy", "the recovery page")])


class Program(unittest.TestCase):
    """The program that runs all the time: `python -m gateway`."""

    def test_the_address_is_free_before_the_lock_is(self):
        """Whoever waits for the lock, such as the installer, may take the address at once."""
        did = []
        with tempfile.TemporaryDirectory() as t, mock.patch.object(program, "Keeper") as k, mock.patch.object(program, "Gate") as g, mock.patch.object(program.threading.Event, "wait", return_value=True), mock.patch.object(program.signal, "signal"), mock.patch.object(program.parts, "trust") as trust:
            k.return_value.close.side_effect = lambda: did.append("lock")
            g.return_value.server_close.side_effect = lambda: did.append("address")
            self.assertEqual(program.main(["--home", t]), 0)
        self.assertEqual(did, ["address", "lock"])
        trust.assert_called_once()  # its Python may look for the certificates of the internet in the wrong place


class Quick(unittest.TestCase):
    def test_no_server_asks_for_the_name_of_this_computer(self):
        """Python's own server looks its address up in the network when it starts. On a Mac that can take many seconds."""
        from attn.deliver import emulator
        from attn.server import http as app
        with mock.patch("socket.getfqdn", side_effect=AssertionError("asked the network for a name")):
            for cls in (Gate, app.App, emulator.Server):
                s = cls.__new__(cls)
                http.server.ThreadingHTTPServer.__init__(s, ("127.0.0.1", 0), None)
                self.assertGreater(s.server_port, 0)
                socketserver.TCPServer.server_close(s)


class Telling(unittest.TestCase):
    """Alerts leave the computer only to an address the owner confirmed, over HTTPS, and say no more than needed."""

    def serve(self, **kw):
        return receiver.serve(self, **kw)

    def test_a_message_arrives_at_the_address_of_the_owner(self):
        u, got = self.serve()
        self.assertEqual(tell.send({"kind": "web", "url": u, "authorized": True}, "Test Desk", "A worker stopped", "Open the app."), "")
        self.assertEqual(got[0][1]["title"], "A worker stopped")
        self.assertEqual(set(got[0][1]), {"app", "title", "text", "content", "at"})

    def test_a_phone_gets_its_secret_name_inside_the_message(self):
        """As ntfy describes it: JSON to the root address, the name as `topic`, urgency 1 to 5."""
        u, got = self.serve()
        r = {"kind": "phone", "url": u.replace("/hook", "/secret-name-of-this-phone"), "authorized": True}
        for n, want in ((5, 5), (0, 1), (9, 5)):
            self.assertEqual(tell.send(r, "Test Desk", "A worker stopped", "Open the app.", n), "")
            path, m, head = got.pop()
            self.assertEqual((path, m), ("/", {"topic": "secret-name-of-this-phone", "title": "A worker stopped", "message": "Open the app.", "priority": want}))
            self.assertNotIn("secret-name", json.dumps(head))

    def test_messages_go_only_where_the_owner_allowed(self):
        u, got = self.serve(status=302, to="https://localhost:1/other")
        self.assertIn("302", tell.send({"kind": "web", "url": u, "authorized": True}, "a", "b", "c"))
        for r in ({"kind": "web", "url": "http://localhost/x", "authorized": True}, {"kind": "web", "url": u}, {"kind": "web", "url": "file:///etc/passwd", "authorized": True}, {"kind": "carrier pigeon", "authorized": True}):
            self.assertTrue(tell.send(r, "a", "b", "c"), r)
        self.assertEqual(len(got), 1)


if __name__ == "__main__":
    unittest.main()
