"""The standing work of a desk, run against recorded answers: images, hourly discovery, stories, deletion and the schedule's own account."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import signal
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from attn import flow, install, tasks, work
from attn.core import Core
from attn.data import fetch, records, sources
from attn.kernel.clock import DAY, HOUR, MINUTE
from attn.kernel.db import MIGRATIONS, Store, split_sql
from attn.kernel.errors import Conflict, Denied, Invalid
from attn.produce import studio
from checks.world import films
from tests.media_stub import Stub
from tests.support import PASS, T0, CoreCase
from tests.test_data import gal, pages

GOES = "https://noaa-goes19.s3.amazonaws.com/"
HEAD = (Path(__file__).parent / "fixtures" / "goes" / "head.bin").read_bytes()


def listing(day: int, keys: list[str]) -> dict:
    at = datetime.fromtimestamp(day / 1000, timezone.utc)
    return {f"{GOES}?list-type=2&prefix=SUVI-L1b-Fe195/{at:%Y/%j}/12/": "".join(f"<Key>{k}</Key>" for k in keys).encode()}


class Daily(CoreCase):
    def setUp(self) -> None:
        super().setUp()
        self.clock.set(1_798_032_600_000)  # 2026-12-23T13:30Z
        films(self.core, self.ws)
        install.workspace(self.core, self.ws)
        self.stub = Stub()
        for p in (mock.patch.object(studio, "worker", self.stub),):
            p.start()
            self.addCleanup(p.stop)

    def net(self, answers: dict) -> fetch.Replay:
        r = fetch.Replay(answers)
        p = mock.patch.object(tasks, "NET", r)
        p.start()
        self.addCleanup(p.stop)
        return r

    def run_all(self, *kinds, limit=60) -> list[str]:
        out = []
        while (s := work.one(self.core, "w", list(kinds))) is not None:
            out.append(s)
            self.assertLess(len(out), limit)
        return out

    def test_only_the_long_exposure_is_stored_and_measured_once(self):
        day = (self.clock.now() - 13 * HOUR) // DAY * DAY + 12 * HOUR
        short = HEAD.replace(b"long_exposure", b"short_exposur")
        net = self.net({**listing(day, ["a.fits", "b.fits"]), GOES + "a.fits": short, GOES + "b.fits": HEAD})
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "goes.day", "d1", {"slot_at": day})
        self.assertEqual(self.run_all("goes.day"), ["done"])
        rows = self.core.store.all("SELECT external_id,id FROM record WHERE external_id LIKE 'suvi195/%' ORDER BY external_id")
        self.assertEqual([r["external_id"][-10:] for r in rows][0], datetime.fromtimestamp(day / 1000, timezone.utc).strftime("%Y-%m-%d"))
        self.assertEqual(records.read(self.core, rows[0]["id"]), HEAD)
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.stub.runs, [("measure", len(HEAD))])
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "goes.day", "d2", {"slot_at": day})
        self.assertEqual(self.run_all("goes.day"), ["done"])
        self.assertEqual((len(net.asked), len(self.stub.runs)), (3, 1), "a second run asks for nothing again")
        self.assertEqual(list((self.home / "work").glob("sun-*")), [])

    def test_missing_image_is_tried_again_and_then_becomes_one_incident(self):
        day = self.clock.now() // DAY * DAY + 12 * HOUR
        self.net({})
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "goes.day", "d1", {"slot_at": day})
        seen = []
        for _ in range(6):
            s = work.one(self.core, "w", ["goes.day"])
            seen.append(s)
            self.clock.advance(2 * MINUTE)
        self.assertEqual(seen, ["queued", "queued", "queued", "failed", None, None])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE cause_key='source:noaa_goes' AND state<>'resolved'"), 1)

    def test_first_day_collects_the_last_images_and_asks_for_stories(self):
        noon = (self.clock.now() - 13 * HOUR) // DAY * DAY + 12 * HOUR
        a = {}
        for k in (0, 2):  # one day in between has no image yet
            a |= {**listing(noon - k * DAY, [f"{k}.fits"]), f"{GOES}{k}.fits": HEAD}
        self.net(a)
        self.assertEqual(self.run_all("goes.backfill"), ["done"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM record WHERE external_id LIKE 'suvi195/%' AND external_id NOT LIKE '%#measure'"), 2)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM job WHERE kind='story.refresh'"), 1)

    def test_a_desk_that_makes_no_films_leaves_the_sun_alone(self):
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, {**flow.read(c, self.ws), "stories_per_day": 0}, self.owner)
            self.core.jobs.enqueue(c, self.ws, "goes.day", "d1", {"slot_at": self.clock.now() // DAY * DAY + 12 * HOUR})
        net = self.net({})
        self.assertEqual(self.run_all("goes.backfill", "goes.day"), ["done", "done"])
        self.assertEqual((net.asked, self.core.store.val("SELECT count(*) FROM incident")), ([], 0))

    def test_after_a_night_the_clips_are_read_before_the_news(self):
        """Eight hours of news wait as well. Whoever opens the lid in the morning looks at the clips."""
        self.clock.advance(9 * HOUR)
        self.core.slots.tick()
        self.assertGreater(self.core.store.val("SELECT count(*) FROM job WHERE kind='discover.hour'"), 7)
        with self.core.store.tx() as c:
            c.execute("UPDATE job SET state='cancelled' WHERE kind='viral.hour' AND key LIKE 'viral:%'")  # the one of the first start
        self.assertEqual(self.core.jobs.lease("w", work.LANES["data"], MINUTE)["kind"], "viral.hour")

    def test_an_hour_fetches_ranks_and_hands_over_to_the_story_desk(self):
        self.clock.set(1_798_034_400_000 + 5_000)  # 14:00:05
        self.net({**pages(), **{sources_gal(1_798_030_800_000 + k * 15 * MINUTE): gal(1_798_030_800_000, [("Northern lights could reach Michigan tonight", "en", ["a.com", "b.com", "c.com"])]) for k in range(4)}})
        self.core.slots.tick()
        self.assertIn("done", self.run_all("discover.hour", limit=4) or ["none"])
        q = self.core.store.all("SELECT s.kind,x.state,x.start_kind FROM slot x JOIN schedule s ON s.id=x.schedule_id WHERE s.kind='discover.hour'")
        self.assertEqual([(r["kind"], r["start_kind"]) for r in q], [("discover.hour", "on_time")])
        self.assertIn(q[0]["state"], ("ok", "partial"))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM job WHERE kind='story.refresh' AND state='queued'"), 1)
        self.assertEqual(self.run_all("story.refresh"), ["done"])
        self.assertGreater(self.core.store.val("SELECT count(*) FROM story"), 0)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM op"), 0, "nothing is ever sent by itself in Review")

    def test_copies_run_on_the_schedule_and_a_rehearsal_once_a_day(self):
        d = Path(tempfile.mkdtemp(prefix="attn-bk-"))
        self.addCleanup(shutil.rmtree, d, True)
        self.core.backup.protect(PASS, d)
        for _ in range(3):
            self.clock.advance(15 * MINUTE)
            self.core.slots.tick()
            self.assertEqual(self.run_all("backup.make"), ["done"])
        self.assertEqual(len(self.core.backup.copies()), 3)
        t = json.loads(self.core.store.val("SELECT v FROM meta WHERE k='backup_tested'"))
        self.assertEqual((t["ok"], t["at"] - 15 * MINUTE <= self.clock.now() - 2 * 15 * MINUTE), (True, True), "tested with the first copy, not with every one")

    def test_without_a_backup_folder_the_owner_is_asked_once(self):
        self.clock.advance(15 * MINUTE)
        self.core.slots.tick()
        self.assertEqual(self.run_all("backup.make"), ["held"])
        self.clock.advance(15 * MINUTE)
        self.core.slots.tick()
        self.run_all("backup.make")
        q = "SELECT count(*) FROM incident WHERE cause_key='backup:unprotected' AND state<>'resolved'"
        self.assertEqual(self.core.store.val(q), 1)
        i = self.core.store.one("SELECT title,cause FROM inbox WHERE kind='incident' AND resolved_at IS NULL")
        self.assertIn("password once", i["cause"])
        d = Path(tempfile.mkdtemp(prefix="attn-bk-"))
        self.addCleanup(shutil.rmtree, d, True)
        self.core.backup.protect(PASS, d)
        self.clock.advance(15 * MINUTE)
        self.core.slots.tick()
        self.assertEqual(self.run_all("backup.make"), ["done"])
        self.assertEqual(self.core.store.val(q), 0, "the next good copy closes it")

    def test_due_records_go_and_the_slot_is_accounted_for(self):
        s = sources.get(self.core.store.c, self.ws, "noaa_swpc")
        with self.core.store.tx() as c:
            rid, _ = records.ingest(self.core, c, self.ws, s, "x", 1, b"[]", delete_by=self.clock.now() + MINUTE)
        self.clock.advance(HOUR)
        self.core.slots.tick()
        self.assertIn("done", self.run_all("data.purge"))
        self.assertIsNotNone(self.core.store.val("SELECT purged_at FROM record WHERE id=?", rid))
        self.assertEqual(self.core.store.val("SELECT x.state FROM slot x JOIN schedule s ON s.id=x.schedule_id WHERE s.kind='data.purge'"), "ok")


def sources_gal(at: int) -> str:
    return f"https://storage.googleapis.com/data.gdeltproject.org/gdeltv3/gal/{datetime.fromtimestamp(at / 1000, timezone.utc):%Y%m%d%H%M}00.gal.json.gz"


class Watch(CoreCase):
    """Whoever looks after the others must not wait behind a long piece of work, and must be missed when it hangs."""

    def loop(self, jobs: dict, chores, for_s: float, beat=None) -> None:
        for s in (signal.SIGTERM, signal.SIGINT):
            self.addCleanup(signal.signal, s, signal.getsignal(s))
        with mock.patch.object(work, "handlers", lambda: jobs), mock.patch.object(work, "housekeeping", chores), mock.patch.multiple(work.Watch, EVERY=0.1, STUCK=0.5), mock.patch.object(work, "BEAT", 0.1), mock.patch.object(work, "heartbeat", beat or work.heartbeat), mock.patch.object(work, "missing", lambda core: None):
            t = threading.Timer(for_s, os.kill, (os.getpid(), signal.SIGTERM))
            t.start()
            work.loop(self.core, "data", list(jobs), chores=True, every=0.05)
            t.join()

    def test_a_long_job_does_not_stop_the_watch(self):
        seen, during = [], []

        def slow(core, job):
            n = len(seen)
            time.sleep(1.2)
            during.append(len(seen) - n)
            return {}
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "data.purge", "k", {})
        self.loop({"data.purge": slow}, lambda core: seen.append(1), 1.8)
        self.assertGreaterEqual(during[0], 5)
        self.assertEqual(self.core.store.val("SELECT state FROM job WHERE key='k'"), "done")

    def test_a_watch_that_hangs_is_no_sign_of_life(self):
        beats, free = [], threading.Event()
        self.addCleanup(free.set)
        self.loop({}, lambda core: free.wait(20), 2.2, beat=lambda *a: beats.append(time.monotonic()))
        t0, last = beats[0], beats[-1]
        self.assertLess(last - t0, 1.2, "the supervisor has to see that this part does not work")

    def test_a_fault_in_one_round_does_not_end_the_watch(self):
        seen, err = [], io.StringIO()

        def bad(core):
            seen.append(1)
            raise ValueError("x")
        with contextlib.redirect_stderr(err):
            self.loop({}, bad, 0.8)
        self.assertGreater(len(seen), 3)
        self.assertIn("ValueError", err.getvalue())

    def test_a_part_that_is_gone_is_one_incident_until_it_is_back(self):
        open_ = lambda: [r["cause_key"] for r in self.core.store.all("SELECT cause_key FROM incident WHERE state<>'resolved' ORDER BY cause_key")]  # noqa: E731
        for n in ("data", "media", "delivery"):
            work.heartbeat(self.core, f"worker-{n}", "worker", {})
        work.missing(self.core)
        self.assertEqual(open_(), [])
        self.clock.advance(100 * 1000)
        for n in ("data", "delivery"):
            work.heartbeat(self.core, f"worker-{n}", "worker", {})
        work.missing(self.core)
        work.missing(self.core)
        self.assertEqual(open_(), ["worker:media"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 1)
        work.heartbeat(self.core, "worker-media", "worker", {})
        work.missing(self.core)
        self.assertEqual(open_(), [])

    def test_one_worker_for_everything_is_enough_and_one_that_never_came_is_missed(self):
        work.heartbeat(self.core, "worker-all", "worker", {})
        work.missing(self.core)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 0)
        self.clock.advance(100 * 1000)
        work.missing(self.core)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 3)

    def test_after_a_sleep_the_others_get_time_to_wake_up(self):
        """The clock jumps on, everybody's last sign of life looks old: that is no fault."""
        w = work.Watch(self.core, threading.Event())
        t = 1000.0
        self.assertFalse(w.steady(t, self.clock.now()))
        self.assertTrue(w.steady(t + 95, self.clock.advance(95_000) or self.clock.now()))
        self.assertFalse(w.steady(t + 100, self.clock.advance(3 * HOUR) or self.clock.now()))
        self.assertFalse(w.steady(t + 180, self.clock.advance(80_000) or self.clock.now()))
        self.assertTrue(w.steady(t + 200, self.clock.advance(20_000) or self.clock.now()))

    def test_after_a_night_the_sources_are_read_again_before_anybody_hears_of_them(self):
        """In the morning every list is old. That is no fault, and it is over a minute later."""
        install.workspace(self.core, self.ws)
        with self.core.store.tx() as c:
            sources.mark(c, self.clock.now(), self.ws, "dailymotion", True)
        told = lambda: [r[0] for r in self.core.store.all("SELECT cause_key FROM incident WHERE state<>'resolved'")]  # noqa: E731
        w, t, wall = work.Watch(self.core, threading.Event()), 1000.0, self.clock.now
        for f in w.round(t, wall()):
            f(self.core)
        self.clock.advance(9 * HOUR)
        for f in w.round(t + 5, wall()):
            f(self.core)
        self.assertEqual(told(), [])
        for s in range(10, 610, 5):
            self.clock.advance(5000)
            due = w.round(t + s, wall())
        for f in due:
            f(self.core)
        self.assertIn("source:dailymotion", told(), "ten minutes awake, and still nothing was read")
        with self.core.store.tx() as c:
            sources.mark(c, self.clock.now(), self.ws, "dailymotion", True)
        self.clock.advance(1000)
        work.housekeeping(self.core)
        self.assertNotIn("source:dailymotion", told(), "that it is over is said at once")


class Workspaces(CoreCase):
    def test_a_second_workspace_shares_nothing_but_its_owner(self):
        self.step_up()
        b = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second desk", "Asia/Seoul")
        install.workspace(self.core, b)
        acc = self.account()
        self.grant("publish", acc)
        ask = lambda ws: self.core.auth.check(self.core.store.c, ws=ws, principal=self.owner, action="publish", account=acc, environment="test", visibility="private", lang="en").ok
        self.assertEqual((ask(self.ws), ask(b)), (True, False))
        self.assertNotEqual(self.core.auth.service(self.ws), self.core.auth.service(b))
        k = lambda ws: self.core.store.val("SELECT public FROM owner_key WHERE workspace_id=?", ws)
        self.assertNotEqual(k(self.ws), k(b))
        helper = self.core.auth.add_member(self.sess["token"], self.ws, "Helper", "helper", "helper passphrase 1", "operator")
        self.assertIsNone(self.core.auth.role(b, helper))
        h = self.core.auth.login("helper", "helper passphrase 1", "x")
        with self.assertRaises(Denied):
            self.core.auth.require(h["token"], b, "view")
        with self.assertRaises(Denied):
            self.core.auth.add_workspace(h["token"], self.ws, "helper passphrase 1", "Mine", "UTC")

    def test_a_practice_workspace_never_connects_a_live_channel(self):
        from attn.deliver import accounts
        self.step_up()
        p = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Practice", "UTC", practice=True)
        with self.core.store.tx() as c:
            with self.assertRaises((Invalid, Denied, Conflict)):
                accounts.create(c, self.clock.now(), p, self.owner, platform="youtube", label="Live", environment="live", adapter="youtube")
            self.assertTrue(accounts.create(c, self.clock.now(), p, self.owner, platform="youtube", label="Test", environment="test", adapter="youtube"))


class Upgrade(CoreCase):
    def test_old_data_with_waiting_jobs_moves_to_the_new_format(self):
        d = Path(tempfile.mkdtemp(prefix="attn-old-"))
        self.addCleanup(shutil.rmtree, d, True)
        one = d / "m1"
        one.mkdir()
        shutil.copy(MIGRATIONS / "0001_base.sql", one)
        st = Store(d / "home" / "attention.db", self.clock)
        self.addCleanup(st.close)
        self.assertEqual(st.migrate(one), [1])
        with st.tx() as c:
            c.execute("INSERT INTO workspace(id,name,tz,created_at) VALUES('ws_old','Old desk','UTC',1)")
            for i in range(50):
                c.execute("INSERT INTO job(id,workspace_id,kind,key,payload,state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", (f"jb{i}", "ws_old", "data.purge", f"k{i}", "{}", "leased" if i < 2 else "queued", 1, 1))
            c.execute("UPDATE job SET lease_owner='gone',lease_until=2,fence=1 WHERE state='leased'")
        self.assertEqual(st.migrate(), [n for n, _ in Store.migrations()][1:])
        self.assertEqual((st.val("SELECT count(*) FROM job WHERE state='queued'"), st.val("SELECT practice FROM workspace")), (48, 0))
        self.assertEqual(st.migrate(), [], "a second run changes nothing")
        st.close()
        core = self.open(d / "home")
        self.assertEqual(core.jobs.reap(), 2)
        self.clock.advance(HOUR)
        n = 0
        while work.one(core, "w", ["data.purge"]):
            n += 1
        self.assertEqual((n, core.store.val("SELECT count(*) FROM job WHERE state='done'")), (50, 50))

    def test_the_old_settings_become_the_workflow(self):
        """What an owner had decided before stays decided: languages, voices, limits, gaps and the languages opened for Autopilot."""
        from attn import flow
        d = Path(tempfile.mkdtemp(prefix="attn-mig-"))
        self.addCleanup(shutil.rmtree, d, True)
        old = d / "old"
        old.mkdir()
        for n, p in Store.migrations():
            if n < 5:
                shutil.copy(p, old)
        st = Store(d / "home" / "attention.db", self.clock)
        self.addCleanup(st.close)
        self.assertEqual(st.migrate(old)[-1], 4)
        with st.tx() as c:
            for w in ("ws_a", "ws_b"):
                c.execute("INSERT INTO workspace(id,name,tz,created_at) VALUES(?,?,'UTC',1)", (w, w))
            c.execute("INSERT INTO account(id,workspace_id,platform,label,environment,adapter,status,mode,langs,created_at) VALUES('ac_1','ws_a','export','Package','live','export','connected','review','[\"en\",\"ko\",\"vi\"]',1)")
            for k, v in {"languages": ["en", "ko"], "stories_per_day": 5, "voices": {"ko": "voice:house-2"}, "language_ok": {"en": {"by": "pr_1", "at": 9}}, "kind_gap_days": {"storm": 2}, "staffing": {"minutes_a_day": 30}}.items():
                c.execute("INSERT INTO setting VALUES('ws_a',?,?,3,'pr_1',7)", (k, json.dumps(v)))
        self.assertIn(5, st.migrate())
        r = flow.read(st.c, "ws_a")
        self.assertEqual((r["stories_per_day"], r["hours"], r["langs"]), (5, ["00:00", "24:00"], {"en": {"voice": "voice:house", "every": False, "to": ["ac_1"]}, "ko": {"voice": "voice:house-2", "every": True, "to": ["ac_1"]}}))
        self.assertEqual({k: (v["gap_h"], v["langs"]) for k, v in r["kinds"].items()}, {k: (48 if k == "storm" else h, ["en", "ko"]) for k, h in flow.GAP_H.items()})
        self.assertEqual(flow.parse(flow.draw(r)), (r, []))
        self.assertEqual({x["k"] for x in st.all("SELECT k FROM setting WHERE workspace_id='ws_a'")}, {"flow", "staffing"})
        self.assertEqual(flow.settings(st.c, "ws_b"), flow.settings(st.c, "ws_never_seen"), "a workspace that had decided nothing gets the usual start")

    def test_deliveries_learn_the_two_states_of_posting_by_hand_and_nothing_is_lost(self):
        d = Path(tempfile.mkdtemp(prefix="attn-mig-"))
        self.addCleanup(shutil.rmtree, d, True)
        old = d / "old"
        old.mkdir()
        for n, p in Store.migrations():
            if n < 9:
                shutil.copy(p, old)
        st = Store(d / "home" / "attention.db", self.clock)
        self.addCleanup(st.close)
        self.assertEqual(st.migrate(old)[-1], 8)
        states = ("planned", "held", "dispatching", "unknown", "uploaded", "processing", "scheduled", "private", "unlisted", "public", "failed", "cancelled", "withdrawn")
        with st.tx() as c:
            c.execute("INSERT INTO workspace(id,name,tz,created_at) VALUES('ws_a','A','UTC',1)")
            c.execute("INSERT INTO account(id,workspace_id,platform,label,environment,adapter,status,created_at) VALUES('ac_1','ws_a','youtube','Mine','live','youtube','connected',1)")
            for i, s in enumerate(states):
                c.execute("INSERT INTO op(id,workspace_id,kind,edition_id,digest,account_id,visibility,publish_at,state,hold_reason,attempts,provider_ref,observed,created_at,updated_at) VALUES(?,'ws_a','publish',?,'d','ac_1','private',5,?,?,?,?,?,1,?)",
                          (f"op_{i}", f"ed_{i}", s, "why" if s == "held" else None, i, f"v{i}", json.dumps({"n": i}), i))
                for k in range(3):
                    c.execute("INSERT INTO op_event VALUES(?,?,?,'',?,?)", (f"op_{i}", k + 1, k, s, json.dumps({"k": k})))
                c.execute("INSERT INTO receipt VALUES(?,'ws_a',?,?,'private','live','{}','h')", (f"rc_{i}", f"op_{i}", i))
        kept = lambda: [[tuple(r) for r in st.all(f"SELECT rowid,* FROM {t} ORDER BY rowid")] for t in ("op", "op_event", "receipt")]
        before = kept()
        self.assertIn(9, st.migrate())
        self.assertEqual(kept(), before, "every delivery, its history and its receipts are the same")
        self.assertEqual(([tuple(r) for r in st.all("PRAGMA foreign_key_check")], st.val("SELECT count(*) FROM sqlite_master WHERE name GLOB '*_9'")), ([], 0))
        new = "INSERT INTO op(id,workspace_id,kind,edition_id,digest,account_id,visibility,publish_at,state,created_at,updated_at) VALUES(?,'ws_a','publish',?,'d','ac_1','public',5,?,1,1)"
        with st.tx() as c:
            c.execute(new, ("op_r", "ed_r", "ready"))
            c.execute(new, ("op_t", "ed_t", "told"))
        for bad in (("op_x", "ed_x", "posted"), ("op_y", "ed_t", "planned")):  # a state nobody knows; a second delivery of the same film to the same place
            with self.assertRaises(sqlite3.IntegrityError), st.tx() as c:
                c.execute(new, bad)
        for gone in ("DELETE FROM op WHERE id='op_0'", "DELETE FROM account"):  # the ties between the tables still hold
            with self.assertRaises(sqlite3.IntegrityError), st.tx() as c:
                c.execute(gone)

    def test_newer_data_is_refused_and_a_broken_step_changes_nothing(self):
        d = Path(tempfile.mkdtemp(prefix="attn-mig-"))
        self.addCleanup(shutil.rmtree, d, True)
        st = Store(d / "a.db", self.clock)
        self.addCleanup(st.close)
        st.migrate()
        v = st.schema_version()
        for _, p in Store.migrations():
            shutil.copy(p, d)
        (d / f"{v + 1:04d}_bad.sql").write_text("CREATE TABLE extra(a TEXT) STRICT;\nINSERT INTO nowhere VALUES(1);\n")
        with self.assertRaises(sqlite3.OperationalError):
            st.migrate(d)
        self.assertEqual((st.schema_version(), st.val("SELECT count(*) FROM sqlite_master WHERE name='extra'")), (v, 0))
        st.c.execute(f"PRAGMA user_version={v + 5}")
        with self.assertRaises(RuntimeError):
            st.migrate()
        self.assertEqual(len(split_sql("SELECT 1;\n-- a note\nSELECT 2;\n")), 2)
        with self.assertRaises(ValueError):
            split_sql("SELECT 1;\nSELECT 2")


class SameBytes(unittest.TestCase):
    def test_both_sides_use_the_same_stop_record(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual((root / "gateway" / "stopfile.py").read_bytes(), (root / "attn" / "kernel" / "stopfile.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
