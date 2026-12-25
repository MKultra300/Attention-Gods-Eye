"""Disposable same-address recovery. All credentials and records are synthetic."""

import shutil
import tempfile
import time
import unittest
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode

from control import Desk
from recovery_host import emergency, inspect_snapshot
from server import host


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join(2)


def request(port, path="/inspect", key=None, origin=None, cookie=""):
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(
            "GET" if key is None else "POST",
            path,
            None if key is None else urlencode({"access": key}),
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": origin or f"http://127.0.0.1:{port}",
                "Cookie": cookie,
            },
        )
        result = conn.getresponse()
        return result.status, result.read().decode(), dict(result.getheaders())
    finally:
        conn.close()


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source, self.copy = root / "source", root / "restore"
        self.copy.mkdir()
        self.desk = Desk(self.source)
        self.owner_key = (self.source / "studio-owner.key").read_text()
        self.token = self.desk.login("studio", "owner", self.owner_key)
        s = self.desk.read(self.token)
        self.desk.act(
            self.token,
            {
                "action": "correct",
                "lang": "en",
                "title": "Private title",
                "voice": "silent",
                "version": s["version"],
                "epoch": s["safe"]["epoch"],
            },
        )
        self.receipt = self.desk.backup("studio")["hash"]
        self.snapshot = self.copy / "studio.snapshot"
        self.key = self.source / "recovery.key"

    def recover(self, port=0):
        return emergency(self.copy, "studio", self.receipt, port, self.key)

    def test_same_address_and_restart_drill(self):
        with host(self.desk, 0) as studio, running(studio) as port:
            self.assertEqual(request(port, "/health")[0], 200)
        start = time.monotonic()
        shutil.copyfile(self.source / "studio.snapshot", self.snapshot)
        before = self.snapshot.read_bytes()
        with self.recover(port) as (srv, key), running(srv):
            self.assertEqual(srv.server_port, port)
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            temporary = key.read_text()
            old = f"eye{port}=" + self.token
            self.assertEqual(request(port, "/recover", cookie=old)[0], 200)
            self.assertEqual(request(port, key=self.owner_key, cookie=old)[0], 403)
            self.assertEqual(
                request(port, key=temporary, origin="https://example.invalid")[0], 403
            )
            self.assertEqual(request(port, "/action", temporary)[0], 403)
            result, page, headers = request(port, key=temporary)
            self.assertEqual(result, 200)
            elapsed = time.monotonic() - start
            self.assertIn("Recheck", page)
            self.assertIn("unreconciled", page)
            self.assertIn(self.receipt, page)
            for secret in [self.token, self.owner_key, temporary, "Private title"]:
                self.assertNotIn(secret, page)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn("Set-Cookie", headers)
            print(
                f"Same-machine recovery fixture, copy to authenticated view {elapsed:.3f} s"
            )
        self.assertFalse(key.exists())
        with self.recover(port) as (srv, new_key), running(srv):
            self.assertEqual(request(port, key=temporary)[0], 403)
            self.assertEqual(request(port, key=new_key.read_text())[0], 200)
        self.assertEqual(self.snapshot.read_bytes(), before)
        self.assertEqual(list(self.copy.iterdir()), [self.snapshot])

    def test_late_corruption_and_expiry(self):
        shutil.copyfile(self.source / "studio.snapshot", self.snapshot)
        with self.recover() as (srv, key), running(srv) as port:
            temporary = key.read_text()
            self.assertEqual(request(port, key=temporary)[0], 200)
            self.snapshot.write_text(
                self.snapshot.read_text().replace("Recheck", "Held")
            )
            self.assertEqual(request(port, key=temporary)[0], 409)
            self.snapshot.unlink()
            self.assertEqual(request(port, key=temporary)[0], 409)
        shutil.copyfile(self.source / "studio.snapshot", self.snapshot)
        with (
            patch("recovery_host.LIFETIME", 0),
            self.recover() as (srv, key),
            running(srv) as port,
        ):
            self.assertEqual(request(port, key=key.read_text())[0], 403)

    def test_missing_wrong_workspace_old_receipt_or_wrong_key(self):
        with self.assertRaises(ValueError):
            inspect_snapshot(self.copy, "studio", self.receipt, self.key)
        shutil.copyfile(self.source / "studio.snapshot", self.snapshot)
        with self.assertRaises(ValueError):
            inspect_snapshot(self.copy, "studio", self.receipt)
        (self.copy / "recovery.key").write_bytes(b"x" * 32)
        with self.assertRaises(ValueError):
            inspect_snapshot(self.copy, "studio", self.receipt)
        self.desk.backup("lab")
        shutil.copyfile(self.source / "lab.snapshot", self.snapshot)
        with self.assertRaises(ValueError):
            inspect_snapshot(self.copy, "studio", self.receipt, self.key)
        # Even a valid later backup fails when given a different approved digest.
        self.desk.backup("studio")
        shutil.copyfile(self.source / "studio.snapshot", self.snapshot)
        with self.assertRaises(ValueError):
            inspect_snapshot(self.copy, "studio", self.receipt, self.key)
