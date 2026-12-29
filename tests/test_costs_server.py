"""The page Costs and its switch, through the buttons of the app: three positions, one press for Free, a password and a limit for everything that may cost money."""
from __future__ import annotations

import unittest

from tests.open_support import FORMS, MANY, PRICED, networks
from tests.support import PASS
from tests.test_server import Served
from tests.viral_support import recorded


class Costs(Served):
    def setUp(self) -> None:
        super().setUp()
        self.net, self.nets = recorded(self), networks(self)
        self.web = self.browser("owner")
        self.run_jobs("viral.hour")

    def get(self, page: str, web=None) -> dict:
        s, b, _ = (web or self.web).get(f"{self.W}/{page}")
        self.assertEqual(s, 200, b)
        return b

    def use(self, to: str, web=None, **form) -> tuple:
        return self.do("costs.choose", {"to": to, **({"limit": "10", "phrase": PASS} if to != "free" else {}), **form}, web or self.web)

    def test_the_page_shows_three_positions_and_what_each_costs(self):
        d = self.get("costs")
        self.assertEqual((d["how"], [d["modes"][k]["name"] for k in ("free", "paid", "both")], d["pace"], d["checked"]), ("free", ["Free", "Paid", "Both"], 3, "2026-12-29"))
        self.assertEqual((d["plans"]["free"]["month"], d["plans"]["best"], d["budget"]["limit"]), (0, "free", 0))
        self.assertEqual(self.get("costs?pace=9")["pace"], 9)
        self.assertEqual([self.web.get(f"{self.W}/costs?pace={x}")[0] for x in ("0", "51", "many")], [422, 422, 422])

    def test_free_is_one_press_and_the_others_ask_for_a_limit_and_the_password(self):
        f = self.get("form/costs.choose?to=free")
        self.assertEqual(([x["type"] for x in f["fields"]], f["passphrase"]), (["hidden"], False))
        f = self.get("form/costs.choose?to=both")
        self.assertEqual(([(x["name"], x["type"]) for x in f["fields"]], f["passphrase"]), ([("to", "hidden"), ("version", "hidden"), ("limit", "money"), ("phrase", "passphrase")], False))
        self.assertEqual(f["fields"][2]["value"], "18.00", "three clips a day on X at $0.20")
        self.assertIn("$0.20", f["fields"][2]["hint"])
        self.assertEqual(self.web.get(f"{self.W}/form/costs.choose?to=cheap")[0], 422)
        s, r, _ = self.use("both")
        self.assertEqual((s, r["said"]), (200, "Set to Both. The app itself may spend at most $10.00 a month."), r)
        self.assertEqual((self.get("costs")["how"], self.get("costs")["budget"]["limit"]), ("both", 10_000_000))
        self.assertEqual(self.get("form/costs.choose?to=paid")["fields"][2]["value"], "10.00", "the limit that stands already")
        s, r, _ = self.use("free")
        self.assertEqual((s, r["said"]), (200, "Set to Free. Nothing can cost money now."), r)

    def test_a_wrong_password_or_amount_changes_nothing(self):
        s, r, _ = self.use("both", phrase="not my password at all")
        self.assertEqual(s, 403, r)
        for bad in ("-5", "a lot", ""):
            s, r, _ = self.use("both", limit=bad)
            self.assertEqual((s, r["detail"]["field"]), (422, "limit"), r)
        self.assertEqual(self.get("costs")["how"], "free")

    def test_only_the_owner_turns_the_switch_and_everybody_sees_it(self):
        self.person("operator")
        w = self.browser("operator")
        self.again(w)
        for to in ("paid", "free"):
            self.assertEqual(self.use(to, w)[0], 403)
        self.assertEqual((self.get("costs", w)["how"], self.get("state", w)["costs"]), ("free", "free"))

    def test_home_says_that_nothing_can_cost_money(self):
        note = lambda: self.get("state")["home"]["change"]["note"]
        self.assertEqual(note(), "Set to Free: nothing can cost money.")
        self.use("both")
        self.assertEqual(note(), "Set to Both. The limit is 10.00 USD.")

    def test_the_list_of_networks_says_what_each_costs_and_what_free_keeps_shut(self):
        k = {x["key"]: x for x in self.get("post")["kinds"]}
        self.assertEqual((k["buffer"]["price"], k["telegram"]["price"], k["x"]["price"]), ("Three channels for nothing", "Free", "$0.20 for each post"))
        self.assertEqual((k["buffer"]["why"], k["service"]["why"], k["x"]["why"]), ("", "", "It costs money, and the app is set to Free."))
        self.use("both")
        self.assertEqual({x["key"]: x["why"] for x in self.get("post")["kinds"]}["x"], "")

    def test_x_is_connected_and_paid_by_the_post(self):
        self.use("both")
        f = self.get("form/line.connect?kind=x")
        self.assertEqual([(x["name"], x.get("value")) for x in f["fields"] if x["type"] == "money"], [("price", "0.20")])
        self.assertIn("$0.20", f["fields"][-1]["hint"])
        s, r, _ = self.do("line.connect", {"kind": "x", **PRICED["x"], "price": "0.20", "phrase": PASS}, self.web)
        self.assertEqual((s, r["said"]), (200, "X @daily_clips is connected. The next press on Share goes there too."), r)
        x = self.get("share")["clips"][0]
        self.assertEqual(self.do("share.out", {"id": x["id"], "to": [r["id"]]}, self.web)[0], 200)
        self.clock.advance(8000)
        self.run_jobs("share.send")
        self.assertEqual((len(self.nets.of("x")), self.get("costs")["budget"]["spent"]), (1, 210_000))
        line = self.get("post")["lines"][0]
        self.assertEqual((line["per_post"], line["asleep"]), (200_000, False))
        when = next(x for x in self.get(f"form/line.change?id={r['id']}")["fields"] if x["name"] == "when")
        self.assertIn(["hour", "Every hour, the best of the hour: about $144.00 a month"], [[o["value"], o["label"]] for o in when["options"]])
        self.use("free")
        self.assertEqual((self.get("post")["lines"][0]["why"], self.get("post")["lines"][0]["asleep"]), ("It costs money, and the app is set to Free.", True))

    def test_a_limit_with_half_a_cent_is_asked_again(self):
        for v in ("12.005", "12,50"):
            s, r, _ = self.do("costs.choose", {"to": "both", "limit": v, "phrase": PASS}, self.web)
            self.assertEqual((s, r["detail"]["field"], self.get("costs")["how"]), (422, "limit", "free"), v)

    def test_the_page_says_when_the_free_plan_ends(self):
        s, r, _ = self.do("share.to", {"to": "x", "on": True}, self.web)
        few, many = (self.get(f"costs?pace={n}") for n in (16, 17))
        self.assertEqual((few["buffer_day"], few["plans"]["free"]["small"], many["plans"]["free"]["small"]), (16, False, True))
        self.assertGreater(many["plans"]["free"]["presses"], many["plans"]["both"]["presses"])

    def test_the_form_says_how_often_buffer_can(self):
        at = lambda name, key: next(x for x in self.get(f"form/{name}")["fields"] if x["name"] == key)
        self.assertIn("every 3 hours on Buffer’s free plan, every hour on its paid plan", at("line.connect?kind=buffer", "alone")["label"])
        self.assertIn("every hour", at("line.connect?kind=telegram", "alone")["label"])
        s, r, _ = self.do("line.connect", {"kind": "buffer", **MANY["buffer"], "alone": True, "phrase": PASS}, self.web)
        self.assertEqual(s, 200, r)
        self.assertIn("every 3 hours", r["said"])
        o = {x["value"]: x["label"] for x in at(f"line.change?id={r['id']}", "when")["options"]}
        self.assertIn("only with Buffer’s paid plan", o["hour"])
        self.assertNotIn("only with", o["3h"])

    def test_one_key_of_buffer_serves_several_networks(self):
        s, r, _ = self.do("line.connect", {"kind": "buffer", **MANY["buffer"], "phrase": PASS}, self.web)
        self.assertEqual((s, r["said"]), (200, "X @daily_clips and Facebook Daily Clips are connected. The next press on Share goes there too."), r)
        x = self.get("share")["clips"][0]
        self.assertEqual([k["name"] for k in x["links"] if k.get("line")], ["X @daily_clips", "Facebook Daily Clips"])

    def test_what_a_service_costs_can_be_corrected_later(self):
        self.use("both")
        form = {"address": f"{self.nets.base}/hook/my-flow", "name": "My page on Facebook"}
        a = self.do("line.connect", {"kind": "service", **form, "month": "20", "phrase": PASS}, self.web)[1]["id"]
        self.assertEqual(self.get("costs")["lines"][0]["month"], 20_000_000)
        f = {x["name"]: x.get("value") for x in self.get(f"form/line.change?id={a}")["fields"]}
        self.assertEqual(f["month"], "20.00")
        s, r, _ = self.do("line.change", {"id": a, "when": "press", "langs": [], "month": "0", "phrase": PASS}, self.web)
        self.assertEqual(s, 200, r)
        self.use("free")
        self.assertEqual((self.get("costs")["lines"][0]["month"], self.get("post")["lines"][0]["asleep"]), (0, False))

    def test_in_paid_without_a_line_it_says_what_is_missing(self):
        s, r, _ = self.use("paid")
        self.assertEqual((s, r["said"]), (200, "Set to Paid. The app itself may spend at most $10.00 a month. No network is connected yet, so nothing goes out."), r)
        d = self.get("share")
        self.assertEqual((d["costs"], d["on"], d["clips"][0]["links"]), ("paid", [], []))
        s, r, _ = self.do("share.out", {"id": d["clips"][0]["id"], "to": ["x"], "open": True}, self.web)
        self.assertEqual((s, "set to Paid" in r["message"]), (422, True), r)

    def test_back_in_free_it_names_what_rests(self):
        self.use("both")
        self.do("line.connect", {"kind": "x", **PRICED["x"], "price": "0.20", "phrase": PASS}, self.web)
        self.do("line.connect", {"kind": "telegram", **FORMS["telegram"], "phrase": PASS}, self.web)
        self.assertEqual(self.use("free")[1]["said"], "Set to Free. Nothing can cost money now. X @daily_clips rests until you choose Paid or Both.")


del Served

if __name__ == "__main__":
    unittest.main()
