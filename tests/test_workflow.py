"""The workflow: what is made in which language, who looks at it, where it goes. Can a loop, a dead end or a way around the checks ever come into force?
And does a change, or taking it back, do anything twice?"""
from __future__ import annotations

import hashlib
import json
import random
import unittest

from attn import flow, install
from attn.data import assets
from attn.deliver import accounts, desk, gate, ops
from attn.kernel.clock import DAY, HOUR, MINUTE
from attn.kernel.errors import Conflict, Denied, Invalid
from attn.story import stories
from tests import test_server as web
from tests.story_support import NOW, SCORES, StoryCase
from tests.support import CoreCase

VOICE = "voice:house"


def dest(**kw) -> dict:
    return {"who": "person", "visibility": "private", "daily": 3, "spacing_h": 4, "quiet": [["22:00", "07:00"]], "times": [], "after": [], **kw}


def rules(**kw) -> dict:
    r = {"stories_per_day": 3, "hours": ["00:00", "24:00"],
         "kinds": {"storm": {"gap_h": 24, "langs": ["en", "ko"], "texts": {}}, "moon": {"gap_h": 480, "langs": ["en"], "texts": {}}},
         "langs": {"en": {"voice": VOICE, "every": True, "to": ["a1", "a2"]}, "ko": {"voice": VOICE, "every": True, "to": ["a2"]}},
         "dests": {"a1": dest(), "a2": dest(after=["a1"], times=["18:30"])}}
    r.update(kw)
    return r


class Shape(unittest.TestCase):
    """The drawing alone, without any data."""

    def codes(self, g: dict) -> list[str]:
        return sorted({p["code"] for p in flow.parse(g)[1]})

    def edge(self, g: dict, *add, drop=()) -> dict:
        return {**g, "edges": [e for e in g["edges"] if tuple(e) not in {tuple(d) for d in drop}] + [list(a) for a in add]}

    def test_a_drawing_says_exactly_what_the_rules_say(self):
        r = rules()
        g = flow.draw(r)
        self.assertEqual(flow.parse(g), (r, []))
        self.assertEqual(flow.parse(json.loads(json.dumps(g)))[0], r)
        shuffled = {**g, "steps": g["steps"][::-1], "edges": g["edges"][::-1]}
        self.assertEqual(flow.parse(shuffled)[0], r)

    def test_a_loop_is_refused_and_named(self):
        g = self.edge(flow.draw(rules()), ("to.a2", "to.a1"))
        r, p = flow.parse(g, {"a1": "Main channel", "a2": "Second channel"})
        self.assertIsNone(r)
        loop = [x for x in p if x["code"] == "loop"]
        self.assertEqual(len(loop), 1)
        for name in ("Main channel", "Second channel"):
            self.assertIn(name, loop[0]["text"])
        self.assertIn("loop", self.codes(self.edge(flow.draw(rules()), ("review.ko", "lang.ko"))))
        self.assertIn("loop", self.codes(self.edge(flow.draw(rules()), ("to.a1", "to.a1"))))

    def test_there_is_no_way_around_a_check(self):
        g = flow.draw(rules())
        for a, b, words in (("lang.ko", "to.a1", ("check", "reader", "approval")), ("lang.ko", "approve.a1", ("check", "reader")), ("check.ko", "approve.a1", ("reader",)), ("review.ko", "to.a1", ("approval",)),
                            ("lang.ko", "review.ko", ("check",)), ("story.moon", "lang.ko", ("facts",)), ("find", "lang.ko", ("facts",)), ("verify.moon", "review.ko", ("check",)), ("find", "to.a1", ("facts", "check", "reader", "approval"))):
            r, p = flow.parse(self.edge(g, (a, b)))
            skip = [x for x in p if x["code"] == "skip"]
            self.assertTrue(r is None and len(skip) == 1, (a, b, p))
            for w in words:
                self.assertIn(w, skip[0]["text"].lower(), (a, b))

    def test_a_step_that_is_taken_out_is_missed(self):
        for gone in ("check.ko", "review.ko", "verify.storm", "approve.a2", "find"):
            g = flow.draw(rules())
            g = {**g, "steps": [s for s in g["steps"] if s["id"] != gone], "edges": [e for e in g["edges"] if gone not in e]}
            r, p = flow.parse(g)
            self.assertTrue(r is None and p, gone)
        g = flow.draw(rules())
        self.assertIsNone(flow.parse(self.edge(g, drop=[("lang.ko", "check.ko")]))[0])

    def test_the_check_of_another_language_does_not_count(self):
        g = self.edge(flow.draw(rules()), ("lang.ko", "check.en"), drop=[("lang.ko", "check.ko")])
        self.assertIn("mismatch", self.codes(g))

    def test_a_language_needs_a_beginning_and_an_end(self):
        g = flow.draw(rules())
        r, p = flow.parse(self.edge(g, drop=[("review.ko", "approve.a2")]))
        self.assertIsNone(r)
        self.assertEqual([x["code"] for x in p], ["unmapped"])
        self.assertIn("Korean", p[0]["text"])
        r, p = flow.parse(self.edge(g, drop=[("verify.storm", "lang.ko")]))
        self.assertEqual((r, [x["code"] for x in p]), (None, ["unmapped"]))
        empty = rules(langs={}, kinds={}, dests={"a1": dest()})
        self.assertEqual(flow.parse(flow.draw(empty)), (empty, []), "making nothing at all is allowed")

    def test_rules_with_impossible_values_are_refused(self):
        for bad in (rules(stories_per_day=-1), rules(stories_per_day=21), rules(stories_per_day=True), rules(stories_per_day="3"), rules(hours=["08:00", "25:00"]), rules(hours=["08:00"]), rules(hours=["08:00", "08:00"]),
                    rules(dests={"a1": dest(), "a2": dest(daily=-1)}), rules(dests={"a1": dest(), "a2": dest(visibility="everyone")}), rules(dests={"a1": dest(), "a2": dest(who="me")}),
                    rules(dests={"a1": dest(), "a2": dest(quiet=[["22:00"]])}), rules(dests={"a1": dest(), "a2": dest(times=["6pm"])}), rules(dests={"a1": dest(), "a2": dest(spacing_h=1000)}),
                    rules(kinds={"storm": {"gap_h": -1, "langs": ["en", "ko"], "texts": {}}}), rules(langs={"en": {"voice": "", "every": True, "to": ["a1"]}, "ko": {"voice": VOICE, "every": "no", "to": ["a2"]}})):
            r, p = flow.parse(flow.draw(bad))
            self.assertTrue(r is None and "value" in [x["code"] for x in p], bad)

    def test_what_nobody_knows_is_refused(self):
        g = flow.draw(rules())
        for bad in ({}, {"schema": "attn.flow.v1"}, [], "x", {**g, "schema": "attn.flow.v2"}, {**g, "steps": g["steps"] + [{"id": "x", "kind": "publish_now"}]}, {**g, "steps": g["steps"] + [g["steps"][0]]},
                    {**g, "edges": g["edges"] + [["find", "nowhere"]]}, {**g, "edges": g["edges"] + ["find"]}, {**g, "steps": [{**s, "secret": 1} for s in g["steps"]]},
                    {**g, "steps": [{**s, "of": "war"} if s["id"] == "story.storm" else s for s in g["steps"]]}, {**g, "steps": [{**s, "of": "xx"} if s["id"] == "lang.ko" else s for s in g["steps"]]},
                    {**g, "steps": g["steps"] * 200}, {**g, "extra": 1}):
            r, p = flow.parse(bad)
            self.assertTrue(r is None and p, str(bad)[:80])

    def test_a_thousand_random_drawings(self):
        """Whatever is drawn: if it is accepted, there is no loop, and every way to a destination leads through facts, check, reader and approval, in this order and in one language."""
        rnd, accepted = random.Random(28), 0
        base = flow.draw(rules())
        ids = [s["id"] for s in base["steps"]]
        for i in range(1000):
            g = json.loads(json.dumps(base))
            for _ in range(rnd.choice((0, 1, 1, 2, 5))):
                if rnd.random() < 0.5:
                    g["edges"].append([rnd.choice(ids), rnd.choice(ids)])
                elif g["edges"]:
                    g["edges"].pop(rnd.randrange(len(g["edges"])))
            r, p = flow.parse(g)
            if r is None:
                self.assertTrue(p)
                continue
            accepted += 1
            step, after = {s["id"]: s for s in g["steps"]}, {}
            for a, b in g["edges"]:
                after.setdefault(a, set()).add(b)
            todo = [("find",)]
            while todo:
                way = todo.pop()
                self.assertLess(len(way), 20, "a loop")
                for n in after.get(way[-1], ()):
                    self.assertNotIn(n, way)
                    if step[n]["kind"] == "destination" and step[way[-1]]["kind"] != "destination":
                        kinds = [step[x]["kind"] for x in way]
                        self.assertEqual(kinds, ["find", "story", "verify", "language", "check", "review", "approve"])
                        self.assertEqual(len({step[x]["of"] for x in way[3:6]}), 1)
                    todo.append((*way, n))
            self.assertEqual(flow.parse(flow.draw(r))[0], r)
        self.assertGreater(accepted, 150)


class FlowCase(StoryCase):
    def setUp(self) -> None:
        super().setUp()
        self.f = flow.Flow(self.core)
        self.step_up()
        self.tok = self.sess["token"]

    def now(self) -> dict:
        return flow.read(self.core.store.c, self.ws)

    def edit(self, fn, by=None) -> dict:
        """Change the draft the way the page does: read it, change it, send it back with what was seen."""
        v = self.f.view(self.ws)
        r = json.loads(json.dumps(flow.parse((v["draft"] or v["now"])["graph"])[0]))
        fn(r)
        return self.f.save(self.ws, by or self.owner, flow.draw(r), (v["draft"] or {}).get("sha", ""))

    def activate(self, only=None, **kw) -> dict:
        self.step_up()
        return self.f.activate(self.sess["token"], self.ws, self.f.view(self.ws)["draft"]["sha"], only=only, **kw)

    def add(self, r: dict, lang: str, *to: str, kinds=("storm", "moon")) -> None:
        r["langs"][lang] = {"voice": assets.HOUSE_VOICE, "every": True, "to": sorted(to)}
        for k in kinds:
            r["kinds"][k]["langs"] = sorted({*r["kinds"][k]["langs"], lang})

    def package(self) -> str:
        return self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", self.ws)

    def everything(self) -> str:
        """A fingerprint of the whole database, except the clock-driven tables nobody touches here."""
        h = hashlib.sha256()
        for (t,) in self.core.store.c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1").fetchall():
            for r in self.core.store.c.execute(f"SELECT * FROM {t}").fetchall():
                h.update(repr(tuple(r)).encode())
        return h.hexdigest()

    def made(self) -> list[tuple]:
        return sorted(tuple(r) for r in self.core.store.all("SELECT s.kind,e.lang,e.revision,e.state FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=?", self.ws))


class InForce(FlowCase):
    def test_a_new_workspace_starts_in_english_and_waits_for_people(self):
        r = self.now()
        self.assertEqual((list(r["langs"]), r["stories_per_day"], set(r["kinds"])), (["en"], 3, set(stories.ORDER)))
        self.assertEqual({d["who"] for d in r["dests"].values()}, {"person"})
        self.assertEqual(self.f.problems(self.core.store.c, self.ws, r), [])
        v = self.f.view(self.ws)
        self.assertEqual((v["now"]["version"], v["draft"], [x["state"] for x in v["versions"]]), (1, None, ["active"]))
        self.assertEqual(flow.parse(v["now"]["graph"])[0], r)
        install.workspace(self.core, self.ws)
        self.assertEqual(self.f.view(self.ws)["now"]["version"], 1, "starting again adds nothing")

    def test_a_change_on_another_page_becomes_a_version_too(self):
        a = self.account(mode="review")
        self.assertEqual(self.f.view(self.ws)["now"]["version"], 2)
        with self.core.store.tx() as c:
            accounts.update(c, self.clock.now(), self.ws, self.owner, a, accounts.get(c, self.ws, a)["version"], mode="observe", quiet=[["21:00", "08:00"]])
        v = self.f.view(self.ws)
        self.assertEqual((v["now"]["version"], v["now"]["by"]), (3, self.owner))
        self.assertEqual((self.now()["dests"][a]["who"], self.now()["dests"][a]["quiet"]), ("nobody", [["21:00", "08:00"]]))
        self.assertEqual(flow.parse(v["now"]["graph"])[0], self.now())
        with self.core.store.tx() as c:
            accounts.update(c, self.clock.now(), self.ws, self.owner, a, accounts.get(c, self.ws, a)["version"], label="Only another name")
        self.assertEqual(self.f.view(self.ws)["now"]["version"], 3, "a name is not a rule")

    def test_what_is_written_is_what_acts(self):
        a = self.account(langs=["en"], visibility_max="private")
        r = self.now()
        self.add(r, "ko", a, self.package())
        r["dests"][a] = dest(who="autopilot", visibility="unlisted", daily=2, spacing_h=6.5, quiet=[["23:00", "06:00"]], times=["09:15", "18:00"], after=[self.package()])
        r["stories_per_day"], r["hours"] = 5, ["06:00", "22:00"]
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)
        self.assertEqual(self.now(), r)
        x = accounts.get(self.core.store.c, self.ws, a)
        self.assertEqual((x["mode"], x["langs"], x["visibility_max"], x["daily_cap"], x["spacing_ms"], x["quiet"]), ("autopilot", ["en", "ko"], "unlisted", 2, 6.5 * HOUR, [["23:00", "06:00"]]))

    def test_the_first_film_finds_the_pictures_it_needs(self):
        """A desk that made no films fetched no pictures of the Sun. Now it needs those of the last days."""
        asked = lambda: self.core.store.val("SELECT count(*) FROM job WHERE kind='goes.backfill' AND key LIKE 'backfill:%:%'")  # noqa: E731
        for n, want in ((0, 0), (2, 1), (4, 1), (0, 1), (1, 2)):
            self.edit(lambda r: r.update(stories_per_day=n))
            self.activate()
            self.assertEqual(asked(), want, n)

    def test_a_language_goes_only_where_the_drawing_says(self):
        """The channel once said it takes Korean, but the drawing connects Korean only to the package. Nothing may widen without being shown."""
        a = self.account(langs=["en", "ko"])
        self.assertNotIn("ko", self.now()["langs"])
        self.edit(lambda r: self.add(r, "ko", self.package()))
        self.assertNotIn("Test channel", " ".join(x["text"] for x in self.f.view(self.ws)["draft"]["differences"]))
        self.activate()
        self.assertEqual(accounts.get(self.core.store.c, self.ws, a)["langs"], ["en"])

    def test_production_follows_the_routes(self):
        a = self.account(langs=["en"])
        r = self.now()
        self.add(r, "ko", a, kinds=("moon",))
        r["kinds"]["storm"]["langs"] = ["en"]
        del r["kinds"]["quiet_sun"]
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)
        self.refresh()
        self.assertEqual([m[:2] for m in self.made()], [("moon", "en"), ("moon", "ko"), ("storm", "en"), ("sunrise", "en")], "the next kind takes the free place")

    def test_nothing_is_made_for_a_destination_that_only_watches(self):
        r = self.now()
        r["dests"][self.package()]["who"] = "nobody"
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)
        self.refresh()
        self.assertEqual(self.made(), [])

    def test_films_are_made_only_in_their_hours(self):
        r = self.now()
        r["hours"] = ["01:00", "05:00"]  # it is 13:30 UTC
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)
        self.refresh()
        self.assertEqual(self.made(), [])
        r["hours"] = ["12:00", "05:00"]
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)
        self.refresh()
        self.assertEqual(len(self.made()), 3)


class Drafts(FlowCase):
    def test_a_draft_changes_nothing_that_is_in_force(self):
        before = self.now()
        d = self.edit(lambda r: (self.add(r, "ko", self.package()), r.update(stories_per_day=1)))
        self.assertEqual((d["problems"], self.now()), ([], before))
        self.refresh()
        self.assertEqual({m[1] for m in self.made()}, {"en"})
        said = " ".join(x["text"] for x in d["differences"])
        for w in ("Korean", "Stories a day: 3 → 1", "Download package"):
            self.assertIn(w, said)

    def test_two_windows_do_not_overwrite_each_other(self):
        v = self.f.view(self.ws)
        g = v["now"]["graph"]
        self.edit(lambda r: r.update(stories_per_day=2))
        with self.assertRaises(Conflict) as e:
            self.f.save(self.ws, self.owner, {**g, "limits": {**g["limits"], "stories_per_day": 9}}, "")
        self.assertEqual(e.exception.code, "stale")
        self.assertEqual(self.f.view(self.ws)["draft"]["graph"]["limits"]["stories_per_day"], 2)

    def test_a_forbidden_connection_is_refused_when_it_is_drawn(self):
        a = self.account()
        g, before = self.f.view(self.ws)["now"]["graph"], self.now()
        for edge, code in ((["lang.en", f"to.{a}"], "skip"), ([f"to.{a}", f"to.{a}"], "loop"), (["review.en", "lang.en"], "backwards"), (["check.en", f"approve.{a}"], "skip")):
            with self.assertRaises(Invalid) as e:
                self.f.save(self.ws, self.owner, {**g, "edges": g["edges"] + [edge]}, "")
            self.assertEqual(e.exception.code, code)
            self.assertEqual(e.exception.detail["at"], edge if code != "loop" else [f"to.{a}"])
        self.assertEqual((self.f.view(self.ws)["draft"], self.now()), (None, before))

    def test_an_unfinished_draft_is_kept_but_never_comes_into_force(self):
        before = self.now()

        def half(r):  # Korean is there, but nothing leads to it yet
            r["langs"]["ko"] = {"voice": VOICE, "every": True, "to": []}
        r = json.loads(json.dumps(before))
        half(r)
        d = self.f.save(self.ws, self.owner, flow.draw(r), "")
        self.assertEqual([p["code"] for p in d["problems"]], ["unmapped", "unmapped"])
        with self.assertRaises(Invalid) as e:
            self.activate()
        self.assertEqual((e.exception.code, self.now()), ("unmapped", before))

    def test_one_destination_after_the_other_is_said_in_words(self):
        a, b = self.account(label="First"), self.account(label="Second")
        d = self.edit(lambda r: r["dests"][b].update(after=[a]))
        self.assertEqual([(x["text"], x["wider"]) for x in d["differences"]], [("“Second” waits until a film is out at “First”", False)])
        self.activate()
        d = self.edit(lambda r: r["dests"][b].update(after=[]))
        self.assertEqual([(x["text"], x["wider"]) for x in d["differences"]], [("“Second” no longer waits for “First”", True)])

    def test_a_draft_changed_past_the_server_is_checked_again(self):
        a = self.account()
        self.edit(lambda r: r.update(stories_per_day=1))
        g = self.f.view(self.ws)["draft"]["graph"]
        with self.core.store.tx() as c:
            c.execute("UPDATE workflow SET graph=? WHERE state='draft'", (json.dumps({**g, "edges": g["edges"] + [["lang.en", f"to.{a}"]]}),))
        with self.assertRaises(Invalid) as e:
            self.activate()
        self.assertEqual((e.exception.code, self.now()["stories_per_day"]), ("skip", 3))

    def test_only_the_owner_with_the_passphrase_puts_it_in_force(self):
        self.core.auth.add_member(self.tok, self.ws, "Op", "op", "another long passphrase", "operator", ["en"])
        s = self.core.auth.login("op", "another long passphrase", "phone")
        d = self.edit(lambda r: r.update(stories_per_day=1), by=s["principal_id"])
        with self.assertRaises(Denied) as e:
            self.f.activate(s["token"], self.ws, d["sha"])
        self.assertEqual(e.exception.code, "role")
        self.clock.advance(HOUR)
        with self.assertRaises(Denied) as e:
            self.f.activate(self.tok, self.ws, d["sha"])
        self.assertEqual((e.exception.code, self.now()["stories_per_day"]), ("step_up", 3))

    def test_in_force_it_works_and_is_on_record(self):
        self.edit(lambda r: self.add(r, "ko", self.package(), kinds=("storm",)))
        out = self.activate(note="Korean for storms")
        v = self.f.view(self.ws)
        self.assertEqual((out["version"], v["now"]["version"], v["now"]["note"], v["draft"]), (2, 2, "Korean for storms", None))
        self.assertEqual([x["state"] for x in v["versions"]], ["active", "retired"])
        self.assertEqual(self.run_jobs("story.refresh"), ["done"])
        self.assertIn(("storm", "ko", 1, "queued"), self.made())
        self.assertNotIn("ko", {m[1] for m in self.made() if m[0] == "moon"})
        b = json.loads(self.core.store.val("SELECT body FROM audit WHERE action='workflow.activated' ORDER BY seq DESC LIMIT 1"))
        self.assertTrue(b["version"] == 2 and any("Korean" in x for x in b["changes"]))

    def test_only_some_of_the_changes(self):
        a = self.account()

        def go(r):
            r["stories_per_day"] = 1
            r["dests"][a]["daily"] = 7
            self.add(r, "ko", self.package())
        d = self.edit(go)
        ids = {x["id"]: x["text"] for x in d["differences"]}
        self.assertEqual(len(ids), len(d["differences"]))
        one = [i for i, t in ids.items() if t.startswith("Stories a day")]
        self.activate(only=one)
        r = self.now()
        self.assertEqual((r["stories_per_day"], r["dests"][a]["daily"], "ko" in r["langs"]), (1, 50, False))
        left = self.f.view(self.ws)["draft"]
        self.assertEqual({x["id"] for x in left["differences"]}, set(ids) - set(one), "the rest waits in the draft")
        lang = [i for i in ids if i == "lang/ko"]
        with self.assertRaises(Invalid) as e:
            self.activate(only=lang)
        self.assertEqual((e.exception.code, "ko" in self.now()["langs"]), ("unmapped", False))
        with self.assertRaises(Invalid):
            self.activate(only=["lang/xx"])
        with self.assertRaises(Invalid):
            self.activate(only=[])
        self.activate()
        self.assertEqual((self.now()["dests"][a]["daily"], "ko" in self.now()["langs"], self.f.view(self.ws)["draft"]), (7, True, None))

    def test_a_change_elsewhere_meanwhile_is_not_undone(self):
        a = self.account()
        self.edit(lambda r: r.update(stories_per_day=1))
        with self.core.store.tx() as c:
            accounts.update(c, self.clock.now(), self.ws, self.owner, a, accounts.get(c, self.ws, a)["version"], daily_cap=9)
        self.assertTrue(self.f.view(self.ws)["draft"]["stale"])
        with self.assertRaises(Conflict) as e:
            self.activate()
        self.assertEqual((e.exception.code, self.now()["stories_per_day"]), ("base", 3))
        d = self.f.renew(self.ws, self.owner, self.f.view(self.ws)["draft"]["sha"])
        self.assertEqual(([x["text"] for x in d["differences"]], d["stale"]), (["Stories a day: 3 → 1"], False))
        self.activate()
        self.assertEqual((self.now()["stories_per_day"], self.now()["dests"][a]["daily"]), (1, 9))

    def test_the_same_thing_changed_twice_is_a_question(self):
        a = self.account()
        self.edit(lambda r: r["dests"][a].update(daily=4))
        with self.core.store.tx() as c:
            accounts.update(c, self.clock.now(), self.ws, self.owner, a, accounts.get(c, self.ws, a)["version"], daily_cap=9)
        d = self.f.renew(self.ws, self.owner, self.f.view(self.ws)["draft"]["sha"])
        self.assertEqual([(x["from"], x["to"]) for x in d["differences"]], [(9, 4)], "both values are shown; nothing is decided in silence")

    def test_a_draft_can_be_thrown_away(self):
        d = self.edit(lambda r: r.update(stories_per_day=1))
        with self.assertRaises(Conflict):
            self.f.discard(self.ws, self.owner, "0" * 64)
        self.f.discard(self.ws, self.owner, d["sha"])
        self.assertIsNone(self.f.view(self.ws)["draft"])
        self.assertEqual(self.f.view(self.ws)["now"]["version"], 1)


class Undo(FlowCase):
    def test_taking_it_back_and_forth_makes_and_sends_nothing_twice(self):
        a = self.account()
        self.grant("publish", a, languages=["en", "ko"])
        self.edit(lambda r: self.add(r, "ko", a, kinds=("storm",)))
        self.activate()
        self.refresh()
        self.drain("edition.render")
        ko = self.core.store.one("SELECT e.* FROM edition e WHERE e.lang='ko'")
        with self.core.store.tx() as c:
            c.execute("UPDATE membership SET langs='[\"en\",\"ko\"]' WHERE principal_id=?", (self.owner,))
            desk.review(self.core, c, self.ws, ko["id"], ko["digest"], self.owner, "pass", SCORES)
            o = desk.approve(self.core, c, self.ws, ko["id"], ko["digest"], a, "private", self.owner)
        n = self.core.store.val("SELECT count(*) FROM edition")
        self.step_up()
        out = self.f.undo(self.tok, self.ws)
        self.assertEqual((out["version"], "ko" in self.now()["langs"]), (4, False))
        op = lambda: self.core.store.one("SELECT state,hold_reason FROM op WHERE id=?", o["id"])
        self.assertEqual(op()["state"], "held")
        self.assertIn("workflow", op()["hold_reason"])
        self.refresh()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM edition"), n, "nothing is made again")
        self.step_up()
        self.f.undo(self.tok, self.ws)
        self.assertEqual((op()["state"], "ko" in self.now()["langs"]), ("planned", True))
        self.refresh()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM edition"), n)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM op"), 1)

    def test_a_film_that_still_waits_is_put_aside_and_comes_back_once(self):
        self.edit(lambda r: self.add(r, "ko", self.package(), kinds=("storm",)))
        self.activate()
        self.refresh()
        self.assertIn(("storm", "ko", 1, "queued"), self.made())
        self.step_up()
        self.f.undo(self.tok, self.ws)
        self.assertIn(("storm", "ko", 1, "held"), self.made())
        self.assertEqual({r["lang"] for r in self.core.store.all("SELECT e.lang FROM job j JOIN edition e ON e.id=json_extract(j.payload,'$.edition_id') WHERE j.kind='edition.render' AND j.state='queued'")}, {"en"})
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE resolved_at IS NULL AND kind='edition'"), 0, "it was a decision, not a fault")
        for _ in range(2):
            self.step_up()
            self.f.undo(self.tok, self.ws)
        self.step_up()
        self.f.undo(self.tok, self.ws)
        self.assertIn(("storm", "ko", 1, "queued"), self.made())
        self.drain("edition.render")
        self.assertEqual([m for m in self.made() if m[1] == "ko"], [("storm", "ko", 1, "review")])

    def test_a_correction_while_a_film_is_put_aside(self):
        """It is not made again behind the owner's back, and when it comes back it says what is true then."""
        self.edit(lambda r: self.add(r, "ko", self.package(), kinds=("moon",)))
        self.activate()
        self.refresh()
        self.step_up()
        self.f.undo(self.tok, self.ws)
        ko = self.edition("moon", "ko")
        q = self.core.store.one("SELECT c.* FROM claim c JOIN story_claim s ON s.claim_id=c.id WHERE s.story_id=? AND c.key='moon.closest.2026'", ko["story_id"])
        with self.core.store.tx() as c:
            c.execute("UPDATE claim SET revision=revision+1 WHERE id=?", (q["id"],))
            stories._follow(self.core, c, self.ws, ko["story_id"], [q["id"]], "verified")
        self.assertEqual([m for m in self.made() if m[:2] == ("moon", "ko")], [("moon", "ko", 1, "held")])
        self.assertEqual(self.edition("moon", "en")["revision"], 2, "the English one is corrected as always")
        self.step_up()
        self.f.undo(self.tok, self.ws)
        self.drain("edition.render")
        d = self.core.store.val("SELECT ref_revision FROM edition_dep WHERE edition_id=? AND kind='claim' AND ref=?", self.edition("moon", "ko")["id"], q["id"])
        self.assertEqual(d, q["revision"] + 1)

    def test_two_versions_side_by_side(self):
        a = self.account(label="Main channel")
        self.edit(lambda r: r.update(stories_per_day=1))
        self.activate()
        d = [x["text"] for x in self.f.compare(self.ws, 1, 3)]
        self.assertEqual(d, ["Stories a day: 3 → 1", "“Main channel” was added: a person approves, at most public", "English goes to “Main channel”"])
        self.assertEqual([x["text"] for x in self.f.compare(self.ws, 3, 2)], ["Stories a day: 1 → 3"])
        self.assertIn(a, self.now()["dests"])

    def test_what_a_person_asked_for_is_not_touched(self):
        self.refresh()
        s = self.core.store.val("SELECT id FROM story WHERE kind='moon'")
        from attn.produce import studio
        with self.core.store.tx() as c:
            studio.create(self.core, c, self.ws, s, "ja", self.owner, reason="asked for by a person", expect=0)
        self.edit(lambda r: r["kinds"].pop("quiet_sun"))
        self.activate()
        self.assertIn(("moon", "ja", 1, "queued"), self.made())
        self.assertIn(("quiet_sun", "en", 1, "held"), self.made())

    def test_an_earlier_version_becomes_a_draft(self):
        self.edit(lambda r: r.update(stories_per_day=1))
        self.activate()
        a = self.account()
        d = self.f.take(self.ws, self.owner, 1)
        self.assertEqual([x["text"] for x in d["differences"]], ["Stories a day: 1 → 3"], "a destination added since then stays as it is")
        self.assertIn(a, self.now()["dests"])
        with self.assertRaises(Conflict):
            self.f.take(self.ws, self.owner, 1)  # there is a draft already
        self.activate()
        self.assertEqual(self.now()["stories_per_day"], 3)


class Effects(FlowCase):
    def test_the_preview_says_what_will_happen_and_does_nothing(self):
        a = self.account(langs=["en"])
        self.refresh()
        self.edit(lambda r: (self.add(r, "ko", a), r["kinds"].pop("quiet_sun"), r["dests"][a].update(who="autopilot", visibility="public")))
        was = self.everything()
        e = self.f.view(self.ws)["draft"]["effects"]
        self.assertEqual(self.everything(), was, "looking changes nothing")
        self.assertEqual([(x["kind"], x["lang"]) for x in e["jobs"]["wait"]], [("quiet_sun", "en")])
        self.assertEqual(sorted((x["kind"], x["lang"]) for x in e["jobs"]["start"]), [("moon", "ko"), ("storm", "ko")])
        self.assertEqual([x["id"] for x in e["accounts"]], [a])
        self.assertEqual((e["spend"]["editions_a_day"], e["spend"]["paid_micro"]), ([3, 6], [0, 0]))
        self.assertTrue(e["authority"]["missing"] and all(x["account"] == a for x in e["authority"]["missing"]))
        self.assertTrue(e["authority"]["wider"])
        self.activate()
        self.assertEqual(self.run_jobs("story.refresh"), ["done"])
        self.assertEqual(sorted(m[:2] for m in self.made() if m[1] == "ko" and m[3] == "queued"), [("moon", "ko"), ("storm", "ko")])
        self.assertIn(("quiet_sun", "en", 1, "held"), self.made())

    def test_replay_gives_what_was_really_made(self):
        """Ten hours of the real day, once lived and once replayed under the same rules."""
        for _ in range(10):
            self.refresh()
            self.clock.advance(HOUR)
        real = sorted((r["kind"], r["lang"], r["created_at"]) for r in self.core.store.all("SELECT s.kind,e.lang,e.created_at FROM edition e JOIN story s ON s.id=e.story_id WHERE e.revision=1"))
        self.assertTrue(real)
        was = self.everything()
        got = self.f.replay(self.ws, self.now(), 7)
        self.assertEqual(sorted((x["kind"], y, x["at"]) for x in got["made"] for y in x["langs"]), real)
        r = self.now()
        r["stories_per_day"] = 1
        self.assertEqual(len(self.f.replay(self.ws, r, 7)["made"]), 1)
        self.assertEqual(self.everything(), was, "a replay writes nothing, sends nothing and costs nothing")

    def test_autopilot_without_a_reader_needs_ten_good_reviews(self):
        r = self.now()
        r["langs"]["en"]["every"] = False
        p = self.f.problems(self.core.store.c, self.ws, r)
        self.assertEqual([x["code"] for x in p], ["readers"])
        self.assertIn("0 of 10", p[0]["text"])
        eid = self.make("storm")["id"]
        with self.core.store.tx() as c:
            for i in range(10):
                c.execute("INSERT INTO review(id,workspace_id,edition_id,digest,reviewer,reviewer_kind,lang,verdict,scores,note,at) VALUES(?,?,?,?,?,'human','en','pass','{}','',?)", (f"rv{i}", self.ws, eid, f"{i}", self.owner, self.clock.now() + i))
        self.assertEqual(self.f.problems(self.core.store.c, self.ws, r), [])
        with self.core.store.tx() as c:
            c.execute("INSERT INTO review(id,workspace_id,edition_id,digest,reviewer,reviewer_kind,lang,verdict,scores,note,at) VALUES('rvx',?,?,'z',?,'human','en','fail','{}','wrong',?)", (self.ws, eid, self.owner, self.clock.now() + 99))
        self.assertIn("0 of 10", self.f.problems(self.core.store.c, self.ws, r)[0]["text"], "one bad review starts the count again")

    def test_a_voice_without_consent_cannot_be_the_voice_of_a_language(self):
        with self.core.store.tx() as c:
            assets.add(self.core, c, self.ws, self.owner, key="voice:guest", kind="voice", title="Guest", creator="A guest", licence="By agreement", origin="original", generation={"sid": 3, "langs": ["en"]}, needs_consent=True)
        r = self.now()
        r["langs"]["en"]["voice"] = "voice:guest"
        self.assertEqual([x["code"] for x in self.f.problems(self.core.store.c, self.ws, r)], ["voice"])
        r["langs"]["en"]["voice"] = "voice:nobody"
        self.assertEqual([x["code"] for x in self.f.problems(self.core.store.c, self.ws, r)], ["voice"])


class Timing(FlowCase):
    def rule(self, a: str, **kw) -> None:
        r = self.now()
        r["dests"][a].update(kw)
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)

    def passed(self) -> dict:
        self.make("storm")
        self.drain("edition.render")
        return self.edition("storm")

    def send(self, e: dict, a: str) -> dict:
        with self.core.store.tx() as c:
            if gate.language_reviewed(c, self.ws, e) is None:
                desk.review(self.core, c, self.ws, e["id"], e["digest"], self.owner, "pass", SCORES)
            return desk.approve(self.core, c, self.ws, e["id"], e["digest"], a, "private", self.owner)

    def test_a_correction_does_not_use_up_the_day(self):
        """Three new stories a day means new stories. A corrected film of an earlier one is not a new story."""
        r = self.now()
        r["stories_per_day"] = 1
        with self.core.store.tx() as c:
            flow.write(self.core, c, self.ws, r, self.owner)
        self.refresh()
        self.assertEqual([m[0] for m in self.made()], ["storm"])
        self.clock.advance(DAY + HOUR)
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET created_at=? WHERE id=?", (self.clock.now() - HOUR, self.edition("storm")["id"]))
            c.execute("INSERT INTO edition(id,workspace_id,story_id,lang,revision,state,script,meta,voice,created_at,updated_at) SELECT 'first',workspace_id,story_id,lang,0,'superseded',script,meta,voice,?,updated_at FROM edition WHERE id=?", (NOW, self.edition("storm")["id"]))
        self.refresh()
        self.assertEqual(len({m[0] for m in self.made()}), 2)

    def test_a_rule_that_would_do_nothing_is_refused(self):
        r = self.now()
        r["dests"][self.package()]["times"] = ["18:00"]
        self.assertEqual([x["code"] for x in self.f.problems(self.core.store.c, self.ws, r)], ["value"])

    def test_posts_wait_for_their_usual_time(self):
        a = self.account(tz="Asia/Seoul")  # 22:30 on 23 December
        self.rule(a, times=["09:00", "23:15"])
        e = self.passed()
        o = self.send(e, a)
        self.assertEqual(o["publish_at"], NOW + 45 * MINUTE)
        self.assertEqual(flow.next_time(["09:00"], "Asia/Seoul", NOW), NOW + 10 * HOUR + 30 * MINUTE)
        self.assertEqual(flow.next_time([], "Asia/Seoul", NOW), NOW)

    def test_a_story_that_ends_before_the_usual_time_goes_now(self):
        a = self.account(tz="UTC")
        self.rule(a, times=["12:00"])  # tomorrow noon; the storm is over at 06:00
        self.assertEqual(self.send(self.passed(), a)["publish_at"], NOW)

    def test_one_destination_waits_for_another(self):
        a, b = self.account(label="First"), self.account(label="Second")
        self.rule(b, after=[a])
        for x in (a, b):
            self.grant("publish", x)
        e = self.passed()
        self.send(e, b)
        check = lambda: gate.check(self.core, self.core.store.c, ws=self.ws, e=self.edition("storm"), account=accounts.get(self.core.store.c, self.ws, b), visibility="private")
        g = check()
        self.assertTrue(g["ok"] and g["wait"] > self.clock.now(), g)
        self.assertIn("First", " ".join(g["notes"]))
        o = self.send(self.edition("storm"), a)
        with self.core.store.tx() as c:
            ops.move(self.core, c, o["id"], "dispatching", {})
            ops.move(self.core, c, o["id"], "private", {})
        self.assertIsNone(check()["wait"])


class Texts(FlowCase):
    def test_a_text_of_a_story_type_is_used_for_new_films(self):
        base = "Will you see it?"
        self.edit(lambda r: r["kinds"]["storm"]["texts"].update(en={"cover": base}))
        self.activate()
        self.refresh()
        e = self.edition("storm")
        self.assertEqual(json.loads(e["script"])["edits"], {"cover": base})

    def test_a_text_with_a_typed_number_or_an_unknown_fact_is_refused(self):
        r = self.now()
        for bad in ({"cover": "Only 7 hours left"}, {"title": "{nothing_like_this} tonight"}, {"beats": {"nowhere": {"h": "x"}}}, {"cover": " "}, {"cover": "x" * 81}):
            r["kinds"]["storm"]["texts"] = {"en": bad}
            p = self.f.problems(self.core.store.c, self.ws, r)
            self.assertEqual([x["code"] for x in p], ["text"], bad)
        r["kinds"]["storm"]["texts"] = {"ko": {"cover": "x"}}
        self.assertEqual([x["code"] for x in self.f.problems(self.core.store.c, self.ws, r)], ["text"], "no text for a language that is not made")


class OnThePage(web.Served):
    """The same over real HTTP, as the page asks for it."""

    def setUp(self) -> None:
        super().setUp()
        self.chan = self.account(label="Main channel")
        self.pack = self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", self.ws)

    def read(self, w=None) -> dict:
        s, b, _ = (w or self.web).get(f"{self.W}/workflow")
        self.assertEqual(s, 200, b)
        return b

    def save(self, fn, w=None):
        v = self.read()
        g = json.loads(json.dumps((v["draft"] or v["now"])["graph"]))
        fn(g)
        return (w or self.web).post(f"{self.W}/workflow", {"graph": g, "expect": (v["draft"] or {}).get("sha", "")})[:2]

    def test_what_the_page_reads(self):
        v = self.read()
        self.assertEqual((v["now"]["by"], v["draft"], v["kinds"]["storm"], v["langs"]["ko"]), ("Owner", None, "Aurora alerts", "Korean"))
        d = {x["id"]: x for x in v["dests"]}
        self.assertEqual((d[self.pack]["visibility"], d[self.chan]["visibility"], d[self.chan]["label"]), (["private"], ["private", "unlisted", "public"], "Main channel"))
        self.assertEqual({x["value"] for x in v["voices"]["ko"]}, {"voice:house", "voice:house-2"})
        self.assertEqual((v["readers"]["en"], v["need"]), (0, 10))
        s, r, _ = self.web.get(f"{self.W}/workflow/1")
        self.assertEqual((s, r["version"], [x["text"] for x in r["since"]]), (200, 1, ["“Main channel” was added: a person approves, at most public", "English goes to “Main channel”"]))
        s, r, _ = self.web.get(f"{self.W}/workflow/2")
        self.assertEqual((r["by"], r["since"], [x["wider"] for x in r["changed"]]), ("Owner", [], [True, True]))
        self.assertEqual([self.web.get(f"{self.W}/workflow/{x}")[0] for x in ("99", "x")], [404, 404])

    def test_a_loop_is_refused_with_its_reason(self):
        s, b = self.save(lambda g: g["edges"].append(["review.en", f"to.{self.chan}"]))
        self.assertEqual((s, b["error"], b["detail"]["at"]), (422, "skip", ["review.en", f"to.{self.chan}"]))
        self.assertIn("“Main channel”", b["message"])
        self.assertIsNone(self.read()["draft"])

    def test_changes_of_the_rules_stand_with_the_other_changes(self):
        b = self.web.get(f"{self.W}/changes")[1]["rules"]
        self.assertEqual(([(v["version"], v["by"], v["state"]) for v in b["versions"]], b["draft"]), ([(2, "Owner", "active"), (1, "The system", "retired")], None))
        d = self.read()
        d["now"]["graph"]["limits"]["stories_per_day"] = 1
        self.assertEqual(self.web.post(f"{self.W}/workflow", {"graph": d["now"]["graph"], "expect": ""})[0], 200)
        self.assertEqual({k: v for k, v in self.web.get(f"{self.W}/changes")[1]["rules"]["draft"].items() if k != "at"}, {"by": "Owner"})

    def test_who_may_draw_and_who_may_decide(self):
        for r in web.PEOPLE:
            self.person(r)
        op, rv, ro = (self.browser(r) for r in web.PEOPLE)
        more = lambda g: g["limits"].update(stories_per_day=2)
        for w in (rv, ro):
            self.assertEqual(self.save(more, w)[0], 403)
        self.assertIsNone(self.read(ro)["draft"])
        s, b = self.save(more, op)
        self.assertEqual((s, b["draft"]["by"], b["draft"]["differences"][0]["text"]), (200, "Operator", "Stories a day: 3 → 2"))
        ask = {"expect": b["draft"]["sha"]}
        self.again(op)
        self.assertEqual(self.do("workflow.activate", ask, op)[:2][1]["error"], "role")
        self.clock.advance(HOUR)
        self.assertEqual(self.do("workflow.activate", ask)[1]["error"], "step_up")
        self.again()
        s, b, _ = self.do("workflow.activate", {**ask, "note": "Two are enough"})
        self.assertEqual((s, b["version"], flow.read(self.core.store.c, self.ws)["stories_per_day"]), (200, 3, 2))
        self.assertEqual(self.do("workflow.undo", {}, op)[1]["error"], "role")
        s, b, _ = self.do("workflow.undo")
        self.assertEqual((s, flow.read(self.core.store.c, self.ws)["stories_per_day"], self.read()["now"]["note"]), (200, 3, "Back to version 2"))

    def test_a_draft_can_be_thrown_away_and_used_from_the_page(self):
        s, b = self.save(lambda g: g["limits"].update(stories_per_day=2))
        self.assertEqual(self.do("workflow.discard", {"expect": "0" * 64})[0], 409)
        self.assertEqual(self.do("workflow.discard", {"expect": b["draft"]["sha"]})[0], 200)
        self.assertIsNone(self.read()["draft"])
        self.again()
        s, b = self.save(lambda g: g["limits"].update(stories_per_day=2))
        a = accounts.get(self.core.store.c, self.ws, self.chan)
        self.assertEqual(self.do("account.update", {"id": self.chan, "version": a["version"], "label": "Main channel", "mode": "review", "langs": ["en"], "visibility_max": "public", "daily_cap": 4, "spacing_h": 0, "tz": "UTC", "quiet_from": "", "quiet_to": ""})[0], 200)
        d = self.read()["draft"]
        self.assertTrue(d["stale"])
        self.assertEqual(self.do("workflow.activate", {"expect": d["sha"]})[1]["error"], "base")
        self.assertEqual(self.do("workflow.renew", {"expect": d["sha"]})[0], 200)
        d = self.read()["draft"]
        self.assertEqual(([x["id"] for x in d["differences"]], d["stale"]), (["stories_per_day"], False))
        self.assertEqual(self.do("workflow.take", {"version": 1})[1]["error"], "draft")

    def test_words_for_a_kind_of_story(self):
        s, f, _ = self.web.get(f"{self.W}/form/workflow.text?kind=storm&lang=en")
        words = {x["name"]: x["value"] for x in f["fields"]}
        self.assertTrue(s == 200 and words["cover"] and any(n.startswith("beats.") for n in words))
        ask = {"kind": "storm", "lang": "en", "expect": "", **{k: v for k, v in words.items() if k not in ("kind", "lang", "expect")}}
        s, b, _ = self.do("workflow.text", {**ask, "cover": "Only 7 hours left"})
        self.assertEqual((s, b["error"], self.read()["draft"]), (422, "text", None))
        s, b, _ = self.do("workflow.text", {**ask, "cover": "Will you see it?"})
        self.assertEqual(s, 200, b)
        d = self.read()["draft"]
        self.assertEqual([x["text"] for x in d["differences"]], ["Aurora alerts in English: your own words for the cover"])
        s, f, _ = self.web.get(f"{self.W}/form/workflow.text?kind=storm&lang=en")
        self.assertEqual({x["name"]: x["value"] for x in f["fields"]}["cover"], "Will you see it?")
        s, b, _ = self.do("workflow.text", {**ask, "expect": d["sha"]})
        self.assertEqual((s, self.read()["draft"]), (200, None), "the standard words again: nothing is left to decide")

    def test_the_last_week_under_other_rules(self):
        self.refresh()
        self.save(lambda g: g["limits"].update(stories_per_day=1))
        s, r, _ = self.web.get(f"{self.W}/replay?days=7")
        self.assertEqual((s, len(r["now"]["made"]), len(r["draft"]["made"])), (200, 3, 1))
        self.assertEqual({x["label"] for x in r["now"]["made"][0]["to"]}, {"Main channel", "Download package"})
        self.assertEqual(self.web.get(f"{self.W}/replay?days=x")[0], 422)

    def test_other_pages_offer_only_what_the_workflow_makes(self):
        s, f, _ = self.web.get(f"{self.W}/form/account.update?id={self.chan}")
        o = {x["value"]: x for x in next(x for x in f["fields"] if x["name"] == "langs")["options"]}
        self.assertEqual((bool(o["en"].get("disabled")), o["ko"]["disabled"]), (False, True))
        self.assertIn("workflow", o["ko"]["why"].lower())
        self.again()
        s, b, _ = self.do("account.add", {"platform": "youtube", "label": "K", "environment": "test", "langs": ["en", "ko"], "tz": "Asia/Seoul"})
        self.assertEqual((s, b["error"]), (422, "language"))
        self.assertEqual(self.do("setting.set", {"k": "languages", "v": ["en"], "version": 1})[0], 404)
        self.assertEqual(self.do("setting.set", {"k": "staffing", "v.minutes_a_day": 30, "v.decision_age_hours": 6, "v.interventions_per_100": 100, "version": 0})[0], 200)

    def test_the_first_version_of_an_older_installation(self):
        with self.core.store.tx() as c:
            c.execute("DELETE FROM workflow")
        flow.tend(self.core)
        self.assertEqual((self.read()["now"]["version"], self.read()["now"]["note"]), (1, "As it was set up"))
        n = self.core.store.val("SELECT count(*) FROM workflow")
        flow.tend(self.core)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM workflow"), n)


del StoryCase, CoreCase
