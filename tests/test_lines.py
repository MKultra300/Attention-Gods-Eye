"""Networks that the app serves by itself: connected once with a signature, one press sends, or the best clip goes out by itself. Never twice, never after Stop."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from attn import recover, work
from attn.deliver import accounts, open as nets
from attn.deliver.net import Http, NoAnswer, NotSent
from attn.kernel import backup
from attn.kernel.errors import Conflict, Denied, Invalid, NotFound
from attn.server import state
from attn.viral import lines, share
from tests.line_support import ME, MINUTE, LineCase
from tests.open_support import APP, BOT, FORMS, HOOK, MANY, TOKEN, networks
from tests.support import DAY, HOUR, PASS

HERE = {"address": "http://127.0.0.1:5678/hook/my-flow", "name": "My page on Facebook"}


class Wire(unittest.TestCase):
    def test_what_never_left_is_told_apart_from_what_may_have_arrived(self):
        n = networks(self)
        with self.assertRaises(NotSent):
            Http("http://127.0.0.1:9")("POST", "/x", {}, {"a": 1})
        n.faults.append(("after", "cut"))
        with self.assertRaises(NoAnswer) as e:
            Http(n.base)("POST", "/hook/x", {}, {"a": 1})
        self.assertNotIsInstance(e.exception, NotSent)
        self.assertEqual(len(n.posts), 1)


class Connect(LineCase):
    """A key is tried before it counts, it lies in the vault only, and the owner signs what the app may do with it."""

    def test_each_network_says_who_it_is(self):
        for kind, label in (("telegram", "World Clips"), ("discord", "Clips"), ("bluesky", "@me.bsky.social"), ("mastodon", "@me@social.example"), ("service", "My page on Facebook")):
            with self.subTest(kind):
                a = self.acc(self.connect(kind))
                self.assertEqual((a["label"], a["adapter"], a["platform"], a["status"], a["environment"], a["mode"]), (label, kind, kind, "connected", "live", "review"))
                self.assertIn(a["id"], share.listing(self.core, self.ws)["on"], "it is switched on for the next press")
        self.assertEqual(self.nets.posts, [], "connecting posts nothing")

    def test_a_wrong_key_is_refused_in_plain_words_and_leaves_nothing_behind(self):
        for kind, form, field, says in (("telegram", {"key": "123456789:AAE-another_key_that_nobody_knows_000"}, "key", "BotFather"), ("telegram", {"key": "hello"}, "key", "BotFather"), ("telegram", {"to": "@elsewhere"}, "to", "administrator"),
                                        ("discord", {"address": f"https://discord.com/api/webhooks/{HOOK[0]}/unknown"}, "address", "Discord"), ("discord", {"address": "https://example.org/api/webhooks/1/x"}, "address", "Webhooks"),
                                        ("bluesky", {"key": "wxyz-wxyz-wxyz-wxyz"}, "key", "app password"), ("bluesky", {"key": "my normal password"}, "key", "app password"), ("mastodon", {"key": "nonsense"}, "key", "token"),
                                        ("mastodon", {"server": "not a server"}, "server", "address"), ("service", {"address": "http://example.org/hook"}, "address", "https"), ("service", {"address": "https://192.168.1.7/hook"}, "address", "https")):
            with self.subTest(kind=kind, form=form), self.assertRaises(Invalid) as e:
                self.connect(kind, **form)
            self.assertEqual(e.exception.detail.get("field"), field)
            self.assertIn(says, e.exception.message)
        self.assertEqual((self.core.store.val("SELECT count(*) FROM account WHERE adapter IN('telegram','discord','bluesky','mastodon','service')"), self.core.store.val("SELECT count(*) FROM grant_")), (0, 0))

    def test_a_bot_that_may_not_post_is_noticed_before_the_first_post(self):
        self.nets.rights = {"status": "administrator", "can_post_messages": False}
        with self.assertRaisesRegex(Invalid, "may not post"):
            self.connect()
        self.nets.rights = {"status": "left"}
        with self.assertRaisesRegex(Invalid, "administrator"):
            self.connect()

    def test_without_the_password_nothing_is_connected(self):
        with self.assertRaises(Denied):
            self.connect(phrase="not the right password")
        self.assertEqual(accounts.lines(self.core.store.c, self.ws), [])

    def test_the_key_stands_nowhere_but_in_the_vault(self):
        for kind in (*FORMS, "service"):
            self.connect(kind)
        self.out(self.best()["id"], *[a["id"] for a in accounts.lines(self.core.store.c, self.ws)])
        self.nets.faults.append(("before", (400, {"ok": False, "error_code": 400, "description": "Bad Request"})))
        self.go()
        dump = "\n".join(self.core.store.c.iterdump())
        for secret in (BOT, HOOK[1], APP, TOKEN, "/hook/my-flow", "short-lived"):
            self.assertNotIn(secret, dump)

    def test_the_same_place_connected_again_is_one_place(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        self.go()
        lines.end(self.core, self.sess["token"], self.ws, a)
        self.assertEqual((self.acc(a)["status"], self.core.vault.has_secret(self.ws, f"line:{a}")), ("revoked", False))
        self.assertEqual(self.connect(), a)
        self.assertEqual(self.acc(a)["status"], "connected")
        self.assertEqual(self.rows(a)[0]["state"], "sent", "it still knows what is there")

    def test_practice_never_reaches_a_real_network(self):
        self.step_up()
        ws = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Try it", "UTC", practice=True)
        with self.assertRaisesRegex(Invalid, "practice"):
            lines.connect(self.core, self.sess["token"], PASS, ws, "telegram", FORMS["telegram"], "press", [])
        self.assertEqual(self.nets.asked, [])

    def test_it_is_no_place_for_films(self):
        a = self.connect()
        self.assertNotIn(a, [x["id"] for x in accounts.listing(self.core.store.c, self.ws)])
        with self.assertRaises(NotFound):
            accounts.get(self.core.store.c, self.ws, a)


class Press(LineCase):
    """One press: what the app serves goes out at once, no page opens for it."""

    def test_one_press_sends_the_clip_with_its_maker_and_the_way_to_my_channel(self):
        a, x = self.connect(), self.best()
        k = next(k for k in x["links"] if k["key"] == a)
        self.assertEqual((k["name"], k["line"], k["auto"], k["address"], k["why"]), ("World Clips", "Telegram", False, "", ""))
        self.assertNotIn("telegram", [k["key"] for k in x["links"]], "one Telegram on the list is enough")
        self.assertEqual(self.out(x["id"], a, "x"), [a, "x"])
        self.assertEqual(self.go(), ["done"])
        post = self.nets.of("telegram")[0]
        self.assertEqual((post["chat_id"], post["text"], post["link_preview_options"]["url"]), (-1001, share.text(x, ME), x["url"]))
        for part in (x["title"], x["creator"], x["url"], ME):
            self.assertIn(part, post["text"])
        r = self.rows(a)[0]
        self.assertEqual((r["state"], r["said"], r["by"]), ("sent", "https://t.me/world_clips/1", self.owner))
        self.assertIn(a, share.ready(self.core, self.ws, x["id"])["done"])

    def test_each_network_gets_what_it_can_show(self):
        ids = {k: self.connect(k) for k in (*FORMS, "service")}
        x = self.best()
        self.out(x["id"], *ids.values())
        self.assertEqual(self.go(), ["done"] * 5)
        self.assertEqual({k: self.rows(i)[0]["said"] for k, i in ids.items()}, {"telegram": "https://t.me/world_clips/1", "discord": "https://discord.com/channels/66/55/902", "mastodon": "https://social.example/@me/4", "service": "",
                                                                             "bluesky": f"https://bsky.app/profile/me.bsky.social/post/{self.nets.of('bluesky')[0]['rkey']}"})
        d, b, m, s = (self.nets.of(k)[0] for k in ("discord", "bluesky", "mastodon", "service"))
        self.assertEqual((d["content"], d["allowed_mentions"]), (share.text(x, ME), {"parse": []}), "nobody is rung by a title that holds @everyone")
        self.assertRegex(d["_head"]["user-agent"], r"^DiscordBot \(https?://\S+, [\d.]+\)$")
        rec, raw = b["record"], b["record"]["text"].encode()
        self.assertEqual((rec["$type"], rec["embed"]["external"]["uri"], b["collection"], rec["langs"]), ("app.bsky.feed.post", x["url"], "app.bsky.feed.post", [x["lang"]]))
        f = rec["facets"][0]
        self.assertEqual((raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode(), f["features"][0]["uri"]), (ME, ME))
        self.assertLessEqual(len(rec["text"]), 300)
        self.assertRegex(b["rkey"], r"^[234567abcdefghij][234567a-z]{12}$")
        self.assertEqual((m["status"], m["visibility"], m["language"]), (share.text(x, ME), "public", x["lang"]))
        self.assertEqual({k: s[k] for k in ("text", "link", "title", "maker", "channel", "value1", "value2")}, {"text": share.text(x, ME), "link": x["url"], "title": x["title"], "maker": x["creator"], "channel": ME, "value1": share.text(x, ME), "value2": x["url"]})

    def test_a_long_title_fits_every_network(self):
        with self.core.store.tx() as c:
            c.execute("UPDATE hot SET title=? WHERE id=?", ("아무도 예상하지 못한 일이 조용한 아침에 일어났습니다 " * 9, self.best()["id"]))
        ids = [self.connect(k) for k in FORMS]
        x = self.best()
        self.out(x["id"], *ids)
        self.go()
        for k, t, most in (("bluesky", self.nets.of("bluesky")[0]["record"]["text"], 300), ("mastodon", self.nets.of("mastodon")[0]["status"], 500), ("discord", self.nets.of("discord")[0]["content"], 2000)):
            self.assertLessEqual(len(t), most, k)
            self.assertTrue(t.endswith(ME), k)

    def test_a_clip_reaches_a_place_once(self):
        a, x = self.connect(), self.best()
        self.assertEqual(self.out(x["id"], a), [a])
        self.assertEqual(self.out(x["id"], a), [])
        self.go()
        self.assertEqual(self.out(x["id"], a), [])
        self.go()
        self.assertEqual(len(self.nets.posts), 1)

    def test_undo_does_not_pretend_that_a_post_can_be_called_back(self):
        a, x = self.connect(), self.best()
        self.out(x["id"], a, "x")
        self.go()
        with self.core.store.tx() as c:
            share.undo(self.core, c, self.ws, x["id"], [a, "x"], self.owner)
        self.assertEqual(share.ready(self.core, self.ws, x["id"])["done"], [a])

    def test_after_stop_nothing_leaves_and_nothing_starts_by_itself_again(self):
        a, x = self.connect(), self.best()
        self.out(x["id"], a)
        stop = self.core.stop.stop(f"ws:{self.ws}", self.owner, "desk", "wait")
        self.go()
        r = self.rows(a)[0]
        self.assertEqual((self.nets.posts, r["state"]), ([], "refused"))
        self.assertIn("stopped", r["said"])
        with self.assertRaises(Conflict):
            self.out(self.best(1)["id"], a)
        self.step_up()
        self.core.stop.resume(self.sess["token"], self.ws, f"ws:{self.ws}", stop["epoch"])
        self.go()
        self.assertEqual(self.nets.posts, [], "what was held does not send itself")
        self.assertEqual(self.out(x["id"], a), [a], "a person may send it now")
        self.go()
        self.assertEqual(len(self.nets.posts), 1)

    def test_one_network_can_be_paused_alone(self):
        a, b = self.connect(), self.connect("discord")
        self.core.stop.stop(f"ch:{a}", self.owner, "desk", "")
        why = {k["key"]: k["why"] for k in self.best()["links"] if k.get("line")}
        self.assertIn("paused", why[a])
        self.assertEqual(why[b], "")
        with self.assertRaisesRegex(Conflict, "paused"):
            self.out(self.best()["id"], a)
        self.out(self.best()["id"], b)
        self.go()
        self.assertEqual([k for k, _ in self.nets.posts], ["discord"])

    def test_without_a_permission_in_force_nothing_leaves(self):
        a, x = self.connect(), self.best()
        self.out(x["id"], a)
        g = self.core.store.one("SELECT id FROM grant_ WHERE account_id=? AND revoked_at IS NULL", a)["id"]
        self.step_up()
        self.core.auth.revoke_grant(self.sess["token"], self.ws, g, "changed my mind")
        self.go()
        self.assertEqual((self.nets.posts, self.rows(a)[0]["state"]), ([], "refused"))
        with self.assertRaisesRegex(Conflict, "taken back"):
            self.out(self.best(1)["id"], a)

    def test_the_permission_ends_after_ninety_days_and_says_so_a_week_before(self):
        a = self.connect()
        self.assertEqual(lines.view(self.core, self.ws)[0]["until"], self.clock.now() + 90 * DAY)
        lines.tend(self.core)
        self.assertEqual(self.inbox(), [])
        self.later(84 * DAY)
        lines.tend(self.core)
        lines.tend(self.core)
        self.assertEqual([(r["ref"], "World Clips" in r["title"]) for r in self.inbox()], [(a, True)])
        self.sess = self.core.auth.login("owner", PASS, "desk")
        lines.allow(self.core, self.sess["token"], PASS, self.ws, a, "press", [])
        lines.tend(self.core)
        self.assertEqual(self.inbox(), [])
        self.assertEqual(lines.view(self.core, self.ws)[0]["until"], self.clock.now() + 90 * DAY)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM grant_ WHERE account_id=? AND revoked_at IS NULL", a), 1, "the old one does not stay beside the new one")

    def test_a_day_has_a_limit(self):
        a = self.connect()
        with self.core.store.tx() as c:
            c.execute("UPDATE account SET daily_cap=2 WHERE id=?", (a,))
        for n in range(3):
            self.out(self.best()["id"], a)
        self.go()
        self.assertEqual([r["state"] for r in self.rows(a)], ["sent", "sent", "refused"])
        self.assertIn("2 a day", self.rows(a)[2]["said"])


class FirstSeconds(LineCase):
    def test_a_press_waits_a_few_seconds_so_undo_is_in_time(self):
        a, x = self.connect(), self.best()
        self.out(x["id"], a)
        self.assertIsNone(work.one(self.core, "delivery", ["share.send"]), "nothing leaves yet")
        with self.core.store.tx() as c:
            self.assertEqual(share.undo(self.core, c, self.ws, x["id"], [a], self.owner), [])
        self.go()
        self.assertEqual((self.nets.posts, self.rows(a)), ([], []))

    def test_what_goes_out_by_itself_waits_for_nobody(self):
        self.connect(when="hour")
        self.assertEqual(work.one(self.core, "delivery", ["share.send"]), "done")
        self.assertEqual(len(self.nets.posts), 1)


class Faults(LineCase):
    """What the line does to a post. The rule: rather one too few than one twice."""

    def send(self, kind: str, *faults) -> str:
        a = self.connect(kind)
        self.nets.faults[:] = faults
        self.out(self.best()["id"], a)
        self.go()
        return a

    def test_no_connection_is_waited_for(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        with mock.patch.dict(nets.AT, telegram="http://127.0.0.1:9"):
            self.assertEqual(self.go(), ["waits"])
        self.assertEqual(self.rows(a)[0]["state"], "waiting")
        self.later(5 * MINUTE)
        self.assertEqual(self.go(), ["done"])
        self.assertEqual((len(self.nets.posts), self.rows(a)[0]["state"]), (1, "sent"))

    def test_what_waited_too_long_is_dropped(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        self.later(7 * HOUR)
        self.go()
        self.assertEqual((self.nets.posts, self.rows(a)[0]["state"]), ([], "refused"))
        self.assertIn("6 hours", self.rows(a)[0]["said"])

    def test_after_a_lost_answer_nothing_is_sent_again_by_itself(self):
        for kind in ("telegram", "discord", "service"):
            for fault in (("after", "cut"), ("after", (502, {}))):
                with self.subTest(kind=kind, fault=fault):
                    n = len(self.nets.posts)
                    a = self.send(kind, fault)
                    self.later(2 * HOUR)
                    self.go()
                    self.assertEqual((len(self.nets.posts) - n, self.rows(a)[-1]["state"]), (1, "unclear"))

    def test_networks_that_know_our_mark_are_simply_asked_again(self):
        for kind in ("bluesky", "mastodon"):
            for fault in (("after", "cut"), ("after", (503, {})), ("before", "cut")):
                with self.subTest(kind=kind, fault=fault):
                    n = len(self.nets.posts)
                    a = self.send(kind, fault)
                    self.assertEqual(self.rows(a)[-1]["state"], "sending", "it may be there")
                    self.later(2 * MINUTE)
                    self.assertEqual(self.go(), ["done"])
                    self.assertEqual((len(self.nets.posts) - n, self.rows(a)[-1]["state"]), (1, "sent"))

    def test_mastodon_forgets_our_mark_after_an_hour_so_then_nothing_is_repeated(self):
        a = self.send("mastodon", ("after", "cut"))
        self.later(61 * MINUTE)
        self.go()
        self.assertEqual((len(self.nets.posts), self.rows(a)[0]["state"]), (1, "unclear"))

    def test_a_crash_in_the_middle_never_ends_in_a_second_post(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        self.later(lines.HOLD)
        j = self.core.jobs.lease("one", ["share.send"], 60_000)
        real = nets.post

        def post(*k, **w):
            real(*k, **w)
            raise KeyboardInterrupt  # the computer is switched off here
        with mock.patch.object(nets, "post", post), self.assertRaises(KeyboardInterrupt):
            lines.send(self.core, j)
        self.assertEqual(self.rows(a)[0]["state"], "sending")
        self.later(HOUR)
        self.core.jobs.reap()
        self.later(HOUR)
        self.go()
        self.assertEqual((len(self.nets.posts), self.rows(a)[0]["state"]), (1, "unclear"))
        self.assertEqual(self.out(self.rows(a)[0]["hot_id"], a), [a], "only a person who has looked sends it again")

    def test_too_many_posts_are_waited_out_as_long_as_the_network_says(self):
        for kind, fault in (("telegram", (429, {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 90", "parameters": {"retry_after": 90}})), ("discord", (429, {"message": "You are being rate limited.", "retry_after": 90.5, "global": False})),
                            ("mastodon", (429, {"error": "Too many requests"}, {"Retry_After": 90}))):
            with self.subTest(kind):
                a = self.send(kind, ("before", fault))
                self.assertEqual(self.rows(a)[-1]["state"], "waiting")
                self.later(80_000)
                self.assertEqual(self.go(), [])
                self.later(20_000)
                self.assertEqual(self.go(), ["done"])
                self.assertEqual(self.rows(a)[-1]["state"], "sent")

    def test_a_key_that_is_no_good_any_more_asks_for_a_new_one_once(self):
        for kind, key, new in (("telegram", BOT, {"key": "123456789:AAE-a_new_key_of_the_same_bot_9876543"}), ("discord", HOOK[1], {"address": f"https://discord.com/api/webhooks/{HOOK[0]}/new-token"}), ("bluesky", APP, {"key": "qrst-qrst-qrst-qrst"}), ("mastodon", TOKEN, {"key": "a-new-token"})):
            with self.subTest(kind):
                a = self.connect(kind)
                self.nets.good.discard(key)
                for n in range(2):
                    self.out(self.best(n)["id"], a) if n == 0 else None
                    self.go()
                self.assertEqual((self.acc(a)["status"], self.rows(a)[-1]["state"]), ("blocked", "refused"))
                self.assertEqual([r["ref"] for r in self.inbox()], [a])
                self.assertTrue(json.loads(self.inbox()[0]["next_action"])["view"], "post")
                with self.assertRaises(Conflict):
                    self.out(self.best()["id"], a)
                self.nets.good.add(next(iter(new.values())).split("/")[-1])
                self.assertEqual(self.connect(kind, **new), a)
                self.assertEqual((self.inbox(), self.acc(a)["status"]), ([], "connected"))
                n = len(self.nets.posts)
                self.out(self.best()["id"], a)
                self.go()
                self.assertEqual(len(self.nets.posts), n + 1)

    def test_a_no_to_one_clip_is_not_the_end_of_the_network(self):
        a = self.send("telegram", ("before", (400, {"ok": False, "error_code": 400, "description": "Bad Request: message is too long"})))
        self.assertEqual((self.rows(a)[0]["state"], self.acc(a)["status"]), ("refused", "connected"))
        self.assertIn("message is too long", self.rows(a)[0]["said"])

    def test_a_post_never_fails_in_silence(self):
        a = self.send("telegram", ("before", (400, {"ok": False, "error_code": 400, "description": "Bad Request: message is too long"})))
        got = lambda: [(x["title"], json.loads(x["next_action"])["view"]) for x in self.inbox()]
        self.assertEqual(got(), [("World Clips did not take a clip", "post")])
        self.assertIn("message is too long", self.inbox()[0]["cause"])
        self.assertEqual(state.build(self.core, self.ws, None)["home"]["decide"]["title"], "World Clips did not take a clip", "somebody who works from Home hears of it")
        self.out(self.best()["id"], a)
        self.go()
        self.assertEqual((self.rows(a)[-1]["state"], got()), ("sent", []), "the next one went through, so there is nothing left to tell")

    def test_an_answer_that_was_lost_asks_until_somebody_has_looked(self):
        a, x = self.connect(), self.best()
        self.nets.faults.append(("after", "cut"))
        self.out(x["id"], a)
        self.go()
        self.assertEqual((self.rows(a)[0]["state"], [i["title"] for i in self.inbox()]), ("unclear", ["Is the clip on World Clips?"]))
        self.out(self.best(1)["id"], a)
        self.go()
        self.assertEqual((self.rows(a)[-1]["state"], len(self.inbox())), ("sent", 1), "the next one going out does not answer it")
        with self.core.store.tx() as c:
            lines.there(self.core, c, self.ws, x["id"], a, self.owner)
        self.assertEqual(self.inbox(), [])

    def test_a_network_that_wants_days_of_rest_says_so_when_it_is_connected(self):
        self.nets.shut_for = 10 * 86_400
        for kind, form in (*((k, {}) for k in ("telegram", "discord", "bluesky", "mastodon")), ("buffer", MANY["buffer"])):
            with self.subTest(kind), self.assertRaisesRegex(Invalid, "nothing more for about 10 days"):
                self.connect(kind, **form)

    def test_what_the_person_stopped_is_no_news(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        self.core.stop.stop(f"ws:{self.ws}", self.owner, "desk", "lunch")
        self.go()
        self.assertEqual((self.rows(a)[0]["state"], self.inbox()), ("refused", []))


    def test_a_failed_sign_in_has_posted_nothing(self):
        a = self.connect("bluesky")
        self.out(self.best()["id"], a)
        self.nets.shut = 503
        self.assertEqual(self.go(), ["waits"])
        self.assertEqual((self.nets.posts, self.rows(a)[0]["state"], self.rows(a)[0]["sent_at"]), ([], "waiting", None))
        self.nets.shut = 0
        self.later(180_000)
        self.assertEqual((self.go(), len(self.nets.posts), self.rows(a)[0]["state"]), (["done"], 1, "sent"))

    def test_a_service_gets_a_short_text_as_well(self):
        """X takes 280 letters, and counts Korean and Japanese ones twice."""
        a = self.connect("service")
        with self.core.store.tx() as c:
            c.execute("UPDATE hot SET title=? WHERE id=?", ("가" * 300, x := self.best()["id"]))
        self.out(x, a)
        self.go()
        b = self.nets.posts[0][1]
        self.assertGreater(share.weigh(b["text"]), 280)
        self.assertTrue(200 < share.weigh(b["short"]) <= 280, share.weigh(b["short"]))
        self.assertIn(b["link"], b["short"])


class Back(LineCase):
    """Brought back on another computer. The row says `sending` and the backup has it before anything leaves, so nothing goes out twice."""

    def setUp(self) -> None:
        super().setUp()
        self.disk = Path(tempfile.mkdtemp(prefix="attn-disk-"))
        self.addCleanup(shutil.rmtree, self.disk, True)
        self.core.backup.protect(PASS, self.disk)

    def second(self):
        """The same installation on another computer, from what lies on the backup disk."""
        home = Path(tempfile.mkdtemp(prefix="attn-new-"))
        self.addCleanup(shutil.rmtree, home, True)
        backup.restore(self.disk, home / "data", PASS, clock=self.clock, kdf_n=2 ** 10)
        return self.open(home / "data")

    def test_the_computer_dies_right_after_a_post(self):
        a = self.connect()
        self.core.backup.make()
        self.out(self.best()["id"], a)
        self.go()
        self.assertEqual(len(self.nets.posts), 1)
        b = self.second()  # the last thing that the disk has seen is that the post was about to leave
        r = b.store.one("SELECT * FROM share WHERE place=?", a)
        self.assertEqual(r["state"], "unclear")
        self.assertIn("Look before you send it again", r["said"])

    def test_nothing_goes_out_there_until_somebody_signs_again(self):
        a = self.connect(when="hour")
        self.go()
        self.core.backup.make()
        self.out(self.best()["id"], a)
        b = self.second()
        self.assertEqual([r["state"] for r in b.store.all("SELECT state FROM share WHERE place=? ORDER BY rowid", a)][:1], ["sent"])
        self.assertIn("stopped", lines.why_not(b, b.store.c, self.ws, accounts.get(b.store.c, self.ws, a, line=True)))
        t = b.auth.login("owner", PASS, "desk")["token"]
        b.auth.step_up(t, PASS)
        recover.finish(b, t, self.ws)
        b.stop.resume(t, self.ws, "install", b.stop.state(self.ws, [])["scopes"]["install"]["epoch"])
        self.assertIn("suspended", lines.why_not(b, b.store.c, self.ws, accounts.get(b.store.c, self.ws, a, line=True)))
        n = len(self.nets.posts)
        lines.tick(b, self.ws)
        while work.one(b, "delivery", ["share.send"]):
            pass
        self.assertEqual(len(self.nets.posts), n)
        lines.tend(b)
        self.assertEqual(b.store.val("SELECT count(*) FROM inbox WHERE kind='line' AND resolved_at IS NULL"), 1)
        lines.allow(b, t, PASS, self.ws, a, "press", [])
        self.assertEqual(lines.why_not(b, b.store.c, self.ws, accounts.get(b.store.c, self.ws, a, line=True)), "", "the key came along in the locked backup, so one password is enough")
        self.assertEqual(b.store.val("SELECT count(*) FROM inbox WHERE kind='line' AND resolved_at IS NULL"), 0)

    def test_a_stop_while_the_disk_writes_the_record_still_counts(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        with mock.patch.object(self.core.backup, "flush", side_effect=lambda: self.core.stop.stop(f"ch:{a}", self.owner, "desk", "wait")):
            self.go()
        r = self.rows(a)[0]
        self.assertEqual((self.nets.posts, r["state"], r["sent_at"]), ([], "refused", None))
        self.assertIn("paused", r["said"])

    def test_without_the_record_on_the_disk_nothing_leaves(self):
        a = self.connect()
        self.out(self.best()["id"], a)
        with mock.patch.object(self.core.backup, "flush", side_effect=OSError("the disk is gone")):
            self.assertEqual(self.go(), ["waits"])
        self.assertEqual((self.nets.posts, self.rows(a)[0]["state"], self.rows(a)[0]["sent_at"]), ([], "waiting", None))
        self.later(6 * MINUTE)
        self.go()
        self.assertEqual(self.rows(a)[0]["state"], "sent")


class Alone(LineCase):
    """By itself: the best clip of the hour, the day or the week, inside the signed limits. Somebody has switched it on."""

    def hour(self, n: int = 1) -> None:
        """What the clock and the worker do every hour."""
        for _ in range(n):
            self.later(HOUR)
            self.read()
            lines.tick(self.core, self.ws)
            self.go()

    def test_nothing_goes_by_itself_until_somebody_says_so(self):
        self.connect()
        self.hour(3)
        self.assertEqual(self.nets.posts, [])

    def test_the_best_clip_of_the_hour_goes_out_every_hour(self):
        want = [x["url"] for x in share.listing(self.core, self.ws, "hour")["clips"][:1]]
        a = self.connect(when="hour")
        self.go()
        self.assertEqual([p["link_preview_options"]["url"] for p in self.nets.of("telegram")], want, "the first one goes at once, so that one sees it work")
        self.hour(3)
        urls = [p["link_preview_options"]["url"] for p in self.nets.of("telegram")]
        self.assertEqual((len(urls), len(set(urls))), (4, 4))
        self.assertEqual({r["by"] for r in self.rows(a)}, {self.core.auth.service(self.ws)})

    def test_every_six_hours_is_not_every_hour(self):
        self.connect(when="6h")
        self.go()
        self.hour(5)
        self.assertEqual(len(self.nets.posts), 1)
        self.hour(1)
        self.assertEqual(len(self.nets.posts), 2)

    def test_the_worker_does_it_right_after_it_has_read_the_lists(self):
        self.connect(when="hour")
        self.go()
        self.later(HOUR)
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "viral.hour", "viral.hour:test", {"force": True})
        while work.one(self.core, "w", ["viral.hour", "share.send"]):
            pass
        self.assertEqual(len(self.nets.posts), 2)

    def test_old_lists_are_not_shared(self):
        self.connect(when="hour")
        self.go()
        self.later(5 * HOUR)
        lines.tick(self.core, self.ws)
        self.go()
        self.assertEqual(len(self.nets.posts), 1)

    def test_it_stays_in_the_chosen_languages(self):
        self.connect(when="hour", langs=["ko"])
        self.go()
        self.hour(3)
        got = {self.core.store.val("SELECT lang FROM share WHERE url=?", p["link_preview_options"]["url"]) for p in self.nets.of("telegram")}
        self.assertEqual(got, {"ko"})

    def test_what_a_person_pasted_or_skipped_stays_out_of_it(self):
        with self.core.store.tx() as c:
            c.execute("UPDATE hot SET state='added' WHERE id=?", (share.listing(self.core, self.ws, "hour")["clips"][0]["id"],))
        x = share.listing(self.core, self.ws, "hour")["clips"]
        with self.core.store.tx() as c:
            share.skip(self.core, c, self.ws, x[1]["id"], self.owner)
        self.connect(when="hour")
        self.go()
        self.assertNotIn(self.nets.of("telegram")[0]["link_preview_options"]["url"], (x[0]["url"], x[1]["url"]))

    def test_it_neither_teaches_the_app_nor_takes_the_clip_from_the_persons_list(self):
        x = share.listing(self.core, self.ws, "hour")["clips"][0]
        a = self.connect(when="hour")
        self.go()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM taste"), 0)
        y = share.listing(self.core, self.ws, "hour")["clips"][0]
        self.assertEqual((y["id"], y["done"]), (x["id"], [a]), "it waits for the other networks, and says where it is already")

    def test_stop_pause_and_the_end_of_the_permission_hold_it(self):
        a = self.connect(when="hour")
        self.go()
        stop = self.core.stop.stop(f"ch:{a}", self.owner, "desk", "")
        self.hour(2)
        self.assertEqual((len(self.nets.posts), len(self.rows(a))), (1, 1))
        self.step_up()
        self.core.stop.resume(self.sess["token"], self.ws, f"ch:{a}", stop["epoch"])
        self.hour(1)
        self.assertEqual(len(self.nets.posts), 2)
        self.later(91 * DAY)
        with self.core.store.tx() as c:
            c.execute("UPDATE hot SET delete_by=delete_by+?", (92 * DAY,))
        self.hour(1)
        self.assertEqual(len(self.nets.posts), 2)

    def test_a_clip_that_was_refused_is_not_tried_every_hour(self):
        a = self.connect(when="hour")
        self.nets.faults.append(("before", (400, {"ok": False, "error_code": 400, "description": "Bad Request: wrong text"})))
        self.go()
        self.hour(1)
        r = self.rows(a)
        self.assertEqual([x["state"] for x in r], ["refused", "sent"])
        self.assertNotEqual(r[0]["url"], r[1]["url"])

    def test_the_choice_can_be_changed_and_it_says_when_the_next_one_goes(self):
        a = self.connect(when="hour")
        self.go()
        v = lines.view(self.core, self.ws)[0]
        self.assertEqual((v["when"], v["next"] > self.clock.now(), v["next"] <= self.clock.now() + 2 * HOUR), ("hour", True, True))
        lines.allow(self.core, self.sess["token"], PASS, self.ws, a, "press", [])
        self.hour(3)
        self.assertEqual((len(self.nets.posts), lines.view(self.core, self.ws)[0]["next"]), (1, None))


del LineCase
