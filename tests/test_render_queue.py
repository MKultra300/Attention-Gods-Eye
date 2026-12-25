"""Local preview queue boundaries. The rendering engine is substituted in unit tests."""

import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import render_queue as rq


@unittest.skipUnless(rq.fcntl, "POSIX lock required")
class QueueTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.q = rq.RenderQueue(self.base)
        self.enterContext(patch("render_queue.available", return_value=True))

    def test_identical_requests_one_worker_cancellation(self):
        started, release = Event(), Event()

        def block(job):
            started.set()
            release.wait(3)
            return b"test"

        with ThreadPoolExecutor(max_workers=3) as pool:
            states = list(pool.map(lambda _: self.q.queue("lab", "en"), range(3)))
            self.assertTrue(all(len(s["jobs"]) == 1 for s in states))
            with patch.object(self.q, "_render", side_effect=block):
                active = pool.submit(self.q.tick)
                self.assertTrue(started.wait(2))
                self.assertFalse(rq.RenderQueue(self.base).tick())
                self.q.revoke("lab")
                release.set()
                self.assertTrue(active.result(timeout=2))
        self.assertEqual(self.q.state("lab")["jobs"][0]["status"], "cancelled")
        with self.assertRaises(ValueError):
            self.q.get("lab", "en")
        with self.assertRaises(ValueError):
            self.q.queue("lab", "ko")

    def test_restart_digest_and_scope(self):
        self.q.queue("studio", "vi")
        with self.q.db() as db:
            db.execute("UPDATE jobs SET status='rendering', attempts=1")
        other = rq.RenderQueue(self.base)
        with patch.object(other, "_render", return_value=b"test"):
            self.assertTrue(other.tick())
            self.assertFalse(other.tick())
        self.assertEqual(other.state("studio")["jobs"][0]["attempts"], 2)
        with self.assertRaises(ValueError):
            self.q.get("lab", "vi")
        self.q.revoke("lab")
        self.assertEqual(self.q.get("studio", "vi"), b"test")
        with self.q.db() as db:
            db.execute("UPDATE jobs SET media=?", (b"changed",))
        with self.assertRaises(ValueError):
            self.q.get("studio", "vi")

    def test_timeout_retry_ceiling(self):
        with patch.object(self.q, "_render", side_effect=TimeoutError):
            for _ in range(7):
                self.q.queue("studio", "ja")
                self.q.tick()
        job = self.q.state("studio")["jobs"][0]
        self.assertEqual((job["attempts"], job["status"]), (4, "failed"))

    def test_missing_changed_and_unmapped(self):
        with self.assertRaises(ValueError):
            self.q.queue("studio", "../hi")
        with patch("render_queue.available", return_value=False):
            self.assertFalse(self.q.state("lab")["available"])
            self.assertFalse(self.q.tick())
            with self.assertRaises(ValueError):
                self.q.queue("lab", "hi")
        with patch("render_queue.RENDERER", "altered"), self.assertRaises(ValueError):
            self.q.queue("lab", "vi")
        self.q.queue("studio", "ko")
        with patch.dict(rq.PINS, ko="altered"):
            self.q.tick()
        self.assertEqual(self.q.state("studio")["jobs"][0]["status"], "failed")

    def test_worker_environment(self):
        self.q.queue("studio", "en")
        with (
            patch.dict(os.environ, ATTENTION_TEST_ONLY="never copy"),
            patch("render_queue.subprocess.Popen", side_effect=OSError) as proc,
        ):
            self.q.tick()
        kwargs = proc.call_args.kwargs
        self.assertNotIn("ATTENTION_TEST_ONLY", kwargs["env"])
        self.assertTrue(kwargs["close_fds"])
        self.assertIn("-I", proc.call_args.args[0])
        self.assertFalse(Path(kwargs["cwd"]).exists())
