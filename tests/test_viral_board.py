"""The board: gathered every hour, one press to a finished clip, and nothing of strangers downloaded."""
from __future__ import annotations

import json
import threading
import time
import unittest
from unittest import mock

from attn import clips, install, work
from attn.data import assets, records, rights, sources
from attn.kernel.clock import DAY, HOUR, MINUTE
from attn.kernel.errors import AttnError, Conflict, Denied, Invalid
from attn.viral import board
from tests.support import PASS
from tests.viral_support import FILM, JPEG, NOW, Permanent, Transient, ViralCase, commons, file


class Gathering(ViralCase):
    def test_every_place_that_may_be_read_is_read(self):
        r = self.read()
        self.assertEqual({k: v["state"] for k, v in r["sources"].items()}, {"dailymotion": "ok", "commons": "ok", "nasa": "ok", "blender": "ok", "youtube_trends": "blocked"})
        self.assertEqual(r["state"], "ok", "a place that waits for a key is no fault")
        self.assertGreater(self.rows(), 40)
        a = self.hot("UFO")
        self.assertEqual((a["platform"], a["reuse"], a["creator"], json.loads(a["numbers"])["hour"]), ("dailymotion", "theirs", "YTN news", 1142))
        b = self.hot("Colpidium")
        self.assertEqual((b["reuse"], json.loads(b["licence"])["name"]), ("free", "CC BY-SA 4.0"))
        for k in ("dailymotion", "commons", "nasa", "blender"):
            s = sources.get(self.core.store.c, self.ws, k)
            self.assertEqual((s["last_ok_at"], sources.health(s, NOW)[0]), (NOW, "live"), k)
            self.assertEqual(self.core.store.val("SELECT count(*) FROM fetch WHERE source_id=? AND state='ok'", s["id"]), 1)

    def test_the_same_hour_twice_changes_nothing(self):
        self.read()
        n, ids = self.rows(), {r["id"] for r in self.core.store.all("SELECT id FROM hot")}
        self.read(force=True)
        self.assertEqual((self.rows(), {r["id"] for r in self.core.store.all("SELECT id FROM hot")}), (n, ids))

    def test_a_new_app_shows_the_most_watched_clip_after_the_first_answer(self):
        """Eleven questions take a dozen seconds. Nobody waits for the last one."""
        page, early = [], lambda: self.core.store.val("SELECT count(*) FROM event WHERE topic='viral' AND body LIKE '%first%'")

        def second(url):
            page.append([x["title"] for x in board.listing(self.core, self.ws)["viral"]])
            return file("dailymotion_ko")
        self.net.on(r"languages=en", file("dailymotion_all"))
        self.net.on(r"languages=ko", second)
        self.read()
        asked = [u for u in self.net.asked if "api.dailymotion.com" in u]
        self.assertIn("languages=en", asked[0], "the list with the most watched clips, not the one that is called trending")
        self.assertIn("languages=ko", asked[1])
        self.assertTrue(page[0], "the first answer is on the page while the second question is being asked")
        self.assertEqual(early(), 1)
        self.clock.advance(HOUR)
        self.read()
        self.assertEqual(early(), 1, "later the old list stands there until the whole new one is here")

    def test_a_new_app_whose_first_answer_fails_goes_on_with_the_next(self):
        self.net.on(r"languages=en", Transient("api.dailymotion.com answered 503."))
        r = self.read()
        self.assertEqual(r["sources"]["dailymotion"]["state"], "partial")
        self.assertGreater(len(board.listing(self.core, self.ws)["viral"]), 5)

    def test_a_fast_place_is_shown_while_a_slow_one_is_still_asked(self):
        asked, go = threading.Event(), threading.Event()

        def slow(url):
            asked.set()
            return b"" if go.wait(20) else b""
        self.net.on(r"mediarequests/top/", slow)
        seen = self.core.store.val("SELECT COALESCE(MAX(seq),0) FROM event")
        t = threading.Thread(target=self.read)
        t.start()
        try:
            self.assertTrue(asked.wait(10))
            until, b = time.monotonic() + 10, self.board("day")
            while time.monotonic() < until and (len({x["platform"] for x in b["free"]}) < 2 or not any(x["picture"] for x in b["viral"][:3])):
                time.sleep(.02)
                b = self.board("day")
            self.assertTrue(t.is_alive(), "the slow place is still being asked")
            self.assertGreater(len(b["viral"]), 3)
            self.assertEqual({x["platform"] for x in b["free"]}, {"nasa", "blender"})
            self.assertTrue(any(x["picture"] for x in b["viral"][:3]), "with their small pictures")
            self.assertGreater(self.core.store.val("SELECT count(*) FROM event WHERE seq>? AND topic='viral'", seen), 1, "open pages hear of each place")
        finally:
            go.set()
            t.join()

    def test_one_place_that_fails_does_not_stop_the_others(self):
        self.read()
        self.clock.advance(HOUR)
        self.net.on("dailymotion.com/videos", Transient("api.dailymotion.com answered 503."))
        self.clock.advance(3 * HOUR)
        r = self.read()
        self.assertEqual((r["sources"]["dailymotion"]["state"], r["sources"]["nasa"]["state"], r["state"]), ("failed", "ok", "partial"))
        self.assertIsNotNone(self.hot("UFO"), "what is known stays, with its age")
        p = next(x for x in self.board()["places"] if x["key"] == "dailymotion")
        self.assertNotEqual(p["health"], "live")
        self.assertIn("503", p["why"])

    def test_a_fault_in_our_own_reading_stays_inside_one_place(self):
        self.net.on("nasa.gov/recent.json", b'{"collection": {"items": [{"nothing": 1}]}}')
        r = self.read()
        self.assertEqual((r["sources"]["nasa"]["state"], r["sources"]["commons"]["state"]), ("failed", "ok"))

    def test_places_that_change_once_a_day_are_not_asked_every_hour(self):
        self.read()
        n = len(self.net.asked)
        self.clock.advance(HOUR)
        r = self.read()
        self.assertEqual({k: v["state"] for k, v in r["sources"].items() if v["state"] == "fresh"}, {"commons": "fresh", "nasa": "fresh", "blender": "fresh"})
        self.assertTrue(all("dailymotion" in u or "dmcdn" in u for u in self.net.asked[n:]), self.net.asked[n:])
        self.assertEqual(self.read(force=True)["sources"]["nasa"]["state"], "ok", "a person can ask at any time")

    def test_the_month_is_read_every_six_hours(self):
        full = lambda: sum(f"created_after={(self.core.clock.now() - 30 * DAY) // 1000}" in u for u in self.net.asked)
        self.read()
        self.assertEqual(full(), 5)
        for _ in range(5):
            self.clock.advance(HOUR)
            self.read()
            self.assertEqual(full(), 0)
        self.clock.advance(HOUR)
        self.read()
        self.assertEqual(full(), 5)

    def test_what_is_switched_off_or_withdrawn_is_not_asked(self):
        with self.core.store.tx() as c:
            sources.set_enabled(c, NOW, self.ws, "dailymotion", False, self.owner)
            c.execute("UPDATE right_ SET status='denied' WHERE subject='nasa' AND use='access'")
        r = self.read()
        self.assertEqual((r["sources"]["dailymotion"]["state"], r["sources"]["nasa"]["state"]), ("off", "blocked"))
        self.assertFalse([u for u in self.net.asked if "dailymotion" in u or "nasa" in u])

    def test_a_place_that_was_never_checked_is_not_asked(self):
        with self.core.store.tx() as c:
            c.execute("DELETE FROM right_ WHERE subject='blender'")
        self.assertEqual(self.read()["sources"]["blender"]["state"], "blocked")

    def test_the_hour_ends_in_the_record(self):
        s = self.core.store.one("SELECT * FROM schedule WHERE workspace_id=? AND kind='viral.hour'", self.ws)
        self.assertEqual(s["every_ms"], HOUR)
        self.clock.set((NOW // HOUR + 1) * HOUR + 6 * MINUTE)
        self.core.slots.tick()
        self.assertIn("done", self.jobs("viral.hour"))
        d = self.core.store.one("SELECT * FROM slot WHERE schedule_id=? ORDER BY slot_at DESC LIMIT 1", s["id"])
        self.assertEqual(d["state"], "ok")
        self.assertGreater(self.rows(), 40)

    def test_a_new_installation_reads_at_once(self):
        self.assertIn("done", self.jobs("viral.hour"))
        self.assertGreater(self.rows(), 40)

    def test_news_and_clips_are_read_by_different_hours(self):
        from attn.discover import hourly
        r = hourly.run(self.core, self.net, self.ws, NOW)
        self.assertFalse(set(r["sources"]) & {"dailymotion", "commons", "nasa", "blender"})

    def test_rows_nobody_names_any_more_leave(self):
        self.read()
        self.net.on("dailymotion.com/videos", b'{"list": []}')
        self.clock.advance(1 * DAY)
        self.read()
        self.assertIsNotNone(self.hot("UFO"))
        self.clock.advance(1 * DAY + HOUR)
        self.read()
        self.assertIsNone(self.hot("UFO"), "yesterday's clip of a stranger is of no use")
        self.assertIsNotNone(self.hot("Colpidium"), "what is still named stays")


    def causes(self) -> list[str]:
        sources.watch(self.core)
        return sorted(r["cause_key"] for r in self.core.store.all("SELECT cause_key FROM incident WHERE state<>'resolved'"))

    def test_no_internet_is_one_cause_not_four(self):
        self.read()
        self.assertEqual(self.causes(), [])
        self.net.on("", Transient("nobody did answer (gaierror)."))
        self.clock.advance(HOUR)
        self.read(force=True)
        self.assertEqual(self.causes(), ["internet"], "known at once, not when the first list is out of date")
        self.clock.advance(9 * HOUR)
        self.read(force=True)
        self.assertEqual(self.causes(), ["internet"], "the longer it lasts the more lists are old, and it is still one cause")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE resolved_at IS NULL"), 1)
        self.net.rules.pop(0)
        self.clock.advance(HOUR)
        self.read(force=True)
        self.assertEqual(self.causes(), [], "it closes by itself")

    def test_one_silent_place_is_named(self):
        self.read()
        self.net.on("nasa.gov", Transient("images-api.nasa.gov answered 503."))
        self.clock.advance(8 * HOUR)
        self.read(force=True)
        self.assertEqual(self.causes(), ["source:nasa"])


class YouTube(ViralCase):
    def test_without_a_key_it_says_what_to_do(self):
        self.read()
        p = next(x for x in self.board()["places"] if x["key"] == "youtube_trends")
        self.assertEqual((p["health"], p["needs"]), ("blocked", "key"))
        self.assertFalse([u for u in self.net.asked if "googleapis" in u])

    def test_with_a_key_its_own_order_is_shown(self):
        self.key()
        self.read()
        self.assertTrue(self.allowed("youtube_trends"))
        i = next(k for k, u in enumerate(self.net.asked) if "youtube/v3/search" in u)
        self.assertEqual(self.net.heads[i], {"X-goog-api-key": "AIza-test-key-0123456789"})
        self.assertFalse([u for u in self.net.asked if "AIza" in u], "a key never stands in an address")
        q = [x for x in self.board("hour", platform="youtube")["viral"]]
        self.assertEqual([x["title"] for x in q], ["Cat opens the fridge again", "This pass should not be possible & yet"])
        self.assertEqual([x["place"] for x in q], [1, 2])
        self.assertFalse(any("hour" in x["count"] for x in q), "nothing is computed from YouTube's numbers")
        self.assertIn("Creative Commons", q[1]["note"])

    def test_the_key_is_a_secret(self):
        self.key()
        self.assertFalse([r for t in ("source", "setting", "audit", "event") for r in self.core.store.all(f"SELECT * FROM {t}") if "AIza" in json.dumps([str(v) for v in dict(r).values()])])

    def test_a_list_that_was_not_read_this_hour_stays_as_it_was(self):
        self.key()
        self.read()
        first = json.loads(self.hot("fridge")["place"])
        self.assertEqual({k for k in first}, {"day:en", "day:ko", "day:vi", "day:ja", "day:hi", "hour:en", "week:en", "month:en"}, "the first time every tab gets something")
        self.clock.advance(HOUR)
        self.net.on("youtube/v3/search", b'{"items": []}')
        self.read()
        left = json.loads(self.hot("fridge")["place"])
        self.assertTrue(set(left) < set(first) or left == first)
        for _ in range(30):  # the list of the month is read once a day
            self.clock.advance(HOUR)
            self.read()
        self.assertEqual(json.loads(self.hot("fridge")["place"]), {}, "a clip that left every list has no place")
        self.assertEqual(self.board("hour", platform="youtube")["viral"], [])

    def test_a_refused_key_is_said_in_plain_words(self):
        self.key()
        self.net.on("youtube/v3/search", Permanent("www.googleapis.com answered 403.", status=403))
        r = self.read()
        self.assertEqual(r["sources"]["youtube_trends"]["state"], "failed")
        p = next(x for x in self.board()["places"] if x["key"] == "youtube_trends")
        self.assertIn("hundred searches", p["why"])

    def test_its_data_does_not_live_longer_than_allowed(self):
        self.key()
        self.read()
        self.assertLessEqual(self.hot("fridge")["delete_by"], NOW + 22 * DAY, "copies are kept a week, and thirty days are the end")

    def test_taking_the_key_away_ends_it(self):
        self.key()
        self.read()
        with self.core.store.tx() as c:
            sources.forget_key(self.core, c, self.ws, self.owner, "youtube_trends")
        self.assertFalse(self.core.vault.has_secret(self.ws, "source/youtube_trends"))
        self.assertIsNone(self.hot("fridge"), "what it gave goes with it")
        self.assertEqual(self.read()["sources"]["youtube_trends"]["state"], "blocked")


class Showing(ViralCase):
    def test_each_window_has_its_own_order(self):
        self.read()
        for w in ("hour", "day", "week", "month"):
            v = [x for x in self.board(w, platform="dailymotion")["viral"]]
            n = [x["count"][w] for x in v]
            self.assertEqual(n, sorted(n, reverse=True), w)
            self.assertTrue(all(n), "nobody watched it in this window: it is not on this list")
        self.assertEqual(self.board("hour")["viral"][0]["count"]["hour"], 1142)

    def test_the_platforms_take_turns_on_the_list(self):
        self.key()
        self.read()
        self.assertEqual([x["platform"] for x in self.board("hour")["viral"][:3]], ["youtube", "dailymotion", "youtube"])

    def test_the_choice_of_language_and_platform(self):
        self.read()
        self.assertEqual({x["lang"] for x in self.board("day", lang="ja")["viral"]}, {"ja"})
        self.assertEqual(self.board("day", platform="tiktok")["viral"], [])
        with self.assertRaises(Invalid):
            self.board("century")

    def test_free_clips_say_why_they_are_there(self):
        day = NOW // DAY * DAY - 2 * DAY
        with self.core.store.tx() as c:
            for k in range(1, 8):
                c.execute("INSERT INTO hot_day VALUES(?,?,?,?)", (self.ws, "commons", day - k * DAY, json.dumps({"ISS_Assembly.webm": 100, "Fireworks_in_summer.webm": 100_000})))
        self.read()
        f = {x["title"]: x for x in self.board()["free"]}
        self.assertRegex(f["ISS Assembly"]["why"], r"^Opened \d+(\.\d)? times as often as usual on Wikimedia Commons on 24 Dec$")
        self.assertRegex(f["Fireworks in summer"]["why"], r"^Opened [\d,]+ times on Wikimedia Commons on 24 Dec$")
        n = next(x for t, x in f.items() if t.startswith("Space Station Astronauts Record"))
        self.assertEqual(n["why"], "New from NASA, 23 Dec")
        self.assertTrue(any(x["why"] == "Among the films most watched at NASA" for x in f.values()))
        self.assertTrue(all(x["reuse"] in ("free", "check") for x in f.values()))
        self.assertEqual(len({x["platform"] for x in self.board()["free"][:3]}), 3, "places take turns here as well")

    def test_growth_is_never_overstated(self):
        """A film that was not among the thousand of the days before may have been opened two thousand times there, not zero times."""
        day = NOW // DAY * DAY - 2 * DAY
        with self.core.store.tx() as c:
            for k in range(1, 8):
                c.execute("INSERT INTO hot_day VALUES(?,?,?,?)", (self.ws, "commons", day - k * DAY, json.dumps({"Something.webm": 90_000, "The_last_one.webm": 2500})))
        self.read()
        f = {x["title"]: x for x in self.board()["free"]}
        self.assertEqual(f["Fireworks in summer"]["why"], "Opened at least 44 times as often as usual on Wikimedia Commons on 24 Dec")

    def test_tragedies_and_politics_are_left_out_unless_somebody_asks(self):
        self.read()
        self.assertFalse([x for x in self.board()["free"] if "Osama" in x["title"]])
        with self.core.store.tx() as c:
            c.execute("UPDATE hot SET category='other' WHERE platform='dailymotion'")
            c.execute("UPDATE hot SET category='politics' WHERE title LIKE '%UFO%'")
        self.assertFalse([x for x in self.board()["viral"] if "UFO" in x["title"]])
        for w in ("hour", "day", "week", "month"):
            n = self.board(w)["left_out"]
            self.assertGreaterEqual(n, 1, "and it says how many")
            self.assertEqual(len(self.board(w, calm=False)["viral"]) - len(self.board(w)["viral"]), n, "as many as the button brings back")
        a = self.board(calm=False)
        self.assertTrue([x for x in a["viral"] if "UFO" in x["title"]])
        self.assertTrue([x for x in a["free"] if "Osama" in x["title"]])
        self.assertEqual(a["left_out"], 0)

    def test_languages_nobody_works_with_here_are_no_leads(self):
        d = json.loads(file("dailymotion_all"))
        d["list"][0].update(title="Ce que le maire envisage pour le calendrier scolaire", language="en", views_last_day=9_999_999)
        self.net.on(r"api\.dailymotion\.com/videos\?.*sort=trending", json.dumps(d).encode())
        self.read()
        self.assertIsNone(self.hot("calendrier"))

    def test_places_that_cannot_be_read_are_named(self):
        self.read()
        p = {x["platform"]: x for x in self.board()["places"]}
        for k in ("tiktok", "instagram", "facebook"):
            self.assertEqual(p[k]["health"], "blocked")
            self.assertTrue(p[k]["open"].startswith("https://"), "its own page can be opened")
        self.assertEqual(p["dailymotion"]["health"], "live")

    def test_what_a_person_hides_stays_hidden(self):
        self.read()
        h = self.hot("UFO")
        with self.core.store.tx() as c:
            board.hide(self.core, c, self.ws, h["id"], self.owner)
        self.read(force=True)
        self.assertNotIn(h["id"], [x["id"] for x in self.board("hour")["viral"]])
        with self.core.store.tx() as c:
            board.hide(self.core, c, self.ws, h["id"], self.owner, False)
        self.assertIn(h["id"], [x["id"] for x in self.board("hour")["viral"]])

    def test_pictures_come_from_this_computer(self):
        self.net.on("CRrWI", b"<html>not a picture</html>")
        self.read()
        p = board.picture(self.core, self.ws, self.board("hour")["viral"][0]["id"])
        self.assertEqual((p.read_bytes(), board.kind(p)), (JPEG, "image/jpeg"))
        self.assertTrue(self.board("hour")["viral"][0]["picture"])
        n = sum(".jpg" in u or "dmcdn" in u for u in self.net.asked)
        self.clock.advance(HOUR)
        self.read()
        self.assertEqual(sum(".jpg" in u or "dmcdn" in u for u in self.net.asked), n, "a picture is fetched once")

    def test_what_is_no_picture_is_not_kept(self):
        self.net.on(r"dmcdn|\.jpg", b"<svg onload=alert(1)>")
        self.read()
        self.assertFalse(self.board("hour")["viral"][0]["picture"])
        self.assertFalse(list((self.core.home / "viral").glob("*")))

    def test_pictures_leave_with_their_rows(self):
        self.net.on(r"dmcdn", JPEG + b"dailymotion")
        self.read()
        n = len(list((self.core.home / "viral").glob("*")))
        self.net.on("dailymotion.com/videos", b'{"list": []}')
        self.clock.advance(9 * DAY)
        self.read()
        self.assertEqual(len(list((self.core.home / "viral").glob("*"))), n - 1)


class Clipping(ViralCase):
    def test_one_press_from_the_list_to_finished_clips(self):
        self.read()
        f = self.clip("Colpidium")
        self.assertEqual(self.film(f)["state"], "fetching")
        self.assertEqual(self.run_all()[-1], "done")
        x = self.film(f)
        self.assertEqual((x["state"], x["url"], x["title"]), ("ready", self.hot("Colpidium")["url"], "Деления инфузорий Colpidium"))
        self.assertEqual(clips.path(self.core, x).read_bytes(), FILM)
        a = self.core.store.one("SELECT * FROM asset WHERE id=?", x["asset_id"])
        self.assertEqual((a["origin"], a["creator"], a["licence"], a["licence_url"], a["attribution"], a["status"]), ("licensed", "Andrei Savitsky", "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/", "Andrei Savitsky, CC BY-SA 4.0", "cleared"))
        e = self.made(f)
        self.assertEqual({q["state"] for q in e}, {"review"})
        d = json.loads(e[0]["meta"])["description"]
        self.assertIn("Cut from “Деления инфузорий Colpidium” by Andrei Savitsky, CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/). Shortened, framed and captioned.", d)
        self.assertIn(x["url"], d)
        self.assertIn("This clip carries the same licence.", d)
        self.assertEqual(self.hot("Colpidium")["film_id"], f)
        self.assertFalse(list((self.core.home / "work").glob("fetch-*")))

    def test_a_film_stays_where_it_was_pressed(self):
        self.read()
        order = lambda: [x["title"] for x in board.listing(self.core, self.ws)["free"]]
        before = order()
        self.assertIn("Colpidium", before[0])
        self.clip("Colpidium")
        self.assertEqual(order(), before, "the progress shows where the finger was")
        self.clock.advance(DAY + HOUR)
        self.assertNotIn("Colpidium", order()[0], "a day later it makes room for a film that was not used yet")

    def test_the_board_follows_the_clip(self):
        self.read()
        f = self.clip("Colpidium")
        one = lambda: next(x for x in self.board()["free"] if "Colpidium" in x["title"])
        self.assertEqual((one()["film"], one()["film_state"], one()["clips"]), (f, "fetching", 0))
        self.run_all()
        self.assertEqual((one()["film_state"], one()["clips"]), ("ready", 2))

    def test_pressed_twice_is_one_film(self):
        self.read()
        a = self.clip("Colpidium")
        self.assertEqual(self.clip("Colpidium"), a)
        self.run_all()
        self.assertEqual(self.clip("Colpidium"), a)
        self.assertEqual((len(self.net.saved), self.core.store.val("SELECT count(*) FROM film")), (1, 1))

    def test_clips_of_strangers_are_never_downloaded(self):
        self.key()
        self.read()
        for w in ("UFO", "fridge", "This pass"):
            with self.assertRaises(Denied) as e:
                self.clip(w, sure=True)
            self.assertIn("maker", e.exception.message)
        self.assertEqual((self.net.saved, self.core.store.val("SELECT count(*) FROM film")), ([], 0))

    def test_where_somebody_else_is_named_a_person_looks_first(self):
        self.read()
        with self.assertRaises(Invalid) as e:
            self.clip("Dragon")
        self.assertEqual(e.exception.detail.get("field"), "sure")
        f = self.clip("Dragon", sure=True)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='viral.clip' AND body LIKE '%looked%'"), 1)
        self.run_all()
        self.assertEqual(self.film(f)["state"], "ready")

    def test_nasa_gives_the_file_that_loads_fastest(self):
        self.read()
        f = self.clip("Venus")
        self.run_all()
        self.assertTrue(self.net.saved[0].endswith("~large.mp4"), self.net.saved)
        d = json.loads(self.made(f)[0]["meta"])["description"]
        self.assertIn("NASA", d)
        self.assertIn("NASA does not endorse this channel.", d)
        self.assertNotIn("same licence", d)

    def test_a_right_that_was_taken_back_stops_it(self):
        self.read()
        with self.core.store.tx() as c:
            rights.set_right(c, NOW, self.ws, self.owner, kind="source", subject="commons", use="rendering", status="denied", conditions="Not any more.")
        with self.assertRaises(Denied):
            self.clip("Colpidium")

    def test_a_broken_line_goes_on_by_itself(self):
        self.read()
        f, n = self.clip("Colpidium"), []

        def broken(url, path):
            n.append(1)
            if len(n) == 1:
                path.write_bytes(FILM[:5000])
                return Transient("upload.wikimedia.org stopped in the middle of the film.", "source:commons")
            self.assertEqual(path.read_bytes(), FILM[:5000], "what was there is used")
            return FILM
        self.net.films["*"] = broken
        self.assertEqual(work.one(self.core, "t", ["clip.find"]), "queued")
        self.assertEqual(self.film(f)["state"], "fetching")
        self.clock.advance(5 * MINUTE)
        self.run_all()
        self.assertEqual(self.film(f)["state"], "ready")

    def test_a_disk_that_stumbles_is_tried_again(self):
        self.read()
        f, n = self.clip("Colpidium"), []

        def full(url, path):
            n.append(1)
            if len(n) == 1:
                raise OSError(28, "No space left on device")
            return FILM
        self.net.films["*"] = full
        self.assertEqual(work.one(self.core, "t", ["clip.find"]), "queued")
        self.assertEqual(self.film(f)["state"], "fetching", "one stumble is not the end")
        self.clock.advance(5 * MINUTE)
        self.run_all()
        self.assertEqual(self.film(f)["state"], "ready")

    def test_a_damaged_film_is_not_used(self):
        self.read()
        self.net.films["*"] = FILM + b"damage"
        f = self.clip("Colpidium")
        for _ in range(4):
            self.jobs("clip.find")
            self.clock.advance(HOUR)
        x = self.film(f)
        self.assertEqual(x["state"], "failed")
        self.assertIn("damaged", x["why"])
        self.assertFalse(list((self.core.home / "footage").glob("*")))

    def test_a_film_that_is_gone_says_so(self):
        self.read()
        self.net.films["*"] = None
        f = self.clip("Colpidium")
        self.assertEqual(self.jobs("clip.find"), ["done"])
        self.assertEqual((self.film(f)["state"], self.film(f)["why"]), ("failed", "This film is not offered any more. Choose another one."))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 0, "nothing is broken here")

    def test_the_second_best_file_is_taken_when_the_first_is_missing(self):
        self.read()
        self.net.films = {u: None for u in ("https://images-assets.nasa.gov/video/How%20Can%20I%20See%20the%20Northern%20Lights/How%20Can%20I%20See%20the%20Northern%20Lights~large.mp4",)}
        f = self.clip("Venus")
        self.run_all()
        self.assertEqual((self.film(f)["state"], len(self.net.saved)), ("ready", 2))

    def test_a_film_that_is_here_already_is_not_kept_twice(self):
        mine = self.take("same.webm", FILM)
        self.jobs()
        self.read()
        f = self.clip("Colpidium")
        self.run_all()
        self.assertEqual(self.hot("Colpidium")["film_id"], mine)
        self.assertIsNone(self.film(f))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM asset WHERE key=?", f"film.{f}"), 0)

    def test_a_full_disk_is_said_before_it_is_full(self):
        self.read()
        f = self.clip("Colpidium")
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=300 << 20)):
            self.jobs("clip.find")
        self.assertEqual(self.film(f)["state"], "failed")
        self.assertIn("space", self.film(f)["why"])
        self.assertEqual(self.net.saved, [])

    def test_somebody_changes_their_mind(self):
        self.read()
        f = self.clip("Colpidium")

        def drop(url, path):
            path.write_bytes(FILM[:9000])
            with self.core.store.tx() as c:
                clips.drop(self.core, c, self.ws, f, self.owner)
            return FILM
        self.net.films["*"] = drop
        self.jobs()
        self.assertEqual(self.film(f)["state"], "gone")
        self.assertFalse([p for d in ("footage", "work") for p in (self.core.home / d).glob("*") if p.is_file()])
        g = self.clip("Colpidium")
        self.net.films.clear()
        self.assertEqual(g, f, "the same line, fetched again")
        self.run_all()
        self.assertEqual(self.film(f)["state"], "ready")

    def test_after_thirty_days_it_is_fetched_again(self):
        self.read()
        f = self.clip("Colpidium")
        self.run_all()
        self.clock.advance(31 * DAY)
        clips.tend(self.core)
        self.assertEqual(self.film(f)["state"], "gone")
        with self.core.store.tx() as c:
            clips.again(self.core, c, self.ws, f, self.owner)
        self.assertEqual(self.film(f)["state"], "fetching")
        self.run_all()
        self.assertEqual((self.film(f)["state"], clips.path(self.core, self.film(f)).is_file()), ("ready", True))
        self.assertEqual(len(self.made(f)), 2, "the clips that were made are still the clips")


class Finding(ViralCase):
    def test_a_word_finds_free_films(self):
        self.net.on("generator=search", commons())
        r = board.find(self.core, self.net, self.ws, "  Aurora  ", self.owner)
        self.assertGreater(r["found"], 4)
        q = [u for u in self.net.asked if "search" in u]
        self.assertEqual(len(q), 2, "NASA and Wikimedia Commons")
        f = self.board(find="aurora")["found"]
        self.assertEqual(len(f), r["found"])
        self.assertEqual({x["platform"] for x in f[:2]}, {"nasa", "commons"})
        self.assertTrue(all(x["reuse"] in ("free", "check") for x in f))
        self.assertTrue(f[0]["picture"])

    def test_a_busy_library_is_named(self):
        self.net.on("generator=search", file("commons_busy"))
        r = board.find(self.core, self.net, self.ws, "volcano", self.owner)
        self.assertGreater(r["found"], 0)
        self.assertIn("Wikimedia Commons is busy", r["note"])

    def test_nothing_found_is_not_a_fault(self):
        self.net.on("generator=search", b'{"batchcomplete": true}')
        self.net.on("images-api.nasa.gov", b'{"collection": {"items": []}}')
        self.assertEqual(board.find(self.core, self.net, self.ws, "xyzzy", self.owner)["found"], 0)

    def test_words_are_cleaned_before_they_leave(self):
        self.net.on("generator=search", b"{}")
        board.find(self.core, self.net, self.ws, 'volcano" OR filetype:bitmap insource:/x/ \u202e', self.owner)
        q = next(u for u in self.net.asked if "generator=search" in u)
        self.assertIn("filetype%3Avideo+volcano+OR+filetype+bitmap+insource+x", q)
        with self.assertRaises(Invalid):
            board.find(self.core, self.net, self.ws, "  !! ", self.owner)


class Pasting(ViralCase):
    def test_the_newest_link_is_on_top(self):
        self.net.on("oembed", lambda url: {"author_name": "", "title": ""})
        ids = [board.add(self.core, self.net, self.ws, f"https://www.tiktok.com/@maker{i}/video/700000000000000000{i}", self.owner)["id"] for i in range(5)]
        self.assertEqual([x["id"] for x in self.board()["viral"]], ids[::-1], "also when several arrive in the same moment")

    def add(self, t: str) -> dict:
        return board.add(self.core, self.net, self.ws, t, self.owner)

    def test_a_tiktok_link_becomes_a_line_on_top(self):
        self.read()
        r = self.add("https://www.tiktok.com/@scout2015/video/6718335390845095173?is_from_webapp=1")
        x = self.board("hour")["viral"][0]
        self.assertEqual((x["id"], x["platform"], x["creator"], x["state"], x["reuse"]), (r["id"], "tiktok", "@scout2015", "added", "theirs"))
        self.assertEqual(x["title"], "Clip by @scout2015")
        self.assertEqual(self.net.saved, [])

    def test_a_youtube_link_brings_its_name(self):
        x = self.board("day")["viral"] or self.add("https://youtu.be/aqz-KE-bpKQ") and self.board("day")["viral"][0]
        self.assertEqual((x["title"], x["creator"]), ("Big Buck Bunny 60fps 4K - Official Blender Foundation Short Film", "Blender"))

    def test_an_unknown_page_is_not_opened(self):
        self.add("https://example.org/some/clip")
        self.assertEqual(self.net.asked, [])
        x = self.board("day")["viral"][0]
        self.assertEqual((x["title"], x["platform"]), ("example.org/some/clip", "web"))

    def test_instagram_and_facebook_are_not_asked_either(self):
        self.add("https://www.instagram.com/someone/reel/DAbc_12-x/")
        self.add("https://www.facebook.com/reel/1234567890")
        self.assertEqual(self.net.asked, [])
        self.assertEqual({x["title"] for x in self.board("day")["viral"]}, {"Clip by @someone", "Facebook clip 1234567890"})

    def test_a_link_to_a_free_library_can_be_cut_at_once(self):
        r = self.add("https://commons.wikimedia.org/wiki/File:Деления_инфузорий_Colpidium.webm")
        self.assertEqual((self.hot("Colpidium")["id"], self.hot("Colpidium")["reuse"]), (r["id"], "free"))
        self.net.on("images-api.nasa.gov/search", file("nasa_search"))
        r = self.add("https://images.nasa.gov/details/How%20Can%20I%20See%20the%20Northern%20Lights")
        self.assertEqual(self.core.store.one("SELECT platform,reuse FROM hot WHERE id=?", r["id"])["platform"], "nasa")

    def test_the_same_link_twice_is_one_line(self):
        a = self.add("https://youtu.be/aqz-KE-bpKQ")
        b = self.add("https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=3")
        self.assertEqual((a["id"], self.rows()), (b["id"], 1))
        with self.core.store.tx() as c:
            board.hide(self.core, c, self.ws, a["id"], self.owner)
        self.add("https://youtu.be/aqz-KE-bpKQ")
        self.assertEqual(len(self.board("day")["viral"]), 1, "added again, shown again")

    def test_what_is_no_link_is_said(self):
        with self.assertRaises(Invalid):
            self.add("javascript:alert(1)")

    def test_the_own_recording_belongs_to_its_line(self):
        r = self.add("https://www.tiktok.com/@scout2015/video/6718335390845095173")
        f = clips.take(self.core, self.ws, self.owner, self.file(), "surf.mp4", mine=True, credit="Scout", url=self.core.store.one("SELECT url FROM hot WHERE id=?", r["id"])["url"])["film"]
        with self.core.store.tx() as c:
            board.belongs(self.core, c, self.ws, r["id"], f, self.owner)
        x = self.board("day")["viral"][0]
        self.assertEqual((x["reuse"], x["film"]), ("yours", f))

    def test_pasted_lines_stay_three_weeks(self):
        self.add("https://www.tiktok.com/@scout2015/video/6718335390845095173")
        self.clock.advance(20 * DAY)
        self.read()
        self.assertIsNotNone(self.hot(platform="tiktok"))
        self.clock.advance(2 * DAY)
        self.read()
        self.assertIsNone(self.hot(platform="tiktok"))


class ByItself(ViralCase):
    alone = True

    def test_once_a_day_the_best_free_film_becomes_clips(self):
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 1)
        f = self.core.store.one("SELECT * FROM film")
        h = self.core.store.one("SELECT * FROM hot WHERE film_id=?", f["id"])
        self.assertEqual((h["reuse"], json.loads(h["licence"])["same"]), ("free", False), "never one that a person has to look at, never one that binds the clip")
        self.assertEqual(f["created_by"], self.core.auth.service(self.ws), "the record says that no person asked for it")
        self.run_all()
        self.assertEqual({e["state"] for e in self.made(f["id"])}, {"review"}, "a person decides what goes out")
        self.clock.advance(3 * HOUR)
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 1, "one a day")
        self.clock.advance(DAY)
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 2)

    def test_it_can_be_switched_off(self):
        with self.core.store.tx() as c:
            self.core.store.put_setting(c, self.ws, "viral", {"per_day": 0}, self.core.store.setting(self.ws, "viral", {})[1], self.owner)
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 0)

    def test_it_waits_while_enough_clips_wait_for_a_person(self):
        self.read()
        self.run_all()
        with self.core.store.tx() as c:
            e = c.execute("SELECT * FROM edition LIMIT 1").fetchone()
            for k in range(board.ENOUGH):
                c.execute("INSERT INTO edition(id,workspace_id,story_id,lang,revision,state,script,meta,digest,files,qc,voice,created_at,updated_at,version,trace_id) SELECT ?,workspace_id,story_id,lang,?,'review',script,meta,digest,files,qc,voice,?,?,1,trace_id FROM edition WHERE id=?",
                          (f"ed_x{k}", 100 + k, NOW, NOW, e["id"]))
        self.clock.advance(DAY)
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 1)

    def test_harm_and_politics_are_never_chosen_alone(self):
        self.read()
        for r in self.core.store.all("SELECT h.* FROM hot h WHERE film_id IS NOT NULL"):
            self.assertNotIn(r["category"], ("harm", "politics"))
        self.clock.advance(DAY)
        for k, chosen in (("harm", False), ("politics", False), ("science", True)):
            with self.core.store.tx() as c:
                c.execute("UPDATE hot SET category=?", (k,))
            self.assertEqual(board.auto(self.core, self.ws) is not None, chosen, k)

    def test_what_the_app_cannot_name_is_left_to_a_person(self):
        self.read()
        self.clock.advance(DAY)
        for k, chosen in (("other", False), ("culture", False), ("space", True)):
            with self.core.store.tx() as c:
                c.execute("UPDATE hot SET state='hidden' WHERE platform<>'commons'")
                c.execute("UPDATE hot SET category=?", (k,))
            self.assertEqual(board.auto(self.core, self.ws) is not None, chosen, k)

    def test_nothing_new_while_everything_is_stopped(self):
        self.core.stop.stop(f"ws:{self.ws}", self.owner, "test", "Stop", NOW)
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 1, "Stop ends publishing. Preparing goes on, like everywhere in this app.")


class TakingBack(ViralCase):
    def test_a_film_that_commons_deleted_is_not_used_any_more(self):
        self.read()
        f = self.clip("Colpidium")
        self.run_all()
        d = json.loads(commons())
        for p in d["query"]["pages"]:
            if "Colpidium" in p["title"]:
                p.pop("videoinfo")
                p["missing"] = True
        self.net.on("commons.wikimedia.org/w/api.php", json.dumps(d).encode())
        self.clock.advance(DAY + HOUR)
        self.read()
        a = self.core.store.one("SELECT * FROM asset WHERE key=?", f"film.{f}")
        self.assertEqual(a["status"], "blocked")
        self.assertIn("Wikimedia Commons", a["conditions"])
        self.assertEqual({(e["state"], e["files"]) for e in self.made(f)}, {("held", "{}")}, "frozen, and its video is deleted")
        self.assertFalse(clips.path(self.core, self.film(f)).is_file())

    def test_a_licence_that_is_not_open_any_more_counts_as_well(self):
        self.read()
        f = self.clip("Colpidium")
        self.run_all()
        self.net.on("commons.wikimedia.org/w/api.php", commons(**{"Деления инфузорий Colpidium.webm": {"License": {"value": ""}, "LicenseShortName": {"value": "Fair use"}}}))
        self.clock.advance(DAY + HOUR)
        self.read()
        self.assertEqual(self.core.store.one("SELECT status FROM asset WHERE key=?", f"film.{f}")["status"], "blocked")

    def test_an_answer_that_did_not_come_changes_nothing(self):
        self.read()
        f = self.clip("Colpidium")
        self.run_all()
        self.net.on("commons.wikimedia.org/w/api.php", Transient("commons.wikimedia.org answered 503."))
        self.clock.advance(DAY + HOUR)
        self.read()
        self.assertEqual(self.core.store.one("SELECT status FROM asset WHERE key=?", f"film.{f}")["status"], "cleared")

    def test_a_place_that_may_not_be_used_any_more_takes_everything_with_it(self):
        self.net.on(r"wikimedia\.org/.*\.jpg", JPEG + b"commons")
        self.read()
        small = board.picture(self.core, self.ws, self.hot("Colpidium")["id"])
        other = board.picture(self.core, self.ws, self.hot(platform="nasa")["id"])
        f = self.clip("Colpidium")
        self.run_all()
        records.revoke_source(self.core, self.ws, "commons", self.owner, "The owner said no.")
        self.assertIsNone(self.hot(platform="commons"))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM hot_day"), 0)
        self.assertEqual(self.core.store.one("SELECT status FROM asset WHERE key=?", f"film.{f}")["status"], "blocked")
        self.assertEqual({(e["state"], e["files"]) for e in self.made(f)}, {("held", "{}")}, "frozen, and its video is deleted")
        self.assertFalse(clips.path(self.core, self.film(f)).is_file())
        self.assertIsNotNone(self.hot(platform="nasa"), "other places are not touched")
        self.assertEqual((small.is_file(), other.is_file()), (False, True), "small pictures are copies as well")

    def test_another_workspace_sees_nothing_of_it(self):
        self.step_up()
        other = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second", "UTC")
        install.workspace(self.core, other)
        self.read()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM hot WHERE workspace_id=?", other), 0)
        with self.assertRaises(AttnError):
            board.reclip(self.core, other, self.owner, self.hot("Colpidium")["id"])


class OlderInstallations(ViralCase):
    def old(self) -> None:
        """What an installation looked like before the board existed."""
        with self.core.store.tx() as c:
            c.execute("DELETE FROM fetch")
            for k in ("dailymotion", "commons", "nasa", "blender"):
                c.execute("DELETE FROM source WHERE key=?", (k,))
                c.execute("DELETE FROM right_ WHERE subject=?", (k,))
            c.execute("UPDATE source SET name='YouTube charts',kind='topics',adapter='none' WHERE key='youtube_trends'")
            c.execute("DELETE FROM slot WHERE schedule_id IN(SELECT id FROM schedule WHERE kind='viral.hour')")
            c.execute("DELETE FROM schedule WHERE kind='viral.hour'")
            c.execute("DELETE FROM job_event WHERE job_id IN(SELECT id FROM job WHERE kind='viral.hour')")
            c.execute("DELETE FROM job WHERE kind='viral.hour'")
            c.execute("DELETE FROM meta WHERE k='catalogue'")

    def test_a_new_version_brings_its_new_places(self):
        self.old()
        with self.core.store.tx() as c:
            sources.set_enabled(c, NOW, self.ws, "gdelt", False, self.owner)
        self.assertEqual(install.renew(self.core), 1)
        s = {r["key"]: r for r in self.core.store.all("SELECT * FROM source WHERE workspace_id=?", self.ws)}
        self.assertTrue({"dailymotion", "commons", "nasa", "blender"} <= set(s))
        self.assertEqual((s["youtube_trends"]["kind"], s["youtube_trends"]["adapter"]), ("clips", "youtube"))
        self.assertEqual(s["gdelt"]["enabled"], 0, "what the owner switched off stays off")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM schedule WHERE workspace_id=? AND kind='viral.hour'", self.ws), 1)
        self.assertIn("done", self.jobs("viral.hour"))
        self.assertEqual(install.renew(self.core), 0, "once is enough")

    def test_not_while_a_copy_is_being_brought_back(self):
        from attn.kernel.backup import set_meta
        self.old()
        with self.core.store.tx() as c:
            set_meta(c, "mode", "recovering")
        self.assertEqual(install.renew(self.core), 0)

    def test_a_revoked_place_stays_revoked(self):
        records.revoke_source(self.core, self.ws, "gdelt", self.owner, "No.")
        with self.core.store.tx() as c:
            c.execute("DELETE FROM meta WHERE k='catalogue'")
        install.renew(self.core)
        s = sources.get(self.core.store.c, self.ws, "gdelt")
        self.assertEqual((s["status"], s["enabled"], self.allowed("gdelt")), ("revoked", 0, False))


class Asking(ViralCase):
    def test_a_question_for_the_maker_in_the_language_of_the_clip(self):
        self.read()
        t = board.request(self.core, self.ws, self.hot("UFO")["id"])
        self.assertEqual(t["lang"], "ko")
        self.assertIn("https://www.dailymotion.com/video/xc8baai", t["text"])
        self.assertRegex(t["text"], "[가-힣]")
        r = board.add(self.core, self.net, self.ws, "https://www.tiktok.com/@scout2015/video/6718335390845095173", self.owner)
        t = board.request(self.core, self.ws, r["id"])
        self.assertEqual(t["lang"], "en")
        self.assertIn("@scout2015", t["text"])

    def test_the_credit_can_be_read_before_the_clip_is_made(self):
        self.read()
        x = next(q for q in self.board()["free"] if "Colpidium" in q["title"])
        self.assertEqual((x["licence"], x["credit"]), ("CC BY-SA 4.0", "Andrei Savitsky, CC BY-SA 4.0"))
        self.assertIn("same licence", x["note"])


class Assets(ViralCase):
    def test_the_right_of_a_film_stands_in_the_list_of_rights(self):
        self.read()
        f = self.clip("Venus")
        a = assets.get(self.core.store.c, self.ws, f"film.{f}")
        self.assertEqual((a["origin"], a["licence"], a["needs_consent"]), ("public_domain", "Public domain", 0))
        self.assertIsNone(assets.problem(self.core.store.c, NOW, self.ws, a, "US"))

    def test_a_recording_of_the_board_keeps_its_page(self):
        self.read()
        f = self.clip("Colpidium")
        with self.assertRaises(Conflict):
            with self.core.store.tx() as c:
                clips.again(self.core, c, self.ws, f, self.owner)
        x = next(q for q in clips.listing(self.core, self.core.store.c, self.ws)["films"] if q["id"] == f)
        self.assertEqual((x["state"], x["url"]), ("fetching", self.hot("Colpidium")["url"]))


if __name__ == "__main__":
    unittest.main()
