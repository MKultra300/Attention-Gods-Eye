"""HTTP boundaries on a disposable desk, an ephemeral loopback port and local fixtures."""

from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import unittest

from control import Desk, LANG, ROOT
from server import host


class LocalHTTP(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.http = host(Desk(self.base), 0)
        self.addCleanup(self.http.server_close)
        self.worker = Thread(target=self.http.serve_forever, args=(0.01,), daemon=True)
        self.worker.start()
        self.addCleanup(self.worker.join, 5)
        self.addCleanup(self.http.shutdown)
        self.port = self.http.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        self.assertEqual(self.http.server_address, ("127.0.0.1", self.port))

    def fetch(self, path, *, cookie=None, post=None, headers=None, status=200):
        """No redirects, proxy lookup, cookie jar or access to a running installation."""
        fields = {"Cookie": cookie} if cookie else {}
        body = None
        if post is not None:
            fields.update(
                {
                    "Origin": self.origin,
                    "Content-Type": "application/json",
                    "X-Attention": "local",
                }
            )
            body = json.dumps(post).encode()
        fields.update(headers or {})
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=30)) as client:
            client.request("POST" if body else "GET", path, body=body, headers=fields)
            response = client.getresponse()
            payload = response.read()
            self.assertEqual(response.status, status, path)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(
                response.headers["Cross-Origin-Resource-Policy"], "same-origin"
            )
            self.assertIn(
                "frame-ancestors 'none'", response.headers["Content-Security-Policy"]
            )
            if response.headers.get_content_type() == "application/json":
                payload = json.loads(payload)
            return payload, response.headers

    def key(self, role, space="studio"):
        return (self.base / f"{space}-{role}.key").read_text()

    def login(self, role="operator", space="studio"):
        _, headers = self.fetch(
            "/login", post={"space": space, "role": role, "key": self.key(role, space)}
        )
        cookie = headers["Set-Cookie"]
        self.assertTrue("HttpOnly" in cookie and "SameSite=Strict" in cookie)
        return cookie.split(";", 1)[0]

    def state(self, cookie):
        return self.fetch("/state", cookie=cookie)[0]

    def act(self, cookie, action, *, status=200, state=None, **kwargs):
        current = state or self.state(cookie)
        data = {
            "action": action,
            "epoch": current["safe"]["epoch"],
            "version": current["version"],
            **kwargs,
        }
        return self.fetch("/action", cookie=cookie, post=data, status=status)[0]

    def test_public_surface_and_unauthenticated_requests(self):
        self.assertEqual(
            self.fetch("/health")[0], {"scope": "local", "publishing": False}
        )
        for path in ("/", "/recover"):
            html, headers = self.fetch(path)
            self.assertEqual(headers.get_content_type(), "text/html")
            self.assertTrue(html and self.key("owner").encode() not in html)
        for path in (
            "/state",
            "/catalog",
            "/proof",
            "/snapshot",
            "/media/en.mp4",
            "/integrity",
        ):
            self.fetch(path, status=403)
        self.fetch("/action", post={"action": "stop"}, status=403)
        self.fetch("/rehearse", post={}, status=403)

    def test_origin_host_content_and_request_validation(self):
        token = self.login()
        self.fetch("/health", headers={"Host": "other.invalid"}, status=403)
        for override in (
            {"Origin": "https://example.invalid"},
            {"Origin": "null"},
            {"Content-Type": "text/plain"},
            {"X-Attention": ""},
        ):
            self.fetch(
                "/action",
                post={"action": "stop"},
                headers=override,
                cookie=token,
                status=403,
            )
        self.fetch("/action", cookie=token, post=["stop"], status=409)
        self.fetch(
            "/action",
            cookie=token,
            post={"action": "stop", "padding": "x" * 8200},
            status=409,
        )
        self.assertFalse(self.state(token)["safe"]["stopped"])

    def test_login_scope_logout_and_rotation(self):
        for role, space in [("owner", "studio"), ("operator", "lab")]:
            self.fetch(
                "/login",
                post={"role": role, "space": space, "key": self.key("operator")},
                status=403,
            )
        session = self.login()
        lab = self.login(space="lab")
        self.assertEqual(
            self.fetch("/state?space=lab", cookie=session)[0]["space"], "studio"
        )
        self.assertEqual(self.state(lab)["space"], "lab")
        _, headers = self.fetch("/logout", cookie=session, post={})
        self.assertTrue("Max-Age=0" in headers["Set-Cookie"])
        self.fetch("/state", cookie=session, status=403)
        replacement = self.login()
        old = self.key("operator")
        self.act(self.login("owner"), "revoke", role="operator", key=self.key("owner"))
        self.fetch("/state", cookie=replacement, status=403)
        self.fetch(
            "/login",
            post={"role": "operator", "space": "studio", "key": old},
            status=403,
        )
        self.assertEqual(self.state(self.login())["role"], "operator")
        self.assertEqual(self.state(lab)["role"], "operator")

    def test_roles_and_no_live_routes(self):
        for role in ("service", "viewer", "reviewer"):
            session = self.login(role)
            self.fetch("/action", cookie=session, post={"action": "stop"}, status=403)
            self.fetch("/rehearse", cookie=session, post={}, status=403)
            self.fetch("/checks", cookie=session, post={}, status=403)
            self.fetch("/snapshot", cookie=session, status=403)
            if role == "service":
                self.fetch("/state", cookie=session, status=403)
        owner = self.login("owner")
        for route in ("publish", "schedule", "dispatch", "upload", "bill"):
            self.fetch("/" + route, cookie=owner, post={}, status=404)
            self.act(owner, route, status=403)
        state = self.state(owner)
        self.assertFalse(state["safe"]["publishing"])
        self.assertEqual(state["safe"]["budget"]["limit"], 0)

    def test_stop_receipt_stale_device_reauthentication(self):
        operator, owner, lab = (
            self.login(),
            self.login("owner"),
            self.login(space="lab"),
        )
        stale = self.state(operator)
        self.act(owner, "hold", lang="en")
        start = monotonic()
        latch = self.act(operator, "stop", state=stale)
        elapsed = monotonic() - start
        self.assertLess(elapsed, 2)
        self.assertTrue(latch["stopped"])
        self.assertFalse(self.state(lab)["safe"]["stopped"])
        receipt = latch["receipts"][0]
        self.assertEqual(receipt["kind"], "stop")
        self.assertEqual(receipt["epoch"], latch["epoch"])
        self.assertLessEqual(
            datetime.fromisoformat(receipt["receivedAt"]),
            datetime.fromisoformat(receipt["committedAt"]),
        )
        self.assertEqual(self.state(owner)["safe"]["receipts"][0], receipt)
        self.act(operator, "pause", state=stale, channel="TikTok", status=409)
        self.act(owner, "resume", state=stale, key=self.key("owner"), status=409)
        self.act(operator, "resume", key=self.key("operator"), status=403)
        self.act(owner, "resume", key="invalid", status=403)
        self.assertTrue(self.state(owner)["safe"]["stopped"])
        resumed = self.act(owner, "resume", key=self.key("owner"))
        self.assertFalse(resumed["stopped"] or resumed["publishing"])
        self.assertGreater(resumed["epoch"], latch["epoch"])

    def test_protected_ranges_integrity_and_recall(self):
        editor, lab = self.login(), self.login(space="lab")
        catalog = self.fetch("/catalog", cookie=editor)[0]
        self.assertEqual(set(catalog["editions"]), set(LANG))
        self.assertEqual(catalog["integrity"], {k: True for k in LANG})
        source = ROOT / "media/en.mp4"
        data, headers = self.fetch(
            "/media/en.mp4", cookie=editor, headers={"Range": "bytes=0-31"}, status=206
        )
        self.assertEqual(
            headers["Content-Range"], f"bytes 0-31/{source.stat().st_size}"
        )
        with source.open("rb") as stream:
            self.assertEqual(data, stream.read(32))
        self.fetch(
            "/media/en.mp4", cookie=editor, headers={"Range": "bytes=20-10"}, status=416
        )
        data, headers = self.fetch("/media/ko.vtt?download", cookie=editor)
        self.assertTrue(data.startswith(b"WEBVTT"))
        self.assertIn("attachment", headers["Content-Disposition"])
        # Change only the disposable host's expected digest, leaving the checkout untouched.
        self.http.pins["ja"] = "mismatch"
        self.fetch("/media/ja.jpg", cookie=editor, status=403)
        self.act(editor, "recall")
        for path in (
            "/media/en.mp4",
            "/media/ko.vtt?download",
            "/media/vi.jpg",
            "/media/hi.json",
        ):
            self.fetch(path, cookie=editor, status=403)
        self.assertTrue(
            self.fetch("/media/ko.vtt", cookie=lab)[0].startswith(b"WEBVTT")
        )

    def test_proof_binding_and_non_authorizing_checks(self):
        token, other = self.login("owner"), self.login("owner", space="lab")
        original, headers = self.fetch("/proof", cookie=token)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertFalse(original["checksCurrent"])
        self.assertNotEqual(
            original["binding"], self.fetch("/proof", cookie=other)[0]["binding"]
        )
        result = self.fetch("/checks", cookie=token, post={})[0]
        self.assertTrue(result["checks"])
        self.assertTrue(all(c["actual"] == c["expected"] for c in result["checks"]))
        current = self.fetch("/proof", cookie=token)[0]
        self.assertTrue(current["checksCurrent"])
        self.assertFalse(self.fetch("/proof", cookie=other)[0]["checksCurrent"])
        self.assertEqual(result["binding"], current["binding"])
        self.assertEqual(self.state(token)["binding"], current["binding"])
        self.assertFalse(current["independent"])
        self.assertEqual(set(current["gates"].values()), {"HOLD"})
        self.assertEqual(len(current["routes"]), 25)
        self.assertTrue(
            all(
                route["result"] == "blocked" and not any(route["grants"].values())
                for route in current["routes"]
            )
        )
        self.act(token, "stop")
        updated = self.fetch("/proof", cookie=token)[0]
        self.assertNotEqual(updated["binding"], current["binding"])
        self.assertFalse(updated["checksCurrent"])
        self.assertTrue(updated["safety"]["stopped"])
        self.assertEqual(updated["safety"]["receipts"][0]["kind"], "stop")
        report = json.dumps(updated)
        self.assertTrue(
            self.key("owner") not in report and token.split("=", 1)[1] not in report
        )

    def test_snapshot_is_workspace_bound_and_excludes_authority(self):
        operator, lab = self.login(), self.login(space="lab")
        self.act(operator, "hold", lang="ko")
        self.act(operator, "backup")
        self.fetch("/snapshot", cookie=lab, status=404)
        copy = self.fetch("/snapshot", cookie=operator)[0]
        self.assertEqual(copy["space"], "studio")
        self.assertEqual(copy["edits"][0][:2], ["ko", "Held"])
        self.assertEqual(set(copy), {"space", "at", "versions", "edits", "history"})
        serialized = json.dumps(copy)
        self.assertTrue(
            self.key("owner") not in serialized
            and operator.split("=", 1)[1] not in serialized
        )

    def test_upgrade_rehearsal_isolated_from_desk(self):
        operator = self.login()
        self.act(operator, "stop")
        before = self.state(operator)
        result = self.fetch("/rehearse", cookie=operator, post={})[0]
        self.assertTrue(result["simulationOnly"] and result["tamperingRejected"])
        self.assertEqual(result["ambiguousWrite"], "isolated")
        restored = result["restoredAfterBrokenPatch"]
        self.assertEqual(restored["active"], result["upgradedTo"])
        self.assertFalse(restored["publishing"])
        self.assertEqual(restored["grants"], 0)
        self.assertEqual(restored["independentReview"], "pending")
        after = self.state(operator)
        for key in ("safe", "version", "config", "history", "edits"):
            self.assertEqual(before[key], after[key])
