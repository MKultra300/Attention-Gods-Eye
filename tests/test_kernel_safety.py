"""Stop, budget, operations, jobs, slots, incidents: races, crashes and replays."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from attn.kernel.errors import Conflict, Denied, StaleLease
from tests.support import DAY, HOUR, PASS, CoreCase

ROOT = Path(__file__).resolve().parents[1]


def together(n, fn):
    out, gate = [None] * n, threading.Barrier(n)

    def run(i):
        gate.wait()
        try:
            out[i] = fn(i)
        except Exception as e:  # the caller asserts on what came back
            out[i] = e
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


class StopTests(CoreCase):
    def test_stop_is_acknowledged_recorded_and_survives_restart(self):
        r = self.core.stop.stop(f"ws:{self.ws}", self.owner, "desk", "test")
        self.assertTrue(r["stopped"])
        self.assertLessEqual(r["received_at"], r["committed_at"])
        again = self.open()
        self.assertTrue(again.stop.blocked(again.store.c, self.ws, "acc")[0])

    def test_stop_for_everything_or_for_one_channel(self):
        st, c = self.core.stop, self.core.store.c
        st.stop("ch:acc", self.owner, "desk", "pause")
        self.assertTrue(st.blocked(c, self.ws, "acc")[0])
        self.assertFalse(st.blocked(c, self.ws, "other")[0])
        st.stop("install", "recovery", "gateway", "all")
        self.assertTrue(st.blocked(c, self.ws, "other")[0])

    def test_resume_needs_fresh_owner_authority_and_the_current_epoch(self):
        st = self.core.stop
        scope = f"ws:{self.ws}"
        e1 = st.stop(scope, self.owner, "desk", "x")["epoch"]
        with self.assertRaises(Denied):
            st.resume(self.sess["token"], self.ws, scope, e1)
        self.step_up()
        e2 = st.stop(scope, self.owner, "phone", "again")["epoch"]
        self.assertGreater(e2, e1)
        with self.assertRaises(Conflict):
            st.resume(self.sess["token"], self.ws, scope, e1)
        st.resume(self.sess["token"], self.ws, scope, e2)
        self.assertFalse(st.blocked(self.core.store.c, self.ws, "a")[0])

    def test_missing_damaged_or_ahead_stop_file_holds(self):
        st, c = self.core.stop, self.core.store.c
        self.assertFalse(st.blocked(c, self.ws, "a")[0])
        good = st.file.read_bytes()
        st.file.write_bytes(b"{broken")
        self.assertTrue(st.blocked(c, self.ws, "a")[0])
        st.file.unlink()
        self.assertTrue(st.blocked(c, self.ws, "a")[0])
        st.file.write_bytes(good)
        self.assertFalse(st.blocked(c, self.ws, "a")[0])

    def test_independent_process_can_stop_through_the_file_alone(self):
        code = ("import sys;sys.path.insert(0,sys.argv[1]);from gateway import stopfile;"
                "print(stopfile.stop(sys.argv[2],'install','recovery page')['epoch'])")
        out = subprocess.run([sys.executable, "-c", code, str(ROOT), str(self.home)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(self.core.stop.blocked(self.core.store.c, self.ws, "a")[0])
        self.core.stop.sync()
        self.assertEqual(self.core.store.val("SELECT stopped FROM stop_state WHERE scope='install'"), 1)


class BudgetTests(CoreCase):
    def budget(self, limit):
        with self.core.store.tx() as c:
            return self.core.budget.create(c, self.ws, "main", "USD", limit, self.clock.now(), self.clock.now() + DAY)

    def use(self, mode):
        with self.core.store.tx() as c:
            self.core.store.put_setting(c, self.ws, "costs", {"mode": mode}, self.core.store.setting(self.ws, "costs")[1], self.owner)

    def test_set_to_free_nothing_that_costs_money_is_promised_to_anybody(self):
        b = self.budget(10)
        self.use("free")
        r = self.reserve(b, "op", 4)
        self.assertEqual((r["state"], self.reserve(b, "gift", 0)["state"], self.reserve(b, "open end", None)["state"]), ("held", "reserved", "held"))
        self.assertIn("set to Free", r["reason"])
        self.assertEqual(self.core.budget.summary(self.core.store.c, b)["reserved"], 0)
        self.use("both")
        self.assertEqual(self.reserve(b, "op", 4)["state"], "reserved", "allowed again, it gets its turn")

    def reserve(self, b, key, amount):
        with self.core.store.tx() as c:
            return self.core.budget.reserve(c, b, key, "test", amount)

    def test_ten_units_three_concurrent_fours_reserves_eight_and_holds_one(self):
        b = self.budget(10)
        out = together(3, lambda i: self.reserve(b, f"op{i}", 4)["state"])
        self.assertEqual(sorted(out), ["held", "reserved", "reserved"])
        s = self.core.budget.summary(self.core.store.c, b)
        self.assertEqual((s["reserved"], s["available"], s["held_count"]), (8, 2, 1))

    def test_duplicates_cost_nothing_extra(self):
        b = self.budget(10)
        out = together(8, lambda i: self.reserve(b, "same", 4)["id"])
        self.assertEqual(len(set(out)), 1)
        self.assertEqual(self.core.budget.summary(self.core.store.c, b)["reserved"], 4)
        with self.assertRaises(Conflict):
            self.reserve(b, "same", 5)

    def test_unbounded_charges_are_held(self):
        self.assertEqual(self.reserve(self.budget(10 ** 9), "x", None)["state"], "held")

    def test_zero_budget_is_the_default_and_free_work_still_runs(self):
        b = self.budget(0)
        self.assertEqual(self.reserve(b, "paid", 1)["state"], "held")
        self.assertEqual(self.reserve(b, "free", 0)["state"], "reserved")

    def test_settle_release_and_a_held_request_gets_its_turn(self):
        b = self.budget(10)
        [self.reserve(b, f"op{i}", 4) for i in range(3)]
        with self.core.store.tx() as c:
            self.core.budget.settle(c, "op0", 1)
            self.core.budget.settle(c, "op0", 1)  # replayed callback
        self.assertEqual(self.reserve(b, "op2", 4)["state"], "reserved")
        s = self.core.budget.summary(self.core.store.c, b)
        self.assertEqual((s["spent"], s["reserved"], s["available"]), (1, 8, 1))
        with self.core.store.tx() as c:
            self.core.budget.release(c, "op1", "cancelled")
        self.assertEqual(self.core.budget.summary(self.core.store.c, b)["available"], 5)

    def test_a_late_bill_above_the_reservation_is_recorded_and_freezes_new_spending(self):
        b = self.budget(10)
        self.reserve(b, "op", 4)
        with self.core.store.tx() as c:
            self.core.budget.settle(c, "op", 7)
        s = self.core.budget.summary(self.core.store.c, b)
        self.assertEqual(s["spent"], 7)
        self.assertTrue(s["frozen_reason"])
        self.assertEqual(self.reserve(b, "next", 1)["state"], "held")


class JobTests(CoreCase):
    def add(self, key="k", **kw):
        with self.core.store.tx() as c:
            return self.core.jobs.enqueue(c, self.ws, "work", key, {"n": 1}, **kw)

    def test_same_key_is_one_job_and_one_lease(self):
        ids = together(6, lambda i: self.add("same")[0])
        self.assertEqual(len(set(ids)), 1)
        got = [j for j in together(6, lambda i: self.core.jobs.lease(f"w{i}", ["work"], 60_000)) if j]
        self.assertEqual(len(got), 1)

    def test_lost_worker_is_replaced_and_its_late_result_is_refused(self):
        self.add()
        j1 = self.core.jobs.lease("w1", ["work"], 60_000)
        self.clock.advance(61_000)
        self.assertEqual(self.core.jobs.reap(), 1)
        self.clock.advance(60_000)
        j2 = self.core.jobs.lease("w2", ["work"], 60_000)
        self.assertEqual(j1["id"], j2["id"])
        self.assertGreater(j2["fence"], j1["fence"])
        with self.assertRaises(StaleLease):
            self.core.jobs.complete(j1["id"], j1["fence"], {})
        self.core.jobs.complete(j2["id"], j2["fence"], {"ok": 1})

    def test_transient_failures_retry_three_times_then_become_one_incident(self):
        for i in range(50):
            self.add(f"k{i}")
        runs = 0
        for _ in range(2000):
            j = self.core.jobs.lease("w", ["work"], 60_000)
            if not j:
                if self.core.store.val("SELECT count(*) FROM job WHERE state='queued'") == 0:
                    break
                self.clock.advance(120_000)
                continue
            runs += 1
            self.core.jobs.fail(j["id"], j["fence"], "transient", "provider unreachable", "provider:yt:down")
        self.assertEqual(runs, 200)  # one try plus three retries each
        rows = self.core.store.all("SELECT * FROM incident")
        self.assertEqual(len(rows), 1)
        inc = rows[0]
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident_job WHERE incident_id=?", inc["id"]), 50)
        self.assertTrue(inc["owner"] and inc["next_action"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE resolved_at IS NULL"), 1)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM job_event WHERE kind='failed_try'"), 200)

    def test_permanent_and_hold_do_not_retry(self):
        self.add("a"), self.add("b")
        for kind, state in (("permanent", "failed"), ("hold", "held")):
            j = self.core.jobs.lease("w", ["work"], 1000)
            self.core.jobs.fail(j["id"], j["fence"], kind, "x", f"c:{kind}")
            self.assertEqual(self.core.store.val("SELECT state FROM job WHERE id=?", j["id"]), state)


class SlotTests(CoreCase):
    def plan(self):
        with self.core.store.tx() as c:
            return self.core.slots.define(c, self.ws, "discover", HOUR, starts_at=self.clock.now())

    def states(self):
        return [(r["start_kind"], r["state"]) for r in self.core.store.all("SELECT * FROM slot ORDER BY slot_at")]

    def test_sleep_through_three_hours_then_wake(self):
        self.plan()
        self.clock.set((self.clock.now() // HOUR + 1) * HOUR + 1000)
        self.core.slots.tick()
        self.clock.advance(3 * HOUR + 10 * 60_000)  # asleep
        together(4, lambda i: self.core.slots.tick())
        k = [s[0] for s in self.states()]
        self.assertEqual(k, ["on_time", "catch_up", "catch_up", "late"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM job"), 4)

    def test_clock_stepping_back_creates_no_duplicates(self):
        self.plan()
        self.clock.set((self.clock.now() // HOUR + 1) * HOUR + 1000)
        self.core.slots.tick()
        self.clock.advance(-30 * 60_000)
        self.core.slots.tick()
        self.clock.advance(31 * 60_000)
        self.core.slots.tick()
        self.assertEqual(len(self.states()), 1)

    def test_very_long_gap_is_recorded_as_missed_not_hidden(self):
        self.plan()
        self.clock.advance(40 * HOUR)
        self.core.slots.tick()
        s = self.states()
        self.assertEqual(len(s), 40)
        self.assertEqual(sum(1 for x in s if x[1] == "missed"), 40 - 24)


CRASH = """
import os, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from attn.core import Core
from attn.kernel.clock import Clock
core = Core(Path(sys.argv[2]), Clock(), kdf_n=1024)
with core.store.tx() as c:
    core.budget.reserve(c, sys.argv[3], 'crash', 't', 4)
    if sys.argv[4] == 'before':
        os._exit(9)
os._exit(9)
"""


class CrashTests(CoreCase):
    def test_power_cut_before_commit_reserves_nothing_and_after_commit_keeps_it(self):
        from attn.kernel.clock import Clock
        now = Clock().now()
        with self.core.store.tx() as c:
            b = self.core.budget.create(c, self.ws, "main", "USD", 10, now - DAY, now + DAY)
        for when, want in (("before", 0), ("after", 4)):
            r = subprocess.run([sys.executable, "-c", CRASH, str(ROOT), str(self.home), b, when], capture_output=True, text=True)
            self.assertEqual(r.returncode, 9, r.stderr)
            self.assertEqual(self.core.budget.summary(self.core.store.c, b)["reserved"], want, when)


if __name__ == "__main__":
    unittest.main()
