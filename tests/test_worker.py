"""Accelerated collector and queue checks. Every input is an isolated fixture."""

import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_discovery import T, event
from worker import operator_load, replay_load, replay_outage, set_stopped, state, tick


def later(seconds):
    return (dt.datetime.fromisoformat(T) + dt.timedelta(seconds=seconds)).isoformat()


class Collector(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.db = Path(root.name) / "worker.sqlite"
        self.source = Path(root.name) / "test.json"

    def test_168_virtual_slots(self):
        # First starts only. These are scheduled test-clock calls, never uptime evidence.
        for hour in range(168):
            first = tick(self.db, later(hour * 3600))
            self.assertEqual(first["slots"], hour + 1)
            current = tick(self.db, later(hour * 3600 + 1))
        self.assertEqual(current["periods"][0]["starts"], 24)
        self.assertEqual(current["periods"][1]["onTime"], 168)
        self.assertEqual(current["periods"][1]["unconfigured"], 168)
        self.assertEqual(current["suppressed"], 168)
        self.assertEqual(current["duplicates"], 0)
        self.assertEqual(current["mode"], "accelerated")
        self.assertFalse(current["items"])
        self.assertEqual(current["health"], "blocked")
        with self.assertRaises(ValueError):
            tick(self.db)

    def test_worker_loss_recovery_gap_stop(self):
        tick(self.db, T)
        self.assertEqual(state(self.db, later(90))["health"], "lost")
        self.assertEqual(tick(self.db, later(180))["recoveries"], 1)
        result = tick(self.db, later(3 * 3600 + 600))
        self.assertEqual(result["gaps"], 2)
        self.assertEqual(result["periods"][1]["missed"], 2)
        self.assertEqual(result["periods"][1]["onTime"], 1)
        set_stopped(self.db)
        stopped = tick(self.db, later(5 * 3600))
        self.assertEqual(stopped["health"], "stopped")
        self.assertEqual(stopped["slots"], 2)
        set_stopped(self.db, False)
        self.assertEqual(tick(self.db, later(5 * 3600 + 10))["slots"], 3)

    def test_prescheduled_stop(self):
        set_stopped(self.db)
        self.assertEqual(tick(self.db, T)["health"], "stopped")
        self.assertEqual(state(self.db, T)["slots"], 0)

    def test_missing_input_retries_then_isolation(self):
        for second in (0, 10, 30, 90, 210, 211):
            result = tick(self.db, later(second), self.source)
        self.assertEqual(result["retries"], 3)
        self.assertEqual(result["incident"], "input_unavailable")
        self.assertEqual(result["incidents"], 1)
        self.assertEqual(result["queue"], 0)
        self.assertEqual(result["slots"], 1)

    def test_source_revocation_and_partial_coverage(self):
        def write(**kw):
            self.source.write_text(json.dumps({"events": [event()], **kw}))

        write(licensed=True, simulated=False)
        result = tick(self.db, T, self.source)
        self.assertEqual(result["periods"][0]["partial"], 1)
        self.assertEqual(len(result["items"]), 1)
        write(licensed=False, simulated=False)
        self.assertFalse(state(self.db, T)["items"])
        self.assertNotIn(b"prism", self.db.read_bytes())

    def test_no_fixture_or_unlicensed_data(self):
        self.source.write_text(
            json.dumps(dict(simulated=True, licensed=False, events=[event()]))
        )
        result = tick(self.db, T, self.source)
        self.assertEqual(result["incident"], "invalid_or_unlicensed")
        self.assertEqual(result["retries"], 0)
        self.assertFalse(result["items"])

    def test_stale_input(self):
        self.source.write_text(
            json.dumps(dict(simulated=False, licensed=True, events=[event()]))
        )
        r = tick(self.db, later(3600), self.source)
        self.assertEqual(r["incident"], "no_eligible_data")
        self.assertFalse(r["items"])

    def test_outages_and_operator_limits(self):
        incidents = replay_outage([(0, "one"), (0, "one"), (1, "two")])
        self.assertEqual(len(incidents), 2)
        self.assertEqual(incidents[0]["histories"][0][-1], (210, "isolated"))
        self.assertEqual(operator_load(None, None, None)["status"], "unknown")
        limits = dict(
            interventions_per_100=5, operator_minutes=30, oldest_decision_minutes=10
        )
        result = operator_load(10, [dict(work_minutes=2, age_minutes=4)], limits)
        self.assertEqual(result["exceeded"], ["interventions_per_100"])

    def test_load_model(self):
        for rate in (2, 4):
            r = replay_load(rate)
            self.assertEqual(r["completed"], r["arrivals"])
            self.assertEqual(r["distinct"], r["completed"])
            self.assertLess(r["queue_peak"], r["capacity"])
            self.assertEqual(r["stop_ack_second"], 900)
            self.assertEqual(r["spend_cents"], 0)
            self.assertEqual(len(r["incidents"]), 1)
            self.assertEqual(len(r["incidents"][0]["histories"]), 50)
            if rate == 2:
                self.assertLess(r["p95_seconds"], 600)
