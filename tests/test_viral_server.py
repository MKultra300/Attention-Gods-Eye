"""The board the way the page uses it: one box, one press, small pictures from this computer, and no way around a stranger's right."""
from __future__ import annotations

import json
from unittest import mock

from attn.kernel.clock import HOUR
from attn.produce import studio
from attn.server import state
from tests.clip_support import Cutter
from tests.test_server import Served
from tests.viral_support import JPEG, recorded

RAW = {"Content-Type": "application/octet-stream"}
TIKTOK = "https://www.tiktok.com/@scout2015/video/6718335390845095173"
KEY = "AIza-a-key-of-the-owner-0123456789"


class Board(Served):
    def setUp(self) -> None:
        super().setUp()
        self.net = recorded(self)
        self.web = self.browser("owner")  # days have passed since the first sign-in
        p = mock.patch.object(studio, "worker", Cutter())
        p.start()
        self.addCleanup(p.stop)
        self.run_jobs("viral.hour")

    def board(self, ask: str = "", web=None) -> dict:
        s, b, _ = (web or self.web).get(f"{self.W}/viral{ask}")
        self.assertEqual(s, 200, b)
        return b

    def line(self, word: str) -> dict:
        r = self.core.store.one("SELECT * FROM hot WHERE workspace_id=? AND title LIKE ?", self.ws, f"%{word}%")
        self.assertIsNotNone(r, word)
        return r

    def test_the_page_has_what_is_viral_and_what_is_free(self):
        b = self.board()
        self.assertEqual(b["window"], "day")
        self.assertTrue(b["viral"] and b["free"] and b["places"])
        self.assertEqual({x["lang"] for x in self.board("?window=hour&lang=ko&platform=dailymotion")["viral"]}, {"ko"})
        self.assertGreaterEqual(self.board("?calm=0")["left_out"], 0)
        s, r, _ = self.web.get(f"{self.W}/viral?window=century")
        self.assertEqual((s, r["detail"].get("field")), (422, "window"))

    def test_small_pictures_come_from_this_computer(self):
        x = next(x for x in self.board()["viral"] if x["picture"])
        s, raw, h = self.web.get(f"{self.W}/viral/picture/{x['id']}")
        self.assertEqual((s, raw, h["Content-Type"]), (200, JPEG, "image/jpeg"))
        self.assertEqual(self.web.get(f"{self.W}/viral/picture/ht_nothing")[0], 404)
        self.assertEqual(self.browser().get(f"{self.W}/viral/picture/{x['id']}")[0], 403, "not without signing in")

    def test_one_press_makes_clips(self):
        i = self.line("Colpidium")["id"]
        s, f, _ = self.web.get(f"{self.W}/form/viral.clip?id={i}")
        self.assertEqual((s, f["fields"]), (200, []), "a free film needs no question")
        s, r, _ = self.do("viral.clip", {"id": i})
        self.assertEqual(s, 200, r)
        self.run_jobs("clip.find", "edition.render")
        x = next(x for x in self.board()["free"] if x["id"] == i)
        self.assertEqual((x["film"], x["film_state"], x["clips"], x["ready"]), (r["film"], "ready", 2, 2))

    def test_what_names_somebody_else_asks_first(self):
        i = self.line("Dragon")["id"]
        f = {x["name"]: x for x in self.web.get(f"{self.W}/form/viral.clip?id={i}")[1]["fields"]}
        self.assertEqual({k: v["type"] for k, v in f.items()}, {"why": "note", "page": "link", "sure": "bool"})
        self.assertTrue(f["page"]["value"].startswith("https://images.nasa.gov/"))
        s, r, _ = self.do("viral.clip", {"id": i})
        self.assertEqual((s, r["detail"].get("field")), (422, "sure"))
        self.assertEqual(self.do("viral.clip", {"id": i, "sure": True})[0], 200)

    def test_nobody_can_cut_a_strangers_clip_from_the_page(self):
        s, r, _ = self.do("viral.clip", {"id": self.line("UFO")["id"], "sure": True})
        self.assertEqual((s, r["error"]), (403, "theirs"))
        self.assertEqual(self.net.saved, [])

    def test_one_box_takes_a_link_or_a_subject(self):
        s, r, _ = self.do("viral.look", {"text": f"  {TIKTOK}?lang=en  "})
        self.assertEqual(s, 200, r)
        self.assertEqual(self.board()["viral"][0]["id"], r["added"])
        s, r, _ = self.do("viral.look", {"text": "Northern lights"})
        self.assertEqual((s, r["go"]), (200, "#/viral?find=Northern%20lights"), r)
        self.assertGreater(r["found"], 0)
        self.assertEqual(len(self.board("?find=Northern%20lights")["found"]), r["found"])
        s, r, _ = self.do("viral.look", {"text": " "})
        self.assertEqual((s, r["detail"].get("field")), (422, "text"))

    def test_a_hidden_clip_can_be_brought_back(self):
        i = self.line("UFO")["id"]
        s, r, _ = self.do("viral.hide", {"id": i})
        self.assertEqual(s, 200, r)
        self.assertNotIn(i, [x["id"] for x in self.board()["viral"]])
        self.assertEqual(self.do(r["undo"]["do"], r["undo"]["args"])[0], 200)
        self.assertIn(i, [x["id"] for x in self.board()["viral"]])

    def test_the_question_to_the_maker_is_ready(self):
        i = self.line("UFO")["id"]
        s, r, _ = self.web.get(f"{self.W}/viral/ask/{i}")
        self.assertEqual((s, r["lang"]), (200, "ko"))
        self.assertIn(self.line("UFO")["url"], r["text"])

    def test_the_file_of_a_clip_i_may_use(self):
        i = self.do("viral.look", {"text": TIKTOK})[1]["added"]
        up = self.web.post(f"{self.W}/film", raw=b"the original " * 300, headers=RAW)[1]["upload"]
        s, r, _ = self.do("film.add", {"upload": up, "name": "scout.mp4", "mine": True, "credit": "@scout2015", "hot": i})
        self.assertEqual(s, 200, r)
        x = self.board()["viral"][0]
        self.assertEqual((x["id"], x["reuse"], x["film"]), (i, "yours", r["film"]))
        self.assertEqual(self.core.store.val("SELECT url FROM film WHERE id=?", r["film"]), TIKTOK, "where it was seen stays written down")
        up = self.web.post(f"{self.W}/film", raw=b"another one " * 300, headers=RAW)[1]["upload"]
        self.assertEqual(self.do("film.add", {"upload": up, "name": "b.mp4", "mine": True, "hot": "ht_nothing"})[0], 404)

    def test_the_key_of_youtube(self):
        f = {x["name"]: x for x in self.web.get(f"{self.W}/form/source.key?key=youtube_trends")[1]["fields"]}
        self.assertEqual(f["value"]["type"], "secret")
        links = [x["value"] for x in f.values() if x["type"] == "link"]
        self.assertTrue({"https://www.youtube.com/t/terms", "https://policies.google.com/privacy"} <= set(links), links)
        s, r, _ = self.do("source.key", {"key": "youtube_trends", "value": KEY})
        self.assertEqual((s, r["error"]), (403, "step_up"))
        self.again()
        s, r, _ = self.do("source.key", {"key": "youtube_trends", "value": "too short"})
        self.assertEqual((s, r["detail"].get("field")), (422, "value"))
        s, r, _ = self.do("source.key", {"key": "youtube_trends", "value": KEY})
        self.assertEqual(s, 200, r)
        self.run_jobs("viral.hour")
        b = self.board()
        self.assertEqual({x["key"]: x["needs"] for x in b["places"]}["youtube_trends"], "")
        self.assertEqual(b["viral"][0]["platform"], "youtube")
        self.assertNotIn(KEY, json.dumps([b, self.web.get(f"{self.W}/sources")[1], [dict(r) for r in self.core.store.all("SELECT * FROM audit")]]))
        self.assertEqual(self.do("source.forget", {"key": "youtube_trends"})[0], 200)
        b = self.board()
        self.assertNotIn("youtube", {x["platform"] for x in b["viral"]})
        self.assertEqual({x["key"]: x["needs"] for x in b["places"]}["youtube_trends"], "key")

    def test_who_may_do_what(self):
        for role, may in (("operator", 200), ("reviewer", 403), ("readonly", 403)):
            self.person(role)
            w = self.browser(role)
            self.assertTrue(self.board(web=w)["free"])
            for name, body in (("viral.clip", {"id": self.line("Colpidium")["id"]}), ("viral.look", {"text": TIKTOK}), ("viral.auto", {"per_day": "1"}), ("viral.now", {}), ("viral.hide", {"id": self.line("Fireworks")["id"]})):
                self.assertEqual(self.do(name, body, w)[0], may, (role, name))
            self.assertEqual(self.do("source.key", {"key": "youtube_trends", "value": KEY}, w)[0], 403)

    def test_one_film_a_day_by_itself(self):
        self.assertEqual(self.board()["auto"], 0)
        self.assertEqual(self.do("viral.auto", {"per_day": "3"})[0], 200)
        self.assertEqual(self.board()["auto"], 3)
        self.assertEqual(self.do("viral.auto", {"per_day": "50"})[0], 422)

    def test_pressed_twice_the_lists_are_read_once(self):
        n = len(self.net.asked)
        a, b = self.do("viral.now")[1], self.do("viral.now")[1]
        self.assertEqual(a["job"][0], b["job"][0], "pressed twice is read once")
        self.run_jobs("viral.hour")
        self.assertGreater(len(self.net.asked), n + 8)

    def test_home_knows_the_best_of_both(self):
        v = self.web.get(f"{self.W}/state")[1]["viral"]
        self.assertEqual((len(v["viral"]), len(v["free"])), (3, 3))
        self.assertEqual(v["at"], self.clock.now())
        state.remember(self.core)
        self.assertNotIn("viral", state.recall_moment(self.core, self.ws, self.clock.now() + HOUR), "numbers of other people's pages are not kept longer than their pages allow")
