"""The large parts for speech come after the installation, in the background. Work that needs one waits for it and loses nothing."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from unittest import mock

from attn import parts, work
from attn.kernel.errors import Wait
from attn.produce import studio
from attn.server import state
from tests.clip_support import ClipCase, heard
from tests.story_support import StoryCase
from tests.support import CoreCase
from tests.test_parts import Shelf

BODIES = {n: hashlib.sha256(n.encode()).digest() * 40_000 for n in parts.ORDER}


class Bringing(CoreCase):
    """A download server of our own instead of the real one, and small files with the names of the real parts."""

    def setUp(self) -> None:
        super().setUp()
        self.shelf, self.models = Shelf(), self.home / "models"
        self.addCleanup(self.shelf.server_close)
        self.addCleanup(self.shelf.shutdown)
        self.models.mkdir()
        self.list = {}
        for n, b in BODIES.items():
            self.shelf.files[f"/{n}.onnx"] = b
            self.list[n] = {"name": n, "folder": f"f-{n}", "url": self.shelf.url(f"/{n}.onnx"), "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest(), "files": {f"{n}.onnx": len(b)}}
        for p in (mock.patch.object(parts, "_list", lambda: self.list), mock.patch.dict(os.environ, {"ATTN_MODELS": str(self.models)}), mock.patch.object(parts.parts.shutil, "disk_usage", return_value=mock.Mock(free=1 << 40))):
            p.start()
            self.addCleanup(p.stop)
        self.slept = []

    def ask(self, *names: str) -> None:
        """Work that cannot go on without these."""
        with self.core.store.tx() as c:
            for n in names:
                i, _ = self.core.jobs.enqueue(c, self.ws, "clip.find", f"asks:{n}", {})
                c.execute("UPDATE job SET error_kind='wait',cause_key=? WHERE id=?", (f"parts:{n}", i))

    def bring(self, **k) -> parts.Bring:
        b = parts.Bring(self.core, threading.Event(), plain=True, **k)
        b.rest = lambda s: self.slept.append(s) or False
        return b

    def lay(self, *names: str) -> None:
        for n in names:
            (self.models / f"f-{n}").mkdir()
            (self.models / f"f-{n}" / f"{n}.onnx").write_bytes(BODIES[n])


class OnlyThen(Bringing):
    """Whoever only shares never needs 700 MB of speech parts, so they come when a video asks for them."""

    def test_nothing_is_fetched_before_work_needs_it(self):
        self.assertTrue(self.bring().round())
        self.assertEqual((self.shelf.seen, parts.lacks(*parts.ORDER)), ([], ["voices", "listen", "speak"]))
        s = parts.status(self.core)
        self.assertEqual((s["wanted"], s["bytes"]), ([], sum(map(len, BODIES.values()))), "the page can say that they are not here, and how large they are")

    def test_only_what_is_asked_for_comes(self):
        self.ask("speak")
        self.assertEqual((parts.status(self.core)["wanted"], parts.status(self.core)["bytes"]), (["speak"], len(BODIES["speak"])))
        self.assertTrue(self.bring().round())
        self.assertEqual(parts.lacks(*parts.ORDER), ["voices", "listen"])
        self.ask("voices")
        self.assertEqual(parts.status(self.core)["wanted"], ["voices", "listen"], "a film with a voice in it needs both, one right after the other")
        self.assertTrue(self.bring().round())
        self.assertEqual(parts.lacks(*parts.ORDER), [])

    def test_work_that_looks_again_at_this_moment_still_asks(self):
        self.ask("speak")
        self.core.jobs.lease("w", ["clip.find"], 60)
        self.assertEqual(self.core.store.val("SELECT state FROM job WHERE key='asks:speak'"), "leased")
        self.assertEqual(parts.status(self.core)["wanted"], ["speak"])

    def test_work_that_asks_is_seen_within_seconds(self):
        n, b = [], self.bring()
        b.rest = lambda s: n.append(s) or len(n) > 3
        b.run()
        self.assertLessEqual(max(n), 5.0)


class Bring(Bringing):
    def setUp(self) -> None:
        super().setUp()
        self.ask(*parts.ORDER)

    def test_what_is_missing_comes_in_the_order_it_is_needed(self):
        self.assertEqual(parts.lacks(*parts.ORDER), ["voices", "listen", "speak"])
        self.assertTrue(self.bring().round())
        self.assertEqual(parts.lacks(*parts.ORDER), [])
        self.assertEqual((self.models / "f-listen" / "listen.onnx").read_bytes(), BODIES["listen"])
        self.assertEqual([p.name for p in self.models.iterdir() if p.name.startswith(".get")], [], "the packed files do not stay")
        self.assertEqual(len(self.shelf.seen), 3)
        self.assertTrue(self.bring().round())
        self.assertEqual(len(self.shelf.seen), 3, "what is here is not fetched again")

    def test_a_part_that_got_lost_or_cut_short_comes_again(self):
        self.lay(*parts.ORDER)
        (self.models / "f-listen" / "listen.onnx").write_bytes(b"cut short")
        self.assertEqual(parts.lacks(*parts.ORDER), ["listen"])
        self.bring().round()
        self.assertEqual((self.models / "f-listen" / "listen.onnx").read_bytes(), BODIES["listen"])

    def test_the_page_hears_how_far_it_is(self):
        self.assertEqual(parts.status(self.core)["gone"], ["voices", "listen", "speak"])
        said, b = [], self.bring()
        tell = b.tell
        b.tell = lambda **k: said.append(tell(**k) or parts.status(self.core))
        b.round()
        dones = [s["done"] for s in said if s]
        self.assertEqual(dones, sorted(dones))
        self.assertGreater(len({round(d, 1) for d in dones}), 5)
        self.assertIsNone(parts.status(self.core), "nothing to say once everything is here")
        self.assertIsNone(state.build(self.core, self.ws, None)["parts"])
        self.assertLess(self.core.store.val("SELECT count(*) FROM event WHERE topic='parts'"), 130, "a hundred steps, not one for every piece")

    def test_no_line_is_said_once_and_an_incident_when_it_lasts(self):
        self.shelf.status, b = 503, self.bring()
        self.assertFalse(b.round())
        s = parts.status(self.core)
        self.assertIn("503", s["why"])
        q = lambda: self.core.store.all("SELECT * FROM incident WHERE cause_key='parts' AND state<>'resolved'")
        self.assertEqual(q(), [], "one bad minute is not yet a matter for a person")
        b.round()
        self.assertEqual(len(q()), 1)
        b.round()
        self.assertEqual(len(q()), 1)
        self.assertIn("by itself", json.loads(q()[0]["detail"])["message"])
        self.shelf.status = 0
        self.assertTrue(b.round())
        self.assertEqual(q(), [], "closed without anybody's help")

    def test_a_file_that_differs_from_the_list_is_said_at_once(self):
        self.shelf.files["/voices.onnx"] = bytes(len(BODIES["voices"]))
        self.assertFalse(self.bring().round())
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE cause_key='parts'"), 1)
        self.assertEqual(parts.lacks("voices"), ["voices"])
        self.assertEqual(parts.lacks("listen", "speak"), [], "one bad part does not keep the others away")

    def test_switching_off_stops_it_and_the_next_start_goes_on(self):
        b = self.bring()
        self.shelf.files["/voices.onnx"] = BODIES["voices"]
        told = []

        def tell(**k):
            told.append(k)
            if len(told) == 4:
                b.stop.set()
        b.tell = tell
        b.round()
        self.assertNotEqual(parts.lacks(*parts.ORDER), [])
        n = sum(p.stat().st_size for p in self.models.glob(".get-*"))
        self.assertGreater(n, 0, "what has arrived stays")
        self.assertTrue(self.bring().round())
        self.assertTrue(any(r and r.startswith("bytes=") for r in self.shelf.seen))

    def test_two_at_once_do_not_get_in_each_others_way(self):
        import fcntl
        with open(self.models / ".lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertFalse(self.bring().round())
            self.assertEqual(self.shelf.seen, [])
        self.assertTrue(self.bring().round())

    def test_it_never_gives_up_and_never_hurries(self):
        self.shelf.status, n, b = 503, [], self.bring()
        b.rest = lambda s: n.append(s) or len(n) > 140
        b.run()
        big = [s for s in n if isinstance(s, float)]  # the short rests on the way are whole numbers
        self.assertEqual(big[:5], [10.0, 30.0, 60.0, 120.0, 300.0])
        self.assertEqual(set(big[5:]), {600.0})

    def test_only_where_the_app_was_told_a_folder(self):
        with mock.patch.dict(os.environ):
            del os.environ["ATTN_MODELS"]
            self.assertIsNone(parts.status(self.core))
        began = []
        with mock.patch.object(parts, "Bring", side_effect=lambda core, stop: began.append(1) or mock.Mock()):
            stop = threading.Event()
            for lane, want in (("data", 0), ("delivery", 0), ("media", 1), ("all", 2)):
                work.bring(self.core, lane, stop)
                self.assertEqual(len(began), want, lane)
            with mock.patch.dict(os.environ):
                del os.environ["ATTN_MODELS"]
                work.bring(self.core, "all", stop)
            self.assertEqual(len(began), 2)


class Waiting(ClipCase):
    """The queue itself, and a recording with speech in it."""

    def setUp(self) -> None:
        super().setUp()
        self.gone = ["listen"]
        p = mock.patch.object(parts, "lacks", lambda *n, at=None: [x for x in n if x in self.gone])
        p.start()
        self.addCleanup(p.stop)
        self.find = self.cut.__call__

    def job(self, fid: str):
        return self.core.store.one("SELECT * FROM job WHERE kind='clip.find' AND key LIKE '%'||?||'%'", fid)

    def deaf(self) -> None:
        """The real worker finds speech and cannot listen."""
        real = self.cut

        def worker(args, *a, **k):
            r = real(args, *a, **k)
            return {"ok": True, "needs": "listen"} if args[0] == "find" and "listen" in self.gone else r
        p = mock.patch.object(studio, "worker", worker)
        p.start()
        self.addCleanup(p.stop)

    def test_a_film_with_speech_waits_and_loses_no_try(self):
        self.deaf()
        f = self.take()
        self.assertEqual(self.jobs("clip.find"), ["waits"])
        j, x = self.job(f), self.film(f)
        self.assertEqual((j["state"], j["retries"], j["cause_key"]), ("queued", 0, "parts:listen"))
        self.assertGreater(j["not_before"], self.clock.now())
        self.assertEqual((x["state"], x["step"]), ("listening", "Waiting for the part that listens"))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 0, "waiting is no fault")
        n = len(self.cut.runs)
        for _ in range(8):
            self.clock.advance(61_000)
            self.assertEqual(self.jobs("clip.find"), ["waits"])
        self.assertEqual(len(self.cut.runs), n, "the file is not searched again as long as the part is missing")
        self.assertEqual(self.job(f)["retries"], 0)
        self.gone = []
        with self.core.store.tx() as c:
            self.assertEqual(self.core.jobs.wake(c, "parts:listen"), 1)
        self.jobs()
        self.assertEqual(self.film(f)["state"], "ready")
        self.assertEqual(len(self.made(f)), 2)

    def test_a_film_without_words_goes_ahead(self):
        self.deaf()
        a = self.take("talk.mp4")
        self.jobs("clip.find")
        with mock.patch.object(studio, "worker", self.cut):
            self.cut.heard = heard("", 1)
            b = self.take("waves.mp4")
            self.jobs()
        self.assertEqual((self.film(a)["state"], self.film(b)["state"]), ("listening", "ready"))
        self.assertEqual([e["state"] for e in self.made(b)], ["review"])

    def test_the_history_of_a_job_does_not_grow_while_it_waits(self):
        self.deaf()
        f = self.take()
        for _ in range(30):
            self.jobs("clip.find")
            self.clock.advance(61_000)
        self.assertLessEqual(self.core.store.val("SELECT count(*) FROM job_event WHERE job_id=?", self.job(f)["id"]), 4)

    def test_which_step_needs_which_part(self):
        self.addCleanup(mock.patch.stopall)
        real = parts.need
        seen = []
        with mock.patch.object(parts, "need", lambda *n: seen.append(n) or real(*n)):
            for args, gone, want in ((["find"], ["voices"], "voices"), (["render"], ["speak"], "speak"), (["render"], ["listen"], "listen")):
                self.gone = gone
                with self.assertRaises(Wait) as e:
                    studio_worker(args + ["a", "b"], Path("."), 5)
                self.assertEqual(e.exception.cause, f"parts:{want}")
                self.assertIn(parts.WORDS[want], e.exception.message)


studio_worker = studio.worker


class Narrated(StoryCase):
    def test_a_narrated_film_goes_back_in_line(self):
        self.languages("en")
        real, gone = studio.worker, ["speak"]

        def worker(args, *a, **k):
            if args[0] == "render" and gone:
                raise Wait("Waiting for the part that speaks.", "parts:speak")
            return real(args, *a, **k)
        with mock.patch.object(studio, "worker", worker):
            self.refresh()
            q = lambda: self.core.store.one("SELECT * FROM edition ORDER BY created_at DESC LIMIT 1")
            while q()["state"] == "queued" and work.one(self.core, "t", ["edition.render"]) != "waits":
                pass
            self.assertEqual(q()["state"], "queued")
            self.assertEqual(self.core.store.val("SELECT retries FROM job WHERE kind='edition.render' LIMIT 1"), 0)
            gone.clear()
            self.clock.advance(61_000)
            self.run_jobs("edition.render")
        self.assertEqual(q()["state"], "review")


del time
