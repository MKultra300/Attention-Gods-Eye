"""Losing the computer. The questions behind every test: what comes back, what must never come back, and can anything be sent twice?"""
from __future__ import annotations

import errno
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from unittest import mock

from attn import recover, work
from attn.core import Core
from attn.data import records, sources
from attn.deliver import accounts, desk, ops
from attn.kernel import backup, seal, stopfile
from attn.kernel.clock import DAY, HOUR, MINUTE
from attn.kernel.db import ins
from attn.kernel.errors import Conflict, Denied, Invalid, KeyDestroyed, NeedsDecision
from attn.produce import studio
from attn.viral import costs
from tests.support import CoreCase, PASS
from tests.test_delivery import Platform


class Locked(CoreCase):
    def tmp(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="attn-bk-"))
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def test_every_size_comes_back_and_no_damage_goes_unnoticed(self):
        k, d = os.urandom(32), self.tmp()
        for n in (0, 1, seal.PIECE - 1, seal.PIECE, seal.PIECE + 1, 3 * seal.PIECE):
            data = os.urandom(n)
            seal.lock(k, "x", [data[: n // 3], data[n // 3:]], d / "x")
            self.assertEqual(b"".join(seal.unlock(k, "x", d / "x")), data)
        good = (d / "x").read_bytes()
        step = seal.PIECE + 16
        body = [good[24 + i * step:24 + (i + 1) * step] for i in range(3)]
        for name, bad in {"cut at a piece": good[:24 + 2 * step], "cut inside": good[:-5], "swapped": good[:24] + body[1] + body[0] + body[2], "one bit": good[:5000] + bytes([good[5000] ^ 1]) + good[5001:], "longer": good + b"x", "empty": b""}.items():
            (d / "bad").write_bytes(bad)
            with self.assertRaises(Invalid, msg=name):
                list(seal.unlock(k, "x", d / "bad"))
        with self.assertRaises(Invalid):
            list(seal.unlock(k, "y", d / "x"))  # a file under another name does not open
        self.assertEqual([p.name for p in d.iterdir() if p.name.endswith(".part")], [])

    def test_only_the_passphrase_opens_the_key(self):
        k = os.urandom(32)
        w = seal.wrap(k, PASS, self.core.auth._kdf, 2 ** 10)
        self.assertEqual(seal.unwrap(w, PASS, self.core.auth._kdf), k)
        self.assertIsNone(seal.unwrap(w, PASS + "!", self.core.auth._kdf))
        with self.assertRaises(Invalid):
            seal.unwrap({**w, "n": 2 ** 40}, PASS, self.core.auth._kdf)

    def test_thinning_keeps_two_hours_a_day_and_a_week(self):
        now = 400 * DAY
        copies = [{"at": now - i * 15 * MINUTE} for i in range(14 * 96)]
        keep, drop = backup.thin(copies, now)
        self.assertEqual(len(keep) + len(drop), len(copies))
        self.assertEqual(sum(now - x["at"] <= 2 * HOUR for x in keep), 9)
        self.assertLessEqual(max(now - x["at"] for x in keep), 7 * DAY)
        self.assertLess(len(keep), 9 + 24 + 8)
        self.assertEqual(backup.thin(keep, now)[0], keep, "thinning again changes nothing")

    def test_setting_up_needs_the_right_passphrase_and_a_free_folder(self):
        d = self.tmp()
        with self.assertRaises(NeedsDecision):
            self.core.backup.make()
        with self.assertRaises(Denied):
            self.core.backup.protect("wrong passphrase here", d)
        self.assertFalse((d / backup.CARD).exists())
        s = self.core.backup.protect(PASS, d)
        self.assertTrue(s["protected"])
        self.assertEqual(s["problem"], "No copy has been made yet.")
        other = Core(self.tmp(), self.clock, kdf_n=2 ** 10)
        self.addCleanup(other.close)
        other.auth.setup_owner("Other", "UTC", "Else", "else", PASS)
        with self.assertRaises(Conflict):
            other.backup.protect(PASS, d)

    def test_a_copy_gives_nothing_away(self):
        d = self.tmp()
        self.core.backup.protect(PASS, d)
        self.core.vault.put_secret(self.ws, "youtube", "refresh-token-value-1234567890")
        self.core.backup.make()
        blob = b"".join(p.read_bytes() for p in d.rglob("*") if p.is_file())
        for s in (b"Sky Desk", b"refresh-token-value", b"SQLite format", b"scrypt\"", self.core.vault.master_file.read_bytes()):
            self.assertNotIn(s, blob, s[:20]) if s != b"scrypt\"" else self.assertIn(s, blob)
        self.assertEqual(sorted({oct(p.stat().st_mode & 0o777) for p in d.rglob("*") if p.is_file()}), ["0o600"])
        self.assertTrue(self.core.backup.rehearse()["ok"])

    def test_full_disk_keeps_the_older_copy_and_leaves_no_rubbish(self):
        d = self.tmp()
        self.core.backup.protect(PASS, d)
        self.core.backup.make()
        self.clock.advance(15 * MINUTE)
        real = os.fsync
        with mock.patch.object(seal.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(OSError):
                self.core.backup.make()
        self.assertIs(os.fsync, real)
        self.assertEqual(len(list((d / "whole").iterdir())), 1)
        self.assertEqual(list((self.home / "work").iterdir()), [])
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "backup.make", "b1", {})
        with mock.patch.object(seal.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.assertEqual(work.one(self.core, "w", ["backup.make"]), "queued")
        self.clock.advance(MINUTE)
        self.assertEqual(work.one(self.core, "w", ["backup.make"]), "done")

    def test_history_put_back_by_hand_is_noticed_and_costs_every_authorization(self):
        self.core.anchor.update(self.core.store.c)
        old = self.home / "old.db"
        self.core.store.c.execute("VACUUM INTO ?", (str(old),))
        acc = self.account()
        self.grant("publish", acc)
        self.core.anchor.update(self.core.store.c)
        self.core.close()
        for x in ("attention.db-wal", "attention.db-shm"):
            (self.home / x).unlink(missing_ok=True)
        shutil.copyfile(old, self.home / "attention.db")
        core = self.open()
        self.assertIn("older than its anchor", core.anchor.problem(core.store.c))
        s = core.auth.login("owner", PASS, "desk")
        with self.assertRaises(Denied):
            recover.accept_history(core, s["token"], self.ws)
        core.auth.step_up(s["token"], PASS)
        before = core.auth.epoch(core.store.c)
        recover.accept_history(core, s["token"], self.ws)
        self.assertIsNone(core.anchor.problem(core.store.c))
        self.assertGreater(core.auth.epoch(core.store.c), before)
        self.assertTrue(core.stop.blocked(core.store.c, self.ws, None)[0])
        self.assertEqual(backup.mode(core.store.c), "recovering")
        recover.finish(core, s["token"], self.ws)
        self.assertEqual(backup.mode(core.store.c), "normal")

    def test_new_passphrase_closes_other_sessions_and_keeps_only_valid_authority(self):
        d, acc = self.tmp(), self.account()
        self.core.backup.protect(PASS, d)
        g1, g2 = self.grant("publish", acc)["id"], self.grant("withdraw", acc)["id"]
        self.step_up()
        self.core.auth.revoke_grant(self.sess["token"], self.ws, g2, "no longer")
        other, new = self.core.auth.login("owner", PASS, "phone"), "a completely new sentence"
        with self.assertRaises(Denied):
            self.core.auth.change_phrase(self.sess["token"], "not the old one at all", new)
        self.assertEqual(self.core.auth.change_phrase(self.sess["token"], PASS, new), {"sessions_closed": 1, "signed_again": 1, "ended": 0})
        self.assertIsNone(self.core.auth.session(other["token"]))
        with self.assertRaises(Denied):
            self.core.auth.login("owner", PASS, "old phrase")
        ask = lambda a: self.core.auth.check(self.core.store.c, ws=self.ws, principal=self.owner, action=a, account=acc, environment="test", visibility="private", lang="en")
        self.assertEqual((ask("publish").ok, ask("publish").grant_id, ask("withdraw").ok), (True, g1, False))
        self.core.auth.change_phrase(self.sess["token"], new, PASS, keep_grants=False)
        self.assertFalse(ask("publish").ok)
        self.core.backup.protect(PASS, d)
        self.assertIsNotNone(seal.unwrap(self.core.backup.card()["wrap"], PASS, self.core.auth._kdf))


class Disaster(Platform):
    def setUp(self) -> None:
        super().setUp()
        self.disk = Path(tempfile.mkdtemp(prefix="attn-disk-"))
        self.addCleanup(shutil.rmtree, self.disk, True)
        self.core.backup.protect(PASS, self.disk)

    def second(self, phrase=PASS, **k):
        """The same installation on another computer."""
        home = Path(tempfile.mkdtemp(prefix="attn-new-"))
        self.addCleanup(shutil.rmtree, home, True)
        r = backup.restore(self.disk, home / "data", phrase, clock=self.clock, kdf_n=2 ** 10, **k)
        core = Core(home / "data", self.clock, kdf_n=2 ** 10)
        self.addCleanup(core.close)
        return core, r

    def owner_on(self, core):
        s = core.auth.login("owner", PASS, "new computer")
        core.auth.step_up(s["token"], PASS)
        return s["token"]

    def jobs(self, core, *kinds):
        n = 0
        while work.one(core, "w", list(kinds) or ["op.dispatch"]) is not None:
            n += 1
            self.assertLess(n, 100)
        return n

    def test_the_whole_story_of_a_dead_computer(self):
        a = self.core.auth
        self.grant("publish", self.acc)
        first = self.sent("public")
        self.drain()
        self.assertEqual(self.op(first)["state"], "public")
        self.step_up()
        helper = a.add_member(self.sess["token"], self.ws, "Helper", "helper", "helper passphrase 1", "operator", ["en"])
        second = self.account(label="Second channel")
        g2 = self.grant("publish", second)["id"]
        with self.core.store.tx() as c:
            accounts.set_status(c, self.clock.now(), self.ws, second, "not_connected", "never signed in")
        with self.core.store.tx() as c:
            bid = c.execute("SELECT id FROM budget WHERE workspace_id=?", (self.ws,)).fetchone()[0]
        costs.choose(self.core, self.sess["token"], PASS, self.ws, "both", 10_000_000)
        with self.core.store.tx() as c:
            self.core.budget.reserve(c, bid, "job-1", "render", 4_000_000)
        self.core.backup.make()
        kept = self.core.store.one("SELECT id FROM record r WHERE source_id=(SELECT id FROM source WHERE key='noaa_swpc') AND superseded_by IS NULL LIMIT 1")["id"]
        sun = self.core.store.one("SELECT id FROM record WHERE source_id=(SELECT id FROM source WHERE key='noaa_goes') LIMIT 1")["id"]

        # Fourteen busy minutes after the copy, each step reaching the other disk within one round of chores.
        self.clock.advance(14 * MINUTE)
        self.step_up()
        a.revoke_grant(self.sess["token"], self.ws, g2, "changed my mind")
        a.disable_member(self.sess["token"], self.ws, helper)
        with self.core.store.tx() as c:
            self.core.budget.settle(c, "job-1", 3_000_000)
            r = self.core.budget.reserve(c, bid, "job-2", "render", 5_000_000)
        self.assertEqual(r["state"], "reserved")
        costs.choose(self.core, self.sess["token"], "", self.ws, "free")
        records.revoke_source(self.core, self.ws, "noaa_goes", self.owner, "terms changed")
        with self.core.store.tx() as c:
            records.purge(self.core, c, "r.id=?", (kept,), "asked to delete")
        later = self.core.store.one("SELECT * FROM op WHERE id=?", first)
        self.core.backup.watch()
        self.assertFalse(self.core.backup.flush(), "nothing changed, nothing written")
        self.core.close()  # the computer is gone

        t = self.clock.now()
        core, r = self.second()
        self.assertEqual(self.clock.now(), t)
        self.assertEqual(r["may_miss_ms"], 14 * MINUTE)
        self.assertEqual((r["skipped"], r["media"]["missing"]), ([], 0))
        self.assertLess(r["seconds"], 30)
        st = core.store
        # nothing that was taken away comes back
        self.assertIsNotNone(st.val("SELECT revoked_at FROM grant_ WHERE id=?", g2))
        self.assertIsNone(core.auth.role(self.ws, helper))
        with self.assertRaises(KeyDestroyed):
            records.read(core, sun)
        with self.assertRaises(KeyDestroyed):
            records.read(core, kept)
        self.assertEqual(st.val("SELECT count(*) FROM record WHERE sealed IS NOT NULL AND source_id=(SELECT id FROM source WHERE key='noaa_goes')"), 0)
        self.assertIsNone(core.auth.session(self.sess["token"]))
        # money is what it was, once, and what was closed stays closed
        self.assertEqual(costs.how(core, self.ws), "free")
        self.assertEqual({k: core.budget.summary(st.c, bid)[k] for k in ("spent", "reserved")}, {"spent": 3_000_000, "reserved": 5_000_000})
        # the post is known, and nobody may act
        self.assertEqual(st.val("SELECT provider_ref FROM op WHERE id=?", first), later["provider_ref"])
        self.assertTrue(core.stop.blocked(st.c, self.ws, self.acc)[0])
        ask = core.auth.check(st.c, ws=self.ws, principal=self.owner, action="publish", account=self.acc, environment="test", visibility="public", lang="en")
        self.assertFalse(ask.ok)
        with st.tx() as c:
            core.jobs.enqueue(c, self.ws, "data.purge", "x", {})
        self.assertIsNone(work.one(core, "w", ["data.purge"]), "read-only: no work starts")
        self.assertTrue(core.auth and backup.audit.verify(st.c)["ok"])
        self.assertIsNone(core.anchor.problem(st.c))

        # the owner's way back
        tok = self.owner_on(core)
        with self.assertRaises(Conflict):
            recover.finish(core, tok, self.ws)
        seen = recover.look(core, self.ws, self.owner)
        self.assertEqual((seen["strangers"], len(self.videos())), (0, 1))
        s = recover.survey(core, self.ws)
        self.assertTrue(s["ready"])
        self.assertEqual([g["suspended"] for g in s["authorizations"]], [True])
        recover.finish(core, tok, self.ws)
        self.assertTrue(core.stop.blocked(st.c, self.ws, self.acc)[0], "finishing does not resume")

        # the old computer wakes up with a delivery of its own
        old = Core(self.home, self.clock, kdf_n=2 ** 10)
        self.addCleanup(old.close)
        self.assertEqual(old.backup.standing()["code"], "replaced")
        work.housekeeping(old)
        self.assertEqual(backup.mode(old.store.c), "replaced")
        with old.store.tx() as c:
            old.jobs.enqueue(c, self.ws, "op.dispatch", "ghost", {"op_id": first})
        self.assertIsNone(work.one(old, "w", ["op.dispatch"]))
        s = old.auth.login("owner", PASS, "old computer")
        old.auth.step_up(s["token"], PASS)
        with self.assertRaises(Denied):
            recover.finish(old, s["token"], self.ws)
        with self.assertRaises(NeedsDecision):
            old.backup.make()
        self.assertEqual(len(self.videos()), 1)

    def test_power_cut_after_the_last_byte_then_a_new_computer(self):
        self.grant("publish", self.acc)
        self.core.backup.make()
        oid = self.sent("private")
        self.fault("final_lost")
        work.one(self.core, "w", ["op.dispatch"])
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("unknown", 1))
        self.core.close()  # the last thing the disk saw is the record written before the upload began
        core, r = self.second()
        o = ops.get(core.store.c, oid)
        self.assertIn(o["state"], ("held", "unknown"))
        tok = self.owner_on(core)
        self.assertEqual(recover.look(core, self.ws, self.owner)["found"], 1)
        self.assertEqual((ops.get(core.store.c, oid)["state"], len(self.videos())), ("private", 1))
        recover.finish(core, tok, self.ws)
        core.stop.resume(tok, self.ws, "install", core.stop.state(self.ws, [])["scopes"]["install"]["epoch"])
        self.jobs(core)
        self.assertEqual(len(self.videos()), 1)

    def test_post_nobody_remembers_is_never_sent_twice(self):
        self.grant("publish", self.acc)
        e = self.make()
        self.pass_review(e)
        self.core.backup.make()
        with mock.patch.object(type(self.core.backup), "flush", lambda *a, **k: False):  # the worst case: the other disk heard nothing
            self.approve(self.edition(), self.acc, "public")
            self.drain()
        self.assertEqual([v["status"]["privacyStatus"] for v in self.videos()], ["public"])
        self.core.close()
        core, r = self.second()
        self.assertEqual(core.store.val("SELECT count(*) FROM op"), 0)
        tok = self.owner_on(core)
        self.assertEqual(recover.look(core, self.ws, self.owner)["strangers"], 1)
        with self.assertRaises(Conflict):
            recover.finish(core, tok, self.ws)

        # even an owner who skips the page cannot post it twice: the channel is asked first
        with core.store.tx() as c:
            backup.set_meta(c, "mode", "normal")
        core.stop.resume(tok, self.ws, "install", core.stop.state(self.ws, [])["scopes"]["install"]["epoch"])
        self.clock.advance(MINUTE)
        now = self.clock.now()
        core.auth.issue_grant(tok, PASS, self.ws, self.owner, "publish", self.acc, environment="test", visibility=["public"], languages=["en"], limits={"per_day": 5, "total": 5}, starts_at=now, expires_at=now + DAY)
        with core.store.tx() as c:
            o = desk.approve(core, c, self.ws, e["id"], e["digest"], self.acc, "public", self.owner)
        self.jobs(core)
        o = ops.get(core.store.c, o["id"])
        self.assertEqual((o["state"], o["gate"]["hold"][0]["code"], len(self.videos())), ("held", "already_posted", 1))

        post = recover.survey(core, self.ws)["strangers"][0]["post"]
        r = recover.settle(core, self.ws, post, self.owner)
        self.assertEqual(r["edition"], e["id"])
        self.assertEqual((ops.get(core.store.c, r["op"])["state"], ops.get(core.store.c, o["id"])["state"]), ("public", "cancelled"))
        with core.store.tx() as c, self.assertRaises(Conflict):
            desk.approve(core, c, self.ws, e["id"], e["digest"], self.acc, "public", self.owner)
        self.assertEqual(recover.look(core, self.ws, self.owner)["strangers"], 0)

    def test_the_same_request_recognises_its_own_lost_post(self):
        self.grant("publish", self.acc)
        e = self.make()
        self.pass_review(e)
        self.core.backup.make()
        with mock.patch.object(type(self.core.backup), "flush", lambda *a, **k: False):
            first = self.approve(self.edition(), self.acc, "private")["id"]
            self.drain()
        self.core.close()
        core, _ = self.second()
        tok = self.owner_on(core)
        with core.store.tx() as c:
            backup.set_meta(c, "mode", "normal")
        core.stop.resume(tok, self.ws, "install", core.stop.state(self.ws, [])["scopes"]["install"]["epoch"])
        now = self.clock.now()
        core.auth.issue_grant(tok, PASS, self.ws, self.owner, "publish", self.acc, environment="test", visibility=["private"], languages=["en"], limits={"per_day": 5, "total": 5}, starts_at=now, expires_at=now + DAY)
        with core.store.tx() as c:
            o = desk.approve(core, c, self.ws, e["id"], e["digest"], self.acc, "private", self.owner)
        self.assertEqual(o["id"], first)
        self.jobs(core)
        self.assertEqual((ops.get(core.store.c, first)["state"], len(self.videos())), ("private", 1))

    def test_damaged_files_fall_back_step_by_step_and_say_so(self):
        self.core.backup.make()
        self.clock.advance(20 * MINUTE)
        self.make()
        self.core.backup.make()
        self.core.close()
        new = max((self.disk / "whole").iterdir())
        b = bytearray(new.read_bytes())
        b[len(b) // 2] ^= 255
        new.write_bytes(b)
        core, r = self.second()
        self.assertEqual(len(r["skipped"]), 1)
        self.assertIsNotNone(core.store.one("SELECT 1 FROM edition"), "the latest decisions still reach back to the older copy")
        self.assertTrue(backup.audit.verify(core.store.c)["ok"])
        core.close()
        save = (self.disk / backup.NOW).read_bytes()
        (self.disk / backup.NOW).write_bytes(save[: len(save) // 2])
        core, r = self.second()
        self.assertEqual(len(r["skipped"]), 2)
        self.assertIsNone(r["latest_at"])
        self.assertEqual({a["status"] for a in accounts.listing(core.store.c, self.ws) if a["adapter"] == "youtube"}, {"not_connected"})
        with self.assertRaises(KeyDestroyed):
            records.read(core, core.store.val("SELECT id FROM record LIMIT 1"))
        s = sources.get(core.store.c, self.ws, "noaa_swpc")
        with core.store.tx() as c:
            rid, how = records.ingest(core, c, self.ws, s, "alerts", self.clock.now(), b"[]")
        self.assertEqual(records.read(core, rid), b"[]", "sources work again with a new key")
        core.close()
        for p in (self.disk / "whole").iterdir():
            p.write_bytes(b"rubbish")
        with self.assertRaises(Invalid):
            self.second()
        with self.assertRaises(Denied):
            self.second("a wrong passphrase")

    def test_restoring_over_a_live_folder_or_from_nothing_is_refused(self):
        self.core.backup.make()
        with self.assertRaises(Conflict):
            backup.restore(self.disk, self.home, PASS, clock=self.clock, kdf_n=2 ** 10)
        with self.assertRaises(Invalid):
            backup.look(self.home)

    def test_unplugged_backup_disk_holds_publishing_until_it_is_back(self):
        self.grant("publish", self.acc)
        oid = self.sent("private")
        away = self.disk.with_name(self.disk.name + "-away")
        self.disk.rename(away)
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], [h["code"] for h in o["gate"]["hold"]], len(self.videos())), ("held", ["backup.unreachable"], 0))
        away.rename(self.disk)
        from attn.deliver import dispatch
        with self.core.store.tx() as c:
            dispatch.retry(self.core, c, self.ws, oid, self.owner)
        self.drain()
        self.assertEqual(self.op(oid)["state"], "private")

    def test_stop_and_deletion_reach_the_other_disk(self):
        self.core.backup.make()
        self.core.stop.stop(f"ws:{self.ws}", self.owner, "phone", "wait")
        with self.core.store.tx() as c:
            m = ins(c, "metric", id="m1", workspace_id=self.ws, op_id="x", name="views", value=5.0, event_at=1, arrived_at=1, revision=1, mode="live", delete_by=self.clock.now() + HOUR)
        self.core.backup.make()
        self.core.close()
        self.clock.advance(2 * HOUR)
        core, _ = self.second()
        self.assertTrue(stopfile.read(core.home)[f"ws:{self.ws}"]["stopped"])
        self.assertIsNone(core.store.one("SELECT 1 FROM metric WHERE id=?", m), "a value past its deletion date is deleted before anyone can open the page")

    def test_finished_media_comes_back_and_orphans_leave(self):
        e = self.make()
        self.core.backup.make()
        n = len(list((self.disk / "objects").glob("*/*.attn")))
        self.assertGreater(n, 0)
        core, r = self.second()
        f = json.loads(e["files"])["video"]["sha256"]
        self.assertEqual(studio.sha_file(studio.blob(core, f)), f)
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET files='{}' WHERE id=?", (e["id"],))
        (self.disk / backup.CARD).write_text(json.dumps({**json.loads((self.disk / backup.CARD).read_text()), "host": self.core.backup.host()["host"], "generation": 1}))
        self.clock.advance(MINUTE)
        self.assertEqual(self.core.backup.make()["media"]["removed"], n)


if __name__ == "__main__":
    import unittest
    unittest.main()
