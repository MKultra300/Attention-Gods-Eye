"""Switching off, updating or restarting must not wait for long work, and long work must not suffer from it: it stops at once, goes back in line and uses up no try."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from attn import work
from attn.change import box, rehearse
from attn.data.fetch import Fetcher
from attn.kernel import jobs
from attn.kernel.errors import Wait
from attn.produce import studio
from attn.viral import board
from gateway.keeper import alive
from tests.support import CoreCase
from tests.viral_support import ViralCase

ROOT = Path(__file__).resolve().parents[1]


def gone(pid: int, within: float) -> bool:
    end = time.monotonic() + within
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


class Leaving(CoreCase):
    def setUp(self) -> None:
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="attn-leave-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.addCleanup(jobs.OFF.clear)
        jobs.OFF.clear()

    def slow(self) -> None:
        """In place of the media program: one that starts another one, as ffmpeg is started, and takes a minute."""
        p = self.dir / "slow"
        p.write_text(f"#!/bin/sh\nsleep 60 &\necho $! > {self.dir}/child\necho $$ > {self.dir}/pid\nwait\n")
        p.chmod(0o755)
        q = mock.patch.object(studio, "python", lambda: str(p))
        q.start()
        self.addCleanup(q.stop)

    def job(self):
        return self.core.store.one("SELECT * FROM job WHERE key='k'")

    def begin(self) -> None:
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "data.purge", "k", {})

    def test_a_long_computation_stops_and_its_work_is_not_lost(self):
        self.slow()
        self.begin()
        with mock.patch.object(work, "handlers", lambda: {"data.purge": lambda core, job: studio.worker(["measure", "a", "b"], self.dir, 60)}):
            threading.Timer(0.6, jobs.OFF.set).start()
            t = time.monotonic()
            self.assertEqual(work.one(self.core, "t", ["data.purge"]), "waits")
            self.assertLess(time.monotonic() - t, 2.5)
        for f in ("pid", "child"):
            self.assertTrue(gone(int((self.dir / f).read_text()), 1), f"{f} still runs")
        j = self.job()
        self.assertEqual((j["state"], j["retries"], j["cause_key"]), ("queued", 0, "app:off"))
        self.assertLessEqual(j["not_before"], self.clock.now(), "it goes on as soon as the app is back")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 0, "nothing is wrong")
        jobs.OFF.clear()
        with mock.patch.object(work, "handlers", lambda: {"data.purge": lambda core, job: {}}):
            self.assertEqual(work.one(self.core, "t", ["data.purge"]), "done")

    def test_a_worker_that_is_asked_to_end_does(self):
        self.slow()
        self.begin()
        for s in (signal.SIGTERM, signal.SIGINT):
            self.addCleanup(signal.signal, s, signal.getsignal(s))
        with mock.patch.object(work, "handlers", lambda: {"data.purge": lambda core, job: studio.worker(["measure", "a", "b"], self.dir, 60)}):
            threading.Timer(0.6, os.kill, (os.getpid(), signal.SIGTERM)).start()
            t = time.monotonic()
            work.loop(self.core, "media", ["data.purge"], chores=False, every=0.05)
            self.assertLess(time.monotonic() - t, 2.5)
        self.assertEqual((self.job()["state"], self.job()["retries"]), ("queued", 0))

    def test_the_media_program_does_not_outlive_the_one_that_started_it(self):
        """A worker that is killed cannot stop anything any more. Its program would go on cutting a film that nobody waits for, beside the one that is started again."""
        pipe = self.dir / "plan.json"
        os.mkfifo(pipe)  # reading the plan takes for ever
        code = (f"import sys, threading\nsys.path.insert(0, {str(ROOT)!r})\nfrom pathlib import Path\nimport subprocess\nfrom attn.produce import studio\nreal = subprocess.Popen\n"
                "def popen(*a, **k):\n    p = real(*a, **k)\n    print(p.pid, flush=True)\n    return p\n"
                f"studio.subprocess.Popen = popen\nstudio.python = lambda: sys.executable\nstudio.worker(['inspect', {str(pipe)!r}, {str(self.dir / 'out')!r}], Path({str(self.dir)!r}), 60)\n")
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env={**os.environ, "ATTN_MODELS": str(self.dir)})
        pid = int(p.stdout.readline())
        time.sleep(0.5)
        self.assertTrue(alive(pid))
        p.kill()
        p.wait()
        p.stdout.close()
        self.assertTrue(gone(pid, 4), "it still runs")

    def test_waiting_for_a_server_ends_too(self):
        n = Fetcher()

        def busy(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 429, "", {"Retry-After": "30"}, None)
        n._open = busy
        threading.Timer(0.3, jobs.OFF.set).start()
        t = time.monotonic()
        with self.assertRaises(Wait) as e:
            n.get("https://a.example/x", ("a.example",), "s", patience=60)
        self.assertLess(time.monotonic() - t, 1.5)
        self.assertEqual(e.exception.cause, "app:off")
        with self.assertRaises(Wait):  # and nothing new is asked
            n._open = lambda *a, **k: self.fail("a request was sent")
            n.get("https://a.example/x", ("a.example",), "s")

    def test_a_film_on_its_way_stops_and_goes_on_later(self):
        class Slow:
            status, headers = 200, {"Content-Length": str(40 << 20)}
            __enter__ = lambda s: s
            __exit__ = lambda s, *a: None

            def read(s, n):
                time.sleep(0.05)
                return b"x" * 1000
        n = Fetcher()
        n._open = lambda *a, **k: Slow()
        threading.Timer(0.3, jobs.OFF.set).start()
        with self.assertRaises(Wait):
            n.save("https://a.example/x", ("a.example",), "s", self.dir / "film", 60 << 20)
        self.assertGreater((self.dir / "film").stat().st_size, 1000, "what is here already stays here")

    def test_a_rehearsal_and_added_code_stop_too(self):
        r = rehearse.Rehearsal.__new__(rehearse.Rehearsal)
        r.t0, r.alive, r.tests, r.work, r.home = time.monotonic(), lambda: True, [], self.dir, self.dir
        with mock.patch.object(rehearse.Rehearsal, "env", lambda s, p, **k: dict(os.environ)):
            threading.Timer(0.4, jobs.OFF.set).start()
            t = time.monotonic()
            with self.assertRaises(Wait):
                r.run(ROOT, "-c", "import time; time.sleep(30)")
            self.assertLess(time.monotonic() - t, 2.5)
        self.assertEqual(r.tests, [], "it is not judged")
        with self.assertRaises(Wait):
            box.call(self.dir, "x", {}, lambda n, a: None)


class Reading(ViralCase):
    def test_a_place_that_was_interrupted_has_not_failed(self):
        self.addCleanup(jobs.OFF.clear)

        def get(*a, **k):
            raise Wait("The app was switched off in the middle of this.", "app:off", seconds=0)
        with mock.patch.object(self.net, "get", get), self.assertRaises(Wait):
            board.collect(self.core, self.net, self.ws, self.clock.now(), force=True)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM fetch WHERE state='failed'"), 0)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM source WHERE status NOT IN('ok','unknown') AND last_ok_at IS NULL AND status_detail LIKE '%switched off%'"), 0)


if __name__ == "__main__":
    unittest.main()
