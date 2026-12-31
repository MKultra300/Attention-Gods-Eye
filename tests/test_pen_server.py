"""Picking who writes the first line, through the buttons of the app: one form the first time, one press after that, and the key never comes back out."""
from __future__ import annotations

import json
import unittest

from attn.deliver import ai
from attn.viral import costs
from tests.open_support import PRICED, networks
from tests.pen_support import KEYS, LINES, OPUS, SOL, minds
from tests.support import PASS
from tests.test_server import Served
from tests.viral_support import recorded


class Ai(Served):
    def setUp(self) -> None:
        super().setUp()
        self.net, self.nets, self.s = recorded(self), networks(self), minds(self)
        self.web = self.browser("owner")
        self.run_jobs("viral.hour")

    def get(self, page: str, web=None) -> dict:
        s, b, _ = (web or self.web).get(f"{self.W}/{page}")
        self.assertEqual(s, 200, b)
        return b

    def pick(self, to: str = OPUS, web=None, **form) -> tuple:
        return self.do("ai.choose", {"to": to, "key": KEYS[ai.model(to)["maker"]], "limit": "5", "phrase": PASS, **form}, web or self.web)

    def form(self, to: str) -> list[tuple]:
        f = self.get(f"form/ai.choose?to={to}")
        self.assertFalse(f["passphrase"], "the password is typed once, in the form itself")
        return [(x["name"], x["type"]) for x in f["fields"]]

    def test_the_form_asks_only_for_what_is_missing(self):
        first = self.get(f"form/ai.choose?to={OPUS}")["fields"]
        self.assertEqual([(x["name"], x["type"]) for x in first], [("to", "hidden"), ("steps", "note"), ("page", "link"), ("key", "secret"), ("version", "hidden"), ("limit", "money"), ("phrase", "passphrase")])
        self.assertEqual((first[2]["value"], first[5]["value"]), ("https://platform.claude.com/settings/keys", "5.00"))
        self.assertIn("About $0.70 for 100 clips", first[5]["hint"])
        self.assertIn("from Free to Both", first[5]["hint"])
        self.assertEqual(self.pick()[0], 200)
        self.assertEqual(self.form("claude-haiku-5-5"), [("to", "hidden")], "the same company: one press")
        self.assertEqual(self.form(SOL), [("to", "hidden"), ("steps", "note"), ("page", "link"), ("key", "secret"), ("phrase", "passphrase")], "a limit is there already")
        self.assertEqual(self.form("app"), [("to", "hidden")])
        self.assertEqual(self.web.get(f"{self.W}/form/ai.choose?to=gpt-3")[0], 422)

    def test_one_form_and_the_model_writes_what_goes_out(self):
        s, r, _ = self.pick()
        self.assertEqual((s, r["said"]), (200, "Claude Opus 5.6 writes the first line from now on. The app itself may spend at most $5.00 a month."), r)
        d = self.get("share")
        x = d["clips"][0]
        self.assertEqual((d["pen"], x["wish"], x["by"]), ({"id": OPUS, "name": "Claude Opus 5.6", "why": "", "can": True}, True, ""))
        s, r, _ = self.do("share.words", {"ids": [x["id"]]}, self.web)
        self.assertEqual((s, r["asked"]), (200, 1), r)
        self.run_jobs("share.words")
        y = self.get(f"share?clip={x['id']}")["clip"]
        self.assertEqual((y["by"], y["hook"] in LINES.values(), y["text"].startswith(y["hook"])), (OPUS, True, True))
        self.assertEqual(self.do("share.out", {"id": x["id"], "to": ["x"], "by": OPUS}, self.web)[0], 200)
        self.assertEqual(self.core.store.val("SELECT hook FROM share WHERE hot_id=?", x["id"]), y["hook"])

    def test_the_pages_that_the_computer_opens_carry_what_stood_on_the_screen(self):
        from unittest import mock

        from attn import browse
        self.pick()
        x = self.get("share")["clips"][0]
        self.do("share.words", {"ids": [x["id"]]}, self.web)
        self.run_jobs("share.words")
        y = self.get(f"share?clip={x['id']}")["clip"]
        for by, first in ((OPUS, y["hook"]), ("", y["title"])):
            with mock.patch.object(browse, "way", lambda: ["open"]), mock.patch.object(browse, "pages") as go:
                self.assertEqual(self.do("share.out", {"id": x["id"], "to": ["x"], "open": True, "by": by}, self.web)[0], 200)
            from urllib.parse import unquote
            self.assertIn(first[:20], unquote(go.call_args[0][0][0]), by)

    def test_the_title_instead_of_the_line(self):
        self.pick()
        x = self.get("share")["clips"][0]
        self.do("share.words", {"ids": [x["id"]]}, self.web)
        self.run_jobs("share.words")
        s, r, _ = self.do("share.plain", {"id": x["id"]}, self.web)
        self.assertEqual((s, r["said"]), (200, "The title stands there again."), r)
        y = self.get(f"share?clip={x['id']}")["clip"]
        self.assertEqual((y["by"], y["wish"], y["text"].startswith(y["title"])), ("", False, True))

    def test_the_owner_picks_and_whoever_may_share_lets_it_write(self):
        self.pick()
        self.person("operator")
        self.person("readonly")
        o, v = self.browser("operator"), self.browser("readonly")
        self.again(o)
        i = self.get("share")["clips"][0]["id"]
        self.assertEqual([self.pick(web=o)[0], self.do("ai.forget", {"maker": "claude"}, o)[0], self.do("share.words", {"ids": [i]}, v)[0], self.do("share.words", {"ids": [i]}, o)[0]], [403, 403, 403, 200])
        self.assertEqual(self.get("ai", v)["id"], OPUS, "everybody sees who writes")

    def test_the_key_never_comes_back_out(self):
        self.pick()
        self.pick(SOL)
        seen = json.dumps([self.get(p) for p in ("ai", "costs", "share", "state", "post", "money", f"form/ai.choose?to={OPUS}")])
        for k in KEYS.values():
            self.assertNotIn(k, seen)
            self.assertNotIn(k[-8:], seen)

    def test_a_key_is_deleted_with_one_press(self):
        self.pick()
        s, r, _ = self.do("ai.forget", {"maker": "claude"}, self.web)
        self.assertEqual((s, r["said"]), (200, "The key from Anthropic is deleted here. The app writes the first line itself."), r)
        self.assertEqual([(m["key"], m["have"]) for m in self.get("ai")["makers"]], [("claude", False), ("gpt", False)])

    def test_the_page_costs_reckons_with_the_model(self):
        self.assertEqual([self.get("costs")["plans"][k]["ai"] for k in ("free", "paid", "both")], [0, 0, 0])
        self.pick()
        d = self.get("costs?pace=10")
        self.assertEqual(([d["plans"][k]["ai"] for k in ("free", "paid", "both")], d["ai"]["name"]), ([0, 10 * 30 * 7_000, 10 * 30 * 7_000], "Claude Opus 5.6"))
        row, all = next(x for x in d["stack"] if "first line" in x["what"]), [m["hundred"] for k in self.get("ai")["makers"] for m in k["models"]]
        self.assertIn(f"{costs.usd(min(all))} to {costs.usd(max(all))} for 100 clips", row["paid"], "the sentence and the list say the same")

    def test_free_puts_the_model_to_rest_and_says_so(self):
        self.pick()
        s, r, _ = self.do("costs.choose", {"to": "free"}, self.web)
        self.assertEqual(r["said"], "Set to Free. Nothing can cost money now. Claude Opus 5.6 rests until you choose Paid or Both.")
        self.assertIn("set to Free", self.get("share")["pen"]["why"])
        self.assertEqual(self.do("share.words", {"ids": [self.get("share")["clips"][0]["id"]]}, self.web)[1]["asked"], 0)

    def test_the_form_says_what_wakes_up_with_the_switch(self):
        self.do("costs.choose", {"to": "both", "limit": "10", "phrase": PASS}, self.web)
        self.do("line.connect", {"kind": "x", **PRICED["x"], "price": "0.20", "phrase": PASS}, self.web)
        self.do("costs.choose", {"to": "free"}, self.web)
        hint = next(x for x in self.get(f"form/ai.choose?to={OPUS}")["fields"] if x["name"] == "limit")["hint"]
        self.assertIn("X @daily_clips wakes up with it", hint)

    def test_a_key_that_stopped_working_can_be_replaced_in_the_same_form(self):
        self.pick()
        self.s.faults.append((401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid"}}))
        self.do("share.words", {"ids": [self.get("share")["clips"][0]["id"]]}, self.web)
        self.run_jobs("share.words")
        self.assertIn(("key", "secret"), self.form(OPUS))


if __name__ == "__main__":
    unittest.main()
