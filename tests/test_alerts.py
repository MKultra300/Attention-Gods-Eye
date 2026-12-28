"""Being told when the app is closed: at once, once per cause, again when nobody acts, and never more than needed."""
from __future__ import annotations

import json
import os
import re
import stat
import unittest

from attn import alerts, work
from attn.deliver import desk
from attn.kernel.clock import DAY, HOUR, MINUTE, SECOND
from attn.kernel.errors import Invalid
from attn.kernel.incidents import open_item
from tests import receiver, story_support, test_server
from tests.support import CoreCase

SECRET = "T0k3n-only-the-owner-knows"


class Telling:
    """An address of one's own, and a worker that does what is due."""

    def route(self, status=200, kind: str = "web") -> list:
        url, got = receiver.serve(self, status)
        self.rid = alerts.add(self.core, self.ws, kind, f"{url}/{SECRET}" if kind == "web" else url.replace("/hook", "/") + self.name, self.owner)
        self.turn()
        got.clear()  # the first message, by which the owner sees that it arrives
        self.clock.advance(alerts.GAP)
        return got

    name = "k7wq-m3zt-9fxe-h2rb-t6vn"

    def report(self, cause="provider:gdelt", message="It did not answer three times."):
        with self.core.store.tx() as c:
            return self.core.incidents.report(c, self.ws, cause, message)

    def turn(self, ahead: int = 0) -> None:
        self.clock.advance(ahead)
        for _ in range(20):
            alerts.tend(self.core)
            if work.one(self.core, "test", ["alert.send"]) is None:
                return
        self.fail("alerts never end")

    def at(self, hour: int) -> None:
        """Go on to this hour of the day in the workspace's time zone (UTC here)."""
        self.clock.advance((hour * HOUR - self.clock.now() % DAY) % DAY)

    def rows(self, **eq) -> list[dict]:
        return [dict(r) for r in self.core.store.all("SELECT * FROM alert ORDER BY at,id") if all(r[k] == v for k, v in eq.items())]


class Address(Telling, CoreCase):
    def test_it_is_a_secret(self):
        self.route()
        self.assertNotIn(SECRET, "\n".join(self.core.store.c.iterdump()))
        shown = alerts.routes(self.core, self.ws)
        self.assertEqual([(r["kind"], r["shown"], r["ready"], r["last"]["state"]) for r in shown], [("web", "localhost", True, "sent")])
        self.assertNotIn(SECRET, json.dumps(shown))
        self.core.hand_over()
        for f in self.home.rglob("*"):
            if f.is_file() and f != self.home / "gateway/routes.json":
                self.assertNotIn(SECRET.encode(), f.read_bytes(), f)

    def test_the_supervisor_gets_what_it_needs_and_nobody_else_can_read_it(self):
        from gateway.__main__ import routes
        self.assertEqual(routes(self.home), [])
        self.route()
        self.core.hand_over()
        f = self.home / "gateway/routes.json"
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
        self.assertEqual([(r["kind"], r["url"].endswith("/" + SECRET), r["authorized"]) for r in routes(self.home)], [("web", True, True)])
        alerts.remove(self.core, self.ws, self.rid, self.owner)
        self.core.hand_over()
        self.assertEqual((routes(self.home), self.core.vault.has_secret(self.ws, f"alert/{self.rid}")), ([], False))

    def test_only_a_proper_https_address(self):
        for bad in ("http://example.org/x", "https://", "ftp://example.org", "https://user:pw@example.org/x", "https://exa mple.org/", "https://example.org:99999/", "javascript:alert(1)", "https://example.org/\nx", ""):
            with self.assertRaises(Invalid, msg=bad) as x:
                alerts.add(self.core, self.ws, "web", bad, self.owner)
            self.assertEqual(x.exception.code, "address", bad)
        self.assertEqual(alerts.routes(self.core, self.ws), [])

    def test_a_phone_name_is_hard_to_guess(self):
        a, b = alerts.topic(), alerts.topic()
        self.assertNotEqual(a, b)
        self.assertRegex(a, r"^[a-z0-9]{4}(-[a-z0-9]{4}){4}$")
        self.assertFalse(set(a) & set("01loi"), "easy to mistype on a phone")
        for bad in ("news", "x" * 65, "a b c d e f g h i j k", "../../../../../../etc"):
            with self.assertRaises(Invalid, msg=bad):
                alerts.add(self.core, self.ws, "phone", f"https://ntfy.sh/{bad}", self.owner)
        alerts.add(self.core, self.ws, "phone", f"https://ntfy.sh/{a}", self.owner)
        r = alerts.routes(self.core, self.ws)[0]
        self.assertNotIn(a, json.dumps(r))
        self.assertEqual(r["shown"], f"ntfy.sh, name ending in {a[-4:]}")

    def test_the_same_address_twice_is_one(self):
        for _ in range(2):
            alerts.add(self.core, self.ws, "web", "https://localhost:9/x", self.owner)
        self.assertEqual(len(alerts.routes(self.core, self.ws)), 1)

    def test_without_its_secret_it_says_so(self):
        """After a restore on another computer the addresses are known, their secrets are not."""
        self.route()
        self.core.vault.delete_secret(self.ws, f"alert/{self.rid}")
        self.report()
        self.turn()
        self.assertEqual([r["ready"] for r in alerts.routes(self.core, self.ws)], [False])


class Told(Telling, CoreCase):
    def test_one_cause_one_message_whatever_it_stops(self):
        got = self.route()
        with self.core.store.tx() as c:
            for i in range(50):
                j, _ = self.core.jobs.enqueue(c, self.ws, "story.refresh", f"k{i}", {})
                self.core.incidents.report(c, self.ws, "provider:gdelt", "It did not answer.", j)
        self.turn()
        self.turn()
        self.assertEqual(len(got), 1)
        m = got[0][1]
        self.assertEqual(m["title"], "An outside service is not answering")
        self.assertIn("50 jobs", m["text"])
        self.assertIn("Retry the held work", m["text"])
        self.assertEqual([(r["state"], r["told"]) for r in self.rows(kind="line")], [("sent", 1)])

    def test_nothing_private_goes_out(self):
        got = self.route()
        self.report("provider:gdelt", "https://example.org/?key=abc123 answered 500 for Nguyen Van A")
        with self.core.store.tx() as c:
            open_item(c, self.clock.now(), self.ws, "op:1", "delivery", "op", "1", "Not sent: Mai’s secret plan", "Mai did not agree", "Channel Mai", {"label": "Ask Mai", "view": "deliveries"}, "high")
        self.turn()
        self.assertEqual(len(got), 1)
        self.assertNotRegex(json.dumps(got[0][1]), "abc123|Nguyen|example.org|Mai|Sky Desk")

    def test_it_says_so_again_when_nobody_acts_and_at_most_three_times(self):
        got = self.route()
        self.report()
        self.turn()
        self.turn(2 * HOUR - MINUTE)
        self.assertEqual(len(got), 1)
        self.turn(2 * MINUTE)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[1][1]["title"], "Still open: An outside service is not answering")
        self.turn(11 * HOUR)
        self.assertEqual(len(got), 3)
        for _ in range(3):
            self.turn(DAY)
        self.assertEqual([x[1]["title"] for x in got[3:]], ["1 decision is waiting"] * 3)  # from then on only the line of the day

    def test_urgent_things_are_repeated_sooner(self):
        got = self.route()
        self.report("disk:full", "No space left.")
        self.turn()
        self.turn(31 * MINUTE)
        self.assertEqual(len(got), 2)

    def test_solved_by_itself_is_said_once_and_only_to_who_was_told(self):
        got = self.route()
        self.report()
        self.turn()
        with self.core.store.tx() as c:
            self.core.incidents.resolve(c, self.ws, "provider:gdelt", "It answers again.")
        self.turn(alerts.GAP)
        self.turn(5 * HOUR)
        self.assertEqual([x[1]["title"] for x in got][1:], ["Solved: An outside service is not answering"])
        self.report("media:x")
        with self.core.store.tx() as c:
            self.core.incidents.resolve(c, self.ws, "media:x", "Gone before anybody was told.")
        self.turn(alerts.GAP)
        self.assertEqual(len(got), 2)

    def test_what_was_solved_while_nobody_could_be_told_is_not_news(self):
        got = self.route([200, 503, 200])
        self.report()
        self.turn()
        with self.core.store.tx() as c:
            self.core.incidents.resolve(c, self.ws, "provider:gdelt", "It answers again.")
        self.turn(alerts.GAP)
        self.assertEqual(len(got), 1, "only the try that failed")

    def test_what_is_solved_on_the_way_is_left_out(self):
        got = self.route()
        self.report("provider:a")
        self.report("media:b")
        alerts.tend(self.core)
        with self.core.store.tx() as c:
            self.core.incidents.resolve(c, self.ws, "media:b", "It works again.")
        self.turn()
        self.turn(alerts.GAP)
        self.assertEqual([x[1]["title"] for x in got], ["An outside service is not answering"])

    def line(self, dedupe="op:1", severity="high", deadline=None):
        with self.core.store.tx() as c:
            return open_item(c, self.clock.now(), self.ws, dedupe, "delivery", "op", "1", "Not sent: x", "y", "z", {"label": "Look", "view": "deliveries"}, severity, deadline)

    def test_with_a_deadline_the_third_message_is_the_last_call(self):
        got, t = self.route(), self.clock.now()
        self.line(deadline=t + 40 * HOUR)
        for h in range(41):
            self.clock.set(t + h * HOUR)
            self.turn()
        said = [x[1]["title"] for x in got if "decision" not in x[1]["title"]]
        self.assertEqual(said, ["A post did not go out", "Still open: A post did not go out", "Last call: A post did not go out"])
        self.assertIn("Decide before ", got[0][1]["text"])

    def test_what_is_too_late_is_no_longer_urgent(self):
        got = self.route()
        self.line(deadline=self.clock.now() - MINUTE)
        self.turn()
        self.assertEqual(got, [])

    def test_the_line_of_the_day_does_not_repeat_what_was_said_this_morning(self):
        got = self.route()
        self.at(8)
        self.line()
        self.turn()
        self.at(9)
        self.turn()
        self.assertEqual([x[1]["title"] for x in got], ["A post did not go out"])

    def test_what_a_person_closes_needs_no_message(self):
        got = self.route()
        self.report()
        self.turn()
        with self.core.store.tx() as c:
            self.core.incidents.resolve(c, self.ws, "provider:gdelt", "I fixed it.", self.owner)
        self.turn(5 * HOUR)
        self.assertEqual(len(got), 1)
        self.report()  # it comes back: that is news again
        self.turn(alerts.GAP)
        self.assertEqual(len(got), 2)

    def test_several_at_once_are_one_message(self):
        got = self.route()
        for i in range(5):
            self.report(f"provider:p{i}")
        self.turn()
        self.assertEqual((len(got), got[0][1]["title"]), (1, "5 things need you"))
        self.assertEqual(len(self.rows(kind="line", state="sent")), 5)

    def test_news_of_ten_minutes_travel_together_but_not_what_is_critical(self):
        got = self.route()
        self.report("provider:a")
        self.turn()
        self.report("media:b")
        self.turn(MINUTE)
        self.assertEqual(len(got), 1)
        self.report("disk:full")
        self.turn(MINUTE)
        self.assertEqual((len(got), got[1][1]["title"]), (2, "2 things need you"))

    def test_someone_who_works_on_it_is_left_alone(self):
        got = self.route()
        i = self.report()
        self.turn()
        with self.core.store.tx() as c:
            self.core.incidents.retry(c, self.ws, i, self.owner)
        self.turn(3 * HOUR)
        self.assertEqual(len(got), 1)

    def test_quiet_lines_come_together_once_a_day(self):
        got = self.route()
        self.at(10)
        with self.core.store.tx() as c:
            for i in range(3):
                open_item(c, self.clock.now(), self.ws, f"x{i}", "proposal", "proposal", f"p{i}", f"Suggestion {i}", "why", "none", {"label": "Look", "view": "inbox"})
        self.turn()
        self.turn(10 * HOUR)
        self.assertEqual(got, [])
        self.at(8)
        self.turn()
        self.assertEqual(got, [])
        self.at(9)
        self.turn()
        self.turn(5 * HOUR)
        self.assertEqual([x[1]["title"] for x in got], ["3 decisions are waiting"])
        self.at(9)
        self.turn()
        self.assertEqual(len(got), 2)

    def test_the_day_follows_the_clock_of_the_workspace(self):
        got = self.route()
        with self.core.store.tx() as c:
            c.execute("UPDATE workspace SET tz='Asia/Ho_Chi_Minh' WHERE id=?", (self.ws,))
            open_item(c, self.clock.now(), self.ws, "x", "proposal", "proposal", "p", "Suggestion", "why", "none", {"label": "Look", "view": "inbox"})
        self.at(1)  # 08:00 there
        self.turn()
        self.assertEqual(got, [])
        self.at(2)
        self.turn()
        self.assertEqual(len(got), 1)


class Phone(Telling, CoreCase):
    def test_how_loud_it_is(self):
        got = self.route(kind="phone")
        self.at(12)
        self.report()
        self.turn()
        path, m, head = got[0]
        self.assertEqual((path, m["topic"], m["priority"], set(m)), ("/", self.name, 4, {"topic", "title", "message", "priority"}))
        self.assertNotIn(self.name, json.dumps(head))
        self.report("disk:full")
        self.turn()
        self.assertEqual(got[1][1]["priority"], 5)

    def test_at_night_only_urgent_things_make_a_sound(self):
        got = self.route(kind="phone")
        self.at(3)
        self.report("source:gdelt")
        self.turn()
        self.assertEqual(got[0][1]["priority"], 2)
        self.at(12)
        self.report("source:sky")
        self.turn()
        self.assertEqual(got[-1][1]["priority"], 3)
        self.at(3)
        self.report("provider:youtube")
        self.turn()
        self.assertEqual(got[-1][1]["priority"], 4)


class Faults(Telling, CoreCase):
    def test_a_busy_address_is_tried_again(self):
        got = self.route([200, 503, 503, 200])
        self.report()
        self.turn()
        self.assertEqual([(r["state"], r["attempts"]) for r in self.rows(kind="line")], [("pending", 1)])
        self.turn(70 * SECOND)
        self.turn(6 * MINUTE)
        self.assertEqual((len(got), [r["state"] for r in self.rows(kind="line")]), (3, ["sent"]))
        self.assertIsNone(self.core.store.val("SELECT 1 FROM inbox WHERE kind='alerts'"))

    def test_an_address_that_never_answers_is_said_in_the_app(self):
        got = self.route([200, 404])
        self.report()
        for ahead in (0, 70 * SECOND, 6 * MINUTE, HOUR):
            self.turn(ahead)
        self.assertEqual(len(got), 3)
        r = self.rows(kind="line")[0]
        self.assertEqual((r["state"], r["attempts"]), ("failed", 3))
        self.assertIn("404", r["detail"])
        self.assertNotIn(SECRET, r["detail"])
        line = self.core.store.one("SELECT * FROM inbox WHERE kind='alerts' AND resolved_at IS NULL")
        self.assertIn("do not reach you", line["title"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 1, "a broken alarm is no reason for another alarm")

    def test_when_it_works_again_the_line_goes(self):
        got = self.route([200, 404, 404, 404, 200])
        self.report()
        for ahead in (0, 70 * SECOND, 6 * MINUTE):
            self.turn(ahead)
        self.assertIsNotNone(self.core.store.one("SELECT 1 FROM inbox WHERE kind='alerts' AND resolved_at IS NULL"))
        self.turn(2 * HOUR)
        self.assertEqual((len(got), got[3][1]["title"]), (4, "An outside service is not answering"), "nobody has heard of it yet, so it is not “still” open")
        self.assertIsNone(self.core.store.one("SELECT 1 FROM inbox WHERE kind='alerts' AND resolved_at IS NULL"))

    def test_without_an_address_nothing_is_pretended(self):
        self.report()
        self.turn()
        self.assertEqual(self.rows(), [])

    def test_a_brought_back_installation_says_nothing_by_itself(self):
        got = self.route()
        self.report()
        with self.core.store.tx() as c:
            c.execute("INSERT OR REPLACE INTO meta VALUES('mode','recovering')")
        self.turn(3 * HOUR)
        self.assertEqual((got, self.rows(kind="line"), self.core.store.val("SELECT count(*) FROM job WHERE kind='alert.send' AND state='queued'")), ([], [], 0), "nothing may wait for the moment the owner says go")

    def test_a_worker_that_dies_while_sending_leaves_nothing_stuck(self):
        got = self.route()
        self.report()
        alerts.tend(self.core)
        j = self.core.jobs.lease("dies", ["alert.send"], 90 * SECOND)
        self.assertIsNotNone(j)
        self.clock.advance(2 * MINUTE)
        self.core.jobs.reap()
        for _ in range(4):
            self.turn(2 * MINUTE)
        self.assertGreaterEqual(len(got), 1)
        self.assertEqual({r["state"] for r in self.rows(kind="line") if r["told"]}, {"sent"})


class Ready(Telling, story_support.StoryCase):
    """The default is Review: a finished video waits for a yes. The inbox has to say so, and so does the alert."""

    def lines(self) -> list[dict]:
        return desk.inbox(self.core.store.c, self.ws, self.clock.now())

    def test_a_finished_video_is_a_line_of_the_inbox(self):
        self.assertEqual([x for x in self.lines() if x["kind"] == "review"], [])
        e = self.make("storm", "en")
        x = next(x for x in self.lines() if x["kind"] == "review")
        s = self.core.store.one("SELECT * FROM story WHERE id=?", e["story_id"])
        self.assertEqual((x["id"], x["deadline"], x["next_action"]["view"], x["next_action"]["ref"]), (f"review:{s['id']}", s["expires_at"], "edition", e["id"]))
        self.assertIn(s["title"][:20], x["title"])
        self.assertIn("English", x["cause"])
        self.pass_review(e)
        self.assertTrue([x for x in self.lines() if x["kind"] == "review"], "passed by a reader, but not approved for a place yet")

    def test_it_goes_when_it_is_decided_or_the_story_is_over(self):
        e = self.make("storm", "en")
        s = self.core.store.one("SELECT * FROM story WHERE id=?", e["story_id"])
        self.clock.set(s["expires_at"] + 1)
        self.assertEqual([x for x in self.lines() if x["kind"] == "review"], [])
        self.clock.set(s["expires_at"] - HOUR)
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET state='held' WHERE id=?", (e["id"],))
        self.assertEqual([x for x in self.lines() if x["kind"] == "review"], [])

    def test_home_does_not_say_that_nothing_waits(self):
        from attn.server import state
        self.make("storm", "en")
        h = state.build(self.core, self.ws, None)["home"]["decide"]
        self.assertNotEqual((h["n"], h["title"]), (0, "Nothing needs a decision"))

    def test_home_and_the_inbox_count_the_same_videos(self):
        from attn.server import state
        e = self.make("storm", "en")
        n = lambda: state.build(self.core, self.ws, None)["home"]["ships"]["title"]  # noqa: E731
        self.assertEqual(n(), "1 finished video waits for your review")
        self.clock.set(self.core.store.val("SELECT expires_at FROM story WHERE id=?", e["story_id"]) + 1)
        self.assertEqual(n(), "Nothing is planned", "its story is over: there is nothing left to review")

    def test_the_languages_nobody_here_reads_are_named(self):
        self.languages("en", "hi")
        self.make("storm", "en")
        self.make("storm", "hi")
        with self.core.store.tx() as c:
            c.execute("UPDATE membership SET langs='[\"en\"]' WHERE workspace_id=?", (self.ws,))
        x = next(x for x in self.lines() if x["kind"] == "review")
        self.assertRegex(x["cause"], "Nobody here .*Hindi")

    def test_one_message_when_the_story_is_done_and_one_before_it_ends(self):
        got = self.route()
        e = self.make("storm", "en")
        with self.core.store.tx() as c:  # another language is still being made
            c.execute("INSERT INTO edition(id,workspace_id,story_id,lang,revision,state,voice,script,meta,files,qc,created_at,updated_at,version) SELECT 'ed_more',workspace_id,story_id,'ko',1,'rendering',voice,script,meta,files,qc,created_at,updated_at,1 FROM edition WHERE id=?", (e["id"],))
        self.turn(alerts.GAP)
        self.assertEqual(got, [])
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET state='review' WHERE id='ed_more'")
        self.turn(MINUTE)
        self.assertEqual([x[1]["title"] for x in got], ["2 videos are ready for your yes"])
        self.turn(HOUR)
        self.assertEqual(len(got), 1)
        end = self.core.store.val("SELECT expires_at FROM story WHERE id=?", e["story_id"])
        self.clock.set(end - 2 * HOUR + MINUTE)
        self.turn()
        self.assertEqual((len(got), got[-1][1]["title"]), (2, "Last call: 2 videos are ready for your yes"))


class InTheApp(test_server.Served):
    def alerts(self, web=None) -> list[dict]:
        return (web or self.web).get(f"{self.W}/health")[1]["alerts"]

    def test_add_try_confirm_remove(self):
        url, got = receiver.serve(self)
        self.assertEqual(self.do("alert.web", {"url": f"{url}/{SECRET}", "sure": False})[0], 422)
        s, r, _ = self.do("alert.web", {"url": f"{url}/{SECRET}", "sure": True})
        self.assertEqual(s, 200, r)
        alerts.tend(self.core)
        work.one(self.core, "test", ["alert.send"])
        self.assertEqual(len(got), 1, "a first message is sent at once, so that the owner can see it arrive")
        a = self.alerts()[0]
        self.assertEqual((a["shown"], a["last"]["state"], a["confirmed_at"]), ("localhost", "sent", None))
        self.assertNotIn(SECRET, json.dumps(self.alerts()))
        self.assertEqual(self.do("alert.arrived", {"id": a["id"]})[0], 200)
        self.assertTrue(self.alerts()[0]["confirmed_at"])
        self.assertEqual(self.do("alert.remove", {"id": a["id"]})[0], 200)
        self.assertEqual(self.alerts(), [])
        self.assertEqual(self.do("alert.test", {"id": a["id"]})[0], 404)

    def test_only_the_owner_chooses_and_others_do_not_see_where(self):
        self.assertEqual(self.do("alert.web", {"url": "https://localhost:9/x", "sure": True})[0], 200)
        for role in ("operator", "reviewer", "readonly"):
            self.person(role)
            w = self.browser(role)
            self.assertEqual(self.do("alert.desktop", {"sure": True}, w)[0], 403, role)
            self.assertEqual(self.do("alert.remove", {"id": self.alerts()[0]["id"]}, w)[0], 403, role)
            self.assertEqual([(a["kind"], a["shown"]) for a in self.alerts(w)], [("web", "")], role)

    def test_the_form_for_the_phone_suggests_a_name_nobody_guesses(self):
        f = {x["name"]: x for x in self.web.get(f"{self.W}/form/alert.phone")[1]["fields"]}
        self.assertRegex(f["topic"]["value"], r"^[a-z0-9-]{24}$")
        self.assertTrue(re.search("ntfy", json.dumps(f)))

    def test_nobody_reaches_the_address_of_another_workspace(self):
        self.assertEqual(self.do("alert.web", {"url": "https://localhost:9/x", "sure": True})[0], 200)
        a = self.alerts()[0]["id"]
        with self.assertRaises(Exception):
            alerts.remove(self.core, "ws_other", a, "x")
        self.assertEqual(len(self.alerts()), 1)


if __name__ == "__main__":
    unittest.main()
