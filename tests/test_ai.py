"""The doors to Anthropic and OpenAI: every model is asked the way its company wants it, only what is needed leaves this computer, and every failure says what happened."""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import unittest
from unittest import mock

from attn.deliver import ai
from attn.kernel.errors import Invalid
from tests.pen_support import KEYS, LINE, minds

SAID, ROLE = "<title>The keeper scored from his own goal</title>", "You write the first line of a post."
BOTH = ("claude-opus-5-6", "gpt-6.2-sol")


class Models(unittest.TestCase):
    """The list that somebody picks from."""

    def test_all_models_of_both_companies_stand_on_the_list_once_with_a_price(self):
        m = ai.book()["models"]
        self.assertEqual({k: sum(x["maker"] == k for x in m) for k in ("claude", "gpt")}, {"claude": 15, "gpt": 20})
        self.assertEqual(len({x["id"] for x in m}), len({x["name"] for x in m}), "no name twice")
        for x in m:
            self.assertTrue(0 < x["in"] < x["out"], x["id"])
        self.assertEqual([x["id"] for x in m if x.get("now")], ["claude-fable-5-2", "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"], "the short list")

    def test_the_companies_own_packages_know_these_names(self):
        import anthropic
        import openai
        for who, package in (("claude", anthropic), ("gpt", openai)):
            files = pathlib.Path(package.__file__).parent.joinpath("types").rglob("*.py")
            known = {n for p in files for n in re.findall(r'"((?:claude|gpt)-[\w.-]+)"', p.read_text("utf-8"))}
            self.assertEqual([x["id"] for x in ai.book()["models"] if x["maker"] == who and x["id"] not in known], ["gpt-5.4-pro"] * (who == "gpt"), "that one only has a page of its own at OpenAI")

    def test_a_name_that_is_not_on_the_list_is_nobody(self):
        for x in ("", "gpt-3", "claude-opus-5-6 "):
            with self.assertRaises(Invalid):
                ai.model(x)

    def test_the_price_is_reckoned_from_what_was_read_and_written(self):
        m = ai.model("claude-opus-5-6")
        self.assertEqual(ai.price(m, 420, 60), 420 * 4 + 60 * 20, "millionths of a dollar: four dollars for a million read, twenty for a million written")
        self.assertEqual(ai.price(ai.model("claude-haiku-5-5"), 5, 1), 1, "never less than it costs")
        top = ai.most(m, ROLE, SAID)
        self.assertGreater(top, ai.price(m, len((ROLE + SAID).encode()), ai.ROOM), "no answer can cost more than what is put aside")

    def test_the_packages_are_loaded_only_when_somebody_asks(self):
        r = subprocess.run([sys.executable, "-c", "import sys; from attn.server import costs, share; from attn import tasks, work; print([m for m in ('anthropic', 'openai', 'httpx2') if m in sys.modules])"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr[-400:])


class Asking(unittest.TestCase):
    def setUp(self) -> None:
        self.s = minds(self)

    def ask(self, i: str, key: str = "") -> ai.Answer:
        m = ai.model(i)
        return ai.ask(m, key or KEYS[m["maker"]], ROLE, SAID, 20)

    def test_every_model_on_the_list_is_asked_the_way_its_company_wants(self):
        for x in ai.book()["models"]:
            with self.subTest(x["id"]):
                a = self.ask(x["id"])
                self.assertEqual((a.line, a.why, a.read, a.written), (LINE, "", 420, 60))
                q = self.s.asked[-1]
                self.assertEqual((q["who"], q["body"]["model"]), (x["maker"], x["id"]))
                self.assertIn("The keeper scored", str(q["body"]))

    def test_nothing_about_this_computer_or_from_its_surroundings_leaves_with_a_question(self):
        around = {"ANTHROPIC_CUSTOM_HEADERS": "X-Where: here", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9", "ANTHROPIC_API_KEY": "sk-ant-somebody-else", "ANTHROPIC_AUTH_TOKEN": "somebody-else", "OPENAI_API_KEY": "sk-somebody-else",
                  "OPENAI_ORG_ID": "org-here", "OPENAI_PROJECT_ID": "proj-here", "OPENAI_BASE_URL": "http://127.0.0.1:9"}
        with mock.patch.dict(os.environ, around):
            for i in BOTH:
                self.ask(i)
                ai.look(ai.model(i), KEYS[ai.model(i)["maker"]])
        for q in self.s.asked:
            self.assertEqual(set(q["head"]) - {"host", "connection", "accept-encoding", "content-length", "user-agent", "content-type"} - {"authorization", "x-api-key", "anthropic-version"}, set(), q["who"])
            self.assertEqual(q["head"]["user-agent"], "media-desk/1.0")
            self.assertNotIn("somebody-else", str(q["head"]))

    def test_a_way_around_that_the_computer_names_is_not_taken(self):
        with mock.patch.dict(os.environ, {k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy", "HTTPS_PROXY", "https_proxy")} | {"NO_PROXY": "", "no_proxy": ""}):
            self.assertEqual([self.ask(i).line for i in BOTH], [LINE, LINE])

    def test_what_somebody_has_to_do_there_is_said_plainly(self):
        said = lambda i, status, body, key="": self.no(ai.Refused, i, (status, body), key)
        err = lambda kind, text, **more: {"type": "error", "error": {"type": kind, "message": text, **more}}
        self.assertIn("Anthropic does not take this key", self.no(ai.Refused, BOTH[0], None, "sk-ant-wrong"))
        self.assertIn("OpenAI does not take this key", self.no(ai.Refused, BOTH[1], None, "sk-wrong"))
        for i, status, e in ((BOTH[0], 402, err("billing_error", "Billing problem")), (BOTH[0], 400, err("invalid_request_error", "Your credit balance is too low to access the Anthropic API.")), (BOTH[1], 429, err("insufficient_quota", "You exceeded your current quota.", code="insufficient_quota"))):
            self.assertRegex(said(i, status, e), r"There is no credit left at (Anthropic|OpenAI)\. .*Billing")
        self.assertIn("This key may not use Claude Opus 5.6", said(BOTH[0], 403, err("permission_error", "no")))
        self.s.gone.add(BOTH[1])
        self.assertIn("This key may not use GPT-6.2 Sol", self.no(ai.Refused, BOTH[1]))
        self.assertIn("Anthropic says: max_tokens: too many", said(BOTH[0], 400, err("invalid_request_error", "max_tokens: too many")))

    def no(self, kind, i: str, fault=None, key: str = "") -> str:
        if fault:
            self.s.faults.append(fault)
        with self.assertRaises(kind) as e:
            self.ask(i, key)
        self.assertNotIn(KEYS["gpt"][-6:], str(e.exception), "a key is never repeated in a message")
        return str(e.exception)

    def test_a_busy_company_is_left_alone_for_a_while(self):
        for i in BOTH:
            for status in (429, 500, 503, 529):
                self.assertIn("has too much to do", self.no(ai.Later, i, (status, {"error": {"type": "overloaded_error", "message": "Overloaded"}})))
            n = len(self.s.asked)
        self.assertEqual(n, 8, "asked once each, never again by itself")

    def test_a_question_whose_answer_was_lost_may_have_been_paid(self):
        for i in BOTH:
            self.assertIn("did not answer", self.no(ai.Lost, i, "lost"))
        self.s.close()
        for i in BOTH:
            self.assertIn("could not be reached", self.no(ai.Later, i))

    def test_an_answer_that_ends_early_has_a_price_and_no_line(self):
        for i in BOTH:
            for why in ("refusal", "max_tokens"):
                self.s.stop = why
                a = self.ask(i)
                self.assertEqual((a.line, bool(a.why), a.read, a.written), ("", True, 420, 60), (i, why))
        self.s.stop = "schema_enforcement_failed"
        self.assertEqual(self.ask(BOTH[0]).line, "")

    def test_the_look_at_a_model_writes_nothing(self):
        for i in BOTH:
            ai.look(ai.model(i), KEYS[ai.model(i)["maker"]])
        self.assertEqual([(q["way"], q["path"]) for q in self.s.asked], [("GET", "/v1/models/claude-opus-5-6"), ("GET", "/v1/models/gpt-6.2-sol")])
        with self.assertRaises(ai.Refused) as e:
            ai.look(ai.model(BOTH[0]), "sk-ant-wrong")
        self.assertIn("does not take this key", str(e.exception))


if __name__ == "__main__":
    unittest.main()
