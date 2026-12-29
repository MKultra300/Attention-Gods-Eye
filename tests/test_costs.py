"""Free, paid, or both: the owner picks one of three positions, and the app keeps to it. In Free it cannot spend a cent. A paid post reserves its price before it leaves."""
from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest import mock

from attn.deliver import accounts, open as nets
from attn.kernel.errors import Conflict, Denied, Invalid
from attn.viral import costs, lines, share
from tests.line_support import ME, MINUTE, LineCase
from tests.open_support import FORMS, KEY, MANY, PRICED, X
from tests.support import DAY, HOUR, PASS

CENT = 10_000


class MoneyCase(LineCase):
    def setUp(self) -> None:
        super().setUp()
        FORMS_HERE = {**FORMS, **PRICED, **MANY}
        self.form = lambda kind: FORMS_HERE.get(kind) or {"address": f"{self.nets.base}/hook/my-flow", "name": "My page on Facebook"}

    def use(self, to: str, limit: int | None = 10_000_000, phrase: str = PASS) -> dict:
        return costs.choose(self.core, self.sess["token"], phrase, self.ws, to, limit)

    def connect(self, kind: str = "telegram", when: str = "press", **form) -> str:
        return lines.connect(self.core, self.sess["token"], PASS, self.ws, kind, {**self.form(kind), **form}, when, [])["id"]

    def purse(self) -> dict:
        with self.core.store.tx() as c:
            return costs.purse(self.core, c, self.ws)

    def press(self, a: str, n: int = 0) -> dict:
        x = self.best(n)
        self.out(x["id"], a)
        self.go()
        return self.rows(a)[-1]

    def keys(self) -> list[str]:
        return [k["key"] for k in self.best()["links"]]


class Switch(MoneyCase):
    """The three positions, and what each one opens and closes."""

    def test_a_new_app_is_set_to_free(self):
        self.assertEqual((costs.how(self.core, self.ws), self.purse()["limit"]), ("free", 0))
        self.assertTrue(self.core.budget.free(self.core.store.c, self.ws), "and the ledger knows it")

    def test_free_needs_no_password_and_the_others_do(self):
        for phrase in ("", "not the right one"):
            with self.assertRaises(Denied):
                self.use("both", phrase=phrase)
        self.assertEqual(costs.how(self.core, self.ws), "free")
        self.use("both")
        self.use("free", None, "")
        self.assertEqual(costs.how(self.core, self.ws), "free")
        with self.assertRaises(Invalid):
            self.use("cheap")

    def test_the_limit_is_signed_with_the_choice(self):
        self.use("paid", 7_000_000)
        self.assertEqual((costs.how(self.core, self.ws), self.purse()["limit"]), ("paid", 7_000_000))
        self.use("free", None, "")
        with self.core.store.tx() as c:
            r = self.core.budget.reserve(c, costs.purse(self.core, c, self.ws)["id"], "anything", "test", 1)
        self.assertEqual(r["state"], "held", "the limit stands there, and still not one millionth can be promised")

    def test_the_limit_comes_back_every_month_with_nothing_spent(self):
        self.use("both", 5_000_000)
        with self.core.store.tx() as c:
            b = costs.purse(self.core, c, self.ws)
            self.core.budget.reserve(c, b["id"], "one", "test", 3_000_000)
            self.core.budget.settle(c, "one", 3_000_000)
        self.later(40 * DAY)
        n = self.purse()
        self.assertEqual((n["id"] == b["id"], n["limit"], n["spent"], n["name"]), (False, 5_000_000, 0, "February 2027"))
        self.assertEqual((n["starts_at"], n["ends_at"]), tuple(int(datetime(2027, m, 1, tzinfo=timezone.utc).timestamp() * 1000) for m in (2, 3)))
        self.assertEqual(self.purse()["id"], n["id"], "one a month")

    def test_a_budget_that_an_unexpected_bill_froze_stays_frozen_in_the_next_month(self):
        self.use("both", 5_000_000)
        with self.core.store.tx() as c:
            b = costs.purse(self.core, c, self.ws)
            self.core.budget.reserve(c, b["id"], "one", "test", 1_000_000)
            self.core.budget.settle(c, "one", 2_000_000)
        self.later(40 * DAY)
        self.assertTrue(self.purse()["frozen_reason"])
        open_ = lambda: self.core.store.val("SELECT count(*) FROM inbox WHERE kind='budget_frozen' AND resolved_at IS NULL")
        self.assertEqual(open_(), 1)
        self.sess = self.core.auth.login("owner", PASS, "desk")
        self.use("both", 5_000_000)
        self.assertEqual((self.purse()["frozen_reason"], open_()), (None, 0), "somebody has looked at the bill and signed again")

    def test_what_costs_money_cannot_be_connected_in_free(self):
        for kind, form in (("x", {}), ("service", {"month": "20"})):
            with self.subTest(kind), self.assertRaises(Invalid) as e:
                self.connect(kind, **form)
            self.assertEqual(e.exception.code, "costs")
        self.nets.plan = 10
        with self.assertRaisesRegex(Invalid, "paid plan"):
            self.connect("buffer")
        self.assertEqual((accounts.lines(self.core.store.c, self.ws), "GET /2/users/me" in self.nets.asked), ([], False), "even looking at the keys costs a cent there")

    def test_set_to_free_a_line_that_costs_money_sleeps_and_the_page_opens_instead(self):
        self.use("both")
        a, t = self.connect("x"), self.connect()
        self.assertEqual((a in self.keys(), "x" in self.keys()), (True, False))
        self.use("free", None, "")
        d = share.listing(self.core, self.ws)
        self.assertEqual((a in self.keys(), "x" in self.keys(), t in self.keys(), a in d["on"], "x" in d["on"], t in d["on"]), (False, True, True, False, True, True))
        with self.assertRaises((Conflict, Invalid)):
            self.out(self.best()["id"], a)
        self.assertIn("set to Free", next(x["why"] for x in lines.view(self.core, self.ws) if x["id"] == a))

    def test_going_back_to_free_stops_a_paid_post_that_is_still_waiting(self):
        self.use("both")
        a = self.connect("x")
        self.out(self.best()["id"], a)
        self.use("free", None, "")
        self.go()
        r = self.rows(a)[0]
        self.assertEqual((self.nets.of("x"), r["state"], self.purse()["reserved"]), ([], "refused", 0))
        self.assertIn("set to Free", r["said"])

    def test_in_paid_no_page_opens_and_none_is_offered(self):
        self.use("paid")
        self.assertEqual((self.keys(), share.listing(self.core, self.ws)["on"]), ([], []))
        with self.assertRaises(Invalid):
            self.out(self.best()["id"], "facebook")
        a = self.connect("x")
        self.assertEqual((self.keys(), share.listing(self.core, self.ws)["on"]), ([a], [a]))
        self.assertEqual(self.press(a)["state"], "sent")

    def test_in_both_lines_and_pages_stand_side_by_side(self):
        self.use("both")
        a = self.connect("x")
        self.assertEqual((self.keys()[0], "facebook" in self.keys(), "x" in self.keys()), (a, True, False), "X is served, so its page need not open")


class Price(MoneyCase):
    """X takes money for each post. The price is put aside before anything leaves."""

    def setUp(self) -> None:
        super().setUp()
        self.use("both", 1_000_000)

    def test_a_post_puts_its_price_aside_and_pays_it_when_it_is_there(self):
        a = self.connect("x")
        looked = self.purse()["spent"]
        self.assertEqual(looked, CENT, "looking at the keys costs a cent at most, and stands in the books too")
        seen = []
        real = nets.post
        with mock.patch.object(nets, "post", lambda *k, **w: (seen.append(self.purse()["reserved"]), real(*k, **w))[1]):
            r = self.press(a)
        self.assertEqual((seen, r["state"], r["said"]), ([200_000], "sent", "https://x.com/daily_clips/status/1001"))
        p = self.purse()
        self.assertEqual((p["spent"] - looked, p["reserved"]), (200_000, 0))
        m = self.core.store.one("SELECT * FROM money WHERE workspace_id=? AND ref LIKE 'share:%'", self.ws)
        self.assertEqual((m["kind"], m["micro"], m["currency"], "price list" in m["note"]), ("actual", 200_000, "USD", True))

    def test_the_post_on_x_carries_the_link_and_fits(self):
        a, x = self.connect("x"), self.best()
        self.press(a)
        t = self.nets.of("x")[0]["text"]
        self.assertTrue(x["url"] in t and t.endswith(ME))
        self.assertLessEqual(share.weigh(t), 280)

    def test_at_the_limit_nothing_more_leaves(self):
        a = self.connect("x")
        for n in range(4):
            self.assertEqual(self.press(a)["state"], "sent", n)
        self.assertIn("$1.00", lines.why_not(self.core, self.core.store.c, self.ws, self.acc(a)))
        with self.assertRaisesRegex(Conflict, r"limit of \$1.00 for this month"):
            self.out(self.best()["id"], a)
        self.assertEqual((len(self.nets.of("x")), self.purse()["spent"]), (4, 800_000 + CENT))
        self.use("both", 2_000_000)
        self.assertEqual(self.press(a)["state"], "sent", "a higher limit, and it goes on")

    def test_two_that_wait_together_cannot_spend_the_same_money(self):
        self.use("both", 300_000)
        a = self.connect("x")
        for n in (0, 1):
            self.out(self.best()["id"], a)
        self.go()
        self.assertEqual(sorted(r["state"] for r in self.rows(a)), ["refused", "sent"])
        self.assertEqual((len(self.nets.of("x")), self.purse()["spent"], self.purse()["reserved"]), (1, 200_000 + CENT, 0))

    def test_a_post_that_x_does_not_take_costs_nothing(self):
        a = self.connect("x")
        self.nets.faults.append(("before", (403, {"title": "Forbidden", "detail": "You are not allowed to create a Post with duplicate content.", "status": 403})))
        r = self.press(a)
        self.assertEqual((r["state"], "duplicate" in r["said"], self.purse()["spent"], self.purse()["reserved"], self.acc(a)["status"]), ("refused", True, CENT, 0, "connected"))

    def test_without_credits_it_says_where_to_get_them(self):
        a = self.connect("x")
        self.nets.faults.append(("before", (402, {"title": "Payment Required", "type": "https://api.x.com/2/problems/credits-depleted", "detail": "credits", "status": 402})))
        r = self.press(a)
        self.assertEqual((r["state"], "console.x.com" in r["said"], self.purse()["reserved"]), ("refused", True, 0))

    def test_a_token_that_may_only_read_asks_for_a_new_one(self):
        a = self.connect("x")
        self.nets.faults.append(("before", (403, {"title": "Forbidden", "detail": "Your client app is not configured with the appropriate oauth1 app permissions for this endpoint.", "status": 403})))
        self.assertIn("Read and write", self.press(a)["said"])
        self.assertEqual(self.acc(a)["status"], "blocked")

    def test_a_lost_answer_keeps_the_money_aside_until_somebody_has_looked(self):
        a = self.connect("x")
        self.nets.faults.append(("after", "cut"))
        self.assertEqual((self.press(a)["state"], self.purse()["reserved"]), ("unclear", 200_000))
        with self.core.store.tx() as c:
            lines.there(self.core, c, self.ws, self.rows(a)[0]["hot_id"], a, self.owner)
        self.assertEqual((self.purse()["reserved"], self.purse()["spent"]), (0, 200_000 + CENT))
        self.nets.faults.append(("before", "cut"))
        r = self.press(a)
        self.assertEqual(self.purse()["reserved"], 200_000)
        self.out(r["hot_id"], a)  # somebody has looked: it is not there
        self.go()
        self.assertEqual((self.rows(a)[-1]["state"], self.purse()["reserved"], self.purse()["spent"]), ("sent", 0, 400_000 + CENT), "paid once, for the one that is there")

    def test_what_waited_for_a_connection_still_has_its_money(self):
        self.use("both", 210_000)
        a = self.connect("x")
        self.out(self.best()["id"], a)
        with mock.patch.dict(nets.AT, x="http://127.0.0.1:9"):
            self.go()
        self.assertEqual((self.rows(a)[0]["state"], self.purse()["available"]), ("waiting", 0))
        self.later(2 * MINUTE)
        self.go()
        self.assertEqual((self.rows(a)[0]["state"], self.purse()["spent"]), ("sent", 210_000), "the last cent was put aside for this very post")

    def test_what_a_lost_post_held_comes_free_by_itself(self):
        a = self.connect("x")
        self.out(self.best()["id"], a)
        with mock.patch.dict(nets.AT, x="http://127.0.0.1:9"):
            self.go()
        with self.core.store.tx() as c:
            c.execute("UPDATE share SET state='refused' WHERE place=?", (a,))  # what a recovery on another computer does with everything that waited
        costs.tend(self.core)
        self.assertEqual(self.purse()["reserved"], 0)

    def test_undo_gives_the_money_back(self):
        a = self.connect("x")
        self.out(self.best()["id"], a)
        with mock.patch.dict(nets.AT, x="http://127.0.0.1:9"):
            self.go()  # no connection: the post waits with its money put aside
        self.assertEqual((self.rows(a)[0]["state"], self.purse()["reserved"]), ("waiting", 200_000))
        with self.core.store.tx() as c:
            share.undo(self.core, c, self.ws, self.rows(a)[0]["hot_id"], [a], self.owner)
        self.assertEqual(self.purse()["reserved"], 0)

    def test_by_itself_it_stops_at_the_limit_and_says_so(self):
        self.use("both", 500_000)
        a = self.connect("x", when="hour")
        self.go()
        for _ in range(4):
            self.later(HOUR)
            self.read()
            lines.tick(self.core, self.ws)
            self.go()
        self.assertEqual((len(self.nets.of("x")), self.purse()["spent"]), (2, 400_000 + CENT))
        v = lines.view(self.core, self.ws)[0]
        self.assertEqual((v["next"], "limit" in v["why"]), (None, True))

    def test_the_signature_is_the_one_of_x_own_example(self):
        """The worked example of X's documentation, "Creating a signature"."""
        k = {"app": "xvz1evFS4wEEPTGEFPHBog", "app2": "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw", "me": "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb", "me2": "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE"}
        s = nets.signature("POST", "https://api.x.com/1.1/statuses/update.json", k, {"status": "Hello Ladies + Gentlemen, a signed OAuth request!", "include_entities": "true"}, "kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg", 1318622958)
        self.assertIn('oauth_signature="Ls93hJiZbQ3akF3HF3x1Bz8%2FzU4%3D"', s)

    def test_the_keys_of_x_are_tried_and_stand_nowhere_but_in_the_vault(self):
        for field in X:
            with self.subTest(field), self.assertRaises(Invalid) as e:
                self.connect("x", **{field: X[field][:-1] + "x"})
            self.assertIn(e.exception.detail["field"], X)
        self.connect("x")
        dump = "\n".join(self.core.store.c.iterdump())
        for v in X.values():
            self.assertNotIn(v, dump)


class Passing(MoneyCase):
    """Buffer: one key, and X, a Facebook page, LinkedIn and Threads get the link without a page that opens. Three channels cost nothing there."""

    def test_one_key_connects_every_channel_that_takes_a_link(self):
        r = lines.connect(self.core, self.sess["token"], PASS, self.ws, "buffer", MANY["buffer"], "press", [])
        got = [(a["label"], a["platform"], a["adapter"], a["per_month"]) for a in accounts.lines(self.core.store.c, self.ws)]
        self.assertEqual(got, [("X @daily_clips", "x", "buffer", 0), ("Facebook Daily Clips", "facebook", "buffer", 0)], "Instagram takes no links, and a group wants a person")
        self.assertEqual(r["label"], "X @daily_clips and Facebook Daily Clips")
        self.assertEqual([k["name"] for k in self.best()["links"] if k.get("line")], ["X @daily_clips", "Facebook Daily Clips"])
        self.assertFalse({"x", "facebook"} & set(self.keys()), "their pages need not open any more")
        self.assertEqual(self.nets.posts, [])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM grant_ WHERE revoked_at IS NULL"), 2, "each place has a signature of its own")

    def test_one_press_serves_them_all_at_once(self):
        self.connect("buffer")
        own, x = [a["id"] for a in accounts.lines(self.core.store.c, self.ws)], self.best()
        self.out(x["id"], *own)
        self.go()
        t, f = self.nets.of("buffer")
        self.assertEqual([(i["channelId"], i["mode"], i["schedulingType"], x["url"] in i["text"], ME in i["text"]) for i in (t, f)], [("ch-x", "shareNow", "automatic", True, True), ("ch-f", "shareNow", "automatic", True, True)])
        self.assertLessEqual(share.weigh(t["text"]), 280)
        self.assertEqual((f["metadata"]["facebook"]["type"], f["metadata"]["facebook"]["linkAttachment"]["url"], "metadata" in t), ("post", x["url"], False))
        self.assertEqual({self.rows(a)[0]["state"] for a in own}, {"sending"}, "Buffer has it, and it is not out yet")
        self.later(MINUTE)
        self.go()
        self.assertEqual([(self.rows(a)[0]["state"], self.rows(a)[0]["said"][:14]) for a in own], [("sent", "https://x.com/")] * 2)
        self.assertEqual(len(self.nets.of("buffer")), 2)

    def test_a_post_takes_two_questions_because_buffer_counts_them(self):
        a = self.connect("buffer")
        n = len(self.nets.asked)
        self.press(a)
        self.later(30_000)
        self.go()
        self.assertEqual((self.rows(a)[0]["state"], len(self.nets.asked) - n), ("sending", 1), "it gets a minute before anybody asks")
        self.later(30_000)
        self.go()
        self.assertEqual((self.rows(a)[0]["state"], len(self.nets.asked) - n), ("sent", 2))

    def test_a_post_that_hangs_there_is_asked_about_less_and_less(self):
        a = self.connect("buffer")
        self.nets.fate, n = ["sending"], len(self.nets.asked)
        self.press(a)
        for _ in range(80):
            self.later(5 * MINUTE)
            self.go()
        self.assertEqual(self.rows(a)[0]["state"], "unclear", "after six hours a person has to look")
        self.assertLessEqual(len(self.nets.asked) - n, 12)

    def test_every_hour_is_more_than_the_free_plan_takes(self):
        r = lines.connect(self.core, self.sess["token"], PASS, self.ws, "buffer", MANY["buffer"], "hour", [])
        self.assertEqual((r["when"], {lines.when(a) for a in accounts.lines(self.core.store.c, self.ws)}), ("3h", {"3h"}), "as often as the plan takes it")
        with self.assertRaisesRegex(Invalid, "16 posts a day") as e:
            lines.allow(self.core, self.sess["token"], PASS, self.ws, r["id"], "hour", [])
        self.assertEqual(e.exception.detail["field"], "when")
        self.use("both")
        lines.allow(self.core, self.sess["token"], PASS, self.ws, r["id"], "hour", [], 6_000_000)
        self.assertEqual(lines.when(self.acc(r["id"])), "hour", "somebody who has the paid plan by now")

    def test_with_the_paid_plan_every_hour_is_fine(self):
        self.nets.plan = 10
        self.use("both")
        self.assertEqual(lines.when(self.acc(self.connect("buffer", "hour"))), "hour")

    def test_when_the_plan_is_used_up_it_says_for_how_long(self):
        a = self.connect("buffer")
        self.nets.faults.append(("before", (429, {}, {"Retry_After": 10 * 86_400})))
        r = self.press(a)
        self.assertEqual((r["state"], "for about 10 days" in r["said"]), ("refused", True), "nothing waits for ten days")
        self.nets.faults.append(("before", (429, {}, {"Retry_After": 600})))
        self.assertEqual(self.press(a)["state"], "waiting", "ten minutes are worth waiting for")

    def test_when_it_cannot_look_after_a_lost_answer_nobody_says_it_is_not_there(self):
        a = self.connect("buffer")
        self.nets.faults.append(("after", "cut"))
        self.press(a)
        self.nets.shut_for = 10 * 86_400
        self.later(3 * MINUTE)
        self.go()
        self.assertEqual((self.rows(a)[0]["state"], len(self.nets.of("buffer"))), ("unclear", 1), "the post is out, and Buffer answers no more questions")

    def test_after_a_lost_answer_it_looks_before_it_sends_again(self):
        a = self.connect("buffer")
        for fault, was in ((("after", "cut"), "there"), (("before", "cut"), "not there"), (("before", (502, {})), "not there")):
            with self.subTest(was):
                n = len(self.nets.of("buffer"))
                self.nets.faults.append(fault)
                self.press(a)
                for _ in range(3):
                    self.later(3 * MINUTE)
                    self.go()
                self.assertEqual((self.rows(a)[-1]["state"], len(self.nets.of("buffer")) - n), ("sent", 1))

    def test_what_buffer_could_not_post_is_told_in_its_words(self):
        a = self.connect("buffer")
        self.nets.fate = ["sending", "error"]
        self.press(a)
        self.later(MINUTE)
        self.go()
        r = self.rows(a)[0]
        self.assertEqual((r["state"], "connected again" in r["said"]), ("refused", True))

    def test_a_no_of_buffer_is_not_the_end_of_the_network(self):
        a = self.connect("buffer")
        self.nets.faults.append(("before", (200, {"data": {"createPost": {"__typename": "LimitReachedError", "message": "You have reached the limit of your plan."}}})))
        r = self.press(a)
        self.assertEqual((r["state"], "limit of your plan" in r["said"], self.acc(a)["status"]), ("refused", True, "connected"))

    def test_a_paid_plan_there_counts_as_money(self):
        self.nets.plan = 10
        self.use("both")
        a = self.connect("buffer")
        self.assertEqual(self.acc(a)["per_month"], 6_000_000)
        self.use("free", None, "")
        self.assertNotIn(a, self.keys())

    def test_a_channel_that_is_served_already_is_not_served_twice(self):
        self.connect("bluesky")
        self.nets.channels.append({"id": "ch-b", "service": "bluesky", "type": "profile", "name": "me.bsky.social", "displayName": "me.bsky.social", "isDisconnected": False, "isLocked": False})
        self.connect("buffer")
        self.assertEqual([a["platform"] for a in accounts.lines(self.core.store.c, self.ws)], ["bluesky", "x", "facebook"])
        self.use("both")
        with self.assertRaisesRegex(Invalid, "through Buffer"):
            self.connect("x")

    def test_a_wrong_key_or_an_empty_account_is_said_in_plain_words(self):
        with self.assertRaises(Invalid) as e:
            self.connect("buffer", key="another-key-that-nobody-knows")
        self.assertEqual(e.exception.detail["field"], "key")
        self.nets.channels = [{**c, "isDisconnected": True} for c in self.nets.channels]
        with self.assertRaisesRegex(Invalid, "no channel"):
            self.connect("buffer")
        self.assertNotIn(KEY, "\n".join(self.core.store.c.iterdump()))


class Sums(unittest.TestCase):
    """What each position costs a month, and what it leaves to the person. Plain arithmetic with the prices that stand in the app."""
    FIRST = ["x", "facebook", "threads", "youtube", "repost"]

    def row(self, how: str, nets_: list, a_day: int = 3) -> dict:
        return costs.sums(nets_, a_day)[how]

    def test_three_networks_go_by_themselves_for_nothing(self):
        f = self.row("free", self.FIRST)
        self.assertEqual((f["month"], f["alone"], f["hand"], f["presses"], f["out"]), (0, ["x", "facebook", "threads"], ["youtube", "repost"], 6, []))

    def test_paid_leaves_nothing_to_press_and_says_what_no_money_buys(self):
        p = self.row("paid", self.FIRST)
        self.assertEqual((p["month"], p["alone"], p["hand"], p["presses"], p["out"]), (3 * 6_000_000, ["x", "facebook", "threads"], [], 0, ["youtube", "repost"]))

    def test_both_pays_only_where_free_ends(self):
        self.assertEqual(self.row("both", self.FIRST)["month"], 0)
        four = [*self.FIRST, "linkedin"]
        self.assertEqual((self.row("free", four)["hand"], self.row("paid", four)["month"]), (["linkedin", "youtube", "repost"], 24_000_000))
        self.assertEqual([(self.row("both", four, n)["month"], self.row("both", four, n)["hand"]) for n in (1, 3, 5)], [(6_000_000, ["youtube", "repost"]), (18_000_000, ["youtube", "repost"]), (24_000_000, ["youtube", "repost"])], "X’s own interface by the post, or Buffer’s plan by the channel: whichever is cheaper")

    def test_the_free_plan_takes_only_so_many_posts_a_day(self):
        self.assertEqual((costs.takes(False), costs.takes(True)), (16, 50), "a thousand or three thousand questions in thirty days, and a post takes two")
        self.assertEqual((self.row("free", self.FIRST, 16)["alone"], self.row("free", self.FIRST, 16)["small"]), (["x", "facebook", "threads"], False))
        f, b = self.row("free", self.FIRST, 17), self.row("both", self.FIRST, 17)
        self.assertEqual((f["alone"], f["month"], f["presses"], f["small"]), ([], 0, 5 * 17, True))
        self.assertEqual((b["month"], b["way"], b["presses"], costs.sums(self.FIRST, 17)["best"]), (18_000_000, "buffer", 2 * 17, "both"))

    def test_networks_with_a_door_of_their_own_never_cost_anything(self):
        for how in ("free", "paid", "both"):
            r = self.row(how, ["telegram", "discord", "bluesky", "mastodon"], 9)
            self.assertEqual((r["month"], len(r["alone"]), r["presses"]), (0, 4, 0))

    def test_it_never_advises_money_that_buys_nothing(self):
        self.assertEqual((costs.sums(self.FIRST, 3)["best"], costs.sums([*self.FIRST, "linkedin"], 3)["best"], costs.sums(["youtube"], 3)["best"]), ("free", "both", "free"))

    def test_an_amount_is_read_as_it_was_meant_or_not_at_all(self):
        self.assertEqual([costs.micro(v) for v in ("5", "12.50", "$1,250", "1,250,000.5", " 0.015 ", "-3", 20)], [5_000_000, 12_500_000, 1_250_000_000, 1_250_000_500_000, 15_000, -3_000_000, 20_000_000])
        for v in ("12,50", "1.250,00", "1,25", "12,5000", "1e3", "1.2.3", "", None, "five"):
            with self.subTest(v), self.assertRaises(Invalid):
                costs.micro(v)
        with self.assertRaisesRegex(Invalid, "two digits"):
            costs.micro("12.005", "limit", 2)

    def test_the_prices_say_where_they_stand_and_when_somebody_looked(self):
        p = costs.prices()
        self.assertEqual((p["schema"], p["x_post"], p["buffer_month"], p["buffer_free"]), ("attn.prices.v1", 200_000, 6_000_000, 3))
        self.assertRegex(p["checked"], r"^20\d\d-\d\d-\d\d$")
        self.assertTrue(all(s["link"].startswith("https://") and s["says"] for s in p["sources"]))
        for r in p["stack"]:
            self.assertTrue(all(r.get(k) for k in ("what", "free", "paid")), r)


class Book(MoneyCase):
    """What the page about costs is told."""

    def test_it_counts_with_the_persons_own_pace(self):
        self.assertEqual({k: costs.view(self.core, self.ws)[k] for k in ("pace", "measured")}, {"pace": 3, "measured": False})
        for _ in range(4):
            self.out(self.best()["id"], "x")
        self.later(DAY // 2)
        self.assertEqual({k: costs.view(self.core, self.ws)[k] for k in ("pace", "measured")}, {"pace": 4, "measured": True})
        self.later(3 * DAY)
        self.assertEqual(costs.view(self.core, self.ws)["pace"], 2, "four in three and a half days, rounded up")
        self.assertEqual({k: costs.view(self.core, self.ws, 9)[k] for k in ("pace", "measured")}, {"pace": 9, "measured": False})
        with self.assertRaises(Invalid):
            costs.view(self.core, self.ws, 0)

    def test_every_connected_line_says_what_it_costs_at_that_pace(self):
        self.use("both", 100_000_000)
        self.connect("x")
        self.connect()
        self.connect("service", month="20")
        now = {x["kind"]: (x["month"], x["post"]) for x in costs.view(self.core, self.ws, 2)["lines"]}
        self.assertEqual(now, {"x": (12_000_000, 200_000), "telegram": (0, 0), "service": (20_000_000, 0)})
        a = next(x["id"] for x in costs.view(self.core, self.ws, 2)["lines"] if x["kind"] == "x")
        lines.allow(self.core, self.sess["token"], PASS, self.ws, a, "hour", [])
        self.assertEqual(next(x["month"] for x in costs.view(self.core, self.ws, 2)["lines"] if x["kind"] == "x"), 26 * 30 * 200_000, "every hour by itself, and two a day by hand")

    def test_the_networks_are_those_that_the_person_has_chosen(self):
        self.assertEqual(costs.view(self.core, self.ws)["nets"], ["x", "facebook", "threads", "youtube", "repost"])
        with self.core.store.tx() as c:
            share.choose(self.core, c, self.ws, "linkedin", True, self.owner)
            share.choose(self.core, c, self.ws, "youtube", False, self.owner)
        self.connect()
        v = costs.view(self.core, self.ws)
        self.assertEqual(set(v["nets"]), {"x", "facebook", "threads", "linkedin", "repost", "telegram"})
        self.assertEqual((v["how"], v["plans"]["free"]["month"], v["plans"]["both"]["month"] > 0), ("free", 0, True))
        self.use("paid")
        self.assertEqual(set(costs.view(self.core, self.ws)["nets"]), set(v["nets"]), "what was chosen is not forgotten because no page opens")


del LineCase
