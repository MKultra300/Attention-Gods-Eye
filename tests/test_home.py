"""What the server tells the first screen of every day: who leads in each language, what repaired itself, where the second copy lies, and four short answers."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from attn.kernel.clock import DAY, HOUR
from attn.server import state
from attn.viral import board, lists
from tests.support import PASS, CoreCase
from tests.test_clip_server import Recordings
from tests.viral_support import ViralCase


class Care(CoreCase):
    def care(self) -> dict:
        return state.build(self.core, self.ws, None)["care"]

    def trouble(self, cause: str, by: str = "") -> None:
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, cause, "The source did not answer.")
        if by:
            with self.core.store.tx() as c:
                self.core.incidents.resolve(c, self.ws, cause, "It answers again.", by)

    def test_what_repaired_itself_in_the_last_day(self):
        self.assertEqual(self.care()["healed"], 0)
        self.trouble("provider:one", "system")
        self.trouble("provider:two", "system")
        self.trouble("provider:three", self.owner)  # a person closed this one
        self.trouble("provider:four")  # still open
        self.trouble("provider:one", "system")  # the same thing once more is still one thing
        self.assertEqual(self.care()["healed"], 2)
        self.clock.advance(DAY + HOUR)
        self.assertEqual(self.care()["healed"], 0)

    def test_a_copy_on_the_same_disk_is_not_a_second_copy(self):
        self.assertEqual(self.care()["copy"], "none")
        self.core.backup.protect(PASS, None, self.owner)
        self.assertEqual(self.care()["copy"], "same")
        far = Path(tempfile.mkdtemp(prefix="attn-far-", dir="/dev/shm" if Path("/dev/shm").is_dir() else None))
        self.addCleanup(shutil.rmtree, far, True)
        if os.stat(far).st_dev == os.stat(self.home).st_dev:
            self.skipTest("this computer has one disk only")
        self.core.backup.protect(PASS, far / "copy", self.owner)
        self.assertEqual(self.care()["copy"], "apart")

    def test_an_installation_from_before_learns_it_from_the_worker(self):
        self.core.backup.protect(PASS, None, self.owner)
        with self.core.store.tx() as c:
            c.execute("DELETE FROM meta WHERE k='backup_apart'")
        self.assertEqual(self.care()["copy"], "", "not known, so nothing is claimed")
        self.core.backup.flush(force=True)
        self.assertEqual(self.care()["copy"], "same")

    def test_the_page_never_asks_the_disk_itself(self):
        self.core.backup.protect(PASS, None, self.owner)
        real = os.stat
        with mock.patch.object(os, "stat", side_effect=lambda p, *a, **k: (_ for _ in ()).throw(OSError("the disk hangs")) if "backup" in str(p) else real(p, *a, **k)):
            self.assertEqual(self.care()["copy"], "same")


class Answers(Recordings):
    def said(self) -> dict:
        return self.web.get(f"{self.W}/state")[1]["home"]

    def test_finished_clips_wait_for_a_press(self):
        self.film()
        h = self.said()
        self.assertEqual((h["ships"]["title"], h["ships"]["text"], h["ships"]["n"]), ("2 clips wait for your press", "Nothing goes out by itself.", 0))
        self.assertEqual((h["decide"]["title"], h["decide"]["text"], h["decide"]["n"]), ("Only the finished clips", "Watch each one, then post it or skip it.", 1))

    def test_one_clip_is_said_as_one(self):
        self.film()
        self.do("clip.drop", {"id": self.clips()[0]["clips"][0]["edition"]})
        self.assertEqual(self.said()["ships"]["title"], "1 clip waits for your press")

    def test_something_more_urgent_than_a_post_is_named_first(self):
        self.film()
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "provider:gdelt", "The source did not answer three times in a row.")
        h = self.said()["decide"]
        self.assertEqual((h["n"], h["text"], h["note"]), (2, "The source did not answer three times in a row.", "1 more in the inbox."))
        self.assertNotIn("clip", h["title"])

    def test_with_nothing_there_nothing_is_asked(self):
        h = self.said()
        self.assertEqual((h["ships"]["title"], h["decide"]["title"]), ("Nothing is planned", "Nothing needs a decision"))


class World(ViralCase):
    """One clip for every language: the first one of its own list."""

    def world(self) -> list:
        return board.in_short(self.core, self.ws)["world"]

    def test_the_first_of_every_list(self):
        self.read()
        w = {x["for"]: x for x in self.world()}
        self.assertEqual(list(w), [la for la in ("en", "ko", "vi", "ja", "hi") if self.board("day", lang=la)["viral"]])
        self.assertTrue({"ko", "ja"} <= set(w))
        for la, x in w.items():
            self.assertEqual(x["id"], self.board("day", lang=la)["viral"][0]["id"], la)
            self.assertEqual(x["n"], 1)

    def test_youtube_keeps_its_own_order(self):
        self.key()
        self.read()
        yt = [x for x in self.world() if x["platform"] == "youtube"]
        self.assertTrue(yt)
        for x in yt:
            self.assertEqual(x["n"], json.loads(self.hot(id=x["id"])["place"])[f"day:{x['for']}"])

    def test_tragedies_do_not_lead(self):
        self.read()
        first = next(x for x in self.world() if x["for"] == "ko")
        with self.core.store.tx() as c:
            c.execute("UPDATE hot SET category='harm' WHERE id=?", (first["id"],))
        self.assertNotIn(first["id"], [x["id"] for x in self.world()])

    def test_only_films_that_nobody_used_yet_are_offered(self):
        self.read()
        a, b, *_ = board.in_short(self.core, self.ws)["free"]
        f = board.reclip(self.core, self.ws, self.owner, a["id"], sure=True)["film"]
        s = board.in_short(self.core, self.ws)
        self.assertEqual((s["free"][0]["id"], len(s["free"])), (b["id"], 3))
        self.assertNotIn(f, [x["film"] for x in s["free"]])

    def test_a_film_that_is_being_made_has_its_picture(self):
        self.read()
        a = next(x for x in board.in_short(self.core, self.ws)["free"] if x["picture"])
        f = board.reclip(self.core, self.ws, self.owner, a["id"], sure=True)["film"]
        self.assertEqual({x["id"]: x["hot"] for x in state.build(self.core, self.ws, None)["films"]}, {f: a["id"]})

    def test_old_numbers_are_not_kept_with_the_moments(self):
        self.read()
        state.remember(self.core)
        self.assertNotIn("viral", state.recall_moment(self.core, self.ws, self.clock.now() + HOUR))
        self.assertEqual(set(lists.WINDOWS), {"hour", "day", "week", "month"})
