"""Store, audit chain, crypto, authority, vault."""
from __future__ import annotations

import json
import random
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from attn.kernel import audit, files, pack
from attn.kernel.authority import LOCK_MS, MAX_FAILS
from attn.kernel.errors import Conflict, Denied, Invalid, KeyDestroyed
from gateway import sig
from tests.support import DAY, HOUR, PASS, CoreCase


class Crypto(unittest.TestCase):
    # RFC 8032 section 7.1, tests 1-3
    VECTORS = [
        ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
         "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
         "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
        ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
         "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
         "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
        ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
         "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
         "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
    ]

    def test_both_checkers_accept_the_published_vectors(self):
        for sk, pk, msg, good in self.VECTORS:
            sk, pk, msg, good = map(bytes.fromhex, (sk, pk, msg, good))
            self.assertEqual(Ed25519PrivateKey.from_private_bytes(sk).sign(msg), good)
            Ed25519PublicKey.from_public_bytes(pk).verify(good, msg)
            self.assertTrue(sig.verify(pk, msg, good))

    def test_the_two_checkers_agree_on_made_and_damaged_signatures(self):
        rnd, seen = random.Random(28), {True: 0, False: 0}
        for i in range(24):
            sk = Ed25519PrivateKey.from_private_bytes(rnd.randbytes(32))
            pk, msg = sk.public_key().public_bytes_raw(), rnd.randbytes(rnd.randrange(0, 200))
            good = sk.sign(msg)
            bad = bytearray(good)
            bad[rnd.randrange(64)] ^= 1 << rnd.randrange(8)
            other = bytearray(pk)
            other[rnd.randrange(32)] ^= 1 << rnd.randrange(8)
            for k, m, g in ((pk, msg, good), (pk, msg + b"x", good), (pk, msg, bytes(bad)), (bytes(other), msg, good)):
                try:
                    Ed25519PublicKey.from_public_bytes(k).verify(g, m)
                    want = True
                except (InvalidSignature, ValueError):
                    want = False
                self.assertEqual(sig.verify(k, m, g), want, i)
                seen[want] += 1
        self.assertEqual(seen[True], 24)
        self.assertEqual(seen[False], 72)

    def test_badly_written_keys_and_signatures_are_refused(self):
        sk = Ed25519PrivateKey.from_private_bytes(b"\x07" * 32)
        pk, msg = sk.public_key().public_bytes_raw(), b"release"
        good = sk.sign(msg)
        s = int.from_bytes(good[32:], "little") + sig.ORDER  # the same signature written a second way
        self.assertFalse(sig.verify(pk, msg, good[:32] + s.to_bytes(32, "little")))
        self.assertFalse(sig.verify(pk, msg, good[:-1]))
        self.assertFalse(sig.verify(pk[:-1], msg, good))
        self.assertFalse(sig.verify(None, msg, good))
        self.assertFalse(sig.verify((sig.FIELD + 1).to_bytes(32, "little"), msg, good))
        for tiny in (b"\x01" + bytes(31), b"\xec" + b"\xff" * 30 + b"\x7f", bytes(32)):  # keys of tiny order accept forged signatures
            self.assertFalse(sig.verify(tiny, msg, tiny + bytes(32)))
            self.assertFalse(sig.verify(tiny, msg, b"\x01" + bytes(63)))

    def test_same_data_same_bytes_and_no_half_written_file(self):
        self.assertEqual(files.stable({"b": 1, "a": ["é", None]}), '{"a":["é",null],"b":1}'.encode())
        self.assertEqual(files.digest(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        with self.assertRaises(ValueError):
            files.stable({"x": float("nan")})
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "x.json"
            files.save_json(p, {"v": 1}, 0o600)
            self.assertEqual((files.load_json(p), p.stat().st_mode & 0o777), ({"v": 1}, 0o600))
            with mock.patch("os.fsync", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
                files.save(p, b"half")
            self.assertEqual(files.load_json(p), {"v": 1})
            self.assertEqual([q.name for q in p.parent.iterdir()], ["x.json"])


class StoreTests(CoreCase):
    def test_failed_transaction_leaves_nothing_behind(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.core.store.tx() as c:
                c.execute("INSERT INTO meta VALUES('a','1')")
                c.execute("INSERT INTO meta VALUES('a','2')")
        other = sqlite3.connect(self.home / "attention.db")
        self.assertIsNone(other.execute("SELECT v FROM meta WHERE k='a'").fetchone())
        other.close()

    def test_a_commit_has_reached_the_disk_itself(self):
        """A Mac calls a write finished while it is still in the memory of the disk. After a power cut a post could be sent a second time."""
        for name in ("synchronous", "fullfsync", "checkpoint_fullfsync"):
            self.assertEqual(self.core.store.c.execute(f"PRAGMA {name}").fetchone()[0], {"synchronous": 2}.get(name, 1), name)

    def test_nested_transaction_is_refused(self):
        with self.core.store.tx():
            with self.assertRaises(RuntimeError):
                with self.core.store.tx():
                    pass

    def test_audit_chain_detects_edit_and_cannot_be_updated_in_place(self):
        s = self.core.store
        with s.tx() as c:
            for i in range(5):
                audit.append(c, i, self.ws, "t", "x", str(i), {"i": i})
        self.assertTrue(audit.verify(s.c)["ok"])
        with self.assertRaises(sqlite3.IntegrityError):
            s.c.execute("UPDATE audit SET body='{}' WHERE seq=2")
        s.c.execute("DROP TRIGGER audit_no_update")
        s.c.execute("UPDATE audit SET body='{}' WHERE seq=3")
        r = audit.verify(s.c)
        self.assertFalse(r["ok"])
        self.assertEqual(r["bad_seq"], 3)

    def test_the_history_refuses_secrets(self):
        with self.core.store.tx() as c:
            with self.assertRaises(Invalid):
                audit.append(c, 1, self.ws, "t", "x", "1", {"nested": {"passphrase": "p"}})

    def test_event_rows_commit_with_the_change_they_describe(self):
        from attn.kernel import events
        s = self.core.store
        before = events.head(s.c)
        try:
            with s.tx() as c:
                events.emit(c, 1, self.ws, "t", "r", {})
                raise ValueError
        except ValueError:
            pass
        self.assertEqual(events.head(s.c), before)


class AuthorityTests(CoreCase):
    def test_guessing_while_signing_counts_like_guessing_at_the_door(self):
        a, now, tok = self.core.auth, self.clock.now(), self.sess["token"]
        doc = {"schema": pack.TRUST, "version": 1, "at": now, "publishers": []}
        ways = [lambda p: a.sign_release(tok, p, self.ws, doc), lambda p: a.sign(tok, p, self.ws, {"x": 1})]
        for i in range(MAX_FAILS):
            with self.assertRaises(Denied) as e:
                ways[i % 2](f"a wrong passphrase {i}")
            self.assertEqual(e.exception.code, "bad_passphrase")
        for w in ways:
            with self.assertRaises(Denied) as e:
                w(PASS)
            self.assertEqual(e.exception.code, "locked", "even the right one waits now")
        with self.assertRaises(Denied):
            a.login("owner", PASS, "another device")
        self.clock.advance(LOCK_MS + 1)
        self.assertTrue(all(w(PASS) for w in ways))

    def test_roles_default_deny_and_workspace_isolation(self):
        a = self.core.auth
        self.step_up()
        a.add_member(self.sess["token"], self.ws, "Viewer", "viewer", "a long enough phrase", "readonly")
        v = a.login("viewer", "a long enough phrase", "phone")
        a.require(v["token"], self.ws, "view")
        for perm in ("stop", "story.write", "edition.approve", "grant.issue", "secret.write"):
            with self.assertRaises(Denied, msg=perm):
                a.require(v["token"], self.ws, perm)
        with self.assertRaises(Denied):
            a.require(v["token"], self.ws, "no.such.permission")
        with self.assertRaises(Conflict):
            a.setup_owner("Other", "UTC", "Second", "second", PASS + "2")
        ws2 = a.add_workspace(self.sess["token"], self.ws, PASS, "Other", "UTC")
        a.require(self.sess["token"], ws2, "view")
        with self.assertRaises(Denied):
            a.require(v["token"], ws2, "view")

    def test_sensitive_actions_need_a_fresh_passphrase(self):
        a = self.core.auth
        with self.assertRaises(Denied) as e:
            a.require(self.sess["token"], self.ws, "secret.write")
        self.assertEqual(e.exception.code, "step_up")
        self.step_up()
        a.require(self.sess["token"], self.ws, "secret.write")
        self.clock.advance(6 * 60_000)
        with self.assertRaises(Denied):
            a.require(self.sess["token"], self.ws, "secret.write")

    def test_revoked_and_expired_sessions_stop_working(self):
        a = self.core.auth
        s2 = a.login("owner", PASS, "phone")
        a.revoke_session(self.sess["token"], s2["id"])
        self.assertIsNone(a.session(s2["token"]))
        self.assertIsNotNone(a.session(self.sess["token"]))
        self.clock.advance(31 * DAY)
        self.assertIsNone(a.session(self.sess["token"]))

    def test_repeated_wrong_passphrases_lock_the_login(self):
        a = self.core.auth
        for _ in range(5):
            with self.assertRaises(Denied):
                a.login("owner", "wrong wrong wrong", "x")
        with self.assertRaises(Denied) as e:
            a.login("owner", PASS, "x")
        self.assertEqual(e.exception.code, "locked")
        self.clock.advance(5 * 60_000 + 1)
        a.login("owner", PASS, "x")

    def check(self, **kw):
        d = dict(ws=self.ws, principal=self.owner, action="publish", account="acc", environment="test",
                 visibility="public", lang="en")
        d.update(kw)
        return self.core.auth.check(self.core.store.c, **d)

    def test_grant_covers_only_its_exact_scope(self):
        self.assertFalse(self.check().ok)
        g = self.grant(account="acc", visibility=["private"], languages=["en"])
        self.assertTrue(self.check(visibility="private").ok)
        for kw in ({"visibility": "public"}, {"visibility": "private", "lang": "ko"}, {"visibility": "private", "account": "b"},
                   {"visibility": "private", "environment": "live"}, {"visibility": "private", "action": "withdraw"},
                   {"visibility": "private", "principal": "someone"}):
            self.assertFalse(self.check(**kw).ok, kw)
        self.core.auth.revoke_grant(self.sess["token"], self.ws, g["id"], "test")
        self.assertFalse(self.check(visibility="private").ok)

    def test_grant_expires_and_edited_grants_fail_their_signature(self):
        g = self.grant(account="acc", days=1)
        self.assertTrue(self.check().ok)
        doc = json.loads(self.core.store.val("SELECT doc FROM grant_ WHERE id=?", g["id"]))
        doc["account"] = "*"
        self.core.store.c.execute("UPDATE grant_ SET doc=?, account_id='*' WHERE id=?", (json.dumps(doc), g["id"]))
        d = self.check()
        self.assertFalse(d.ok)
        self.assertIn("changed after the owner signed it", " ".join(d.reasons))
        self.grant(account="acc", days=1)
        self.clock.advance(DAY + 1)
        self.assertFalse(self.check().ok)

    def test_nobody_can_give_himself_more_rights(self):
        a = self.core.auth
        self.step_up()
        a.add_member(self.sess["token"], self.ws, "Op", "op", "operator passphrase", "operator")
        op = a.login("op", "operator passphrase", "x")
        with self.assertRaises(Denied):
            a.issue_grant(op["token"], "operator passphrase", self.ws, op["principal_id"], "publish", "*", environment="live",
                          visibility=["public"], languages=["en"], limits={}, starts_at=0, expires_at=9 ** 15)
        now = self.clock.now()
        valid = dict(environment="test", visibility=["public"], languages=["en"], limits={"per_day": 1, "total": 1},
                     starts_at=now, expires_at=now + DAY)
        with self.assertRaises(Denied) as e:
            a.issue_grant(self.sess["token"], "not the passphrase", self.ws, self.owner, "publish", "acc", **valid)
        self.assertEqual(e.exception.code, "bad_passphrase")
        a.issue_grant(self.sess["token"], PASS, self.ws, self.owner, "publish", "acc", **valid)
        with self.assertRaises(Denied):
            a.add_member(op["token"], self.ws, "Evil", "evil", "another passphrase", "owner")

    def test_grants_need_an_end_and_a_limit(self):
        with self.assertRaises(Invalid):
            self.grant(account="acc", days=400)
        with self.assertRaises(Invalid):
            self.grant(account="acc", limits={})

    def test_authority_epoch_suspends_every_earlier_grant(self):
        self.grant(account="acc")
        with self.core.store.tx() as c:
            self.core.auth.bump_epoch(c, "restore")
        d = self.check()
        self.assertFalse(d.ok)
        self.assertIn("confirm", " ".join(d.reasons))


class VaultTests(CoreCase):
    def test_destroying_a_key_makes_every_copy_unreadable(self):
        v = self.core.vault
        k = v.new_key("source:x")
        blob = v.seal(k, b"restricted", b"rec1")
        self.assertNotIn(b"restricted", blob)
        self.assertEqual(v.open(k, blob, b"rec1"), b"restricted")
        with self.assertRaises(Exception):
            v.open(k, blob, b"other record")
        v.destroy(k, "revoked")
        with self.assertRaises(KeyDestroyed):
            v.open(k, blob, b"rec1")
        self.assertFalse(self.open().vault.has(k))

    def test_secrets_are_write_only_to_people_and_never_on_disk_in_clear(self):
        v = self.core.vault
        v.put_secret(self.ws, "youtube", "sekrit-token-value-123")
        self.assertEqual(v.get_secret(self.ws, "youtube"), "sekrit-token-value-123")
        listed = v.list_secrets(self.ws)
        self.assertEqual([x["name"] for x in listed], ["youtube"])
        self.assertNotIn("sekrit", json.dumps(listed))
        for p in self.home.rglob("*"):
            if p.is_file():
                self.assertNotIn(b"sekrit-token-value-123", p.read_bytes(), p)
        with self.assertRaises(KeyDestroyed):
            v.get_secret("other-workspace", "youtube")


class EditConflicts(CoreCase):
    def test_stale_write_is_rejected_and_first_edit_survives(self):
        s = self.core.store
        with s.tx() as c:
            s.put_setting(c, self.ws, "theme", {"v": 1}, 0, self.owner)
        with s.tx() as c:
            s.put_setting(c, self.ws, "theme", {"v": 2}, 1, self.owner)
        with self.assertRaises(Conflict):
            with s.tx() as c:
                s.put_setting(c, self.ws, "theme", {"v": 3}, 1, self.owner)
        self.assertEqual(s.setting(self.ws, "theme")[0], {"v": 2})


if __name__ == "__main__":
    unittest.main()
