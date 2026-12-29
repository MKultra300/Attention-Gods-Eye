"""The loop of the app: the most viral clip, one press, out on every network with its maker's name and the way to my channel."""
from __future__ import annotations

import json
import unittest
from urllib.parse import parse_qs, unquote, urlsplit

from attn import install
from attn.kernel.clock import DAY
from attn.kernel.errors import Conflict, Invalid
from attn.viral import board, share
from tests.support import CoreCase
from tests.viral_support import ViralCase

ME = "https://www.youtube.com/@my-channel"
CLIP = {"id": "hot_1", "platform": "youtube", "platform_name": "YouTube", "external_id": "M7lc1UVf-VE", "url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "A cat opens the fridge & shares", "creator": "Cat Channel", "lang": "en", "category": "culture", "seconds": 41}


def of(links: list[dict], key: str) -> dict:
    return next(x for x in links if x["key"] == key)


class Words(unittest.TestCase):
    """What each network is given."""

    def test_every_network_gets_the_clip_its_maker_and_the_way_to_my_channel(self):
        links = share.links(CLIP, ME)
        self.assertEqual([x["name"] for x in links], ["X", "Facebook", "Threads", "YouTube", "WhatsApp", "Telegram", "Reddit", "Bluesky", "LinkedIn"])
        for key, host in (("x", "x.com"), ("facebook", "www.facebook.com"), ("threads", "www.threads.com"), ("youtube", "www.youtube.com"), ("whatsapp", "wa.me"), ("telegram", "t.me"), ("reddit", "www.reddit.com"), ("bluesky", "bsky.app"), ("linkedin", "www.linkedin.com")):
            self.assertEqual(urlsplit(of(links, key)["address"]).hostname, host)
            self.assertEqual(urlsplit(of(links, key)["address"]).scheme, "https")
        for key in ("x", "threads", "telegram"):
            q = parse_qs(urlsplit(of(links, key)["address"]).query)
            self.assertEqual(q["url"], [CLIP["url"]])
            self.assertEqual(q["text"], [f"A cat opens the fridge & shares\n\nBy Cat Channel\nMore like this every day: {ME}"])
        for key in ("whatsapp", "bluesky"):
            self.assertEqual(parse_qs(urlsplit(of(links, key)["address"]).query)["text"], [share.text(CLIP, ME)])
        self.assertEqual(share.text(CLIP, ME), f"A cat opens the fridge & shares\n{CLIP['url']}\n\nBy Cat Channel\nMore like this every day: {ME}")
        self.assertEqual(parse_qs(urlsplit(of(links, "reddit")["address"]).query), {"url": [CLIP["url"]], "title": [CLIP["title"]]})

    def test_where_a_network_takes_no_text_it_is_pasted(self):
        links = share.links(CLIP, ME)
        self.assertEqual([x["key"] for x in links if x["paste"]], ["facebook", "youtube", "linkedin"])
        self.assertEqual(parse_qs(urlsplit(of(links, "facebook")["address"]).query), {"u": [CLIP["url"]]})
        self.assertIn("Create post", of(share.links(CLIP, ""), "youtube")["how"])
        self.assertTrue(all(x["how"] for x in links if x["paste"]))

    def test_a_long_title_is_cut_and_a_link_never_is(self):
        for la, title in (("en", "Nobody expected this to happen on a quiet morning " * 9), ("ko", "아무도 예상하지 못한 일이 조용한 아침에 일어났습니다 " * 12), ("vi", "Không ai ngờ chuyện này xảy ra vào một buổi sáng yên tĩnh " * 9)):
            links = share.links({**CLIP, "title": title, "lang": la}, ME)
            q = parse_qs(urlsplit(of(links, "x")["address"]).query)
            self.assertLessEqual(share.weigh(q["text"][0] + " " + q["url"][0]), 280, la)
            self.assertGreater(share.weigh(q["text"][0] + " " + q["url"][0]), 230, la)
            self.assertTrue(q["text"][0].endswith(ME) and "…" in q["text"][0], la)
            sky = parse_qs(urlsplit(of(links, "bluesky")["address"]).query)["text"][0]
            self.assertLessEqual(len(sky), 300, la)
            self.assertIn(CLIP["url"], sky)
            self.assertTrue(sky.endswith(ME), la)

    def test_the_text_speaks_the_language_of_the_clip(self):
        for la, word in (("ko", "영상"), ("vi", "Mỗi ngày"), ("ja", "毎日"), ("hi", "रोज़"), ("", "More like this"), ("fr", "More like this")):
            self.assertIn(word, share.text({**CLIP, "lang": la}, ME), la)

    def test_a_clip_is_reposted_where_it_lives(self):
        tiktok = {**CLIP, "platform": "tiktok", "platform_name": "TikTok", "url": "https://www.tiktok.com/@cat/video/7300000000000000001", "external_id": "7300000000000000001"}
        first = share.links(tiktok, ME)[0]
        self.assertEqual((first["key"], first["name"], first["address"], first["paste"]), ("repost", "TikTok", tiktok["url"], False))
        self.assertIn("Repost", first["how"])
        self.assertEqual(share.links({**CLIP, "platform": "instagram", "platform_name": "Instagram", "url": "https://www.instagram.com/reel/Cabc123xyz/"}, ME)[0]["name"], "Instagram")
        self.assertNotIn("repost", [x["key"] for x in share.links(CLIP, ME)])

    def test_nothing_hidden_or_unnamed_goes_out(self):
        t = share.text({**CLIP, "title": "A cat\u200b\u202e opens\nthe fridge", "creator": ""}, "")
        self.assertEqual(t, f"A cat opens the fridge\n{CLIP['url']}")

    def test_the_player_is_the_one_of_the_network_itself(self):
        for p, i, url, host in (("youtube", "M7lc1UVf-VE", CLIP["url"], "www.youtube-nocookie.com"), ("dailymotion", "x9abc12", "https://www.dailymotion.com/video/x9abc12", "geo.dailymotion.com"), ("tiktok", "7300000000000000001", "https://www.tiktok.com/@cat/video/7300000000000000001", "www.tiktok.com"),
                                ("instagram", "Cabc123xyz", "https://www.instagram.com/reel/Cabc123xyz/", "www.instagram.com"), ("facebook", "1234567890", "https://www.facebook.com/reel/1234567890", "www.facebook.com")):
            src = share.player({**CLIP, "platform": p, "external_id": i, "url": url})
            self.assertEqual(urlsplit(src).hostname, host)
            self.assertIn(i, unquote(src))
            self.assertIn(f"https://{host}", share.FRAMES)
        self.assertEqual(share.player({**CLIP, "platform": "tiktok", "external_id": "ZMabc12", "url": "https://vm.tiktok.com/ZMabc12/"}), "", "a short link has no number to play")
        self.assertEqual(share.player({**CLIP, "platform": "web", "external_id": "example.org/x", "url": "https://example.org/x"}), "")

    def test_with_a_channel_on_youtube_its_own_text_box_opens(self):
        for me, want in (("https://www.youtube.com/@my-channel", "https://www.youtube.com/@my-channel/posts"), ("https://youtube.com/@my-channel/videos?x=1", "https://www.youtube.com/@my-channel/posts"),
                         ("https://www.youtube.com/channel/UCBR8-60-B28hp2BmDPdntcQ", "https://www.youtube.com/channel/UCBR8-60-B28hp2BmDPdntcQ/posts"), ("https://www.youtube.com/@한글", "https://www.youtube.com/@%ED%95%9C%EA%B8%80/posts"),
                         ("https://www.tiktok.com/@me", "https://www.youtube.com/"), ("", "https://www.youtube.com/")):
            k = next(k for k in share.links(CLIP, me) if k["key"] == "youtube")
            self.assertEqual((k["address"], k["paste"]), (want, True), me)
            self.assertIn("Create post" if want.endswith(".com/") else "at the top", k["how"])


class Loop(ViralCase):
    """From the list to the networks, and on to the next clip."""

    def setUp(self) -> None:
        super().setUp()
        self.read()

    def list(self, window: str = "day", **k) -> dict:
        return share.listing(self.core, self.ws, window, **k)

    def out(self, hid: str, *to) -> dict:
        with self.core.store.tx() as c:
            return share.out(self.core, c, self.ws, hid, list(to), self.owner)

    def skip(self, hid: str) -> None:
        with self.core.store.tx() as c:
            share.skip(self.core, c, self.ws, hid, self.owner)

    def test_the_most_viral_clip_comes_first_and_leaves_when_it_is_out(self):
        first = self.board()["viral"][0]
        d = self.list()
        self.assertEqual(d["clips"][0]["id"], first["id"])
        self.assertEqual([x["key"] for x in d["clips"][0]["links"] if x["key"] in d["on"]], ["x", "facebook", "threads", "youtube"])
        self.assertTrue(d["clips"][0]["player"] and d["clips"][0]["text"])
        self.out(first["id"], "x", "threads")
        d = self.list()
        self.assertNotIn(first["id"], [x["id"] for x in d["clips"]])
        self.assertEqual([(r["title"], r["to"]) for r in d["recent"]], [(first["title"], ["X", "Threads"])])
        self.assertEqual(d["today"], {"clips": 1, "shares": 2})
        self.out(first["id"], "facebook", "x")
        self.assertEqual(self.list()["recent"][0]["to"], ["X", "Threads", "Facebook"], "pressed twice it is written down once")
        for w in ("hour", "week", "month"):
            self.assertNotIn(first["url"], [x["url"] for x in self.list(w)["clips"]], w)

    def test_nothing_is_fetched_and_nothing_is_cut(self):
        for x in self.list()["clips"][:4]:
            self.out(x["id"], "x")
        self.assertEqual(self.net.saved, [])
        for t in ("film", "edition", "op"):
            self.assertEqual(self.core.store.val(f"SELECT count(*) FROM {t}"), 0, t)

    def test_a_wrong_press_is_taken_back(self):
        a = self.list()["clips"][0]
        self.out(a["id"], "x", "facebook")
        with self.core.store.tx() as c:
            share.undo(self.core, c, self.ws, a["id"], ["x", "facebook"], self.owner)
        d = self.list()
        self.assertEqual((d["clips"][0]["id"], d["recent"], d["today"]["shares"]), (a["id"], [], 0))
        self.assertEqual(self.core.store.val("SELECT yes FROM taste WHERE k='all'"), 0)

    def test_after_a_stop_nothing_is_handed_out(self):
        a = self.list()["clips"][0]
        self.core.stop.stop(f"ws:{self.ws}", self.owner, "test", "enough")
        with self.assertRaises(Conflict) as x:
            self.out(a["id"], "x")
        self.assertEqual((x.exception.code, self.core.store.val("SELECT count(*) FROM share")), ("stopped", 0))

    def test_only_a_place_that_was_offered_is_accepted(self):
        a = self.list()["clips"][0]
        self.assertRaises(Invalid, self.out, a["id"], "myspace")
        self.assertRaises(Invalid, self.out, a["id"], "repost")
        self.assertRaises(Invalid, self.out, a["id"])

    def test_a_skipped_clip_does_not_come_back_unless_i_say_so(self):
        a, b = (x["id"] for x in self.list()["clips"][:2])
        self.skip(a)
        self.assertEqual(self.list()["clips"][0]["id"], b)
        self.read(force=True)
        self.assertNotIn(a, [x["id"] for x in self.list()["clips"]])
        with self.core.store.tx() as c:
            share.back(self.core, c, self.ws, a, self.owner)
        self.assertEqual(self.list()["clips"][0]["id"], a)
        self.assertEqual(self.core.store.val("SELECT no FROM taste WHERE k='all'"), 0)

    def test_what_i_share_and_skip_moves_the_next_clips(self):
        rows = [{**CLIP, "id": f"h{i}", "url": f"https://www.youtube.com/watch?v=aaaaaaaaa{i:02d}", "lang": la, "category": about, "creator": f"m{i}"} for i, (la, about) in enumerate([("en", "sport")] * 6 + [("ko", "culture")] * 6)]
        now = self.clock.now()
        with self.core.store.tx() as c:
            for r in rows[:2]:
                share.learn(c, now, self.ws, r, False)
            for r in rows[6:8]:
                share.learn(c, now, self.ws, r, True)
            self.assertEqual([r["id"] for r in share.order(rows, share.leaning(c, now, self.ws))], [r["id"] for r in rows], "four choices say nothing yet")
            for r in rows[2:5]:
                share.learn(c, now, self.ws, r, False)
            for r in rows[8:11]:
                share.learn(c, now, self.ws, r, True)
            lean = share.leaning(c, now, self.ws)
            q = [r["id"] for r in share.order(rows, lean)]
            self.assertLess(q.index("h11"), q.index("h5"), "Korean culture was shared, English sport was skipped")
            self.assertLess(q.index("h0"), 12)
            self.assertIn("Korean", share.because(rows[11], lean))
            self.assertEqual(share.because(rows[5], lean), "", "it never says why something comes late, only why something comes early")
            later = share.leaning(c, now + 400 * DAY, self.ws)
        self.assertEqual(later, {}, "what was chosen a year ago counts for nothing")

    def test_learning_can_be_seen_forgotten_and_switched_off(self):
        now = self.clock.now()
        with self.core.store.tx() as c:
            for i in range(6):
                share.learn(c, now, self.ws, {**CLIP, "lang": "ko", "creator": f"k{i}"}, True)
                share.learn(c, now, self.ws, {**CLIP, "lang": "en", "category": "sport", "seconds": 600, "creator": f"e{i}"}, False)
        d = self.list()["learned"]
        self.assertEqual((d["on"], d["choices"]), (True, 12))
        self.assertIn("Korean", " ".join(d["more"]))
        self.assertIn("sport", " ".join(d["less"]))
        with self.core.store.tx() as c:
            share.learning(self.core, c, self.ws, False, self.owner)
        self.assertEqual(self.list()["learned"]["on"], False)
        self.assertEqual([x["id"] for x in self.list()["clips"]], [x["id"] for x in self.board()["viral"]][:len(self.list()["clips"])], "switched off, the lists keep their own order")
        with self.core.store.tx() as c:
            share.forget(self.core, c, self.ws, self.owner)
        self.assertEqual(self.list()["learned"]["choices"], 0)

    def test_names_of_clips_from_youtube_are_forgotten_after_four_weeks(self):
        self.key()
        self.read(force=True)
        yt = next(x for x in self.list()["clips"] if x["platform"] == "youtube")
        dm = next(x for x in self.list()["clips"] if x["platform"] == "dailymotion")
        self.out(yt["id"], "x")
        self.out(dm["id"], "x")
        self.clock.advance(29 * DAY)
        share.tend(self.core)
        r = {x["url"]: x for x in self.list()["recent"]}
        self.assertEqual((r[yt["url"]]["title"], r[dm["url"]]["title"]), ("A clip on YouTube", dm["title"]))

    def test_my_networks_are_remembered(self):
        with self.core.store.tx() as c:
            share.choose(self.core, c, self.ws, "telegram", True, self.owner)
        with self.core.store.tx() as c:
            share.choose(self.core, c, self.ws, "facebook", False, self.owner)
        self.assertEqual(self.list()["on"], ["x", "threads", "youtube", "telegram", "repost"])
        with self.core.store.tx() as c:
            self.assertRaises(Invalid, share.choose, self.core, c, self.ws, "myspace", True, self.owner)

    def test_my_channel_stands_under_every_share(self):
        def put(u):
            with self.core.store.tx() as c:
                return share.my_channel(self.core, c, self.ws, u, self.owner)
        self.assertEqual(self.list()["channel"], "")
        self.assertNotIn("More like this", self.list()["clips"][0]["text"])
        self.assertEqual(put(" youtube.com/@my-channel "), "https://youtube.com/@my-channel")
        d = self.list()
        self.assertEqual(d["channel"], "https://youtube.com/@my-channel")
        self.assertTrue(d["clips"][0]["text"].endswith("https://youtube.com/@my-channel"))
        for bad in ("my channel", "javascript:alert(1)", "https://youtube.com/", "http://127.0.0.1/x", "ftp://example.org/x", "https://user:pw@example.org/x"):
            self.assertRaises(Invalid, put, bad)
        self.assertEqual(put(""), "")

    def test_a_clip_that_somebody_added_can_be_shared_at_once(self):
        hid = board.add(self.core, self.net, self.ws, "https://www.tiktok.com/@cat/video/7300000000000000001", self.owner)["id"]
        a = self.list()["clips"][0]
        self.assertEqual((a["id"], a["links"][0]["key"], a["links"][0]["name"]), (hid, "repost", "TikTok"))
        self.out(hid, "repost", "x")
        self.assertEqual(self.list()["recent"][0]["to"], ["TikTok", "X"])


    def test_a_place_on_the_earth_brings_its_own_clips(self):
        d = self.list(lang="ko")
        self.assertGreater(len(d["clips"]), 1)
        self.assertEqual({x["lang"] for x in d["clips"]}, {"ko"})
        self.assertGreater(len(d["world"]), 2, "the other places stay in sight")
        self.assertEqual([x["for"] for x in d["world"]], [x["for"] for x in self.list()["world"]])

    def test_what_went_out_stays_in_the_book_when_the_lists_forget_the_clip(self):
        a = self.list()["clips"][0]
        self.out(a["id"], "x")
        self.assertTrue(self.list()["recent"][0]["there"])
        with self.core.store.tx() as c:
            c.execute("DELETE FROM hot WHERE id=?", (a["id"],))
        r = self.list()["recent"][0]
        self.assertEqual((r["title"], r["to"], r["there"]), (a["title"], ["X"], False), "nothing more can be done with it here")

    def test_a_clip_that_is_asked_for_stands_there_with_what_is_done(self):
        q = self.list()["clips"]
        self.out(q[3]["id"], "x")
        d = self.list(clip=q[3]["id"])
        self.assertEqual((d["clip"]["id"], d["clip"]["done"], d["clip"]["text"]), (q[3]["id"], ["x"], q[3]["text"]))
        self.assertNotIn(q[3]["id"], [x["id"] for x in d["clips"]], "it does not wait any more")
        self.assertEqual({tuple(x["done"]) for x in d["clips"]}, {()})
        self.assertIsNone(self.list()["clip"])
        self.assertIsNone(self.list(clip="hot_that_went_away")["clip"], "an old address brings the first clip and no error")


class Fresh(CoreCase):
    """What a new app does by itself."""

    def test_a_new_app_finds_clips_and_makes_no_films(self):
        install.workspace(self.core, self.ws)
        from attn import flow
        self.assertEqual(flow.read(self.core.store.c, self.ws)["stories_per_day"], 0)
        self.assertEqual(board.listing(self.core, self.ws)["auto"], 0)
        self.assertIn("viral.hour", [r[0] for r in self.core.store.all("SELECT kind FROM job")])
        self.assertEqual(json.loads(self.core.store.val("SELECT v FROM setting WHERE k='flow'"))["stories_per_day"], 0)


if __name__ == "__main__":
    unittest.main()
