"""The page Post and its buttons, over HTTP, the way the browser uses them."""
from __future__ import annotations

from urllib.parse import quote

from tests.clip_support import heard
from tests.test_clip_server import Recordings

FOUR = ["tiktok", "instagram", "youtube", "facebook"]


class Post(Recordings):
    def setUp(self) -> None:
        super().setUp()
        self.film()

    def page(self, web=None) -> dict:
        s, b, _ = (web or self.web).get(f"{self.W}/post")
        self.assertEqual(s, 200, b)
        return b

    def press(self, to: str, clip: dict | None = None, web=None, **k):
        p = self.page(web)
        x, n = clip or p["clips"][0], {n["platform"]: n["account"] for n in p["networks"]}
        return self.do("post.give", {"id": x["id"], "digest": x["digest"], "to": n[to], "every": list(n.values()), **k}, web)

    def test_four_networks_five_presses(self):
        """Post on TikTok; yes, next: Instagram; yes, next: YouTube; yes, next: Facebook; yes."""
        clip, last = self.page()["clips"][0], None
        for to in FOUR:
            s, r, _ = self.press(to, clip, **({"done": last} if last else {}))
            self.assertEqual(s, 200, r)
            self.assertEqual((r["name"], r["file"], r["text"]), ("Why does nobody talk about this.mp4", f"{self.W}/post/{r['op']}/video", clip["text"][to]))
            last = r["op"]
        s, r, _ = self.do("post.up", {"id": last})
        self.assertEqual((s, r["said"]), (200, "Done. It is up on TikTok, Instagram, YouTube and Facebook."))
        p = self.page()
        self.assertNotIn(clip["id"], [x["id"] for x in p["clips"]])
        self.assertEqual({(x["platform"], x["state"]) for x in p["posted"]}, {(k, "told") for k in FOUR})

    def test_the_film_comes_with_its_title_as_name_and_only_after_the_yes(self):
        clip = self.page()["clips"][0]
        s, r, _ = self.press("tiktok", clip)
        s, body, h = self.web.get(r["file"])
        self.assertEqual((s, body[4:8]), (200, b"ftyp"))
        self.assertEqual(h["Content-Disposition"], 'attachment; filename="Why does nobody talk about this.mp4"')
        other = next(x["op"] for k, x in self.page()["clips"][0]["ops"].items() if k == "facebook")
        s, b, _ = self.web.get(f"{self.W}/post/{other}/video")
        self.assertEqual((s, b["error"]), (409, "not_given"))
        self.assertEqual(self.web.get(f"{self.W}/post/op_nothing/video")[0], 404)

    def test_a_stop_after_the_press_still_counts(self):
        s, r, _ = self.press("tiktok")
        self.do("stop.all", {"reason": "wait"})
        s, b, _ = self.web.get(r["file"])
        self.assertEqual((s, b["error"], b["detail"]["reasons"][0]["code"]), (409, "gate", "stopped"))
        s, b, _ = self.press("instagram", done=r["op"])
        self.assertEqual((s, b["error"]), (409, "gate"))
        self.assertEqual(self.page()["clips"][0]["ops"]["tiktok"]["state"], "told", "what is up is written down, whatever comes next")

    def test_who_may_do_it(self):
        self.person("reviewer")
        self.person("readonly")
        s, r, _ = self.press("tiktok")
        for who in ("reviewer", "readonly"):
            w = self.browser(who)
            self.assertTrue(self.page(w)["networks"], who)
            self.assertEqual(self.press("instagram", web=w)[0], 403, who)
            self.assertEqual(w.get(r["file"])[0], 403, who)

    def test_mistakes_and_second_thoughts(self):
        s, r, _ = self.press("tiktok")
        self.assertEqual(self.do("post.up", {"id": r["op"]})[0], 200)
        s, b, _ = self.do("post.back", {"id": r["op"]})
        self.assertEqual((s, self.page()["clips"][0]["ops"]["tiktok"]["state"]), (200, "ready"))
        for k in ("instagram", "youtube", "facebook"):
            s, b, _ = self.do("post.leave", {"id": self.page()["clips"][0]["ops"][k]["op"]})
            self.assertEqual(s, 200, b)
        s, b, _ = self.do("post.up", {"id": r["op"]})
        self.assertEqual(b["said"], "Done. It is up on TikTok.")

    def test_skip_does_the_right_thing_at_every_moment(self):
        a, b = self.page()["clips"][:2]
        s, r, _ = self.do("post.skip", {"id": a["id"]})
        self.assertEqual((s, r["undo"]), (200, {"do": "clip.back", "args": {"id": a["id"]}}), r)
        self.assertEqual([x["id"] for x in self.page()["clips"]], [b["id"]])
        s, r, _ = self.press("tiktok", b)
        s, x, _ = self.do("post.skip", {"id": b["id"]})
        self.assertEqual((s, x["error"]), (409, "asked"), x)
        self.do("post.up", {"id": r["op"]})
        s, x, _ = self.do("post.skip", {"id": b["id"]})
        self.assertEqual((s, "undo" in x), (200, False), x)
        p = self.page()
        self.assertEqual((p["clips"], [y["platform"] for y in p["posted"]]), ([], ["tiktok"]))

    def test_a_chip_is_saved_the_moment_it_is_pressed(self):
        p = self.page()
        fb = next(n["account"] for n in p["networks"] if n["platform"] == "facebook")
        self.assertEqual(self.do("post.to", {"to": fb, "on": False, "id": p["clips"][0]["id"]})[0], 200)
        self.assertEqual([n["platform"] for n in self.page()["networks"] if n["on"]], FOUR[:3])
        self.person("readonly")
        self.assertEqual(self.do("post.to", {"to": fb, "on": True}, self.browser("readonly"))[0], 403)

    def test_a_language_the_owner_understands(self):
        self.cut.heard = heard("ko")
        self.film("seoul.mp4", b"another film " * 90)
        clip = next(x for x in self.page()["clips"] if x["lang"] == "ko")
        self.assertFalse(clip["reads"])
        s, b, _ = self.press("tiktok", clip)
        self.assertEqual((s, b["error"], b["detail"]), (403, "language", {"lang": "ko", "own": True}))
        s, b, _ = self.do("post.reads", {"lang": "ko"})
        self.assertEqual(s, 200, b)
        s, r, _ = self.press("tiktok", clip)
        self.assertEqual(s, 200, r)
        self.assertIn(quote("왜 아무도 이 이야기를 하지 않을까요.mp4"), self.web.get(r["file"])[2]["Content-Disposition"])

    def test_a_link_is_kept_only_when_it_belongs_to_that_network(self):
        s, r, _ = self.press("tiktok")
        self.do("post.up", {"id": r["op"]})
        for bad in ("https://www.youtube.com/watch?v=abc", "javascript:alert(1)", "https://tiktok.com.evil.example/x", "hello"):
            s, b, _ = self.do("post.link", {"id": r["op"], "link": bad})
            self.assertEqual((s, b["detail"]["field"]), (422, "link"), bad)
        s, b, _ = self.do("post.link", {"id": r["op"], "link": "https://www.tiktok.com/@me/video/7301"})
        self.assertEqual(s, 200, b)
        self.assertEqual(next(x["link"] for x in self.page()["posted"]), "https://www.tiktok.com/@me/video/7301")

    def test_the_delivery_page_says_who_said_it_and_what_is_missing(self):
        s, r, _ = self.press("tiktok")
        self.do("post.up", {"id": r["op"]})
        s, o, _ = self.web.get(f"{self.W}/op/{r['op']}")
        self.assertEqual((o["state"], o["missing"], o["proves"]), ("told", ["The platform’s own word that it is public"], "Only that a person said so."))

    def test_home_does_not_call_it_live_or_shipped_by_itself(self):
        self.press("tiktok")
        s, b, _ = self.web.get(f"{self.W}/state")
        self.assertEqual({(o["platform"], o["state"]) for o in b["ops"]}, {(k, "ready") for k in FOUR})
        self.assertEqual(b["home"]["ships"]["n"], 0)
        self.assertEqual(b["home"]["change"]["text"], "No audience numbers yet. Views stand in each network’s own app.")  # a clip that waits for a press has reached nobody


class Narrated(Recordings):
    """A film of our own with a computer voice: the eight points first, then the same way out."""

    def passed(self):
        self.refresh()
        self.run_jobs("edition.render")
        e = self.edition()
        self.pass_review(e)
        return e, {a["platform"]: a["id"] for a in self.web.get(f"{self.W}/destinations")[1]["accounts"] if a["adapter"] == "hand"}

    def test_the_yes_for_a_network_brings_it_to_the_page(self):
        e, acc = self.passed()
        s, f, _ = self.web.get(f"{self.W}/form/edition.approve?id={e['id']}")
        o = next(x for x in f["fields"][0]["options"] if x["value"] == acc["tiktok"])
        self.assertEqual((o["disabled"], o["label"], o["visibility"]), (False, "TikTok (you post it)", ["public"]))
        s, r, _ = self.do("edition.approve", {"id": e["id"], "digest": e["digest"], "account": acc["tiktok"], "visibility": "public"})
        self.assertEqual(s, 200, r)
        self.run_jobs("op.dispatch")
        x = next(x for x in self.web.get(f"{self.W}/post")[1]["clips"] if x["id"] == e["id"])
        o = x["ops"]["tiktok"]
        self.assertEqual(o["state"], "held", "what is public rests on terms the owner has accepted and pages somebody has opened, by hand as well")
        self.assertIn("computer", x["label"])
        box = [b for b in self.web.get(f"{self.W}/state")[1]["inbox"] if b["ref"] == o["op"]]
        self.assertEqual(len(box), 1, "and it says so in the inbox")

    def test_a_film_nobody_scored_is_not_given_out(self):
        self.refresh()
        self.run_jobs("edition.render")
        e = self.edition()
        acc = {a["platform"]: a["id"] for a in self.web.get(f"{self.W}/destinations")[1]["accounts"] if a["adapter"] == "hand"}
        s, b, _ = self.do("post.give", {"id": e["id"], "digest": e["digest"], "to": acc["tiktok"], "every": [acc["tiktok"]]})
        self.assertEqual((s, b["error"], b["detail"]), (409, "review", {"edition": e["id"]}))
