"""Networks that the app serves by itself, through the buttons of the app: connect, one press, pause, change, disconnect."""
from __future__ import annotations

import unittest

from attn.viral import lines
from tests.open_support import BOT, FORMS, networks
from tests.support import PASS
from tests.test_server import Served
from tests.viral_support import recorded


class Lines(Served):
    def setUp(self) -> None:
        super().setUp()
        self.net, self.nets = recorded(self), networks(self)
        self.web = self.browser("owner")
        self.run_jobs("viral.hour")

    def run_jobs(self, *kinds, limit=200):
        self.clock.advance(lines.HOLD)  # the first seconds after a press belong to Undo
        return super().run_jobs(*kinds, limit=limit)

    def get(self, page: str, web=None) -> dict:
        s, b, _ = (web or self.web).get(f"{self.W}/{page}")
        self.assertEqual(s, 200, b)
        return b

    def connect(self, kind: str = "telegram", **form) -> tuple:
        return self.do("line.connect", {"kind": kind, **FORMS[kind], "phrase": PASS, **form}, self.web)

    def test_connected_in_the_app_one_press_serves_it(self):
        s, r, _ = self.connect()
        self.assertEqual((s, r["said"]), (200, "World Clips is connected. The next press on Share goes there too."), r)
        d = self.get("share")
        a, x = r["id"], d["clips"][0]
        self.assertIn(a, d["on"])
        self.assertEqual([k["name"] for k in x["links"] if k.get("line")], ["World Clips"])
        s, r, _ = self.do("share.out", {"id": x["id"], "to": [a, "x"]}, self.web)
        self.assertEqual((s, r["shared"], r["said"]), (200, [a, "x"], "On its way to World Clips. Open now: X."), r)
        self.run_jobs("share.send")
        self.assertEqual(self.nets.of("telegram")[0]["text"], x["text"])
        b = self.get("post")
        self.assertEqual((b["shared"][0]["to"], b["shared"][0]["posts"]), (["World Clips", "X"], [{"key": a, "name": "World Clips", "state": "sent", "said": "https://t.me/world_clips/1", "alone": False}]))
        s, r, _ = self.do("share.undo", {"id": x["id"], "to": [a, "x"]}, self.web)
        self.assertEqual((s, r["said"], r["stays"]), (200, "Taken back here. It stands on World Clips already: delete it there.", ["World Clips"]))
        self.assertEqual(self.get("post")["shared"][0]["keys"], [], "nothing is left here to take back")

    def test_home_counts_what_went_out_this_week(self):
        text = lambda: self.get("state")["home"]["change"]["text"]
        self.assertEqual(text(), "No audience numbers yet. Views stand in each network’s own app.")
        ids = [x["id"] for x in self.get("share")["clips"][:3]]
        self.do("share.out", {"id": ids[0], "to": ["x", "facebook"]}, self.web)
        self.assertEqual(text(), "1 clip went out this week, none the week before. Views stand in each network’s own app.")
        self.clock.advance(7 * 24 * 3600 * 1000 + 1000)
        self.web = self.browser("owner")
        for i in ids[1:]:
            self.do("share.out", {"id": i, "to": ["x"]}, self.web)
        self.assertEqual(text(), "2 clips went out this week, 1 the week before. Views stand in each network’s own app.")

    def test_with_nothing_but_own_lines_no_page_opens(self):
        a = self.connect()[1]["id"]
        s, r, _ = self.do("share.out", {"id": self.get("share")["clips"][0]["id"], "to": [a], "open": True}, self.web)
        self.assertEqual((s, r["said"], r["opened"]), (200, "On its way to World Clips.", False), r)

    def test_by_itself_from_the_first_hour(self):
        s, r, _ = self.connect(alone=True)
        self.assertEqual(s, 200, r)
        self.assertRegex(r["said"], "^World Clips is connected. The first clip is on its way: “.+”.$")
        self.run_jobs("share.send")
        self.assertEqual(len(self.nets.of("telegram")), 1)
        x = self.get("post")
        self.assertEqual((x["lines"][0]["when"], x["shared"][0]["posts"][0]["alone"]), ("hour", True))
        self.assertEqual([(q["label"], q["next"] > x["now"]) for q in self.get("share")["alone"]], [("World Clips", True)])
        self.assertGreater(len(self.get("share")["clips"]), 5)
        h = self.get("state")["home"]["ships"]
        self.assertEqual((h["title"], h["text"], h["at"], h["ids"]), ("The best clip of the hour", "To World Clips, by itself.", x["lines"][0]["next"], []))

    def test_the_form_says_what_to_do_there_and_who_signs(self):
        for kind in (*FORMS, "service"):
            f = self.get(f"form/line.connect?kind={kind}")
            self.assertEqual([x["type"] for x in f["fields"]][:2], ["hidden", "note"])
            self.assertEqual((f["fields"][-1]["name"], f["passphrase"]), ("phrase", False))
            self.assertTrue(all(len(x) > 20 for x in f["fields"][1]["value"]), kind)
            self.assertIn("90 days", f["fields"][-1]["hint"])
        self.assertEqual(self.web.get(f"{self.W}/form/line.connect?kind=fax")[0], 422)

    def test_what_is_wrong_stands_at_its_field(self):
        s, r, _ = self.connect(key="hello")
        self.assertEqual((s, r["detail"]["field"]), (422, "key"), r)
        s, r, _ = self.connect(phrase="not my password at all")
        self.assertEqual(s, 403, r)
        self.assertEqual(self.get("post")["lines"], [])

    def test_only_the_owner_connects_and_an_operator_may_use_it(self):
        a = self.connect()[1]["id"]
        self.person("operator")
        w = self.browser("operator")
        self.again(w)
        for name, body in (("line.connect", {"kind": "telegram", **FORMS["telegram"], "phrase": PASS}), ("line.change", {"id": a, "when": "hour", "langs": [], "phrase": PASS}), ("line.end", {"id": a})):
            self.assertEqual(self.do(name, body, w)[0], 403, name)
        self.assertEqual(self.do("share.out", {"id": self.get("share")["clips"][0]["id"], "to": [a]}, w)[0], 200)

    def test_it_is_paused_and_started_again_like_every_channel(self):
        a = self.connect()[1]["id"]
        st = self.get("state")
        self.assertEqual(([x["label"] for x in st["lines"]], st["stop"]["scopes"][f"ch:{a}"]["stopped"], a in [x["id"] for x in st["accounts"]]), (["World Clips"], False, False))
        x = self.get("share")["clips"][0]
        self.assertEqual(self.do("share.out", {"id": x["id"], "to": [a]}, self.web)[0], 200)
        s, r, _ = self.do("stop.channel", {"id": a}, self.web)
        self.assertEqual((s, r["in_flight"]), (200, []), r)
        self.run_jobs("share.send")
        self.assertEqual(self.nets.posts, [])
        s, r, _ = self.do("share.out", {"id": x["id"], "to": [a]}, self.web)
        self.assertEqual((s, "paused" in r["message"]), (409, True), r)
        self.again()
        self.assertEqual(self.do("resume", {"scope": f"ch:{a}", "epoch": self.get("state")["stop"]["scopes"][f"ch:{a}"]["epoch"]}, self.web)[0], 200)
        self.assertEqual(self.do("share.out", {"id": x["id"], "to": [a]}, self.web)[0], 200)

    def test_what_a_stop_cannot_call_back_is_named(self):
        a = self.connect("mastodon")[1]["id"]
        self.nets.faults.append(("after", "cut"))
        x = self.get("share")["clips"][0]
        self.do("share.out", {"id": x["id"], "to": [a]}, self.web)
        self.run_jobs("share.send")
        for name in ("stop.channel", "stop.all"):
            s, r, _ = self.do(name, {"id": a} if name == "stop.channel" else {}, self.web)
            self.assertEqual((s, [(q["title"], q["at"]) for q in r["in_flight"]]), (200, [(x["title"], "post")]), r)

    def test_how_often_is_changed_with_a_signature_and_disconnecting_needs_none(self):
        a = self.connect()[1]["id"]
        s, r, _ = self.do("line.change", {"id": a, "when": "6h", "langs": ["ko"], "phrase": PASS}, self.web)
        self.assertEqual((s, r["said"]), (200, "World Clips: Every 6 hours, the best of the day. The permission holds for 90 days."), r)
        self.assertEqual([(x["when"], x["langs"]) for x in self.get("post")["lines"]], [("6h", ["ko"])])
        self.assertEqual({x["name"]: x.get("value") for x in self.get(f"form/line.change?id={a}")["fields"] if x["name"] in ("when", "langs")}, {"when": "6h", "langs": ["ko"]})
        self.assertEqual(self.do("line.change", {"id": a, "when": "6h", "langs": ["ko"], "phrase": "somebody else"}, self.web)[0], 403)
        s, r, _ = self.do("line.end", {"id": a}, self.web)
        self.assertEqual((s, r["said"]), (200, "World Clips is disconnected. What is there stays there."), r)
        self.assertEqual((self.get("post")["lines"], a in self.get("share")["on"]), ([], False))

    def test_a_lost_answer_is_settled_by_somebody_who_has_looked(self):
        a = self.connect("discord")[1]["id"]
        for do, state, posts in (("share.there", "sent", 1), ("share.out", "sent", 3)):
            self.nets.faults.append(("after", "cut"))
            x = self.get("share")["clips"][0]
            self.do("share.out", {"id": x["id"], "to": [a]}, self.web)
            self.run_jobs("share.send")
            self.assertEqual(self.get("post")["shared"][0]["posts"][0]["state"], "unclear")
            self.assertEqual(self.do(do, {"id": x["id"], "to": a if do == "share.there" else [a]}, self.web)[0], 200)
            self.run_jobs("share.send")
            self.assertEqual((self.get("post")["shared"][0]["posts"][0]["state"], len(self.nets.posts)), (state, posts), do)
        self.assertEqual(self.do("share.there", {"id": x["id"], "to": a}, self.web)[0], 409)

    def test_no_answer_of_the_app_holds_a_key(self):
        a = self.connect()[1]["id"]
        for page in ("post", "share", "state", "destinations", "history", "settings", f"form/line.change?id={a}", "form/line.connect?kind=telegram"):
            self.assertNotIn(BOT, str(self.get(page)), page)

    def test_practice_offers_none(self):
        for page in ("post", "share"):
            self.assertEqual([k["key"] for k in self.get(page)["kinds"]], ["buffer", "telegram", "discord", "bluesky", "mastodon", "x", "service"], page)
        self.step_up()
        ws = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Try it", "UTC", practice=True)
        self.assertEqual([self.web.get(f"/api/w/{ws}/{page}")[1]["kinds"] for page in ("post", "share")], [[], []])


del Served
