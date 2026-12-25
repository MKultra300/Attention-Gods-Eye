"""All dispatches, bills and provider receipts here are synthetic, local state."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
import unittest

from safety import Safety, Simulation


W, OWNER, OPERATOR = "studio", "owner@example.invalid", "test-worker"
ACCOUNT, CHANNEL = "fixture-account", "Shorts"


class SafetyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "safety.sqlite"
        self.sim = Simulation(self.path)
        self.sim.create(W, OWNER, 10)

    def prepare(self, edition="one", deps=(), seconds=300):
        self.sim.draft(W, OWNER, edition, CHANNEL, ACCOUNT, deps)
        self.sim.approve(W, OWNER, edition, OPERATOR, 1, seconds=seconds)

    def reserve(self, edition="one", **kwargs):
        return self.sim.reserve(W, OPERATOR, "op-" + edition, edition, 1, **kwargs)

    def publish(self, edition, status, deps):
        self.prepare(edition, deps)
        self.reserve(edition, job=1)
        operation = "op-" + edition
        self.sim.dispatch(W, OPERATOR, operation, 1)
        self.sim.provider_status(W, OWNER, operation, "processing")
        self.sim.provider_status(W, OWNER, operation, status)
        return self.sim.reconcile(W, OWNER, operation)

    def test_durable_stop_stale_device_and_resume(self):
        self.prepare()
        self.reserve(job=1)
        remote = Safety(self.path)
        started = time.monotonic()
        state = remote.stop(W, OWNER)
        self.assertLess(time.monotonic() - started, 2)
        receipt = state["receipts"][0]
        self.assertEqual(receipt["kind"], "stop")
        self.assertGreaterEqual(
            datetime.fromisoformat(receipt["committedAt"]),
            datetime.fromisoformat(receipt["receivedAt"]),
        )
        self.assertEqual(Safety(self.path).state(W), state)
        self.assertFalse(remote.state("lab")["stopped"])
        with self.assertRaises(ValueError):
            self.sim.resume(W, OWNER, 1)
        replaced = remote.invalidate(W, OWNER, state["epoch"])
        self.assertTrue(replaced["stopped"])
        with self.assertRaises(ValueError):
            self.sim.resume(W, OWNER, state["epoch"])
        with self.assertRaises(ValueError):
            self.sim.pause(W, OWNER, CHANNEL, 1)
        resumed = self.sim.resume(W, OWNER, replaced["epoch"])
        self.assertFalse(resumed["stopped"])
        self.assertFalse(resumed["publishing"])
        with self.assertRaises(PermissionError):
            self.sim.dispatch(W, OPERATOR, "op-one", resumed["epoch"])
        self.assertTrue(remote.stop(W, OWNER)["stopped"])

    def test_pause_and_revoked_grant(self):
        self.prepare()
        self.reserve(job=1)
        self.sim.pause(W, OWNER, CHANNEL, 1)
        state = self.sim.stop(W, OWNER)
        state = self.sim.resume(W, OWNER, state["epoch"])
        self.assertEqual(state["paused"], [CHANNEL])
        with self.assertRaises(ValueError):
            self.sim.dispatch(W, OPERATOR, "op-one", state["epoch"])

    def test_role_scope_expiry_and_tenant_boundaries(self):
        self.prepare()
        self.prepare("expired", seconds=0)
        with self.assertRaises(PermissionError):
            self.reserve("expired", job=1)
        with self.assertRaises(PermissionError):
            self.sim.reserve(W, "someone", "op-one", "one", 1, job=1)
        self.reserve(job=1)
        self.sim.create("other", "another owner", 3)
        with self.assertRaises(ValueError):
            self.sim.dispatch("other", OPERATOR, "op-one", 1)
        with self.assertRaises(PermissionError):
            self.sim.draft("other", OWNER, "new", CHANNEL, ACCOUNT, [])
        with self.assertRaises(PermissionError):
            self.sim.record(W, OPERATOR, "op-one", "bill", "charge", 1)
        self.assertEqual(self.sim.state("other")["budget"]["available"], 3)
        self.assertEqual(self.sim.state(W)["budget"]["available"], 9)

    def test_racing_reservations_and_duplicate_id(self):
        editions = ("a", "b", "c")
        for edition in editions:
            self.prepare(edition)
        start = Barrier(3)

        def reserve(edition):
            start.wait(timeout=4)
            return self.reserve(edition, job=2, agent=1, retry=1, retries=1)

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(reserve, editions))
        self.assertCountEqual(
            [r["status"] for r in results], ["queued", "queued", "held"]
        )
        accepted = next(r for r in results if not r["hold"])
        self.assertEqual(
            self.reserve(accepted["edition"], job=2, agent=1, retry=1, retries=1),
            accepted,
        )
        with self.assertRaises(ValueError):
            self.reserve(accepted["edition"], job=1)
        with self.assertRaises(ValueError):
            self.sim.reserve(W, OPERATOR, "different-id", accepted["edition"], 1, job=1)
        self.prepare("uncapped")
        self.assertEqual(
            self.reserve("uncapped", job=0, agent=None)["hold"], "unbounded"
        )
        with self.assertRaises(ValueError):
            self.reserve("uncapped", job=-1)
        budget = self.sim.state(W)["budget"]
        self.assertEqual((budget["reserved"], budget["available"]), (8, 2))

    def test_worker_crash_before_send_requires_fenced_retry(self):
        self.prepare()
        self.reserve(job=1, retry=1, retries=1)
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os,sys; from safety import Simulation; "
                "Simulation(sys.argv[1]).dispatch('studio','test-worker','op-one',1,"
                "before_send=lambda:os._exit(19))",
                str(self.path),
            ],
            cwd=Path(__file__).resolve().parents[1],
            timeout=10,
        )
        self.assertEqual(result.returncode, 19)
        worker = Simulation(self.path)
        self.assertEqual(worker.state(W)["unknown"], ["op-one"])
        with self.assertRaises(ValueError):
            worker.dispatch(W, OPERATOR, "op-one", 1)
        with self.assertRaises(ValueError):
            worker.reconcile(W, OWNER, "op-one", available=False)
        self.assertEqual(worker.state(W)["inFlight"], ["op-one"])
        self.assertEqual(worker.reconcile(W, OWNER, "op-one")["status"], "failed")
        worker.dispatch(W, OPERATOR, "op-one", 1)
        self.assertEqual(worker.state(W)["budget"]["reserved"], 2)
        self.assertEqual(self.sends(), 1)

    def sends(self):
        return sum(
            row["kind"] == "simulated-send" for row in self.sim.state(W)["receipts"]
        )

    def test_timeout_after_accept_duplicate_callback_and_redaction(self):
        self.prepare()
        self.reserve(job=1, retries=1, retry=1)

        def timeout():
            raise TimeoutError()

        with self.assertRaises(TimeoutError):
            self.sim.dispatch(W, OPERATOR, "op-one", 1, after_send=timeout)
        self.assertEqual(self.sim.state(W)["unknown"], ["op-one"])
        with self.assertRaises(ValueError):
            self.sim.dispatch(W, OPERATOR, "op-one", 1)
        evidence = Simulation(self.path).reconcile(W, OWNER, "op-one")
        self.assertEqual(evidence["status"], "uploaded")
        before = self.sim.state(W)["receipts"]
        for account, post in [("other", evidence["post"]), (ACCOUNT, "other")]:
            with self.assertRaises(ValueError):
                self.sim.reconcile(W, OWNER, "op-one", callback=(account, post))
        for _ in range(2):
            self.assertEqual(
                self.sim.reconcile(
                    W, OWNER, "op-one", callback=(ACCOUNT, evidence["post"])
                ),
                evidence,
            )
        self.assertEqual(self.sim.state(W)["receipts"], before)
        for sensitive in [OWNER, ACCOUNT, "op-one", evidence["post"]]:
            self.assertNotIn(sensitive, json.dumps(before))
        self.assertEqual(self.sends(), 1)
        with (
            sqlite3.connect(self.path) as db,
            self.assertRaises(sqlite3.IntegrityError),
        ):
            db.execute("DELETE FROM safe_receipts")

    def test_mid_dispatch_stop_fences_send(self):
        self.prepare(deps=["asset"])
        self.reserve(job=1)
        started, go = Event(), Event()

        def wait():
            started.set()
            self.assertTrue(go.wait(timeout=5))

        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(
                self.sim.dispatch, W, OPERATOR, "op-one", 1, before_send=wait
            )
            self.assertTrue(started.wait(timeout=5))
            state = Safety(self.path).stop(W, OWNER)
            go.set()
            self.assertEqual(state["inFlight"], ["op-one"])
            with self.assertRaises(ValueError):
                pending.result(timeout=5)
        self.assertEqual(self.sends(), 0)
        self.assertEqual(self.sim.reconcile(W, OWNER, "op-one")["status"], "failed")
        self.assertFalse(self.sim.state(W)["cancelled"])

    def test_stop_after_provider_acceptance_preserves_uncertainty(self):
        self.prepare()
        self.reserve(job=1)

        def lost_ack():
            state = Safety(self.path).stop(W, OWNER)
            self.assertEqual(state["unknown"], ["op-one"])
            self.assertFalse(state["cancelled"])
            raise TimeoutError()

        with self.assertRaises(TimeoutError):
            self.sim.dispatch(W, OPERATOR, "op-one", 1, after_send=lost_ack)
        self.assertEqual(self.sim.reconcile(W, OWNER, "op-one")["status"], "uploaded")
        self.assertEqual(self.sim.state(W)["cancellationPending"], ["op-one"])
        self.assertEqual(self.sends(), 1)
        with self.assertRaises(ValueError):
            self.sim.provider_status(W, OWNER, "op-one", "processing")

    def test_mid_dispatch_dependency_revoke(self):
        self.prepare(deps=["asset"])
        self.reserve(job=1)
        with self.assertRaises(ValueError):
            self.sim.dispatch(
                W,
                OPERATOR,
                "op-one",
                1,
                before_send=lambda: self.sim.revoke(W, OWNER, "asset", 1),
            )
        self.assertEqual(self.sends(), 0)

    def test_duplicate_concurrent_dispatch(self):
        self.prepare()
        self.reserve(job=2)
        start = Barrier(2)

        def attempt(_):
            start.wait(timeout=4)
            try:
                return self.sim.dispatch(W, OPERATOR, "op-one", 1)["status"]
            except ValueError:
                return "held"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(attempt, range(2)), ["uploaded", "held"])
        self.assertEqual(self.sends(), 1)

    def test_visibility_and_analytics_evidence(self):
        self.prepare()
        self.reserve(job=1)
        self.assertEqual(self.sim.reconcile(W, OWNER, "op-one")["status"], "queued")
        self.sim.dispatch(W, OPERATOR, "op-one", 1)
        self.sim.provider_status(W, OWNER, "op-one", "processing")
        self.assertEqual(self.sim.reconcile(W, OWNER, "op-one")["status"], "processing")
        self.sim.provider_status(W, OWNER, "op-one", "private")
        private = self.sim.reconcile(W, OWNER, "op-one")
        self.assertEqual(private["missing"], ["analytics"])
        self.assertFalse(private["publicVerified"])
        self.sim.provider_status(W, OWNER, "op-one", "public", analytics={"views": 0})
        public = self.sim.reconcile(W, OWNER, "op-one")
        self.assertEqual(public["missing"], [])
        self.assertEqual(public["analytics"], {"views": 0})
        self.assertTrue(public["publicVerified"])

    def test_scheduled_stop_requires_actual_provider_confirmation(self):
        self.publish("later", "scheduled", [])
        state = self.sim.stop(W, OWNER)
        self.assertEqual(state["scheduled"], state["cancellationPending"])
        self.assertEqual(state["scheduled"], ["op-later"])
        self.assertEqual(state["cancelled"], [])
        with self.assertRaises(ValueError):
            self.sim.provider_status(W, OWNER, "op-later", "public")
        self.sim.request_remedy(W, OWNER, "op-later", "cancel", state["epoch"])
        self.sim.submit_remedy(W, OWNER, "op-later", state["epoch"])
        self.assertFalse(self.sim.state(W)["cancelled"])
        self.assertEqual(
            self.sim.reconcile(W, OWNER, "op-later")["status"], "cancelled"
        )
        self.assertEqual(self.sim.state(W)["cancelled"], ["op-later"])
        self.assertFalse(self.sim.state(W)["cancellationPending"])

    def test_consent_and_claim_trace_correct_and_withdraw(self):
        dependencies = ["shared-consent", "old-claim"]
        self.sim.draft(W, OWNER, "draft", CHANNEL, ACCOUNT, dependencies)
        self.prepare("queued", dependencies)
        self.reserve("queued", job=1)
        self.publish("future", "scheduled", dependencies)
        self.publish("live", "public", dependencies)
        self.publish("also-live", "public", dependencies)
        for dependency in dependencies:
            self.sim.revoke(W, OWNER, dependency, 1)
            impact = self.sim.trace(W, OWNER, dependency)
            self.assertCountEqual(
                [r["status"] for r in impact],
                ["draft", "queued", "scheduled", "public", "public"],
            )
            self.assertTrue(all(r["frozen"] for r in impact))
        with self.assertRaises(ValueError):
            self.sim.dispatch(W, OPERATOR, "op-queued", 1)
        with self.assertRaises(ValueError):
            self.sim.draft(W, OWNER, "bad-revision", CHANNEL, ACCOUNT, dependencies)
        self.sim.draft(W, OWNER, "fixed", CHANNEL, ACCOUNT, ["corrected-claim"])
        with self.assertRaises(PermissionError):
            self.sim.request_remedy(W, OPERATOR, "op-live", "withdraw", 1)
        for edition, action, revised in [
            ("live", "withdraw", None),
            ("also-live", "correct", "fixed"),
            ("future", "cancel", None),
        ]:
            operation = "op-" + edition
            self.sim.request_remedy(W, OWNER, operation, action, 1, replacement=revised)
            self.sim.submit_remedy(W, OWNER, operation, 1)

            def impact():
                return next(
                    row
                    for row in self.sim.trace(W, OWNER, "old-claim")
                    if row["edition"] == edition
                )

            self.assertEqual(impact()["confirmation"], "submitted")
            self.sim.reconcile(W, OWNER, operation)
            self.assertEqual(impact()["confirmation"], "confirmed")
            self.assertEqual(impact()["remedy"], action)

    def test_failed_job_late_bill_credit_shared_revenue_overhead(self):
        self.prepare()
        self.reserve(job=4, agent=1, retry=1, retries=1, estimate=3)
        self.sim.dispatch(W, OPERATOR, "op-one", 1)
        self.sim.provider_status(W, OWNER, "op-one", "failed")
        evidence = self.sim.reconcile(W, OWNER, "op-one")
        self.assertEqual(evidence["status"], "failed")
        with self.assertRaises(ValueError):
            self.sim.dispatch(W, OPERATOR, "op-one", 1)

        def record(event, kind, amount):
            return self.sim.record(W, OWNER, "op-one", event, kind, amount)

        first = record("initial", "charge", 2)
        self.assertEqual(first["reserved"], 4)
        self.assertIsNone(first["profit"])
        self.assertIsNone(first["revenue"])
        self.assertEqual(first["estimate"], 3)
        self.assertEqual(self.sim.settle(W, OWNER, "op-one")["available"], 8)
        record("late", "charge", 1)
        record("refund", "credit", 1)
        repeat = record("shared-id", "shared", 1)
        self.assertEqual(record("shared-id", "shared", 1), repeat)
        record("overhead-id", "overhead", 1)
        budget = record("earned", "revenue", 7)
        self.assertEqual((budget["actual"], budget["available"]), (3, 6))
        self.assertEqual((budget["contribution"], budget["profit"]), (4, 3))
        with self.assertRaises(ValueError):
            record("excessive", "charge", 2)
        with self.assertRaises(ValueError):
            record("shared-id", "shared", 3)
        self.assertEqual(self.sim.state(W)["budget"], budget)
