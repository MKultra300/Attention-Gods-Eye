"""The page Checks: proof counts for exactly one app, a check is only as good as its weakest part, and nothing is claimed that nobody has seen."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import zipfile
from pathlib import Path
from unittest import mock

from attn import proof, work
from attn.server import proof as _  # noqa: F401  its buttons
from attn.kernel.errors import Conflict, Denied, Invalid
from attn.server import actions
from tests.run import classes
from tests.support import DAY, HOUR, PASS, CoreCase

ROOT = Path(__file__).resolve().parents[1]
SMALL = {"schema": "attn.scope.v1", "revision": 1, "frozen_at": "2026-12-28", "changes": [{"revision": 1, "at": "2026-12-28", "why": "First list."}], "days": {"here": 30, "maker": 90, "people": 180},
         "gates": [{"key": "pilot", "title": "Trying it out", "say": "", "needs": ["A01"]}, {"key": "live", "title": "Posting", "say": "", "needs": ["A02"], "also": ["pilot"]},
                   {"key": "unattended", "title": "Alone", "say": "", "needs": ["A01"]}],
         "checks": [{"id": "A01", "group": "Run", "title": "One", "ask": "", "parts": [{"id": "a", "what": "It works", "as": "controlled", "need": ["test_data.Doors", "test_data.Scores"]}]},
                    {"id": "A02", "group": "Run", "title": "Two", "ask": "", "parts": [{"id": "a", "what": "People manage", "as": "people", "need": ["people:newcomers"], "of": [5, 4]},
                                                                                      {"id": "b", "what": "In a browser", "as": "controlled", "need": ["test_browser.Home"]},
                                                                                      {"id": "c", "what": "Not there yet", "as": "controlled", "need": [], "open": "Being built."}]}],
         "maker": {"why": "Needs the test browser.", "tests": ["test_browser."]}}


class ProofCase(CoreCase):
    small = True

    def setUp(self) -> None:
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="attn-proof-"))
        self.addCleanup(__import__("shutil").rmtree, self.dir, ignore_errors=True)
        self.maker([])
        if self.small:
            (self.dir / "scope.json").write_text(json.dumps(SMALL))
            self.use(FILE=self.dir / "scope.json")
        self.use(EVIDENCE=self.dir / "evidence.json")

    def use(self, **k) -> None:
        for n, v in k.items():
            p = mock.patch.object(proof, n, v)
            p.start()
            self.addCleanup(p.stop)

    def maker(self, facts: list, program: str = "") -> None:
        (self.dir / "evidence.json").write_text(json.dumps({"schema": "attn.evidence.v1", "program": program or proof.program(), "version": "1.0.0", "facts": facts}))

    def put(self, name: str, result: str = "pass", **k) -> None:
        with self.core.store.tx() as c:
            proof.put(self.core, c, name, result, {"tests": 3, "s": 1.0, "say": "", **k})

    def page(self) -> dict:
        return proof.judge(self.core, self.ws)

    def part(self, ref: str) -> dict:
        a, b = ref.split(".")
        return next(p for x in self.page()["checks"] if x["id"] == a for p in x["parts"] if p["id"] == b)

    def gate(self, key: str) -> dict:
        return next(g for g in self.page()["gates"] if g["key"] == key)


class Judging(ProofCase):
    def test_without_proof_nothing_is_passed(self):
        p = self.page()
        self.assertEqual({x["result"] for x in p["checks"]}, {"untested"})
        self.assertFalse(any(g["go"] for g in p["gates"]))
        self.assertEqual(p["sum"], {"pass": 0, "fail": 0, "blocked": 0, "untested": 2})

    def test_a_check_is_as_good_as_its_weakest_part(self):
        self.put("test_data.Doors")
        self.assertEqual(self.part("A01.a")["result"], "untested")
        self.put("test_data.Scores")
        self.assertEqual((self.part("A01.a")["result"], self.gate("pilot")["go"]), ("pass", True))
        self.put("test_data.Scores", "fail", say="1 of 3 went wrong.")
        x = self.part("A01.a")
        self.assertEqual((x["result"], self.gate("pilot")["go"]), ("fail", False))
        self.assertIn("1 of 3 went wrong.", x["say"])
        self.assertEqual(self.gate("live")["missing"], ["A01", "A02"], "what the trial needs is needed for posting too")

    def test_proof_belongs_to_exactly_one_app(self):
        for n in ("test_data.Doors", "test_data.Scores"):
            self.put(n)
        real = proof.binding(self.core)
        self.assertEqual(set(real), {"release", "configuration", "model", "policy", "inputs", "environment"})
        for k, words in (("release", "app"), ("configuration", "program parts"), ("model", "speech"), ("policy", "terms"), ("inputs", "tests"), ("environment", "computer")):
            with mock.patch.object(proof, "binding", lambda core, k=k: {**real, k: "another"}):
                x = self.part("A01.a")
                self.assertEqual((x["result"], self.gate("pilot")["go"]), ("untested", False), k)
                self.assertIn(words, x["say"], k)
        self.assertTrue(self.gate("pilot")["go"])

    def test_missing_changed_borrowed_or_old_proof_opens_it_again(self):
        for n in ("test_data.Doors", "test_data.Scores"):
            self.put(n)
        c = self.core.store.c
        keep = [tuple(r) for r in c.execute("SELECT * FROM proof")]

        def back() -> None:
            c.execute("DELETE FROM proof")
            for r in keep:
                c.execute(f"INSERT INTO proof VALUES({','.join('?' * len(r))})", r)
        for what, sql in (("missing", "DELETE FROM proof WHERE part='test_data.Scores'"),
                          ("another result", "UPDATE proof SET detail=replace(detail,'\"tests\":3','\"tests\":30') WHERE part='test_data.Scores'"),
                          ("another time", "UPDATE proof SET at=at+1 WHERE part='test_data.Scores'"),
                          ("borrowed from another test", "UPDATE proof SET part='test_data.Scores',id=id||'x' WHERE part='test_data.Doors'")):
            back()
            self.assertTrue(self.gate("pilot")["go"])
            if what.startswith("borrowed"):
                c.execute("DELETE FROM proof WHERE part='test_data.Scores'")
            c.execute(sql)
            self.assertFalse(self.gate("pilot")["go"], what)
            self.assertEqual(self.part("A01.a")["result"], "untested", what)
        back()
        c.execute("UPDATE proof SET result='pass',sha256=? WHERE part='test_data.Scores'", (hashlib.sha256(b"made up").hexdigest(),))
        self.assertIn("changed", self.part("A01.a")["say"])
        back()
        self.clock.advance(31 * DAY)
        self.assertFalse(self.gate("pilot")["go"])
        self.assertIn("old", self.part("A01.a")["say"])

    def test_what_the_maker_checked_counts_for_the_same_program_only(self):
        fact = lambda n, r="pass", where="Linux x86_64": {"name": n, "result": r, "at": self.clock.now() - DAY, "s": 1.0, "tests": 2, "where": where, "by": "maker", "say": ""}
        self.maker([fact("test_data.Doors"), fact("test_data.Scores")])
        x = self.part("A01.a")
        self.assertEqual((x["result"], {f["by"] for f in x["facts"]}), ("pass", {"maker"}))
        self.maker([fact("test_data.Doors"), fact("test_data.Scores")], program="0" * 64)
        self.assertEqual(self.part("A01.a")["result"], "untested")
        self.maker([fact("test_data.Doors"), fact("test_data.Scores"), fact("test_data.Scores", "fail", "macOS arm64")])
        self.assertEqual(self.part("A01.a")["result"], "fail", "one computer on which it fails is enough")
        self.maker([fact("test_data.Doors"), fact("test_data.Scores")])
        self.put("test_data.Scores", "fail")
        self.assertEqual(self.part("A01.a")["result"], "fail", "what happens on this computer counts more")

    def test_an_earlier_failure_is_not_forgotten(self):
        self.put("test_data.Doors")
        self.put("test_data.Scores", "fail")
        self.clock.advance(HOUR)
        self.put("test_data.Scores")
        x = self.part("A01.a")
        self.assertEqual((x["result"], x["misses"]), ("pass", 1))

    def test_people_are_counted_and_never_invented(self):
        note = lambda tried, managed: proof.note(self.core, self.owner, "A02.a", tried, managed, "Mai", "Alone at the desk.")
        self.assertIn("0 of 5", self.part("A02.a")["say"])
        note(3, 3)
        x = self.part("A02.a")
        self.assertEqual(x["result"], "untested")
        self.assertIn("3 of 5", x["say"])
        note(2, 1)
        self.assertEqual(self.part("A02.a")["result"], "pass")
        note(1, 0)
        self.assertEqual(self.part("A02.a")["result"], "fail", "four of six are less than four of five")
        for a, b in ((0, 0), (2, 3), (-1, 0), (1000, 1)):
            with self.assertRaises(Invalid):
                note(a, b)
        with self.assertRaises(Invalid):
            proof.note(self.core, self.owner, "A01.a", 5, 5, "Mai", "")  # this one is not decided by people

    def test_what_is_not_built_says_so(self):
        x = self.part("A02.c")
        self.assertEqual((x["result"], x["built"], x["say"]), ("untested", False, "Being built."))
        self.assertEqual({a["id"]: a["built"] for a in self.page()["checks"]}, {"A01": "built", "A02": "partly"})

    def test_looking_changes_nothing_and_gives_no_permission(self):
        for n in ("test_data.Doors", "test_data.Scores"):
            self.put(n)
        n = self.core.store.c.total_changes
        self.assertTrue(self.gate("pilot")["go"])
        self.assertEqual(self.core.store.c.total_changes, n)

    def test_running_alone_needs_a_quiet_house(self):
        for n in ("test_data.Doors", "test_data.Scores"):
            self.put(n)
        self.assertTrue(self.gate("unattended")["go"])
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "worker:lost", "The worker stopped.")
            c.execute("UPDATE incident SET severity='critical'")
        g = self.gate("unattended")
        self.assertFalse(g["go"])
        self.assertIn("open", g["why"])


class Whole(CoreCase):
    """The real list."""

    def test_it_holds_all_27_checks_and_every_test(self):
        s = proof.scope()
        self.assertEqual(sorted(c["id"] for c in s["checks"]), sorted([f"A{i:02}" for i in range(1, 10)] + [f"B{i:02}" for i in range(1, 19)]))
        have = {k.removeprefix("tests.") for k in classes([])}
        self.assertEqual(sorted(have - set(proof.tried())), [], "it does not say what it tried")
        need = {n for c in s["checks"] for p in c["parts"] for n in p["need"]}
        used = {n for n in need if n.startswith("test_")}
        self.assertEqual(sorted(used - have), [], "named, but there is no such test")
        self.assertEqual(sorted(have - used), [], "a test that belongs to no check")
        self.assertEqual(sorted(n for n in need if n.startswith("read:") and n[5:] not in proof.READ), [])
        for c in s["checks"]:
            for p in c["parts"]:
                self.assertTrue(p["need"] or p.get("open"), f"{c['id']}.{p['id']} would pass without anything")
                self.assertIn(p["as"], proof.AS)
                self.assertEqual(any(n.startswith("people:") for n in p["need"]), "of" in p)
        for g in s["gates"]:
            self.assertEqual([x for x in g["needs"] if x not in {c["id"] for c in s["checks"]}], [])
        self.assertEqual(s["changes"][-1]["revision"], s["revision"])

    def test_every_next_step_exists(self):
        pages = set(re.findall(r'P\("(\w+)"', (ROOT / "web/js/shell.js").read_text("utf-8")))
        d = proof.judge(self.core, self.ws)
        steps = [p["next"] for c in d["checks"] for p in c["parts"] if p["next"]] + [f["next"] for c in d["checks"] for p in c["parts"] for f in p["facts"] if f.get("next")]
        self.assertGreater(len(steps), 20)
        for n in steps:
            self.assertTrue(n["label"])
            self.assertTrue(n.get("view") in pages or n.get("do") in actions.ACTS, n)
        for c in d["checks"]:
            for p in c["parts"]:
                if p["result"] != "pass":
                    self.assertTrue(p["say"], f"{c['id']}.{p['id']} does not say why")

    def test_each_test_says_in_words_what_it_tried(self):
        w = proof.tried()
        self.assertIn("each transient fault ends in one confirmed post", w["test_delivery.Faults"])
        self.assertGreater(sum(map(len, w.values())), 900)

    def test_the_program_is_what_runs_and_not_its_number_or_its_proof(self):
        self.assertRegex(proof.program(), r"^[0-9a-f]{64}$")
        with tempfile.TemporaryDirectory() as t:
            a = Path(t)
            for p in ("attn/x.py", "checks/scope.json", "checks/evidence.json", "docs/PLAN.md", "VERSION", "attn/__pycache__/x.pyc"):
                (a / p).parent.mkdir(parents=True, exist_ok=True)
                (a / p).write_text("1")
            one = proof.measure(a)
            for p in ("checks/evidence.json", "docs/PLAN.md", "VERSION", "attn/__pycache__/x.pyc"):  # the plan holds the checkpoint, which is written from the proof
                (a / p).write_text("2")
            self.assertEqual(proof.measure(a), one)
            (a / "attn/x.py").write_text("2")
            self.assertNotEqual(proof.measure(a), one)


class Reading(ProofCase):
    """What the app reads from its own real work."""
    small = False

    def say(self, name: str) -> tuple[str, str]:
        r = proof.READ[name](self.core, self.ws, self.clock.now())
        return r["result"], r["say"]

    def hours(self, n: int, **k) -> str:
        s = self.core.store.val("SELECT id FROM schedule WHERE workspace_id=? AND kind='discover.hour'", self.ws)
        now = self.clock.now() // HOUR * HOUR
        with self.core.store.tx() as c:
            c.execute("DELETE FROM slot WHERE schedule_id=?", (s,))
            for i in range(n):
                at = now - (n - i) * HOUR
                c.execute("INSERT INTO slot(schedule_id,slot_at,state,start_kind,started_at,finished_at,clock) VALUES(?,?,?,?,?,?,?)",
                          (s, at, k.get("state", "ok"), k.get("kind", "on_time"), at + k.get("late", 1000), at + 60000, k.get("clock", "real")))
        return s

    def test_a_day_and_a_week_without_a_gap(self):
        from attn import install
        install.workspace(self.core, self.ws)
        self.assertEqual(self.say("hours24")[0], "untested")
        s = self.hours(24)
        self.assertEqual(self.say("hours24")[0], "pass")
        self.assertEqual(self.say("hours168")[0], "untested")
        self.assertIn("24 of 168", self.say("hours168")[1])
        self.core.store.c.execute("DELETE FROM slot WHERE schedule_id=? AND slot_at=(SELECT slot_at FROM slot WHERE schedule_id=? ORDER BY slot_at LIMIT 1 OFFSET 12)", (s, s))
        self.assertEqual(self.say("hours24")[0], "untested", "the row is broken")
        self.hours(168)
        self.assertEqual(self.say("hours168")[0], "pass")
        c = self.core.store.c
        c.execute("UPDATE slot SET started_at=slot_at+400000 WHERE rowid IN (SELECT rowid FROM slot WHERE schedule_id=? LIMIT 1)", (s,))
        self.assertEqual(self.say("hours168")[0], "pass", "one late start is allowed")
        c.execute("UPDATE slot SET started_at=slot_at+400000 WHERE rowid IN (SELECT rowid FROM slot WHERE schedule_id=? LIMIT 2)", (s,))
        self.assertEqual(self.say("hours168")[0], "fail")
        self.hours(168, clock="accelerated")
        self.assertEqual(self.say("hours24")[0], "untested", "a faster clock proves nothing about real hours")

    def test_a_new_installation_claims_nothing(self):
        from attn import install
        install.workspace(self.core, self.ws)
        got = {k: self.say(k) for k in proof.READ}
        self.assertEqual({k: v for k, v in got.items() if v[0] == "pass"}, {})
        self.assertTrue(all(v[1] for v in got.values()))
        self.assertEqual({k for k, v in got.items() if v[0] == "fail"}, set())

    def test_only_a_real_platform_can_confirm_a_post(self):
        from attn import install
        install.workspace(self.core, self.ws)
        with self.core.store.tx() as c:
            for i, (env, state) in enumerate((("test", "public"), ("live", "told"))):
                a = f"ac_{i}"
                c.execute("INSERT INTO account(id,workspace_id,platform,label,environment,adapter,status,mode,langs,market,tz,quiet,visibility_max,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (a, self.ws, "youtube", a, env, "youtube", "connected", "review", "[]", "*", "UTC", "[]", "public", 1))
                c.execute("INSERT INTO op(id,workspace_id,kind,edition_id,digest,account_id,visibility,publish_at,state,created_at,updated_at,confirmed_at) VALUES(?,?,'publish',?,'d',?,'public',1,?,1,1,?)",
                          (f"op_{i}", self.ws, f"e{i}", a, state, 1 if env == "test" else None))
        self.assertEqual(self.say("posted")[0], "blocked")
        self.core.store.c.execute("UPDATE op SET state='private',confirmed_at=? WHERE id='op_1'", (self.clock.now(),))
        r, t = self.say("posted")
        self.assertEqual(r, "untested", "private proves private only")
        self.assertIn("private", t)
        self.core.store.c.execute("UPDATE op SET state='public' WHERE id='op_1'")
        self.assertEqual(self.say("posted")[0], "pass")

    def test_the_picture_rate_is_the_measured_one(self):
        with self.core.store.tx() as c:
            c.execute("INSERT INTO touch VALUES('t1',?,?,'frames','gpu',?,?)", (self.ws, self.owner, self.clock.now(), 0))
        self.assertEqual(self.say("pictures")[0], "fail")
        self.core.store.c.execute("UPDATE touch SET spent_ms=970")
        self.assertEqual(self.say("pictures")[0], "pass")


class Elsewhere(ProofCase):
    def test_several_computers_are_one_proof_and_one_failure_is_enough(self):
        f = lambda where, result="pass", at=0: {"name": "test_browser.Home", "result": result, "at": self.clock.now() + at, "s": 2.0, "tests": 3, "where": where, "by": "maker", "say": ""}
        self.maker([f("Mac, arm64"), f("Ubuntu, x86_64", at=5)])
        p = self.part("A02.b")
        self.assertEqual((p["result"], len(p["facts"])), ("pass", 1))
        self.assertEqual((p["facts"][0]["where"], p["facts"][0]["at"]), ("Mac, arm64; Ubuntu, x86_64", self.clock.now() + 5))
        self.maker([f("Mac, arm64", "fail"), f("Ubuntu, x86_64")])
        p = self.part("A02.b")
        self.assertEqual((p["result"], p["facts"][0]["where"]), ("fail", "Mac, arm64"), "it names the computer on which it failed")
        self.assertIn("Mac, arm64", p["say"])
        self.maker([f("Mac, arm64", "untested"), f("Ubuntu, x86_64")])
        self.assertEqual((self.part("A02.b")["result"], self.part("A02.b")["facts"][0]["where"]), ("pass", "Ubuntu, x86_64"), "a computer that lacks something says nothing against it")


class Independent(ProofCase):
    def test_the_makers_own_tests_never_clear_an_independent_check(self):
        scope = json.loads(json.dumps(SMALL))
        scope["checks"][0]["parts"][0] |= {"as": "independent", "need": ["run:hidden"]}
        (self.dir / "scope.json").write_text(json.dumps(scope))
        proof._scope.cache_clear()
        self.addCleanup(proof._scope.cache_clear)
        f = {"name": "run:hidden", "result": "pass", "at": self.clock.now(), "s": 9.0, "tests": 40, "where": "Ubuntu, x86_64", "by": "maker", "say": ""}
        self.maker([f])
        p = self.part("A01.a")
        self.assertEqual(p["result"], "untested")
        self.assertIn("somebody else", p["say"])
        self.maker([{**f, "by": "independent"}])
        self.assertEqual(self.part("A01.a")["result"], "pass")


class Running(ProofCase):
    def begin(self, which: str = "open") -> int:
        with self.core.store.tx() as c:
            return proof.start(self.core, c, self.ws, self.owner, which)["jobs"]

    def go(self) -> str | None:
        return work.one(self.core, "worker-media", ["proof.run", "clip.find"])

    def stand_in(self, text: str) -> None:
        p = self.dir / "one"
        p.write_text("#!/bin/sh\n" + text)
        p.chmod(0o755)
        self.use(command=lambda name: [str(p), name])

    def test_a_real_one_runs_by_itself_and_leaves_nothing(self):
        self.assertEqual(self.begin(), 2, "the browser is not on this computer")
        self.assertEqual(self.begin(), 0, "pressed twice")
        (self.home / "work").mkdir(exist_ok=True)
        before = {p for p in self.home.rglob("*") if "work" in p.parts}
        self.assertEqual((self.go(), self.go(), self.go()), ("done", "done", None))
        x = self.part("A01.a")
        self.assertEqual(x["result"], "pass")
        self.assertTrue(all(f["tests"] >= 1 and f["by"] == "here" for f in x["facts"]))
        self.assertEqual({p for p in self.home.rglob("*") if "work" in p.parts}, before)
        self.assertEqual(self.begin(), 0, "what is proven is not run again")
        self.assertEqual(self.begin("all"), 2)

    def test_it_has_its_own_folder_and_no_way_out(self):
        self.stand_in(f'env > {self.dir}/env\necho "Ran 1 test in 0.1s" >&2; echo OK >&2')
        self.begin()
        with mock.patch.dict(os.environ, {"ATTN_HOME": str(self.home), "ATTN_PASSPHRASE": PASS, "MY_TOKEN": "secret-token-1"}):
            self.go()
        e = (self.dir / "env").read_text()
        self.assertNotIn(PASS, e)
        self.assertNotIn("secret-token-1", e)
        self.assertNotIn(f"ATTN_HOME={self.home}\n", e)
        self.assertIn("HTTPS_PROXY=http://127.0.0.1:9\n", e)

    def test_a_failure_gets_a_second_try_and_both_are_written_down(self):
        self.stand_in(f'if [ -e {self.dir}/again ]; then echo "Ran 2 tests in 0.1s" >&2; echo OK >&2; exit 0; fi\ntouch {self.dir}/again\necho "FAIL: a slow moment" >&2; echo "Ran 2 tests in 0.1s" >&2; exit 1')
        self.begin()
        self.assertEqual(self.go(), "done")
        f = next(f for f in self.part("A01.a")["facts"] if f["result"] == "pass")
        self.assertEqual(f["tries"], 2)
        self.assertIn("second", f["say"])
        self.assertIn("a slow moment", proof.log(self.core, f["name"]))

    def test_what_tests_nothing_has_failed(self):
        for out, want in (("Ran 0 tests in 0.0s\\nNO TESTS RAN", "fail"), ("Ran 3 tests in 0.0s\\nOK (skipped=3)", "untested"), ("Ran 3 tests in 0.0s\\nOK (skipped=1)", "pass"), ("no idea", "fail")):
            self.stand_in(f'printf "{out}\\n" >&2')
            self.begin("all")
            self.go()
            f = self.core.store.one("SELECT result FROM proof ORDER BY at DESC,rowid DESC LIMIT 1")
            self.assertEqual(f["result"], want, out)
            with self.core.store.tx() as c:
                proof.stop(self.core, c, self.ws, self.owner)

    def test_a_clip_goes_first(self):
        self.stand_in("sleep 30")
        self.begin()
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "clip.find", "later", {}, priority=15, not_before=self.clock.now() + 1000)
        self.clock.advance(500)
        t = time.monotonic()
        __import__("threading").Timer(0.5, self.clock.advance, (1000,)).start()
        self.assertEqual(self.go(), "waits")
        self.assertLess(time.monotonic() - t, 4)
        j = self.core.store.one("SELECT * FROM job WHERE kind='proof.run' ORDER BY updated_at DESC LIMIT 1")
        self.assertEqual((j["state"], j["retries"]), ("queued", 0))

    def test_stop_ends_the_rest(self):
        self.stand_in("sleep 30")
        self.begin()

        def stop() -> None:
            with self.core.store.tx() as c:
                proof.stop(self.core, c, self.ws, self.owner)
            self.core.store.release_thread()
        __import__("threading").Timer(0.5, stop).start()
        t = time.monotonic()
        self.go()
        self.assertLess(time.monotonic() - t, 6)
        self.assertIsNone(self.go())
        self.assertIsNone(self.page()["run"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM proof"), 0, "what was cut off is no proof")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 0)
        self.assertEqual(self.begin(), 2, "and it can begin again")

    def test_the_page_knows_how_far_it_is(self):
        self.stand_in('echo "Ran 1 test in 0.1s" >&2; echo OK >&2')
        self.assertIsNone(self.page()["run"])
        self.begin()
        r = self.page()["run"]
        self.assertEqual((r["left"], r["of"]), (2, 2))
        self.go()
        self.assertEqual((self.page()["run"]["left"], self.page()["run"]["of"]), (1, 2))
        self.go()
        self.assertIsNone(self.page()["run"])

    def test_only_what_stands_in_the_list_is_run(self):
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "proof.run", "odd", {"name": "os.system"}, priority=95)
        with mock.patch.object(proof, "command", lambda n: self.fail("it was started")):
            self.assertEqual(self.go(), "failed")


class Giving(ProofCase):
    def give(self) -> zipfile.ZipFile:
        f = proof.export(self.core, self.ws, self.owner)
        self.addCleanup(f.unlink, missing_ok=True)
        z = zipfile.ZipFile(f)
        self.addCleanup(z.close)
        return z

    def test_it_holds_what_a_stranger_needs_to_judge(self):
        self.put("test_data.Doors", out="Ran 3 tests")
        proof.note(self.core, self.owner, "A02.a", 5, 4, "Mai", "")
        z = self.give()
        names = set(z.namelist())
        self.assertLessEqual({"READ ME.txt", "checks.html", "proof.json", "scope.json", "receipts.json", "costs.json", "hours.json", "open risks.json", "traces.json", "recording.json", "list.json", "output/test_data.Doors.txt"}, names)
        p = json.loads(z.read("proof.json"))
        self.assertEqual(set(p["binding"]), {"release", "configuration", "model", "policy", "inputs", "environment"})
        self.assertEqual(len(p["checks"]), 2)
        lst = json.loads(z.read("list.json"))
        self.assertEqual({n: hashlib.sha256(z.read(n)).hexdigest() for n in names - {"list.json"}}, lst["files"])
        self.assertTrue(proof.genuine(lst))
        self.assertFalse(proof.genuine({**lst, "files": {**lst["files"], "proof.json": "0" * 64}}))

    def test_nobody_is_named_and_no_secret_leaves(self):
        self.core.vault.put_secret(self.ws, "youtube:ac_1", "very-secret-token")
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "provider:x", "Something with mai@example.org and +84 901 234 567 went wrong at https://user:pw@example.org/a?key=very-secret-token.")
        proof.note(self.core, self.owner, "A02.a", 5, 4, "Mai Tran", "Mai Tran sat beside.")
        z = self.give()
        for n in z.namelist():
            b = z.read(n).decode("utf-8")
            for w in ("very-secret-token", "mai@example.org", "901 234 567", "Mai Tran", self.core.store.val("SELECT name FROM principal LIMIT 1"), str(self.home)):
                self.assertNotIn(w, b, n)

    def test_it_is_written_down_and_leaves_no_copy(self):
        self.give()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='proof.export'"), 1)

    def test_what_is_gone_stays_gone(self):
        """A film of a source that was taken back is named by its number only."""
        z = self.give()
        self.assertNotIn("title", json.dumps(json.loads(z.read("traces.json"))))


del Conflict, Denied
