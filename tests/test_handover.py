"""What the app leaves for the gateway, what it signs for it, and how it takes back the data from before an update."""
from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from unittest import mock

from attn.kernel import backup, stopfile
from attn.kernel.db import Store
from attn.kernel.errors import Denied
from gateway import pack
from gateway.releases import owner_card, unlock
from tests.support import DAY, HOUR, PASS, CoreCase
from tests.test_delivery import Platform

ROOT = Path(__file__).resolve().parents[1]


class Card(CoreCase):
    def test_the_gateway_knows_the_owner_without_knowing_a_secret(self):
        self.core.hand_over()
        f = self.home / "gateway/owner.json"
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertEqual(set(json.loads(f.read_text())), {"schema", "install", "public", "salt", "n"})
        self.assertTrue(unlock(owner_card(self.home), PASS))
        self.assertFalse(unlock(owner_card(self.home), PASS + " "))

    def test_a_new_passphrase_reaches_the_gateway(self):
        self.core.hand_over()
        before = owner_card(self.home)
        self.core.auth.change_phrase(self.sess["token"], PASS, "another long passphrase")
        self.core.hand_over()
        now = owner_card(self.home)
        self.assertEqual(before["install"], now["install"])
        self.assertEqual((unlock(now, PASS), unlock(now, "another long passphrase")), (False, True))

    def test_without_an_owner_there_is_no_card(self):
        import tempfile
        d = Path(tempfile.mkdtemp(prefix="attn-none-"))
        self.addCleanup(shutil.rmtree, d, True)
        self.open(d).hand_over()
        self.assertEqual(owner_card(d), {})

    def test_the_backup_keeps_the_same_installation_number(self):
        import tempfile
        self.core.hand_over()
        d = Path(tempfile.mkdtemp(prefix="attn-bk-"))
        self.addCleanup(shutil.rmtree, d, True)
        self.core.backup.protect(PASS, d)
        self.assertEqual(self.core.backup.card()["install"], owner_card(self.home)["install"])


class Signed(CoreCase):
    def doc(self, **kw) -> dict:
        n = self.clock.now()
        return {"schema": pack.APPROVAL, "action": "activate", "package": "a" * 64, "install": "in_1", "scope": "installation", "from": "b" * 64, "at": n, "until": n + DAY, **kw}

    def key(self) -> bytes:
        self.core.hand_over()
        return owner_card(self.home)["public"]

    def test_the_gateway_accepts_what_the_owner_signed(self):
        a = self.core.auth.sign_release(self.sess["token"], PASS, self.ws, self.doc())
        self.assertEqual(pack.approved(a, self.key(), self.clock.now(), action="activate", package="a" * 64)["package"], "a" * 64)
        t = {"schema": pack.TRUST, "version": 1, "at": self.clock.now(), "publishers": [{"id": "me", "name": "Me", "public": "c" * 64, "kinds": ["app"], "until": self.clock.now() + DAY}]}
        self.assertIn("me", pack.trusted(self.core.auth.sign_release(self.sess["token"], PASS, self.ws, t), self.key()))

    def test_a_signature_counts_for_one_purpose_only(self):
        """The same key signs publishing permissions and releases. Neither can be passed off as the other."""
        d = self.doc()
        s = self.core.auth.sign(self.sess["token"], PASS, self.ws, d)
        with self.assertRaises(pack.Refused):
            pack.approved({"doc": d, "sig": s["sig"]}, self.key(), self.clock.now(), action="activate")
        a = self.core.auth.sign_release(self.sess["token"], PASS, self.ws, d)
        self.assertFalse(self.core.auth.verify(self.core.store.c, self.ws, d, {**s, "sig": a["sig"]}))

    def test_only_the_owner_with_the_right_password_can_sign(self):
        self.core.auth.step_up(self.sess["token"], PASS)
        self.core.auth.add_member(self.sess["token"], self.ws, "Op", "op", "operator passphrase", "operator")
        op = self.core.auth.login("op", "operator passphrase", "desk")["token"]
        for tok, phrase in ((op, "operator passphrase"), (op, PASS), (self.sess["token"], "a wrong passphrase"), (None, PASS)):
            with self.assertRaises(Denied):
                self.core.auth.sign_release(tok, phrase, self.ws, self.doc())
        with self.assertRaises(Exception):
            self.core.auth.sign_release(self.sess["token"], PASS, self.ws, {"schema": "attn.grant.v1"})


class OlderCode(CoreCase):
    """The old version opens data a newer one changed only if the gateway says that this change was made for it."""

    def test_older_code_does_not_open_newer_data(self):
        p = self.home / "attention.db"
        with closing(sqlite3.connect(p)) as c:
            c.execute("PRAGMA user_version=99")
        for ok, opens in ((None, False), ("98", False), ("99", True)):
            with mock.patch.dict(os.environ, {"ATTN_SCHEMA_OK": ok} if ok else {}), closing(Store(p, self.clock)) as s:
                if opens:
                    self.assertEqual(s.migrate(), [])
                else:
                    with self.assertRaises(RuntimeError):
                        s.migrate()


class Adopt(Platform):
    """Back to the copy from before an update. What was decided and sent since then must not be forgotten."""

    def test_the_copy_comes_back_with_the_latest_decisions(self):
        a = self.acc
        g = self.grant("publish", a)
        before = self.home / "before.db"
        with closing(sqlite3.connect(self.home / "attention.db")) as src, closing(sqlite3.connect(before)) as dst:
            src.backup(dst)
        at = self.clock.now()
        self.clock.advance(HOUR)
        op = self.sent("public")  # sent by the new version, after the copy
        self.drain()
        self.core.auth.revoke_grant(self.sess["token"], self.ws, g["id"], "changed my mind")
        self.core.stop.stop("ch:" + a, self.owner, "desk", "pause")
        with closing(sqlite3.connect(self.home / "attention.db")) as c:  # the new version also changed the shape of the data
            c.execute("CREATE TABLE brand_new(x)")
            c.execute("ALTER TABLE op ADD COLUMN extra TEXT")
            c.execute("ALTER TABLE incident RENAME TO trouble")
            c.execute("PRAGMA user_version=99")
        self.core.close()
        r = backup.adopt(self.home, before, at, clock=self.clock, kdf_n=2 ** 10)
        core = self.open()
        self.assertEqual(core.store.schema_version(), Store.migrations()[-1][0])
        self.assertEqual(core.store.val("SELECT state FROM op WHERE id=?", op), "public")
        self.assertIsNotNone(core.store.val("SELECT revoked_at FROM grant_ WHERE id=?", g["id"]))
        self.assertEqual(backup.mode(core.store.c), "recovering")
        self.assertTrue(core.stop.blocked(core.store.c, self.ws, a)[0])
        self.assertTrue(stopfile.read(self.home)["install"]["stopped"])
        self.assertIsNone(core.auth.session(self.sess["token"]))
        self.assertIsNone(core.anchor.problem(core.store.c))
        self.assertTrue(any("trouble" in x or "incident" in x for x in r["skipped"]), r["skipped"])
        self.assertTrue(list((self.home / "aside").glob("*/attention.db")), "what was replaced is kept")

    def test_a_damaged_copy_changes_nothing(self):
        bad = self.home / "before.db"
        bad.write_bytes(b"SQLite format 3\0" + os.urandom(9000))
        was = self.core.store.val("SELECT count(*) FROM audit")
        with self.assertRaises(Exception):
            backup.adopt(self.home, bad, self.clock.now(), clock=self.clock, kdf_n=2 ** 10)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit"), was)


class CommandLine(CoreCase):
    def run_it(self, *a, stdin=""):
        return subprocess.run([sys.executable, "-P", "-m", "attn", *a], cwd=self.home, env={**os.environ, "PYTHONPATH": str(ROOT)}, input=stdin, capture_output=True, text=True, timeout=60)

    def test_restore_reads_the_passphrase_from_its_input(self):
        """Not from the command line, where every program on the computer could read it."""
        d = self.home / "backup"
        d.mkdir()
        self.core.backup.protect(PASS, d)
        self.core.backup.make()
        new = self.home / "new"
        r = self.run_it("--home", str(new), "restore", "--from", str(d), "--stdin", stdin="a wrong passphrase\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not open", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        r = self.run_it("--home", str(new), "restore", "--from", str(d), "--stdin", stdin=PASS + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["copy_at"])
