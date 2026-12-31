"""One command for somebody from outside: python -m checks. It judges from what it has run itself, and says so when that was nothing."""
from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from attn import proof
from checks import __main__ as C


class Command(TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="attn-command-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.evidence = self.dir / "evidence.json"
        p = mock.patch.object(proof, "EVIDENCE", self.evidence)
        p.start()
        self.addCleanup(p.stop)

    def run_(self, *argv: str) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = C.main([str(a) for a in argv])
        return code, out.getvalue()

    def fact(self, name="test_data.Doors", result="pass", where="Computer A", at=0, **k) -> dict:
        return {"name": name, "result": result, "at": at or C.now(), "s": 1.0, "tests": 3, "where": where, "by": "maker", "say": "", **k}

    def test_it_judges_from_what_it_has_run_itself(self):
        self.evidence.write_text(json.dumps({"schema": "attn.evidence.v1", "program": proof.program(), "version": "1", "facts": [self.fact("test_kernel_safety.StopTests")]}))
        code, out = self.run_("--only", "test_data.Doors", "-j", "1", "--out", self.dir / "r.json")
        self.assertEqual(code, 0, out)
        r = json.loads((self.dir / "r.json").read_text())
        self.assertEqual(([f["name"] for f in r["facts"]], r["program"]), (["test_data.Doors"], proof.program()))
        self.assertEqual(len(re.findall(r"^[AB]\d\d ", out, re.M)), 27, "every check is named, also the ones without proof")
        self.assertIn(proof.program()[:12], out)
        self.assertNotIn("StopTests", out, "what the maker says is not what the checker has seen")

    def test_a_failure_ends_with_one_and_nothing_with_two(self):
        with mock.patch.object(C, "run", lambda k: {"name": k, "ok": False, "tests": 3, "skipped": 0, "s": 0.1, "out": "FAIL: the door stands open"}):
            code, out = self.run_("--only", "test_data.Doors")
        self.assertEqual((code, "the door stands open" in out), (1, True))
        with mock.patch.object(C, "run", lambda k: {"name": k, "ok": True, "tests": 3, "skipped": 3, "s": 0.1, "out": ""}):
            self.assertEqual(self.run_("--only", "test_data.Doors")[0], 2, "everything skipped is nothing seen")
        with self.assertRaises(SystemExit) as e:
            self.run_("--only", "test_nothing.Here")
        self.assertIn("test_nothing.Here", str(e.exception))

    def test_an_independent_checker_brings_tests_of_his_own(self):
        d = self.dir / "own"
        d.mkdir()
        (d / "test_own.py").write_text("import unittest\nfrom attn import brand\nclass Own(unittest.TestCase):\n    def test_name(self):\n        self.assertTrue(brand.NAME)\n")
        code, out = self.run_("--hidden", d, "--only", "none", "--out", self.dir / "r.json")
        f = json.loads((self.dir / "r.json").read_text())["facts"]
        self.assertEqual((code, [(x["name"], x["result"], x["tests"], x["by"]) for x in f]), (0, [("run:hidden", "pass", 1, "independent")]))
        self.assertRegex(f[0]["say"], r"[0-9a-f]{12}", "it says which tests they were")
        (d / "test_own.py").write_text("import unittest\nclass Own(unittest.TestCase):\n    def test_name(self):\n        self.fail('no')\n")
        self.assertEqual(self.run_("--hidden", d, "--only", "none")[0], 1)
        (d / "test_own.py").unlink()
        self.assertEqual(self.run_("--hidden", d, "--only", "none")[0], 1, "a folder without tests proves nothing")

    def test_proof_from_elsewhere_counts_for_the_same_program_only(self):
        a, b = self.dir / "a.json", self.dir / "b.json"
        a.write_text(json.dumps({"schema": "attn.evidence.v1", "program": proof.program(), "facts": [self.fact(at=1000), self.fact(where="Computer B", at=1000)]}))
        b.write_text(json.dumps({"schema": "attn.evidence.v1", "program": proof.program(), "facts": [self.fact(at=2000, result="fail")]}))
        self.assertEqual(self.run_("keep", a, b)[0], 0)
        have = json.loads(self.evidence.read_text())
        self.assertEqual([(f["where"], f["result"], f["at"]) for f in have["facts"]], [("Computer A", "fail", 2000), ("Computer B", "pass", 1000)], "the newest one of each computer")
        b.write_text(json.dumps({"schema": "attn.evidence.v1", "program": "0" * 64, "facts": [self.fact(at=3000)]}))
        with self.assertRaisesRegex(SystemExit, "another program"):
            self.run_("keep", b)
        self.evidence.write_text(json.dumps({**have, "program": "0" * 64}))
        self.run_("keep", a)
        self.assertEqual(len(json.loads(self.evidence.read_text())["facts"]), 2, "what was proven about an earlier program is gone")

    def test_the_life_of_an_installation_counts_for_its_own_version_only(self):
        f, here = self.dir / "installed.json", (proof.ROOT / "VERSION").read_text().strip()
        tell = lambda v: f.write_text(json.dumps({"schema": "attn.installed-check.v1", "version": v, "ok": True, "steps": [{"step": "Install", "ok": True, "seconds": 12.0, "told": ""}]}))  # noqa: E731
        tell(here)
        self.assertEqual(self.run_("keep", f)[0], 0)
        tell("0.9.0")
        with self.assertRaisesRegex(SystemExit, "another program"):
            self.run_("keep", f)

    def test_the_notes_at_github_come_back_whole(self):
        many = [self.fact(f"test_{i:03}.{'Long' * 6}", at=C.now()) for i in range(260)]
        lines = C.notes({"schema": "attn.evidence.v1", "program": proof.program(), "facts": many})
        self.assertLessEqual(len(lines), 10, "GitHub keeps ten of them for each step")
        self.assertTrue(all(len(x) < 4096 and "\n" not in x for x in lines))
        back = C.back([{"title": x.split("title=")[1].split("::")[0], "message": x.split("::", 2)[2]} for x in lines])
        self.assertEqual([(f["name"], f["result"], f["tests"], f["where"]) for r in back for f in r["facts"]], [(f["name"], "pass", 3, "Computer A") for f in many])
        self.assertEqual({r["program"] for r in back}, {proof.program()})

    def test_what_ran_at_github_becomes_proof(self):
        a, b = self.dir / "tests.json", self.dir / "installed.json"
        a.write_text(json.dumps({"schema": "attn.tests.v1", "all": True, "s": 400.0, "classes": [{"name": "tests.test_data.Doors", "ok": True, "tests": 3, "skipped": 0, "s": 1.5}, {"name": "tests.test_box.Outside", "ok": True, "tests": 4, "skipped": 4, "s": 0.2}]}))
        b.write_text(json.dumps({"schema": "attn.installed-check.v1", "version": (proof.ROOT / "VERSION").read_text().strip(), "ok": True, "steps": [{"step": "Install", "ok": True, "seconds": 12.0, "told": ""}, {"step": "Remove", "ok": True, "seconds": 1.0, "told": ""}]}))
        code, out = self.run_("say", a, b, self.dir / "not there.json")
        got = {f["name"]: f for r in C.back([{"title": x.split("title=")[1].split("::")[0], "message": x.split("::", 2)[2]} for x in out.splitlines() if x.startswith("::notice")]) for f in r["facts"]}
        self.assertEqual({n: (f["result"], f["tests"]) for n, f in got.items()}, {"test_data.Doors": ("pass", 3), "test_box.Outside": ("untested", 0), "run:clean": ("pass", 3), "run:installed": ("pass", 2)})
        self.assertIn("2 of 2 steps", got["run:installed"]["say"])
        x = json.loads(a.read_text())
        x["classes"][0]["ok"] = False
        a.write_text(json.dumps(x))
        self.assertEqual({f["name"]: f["result"] for f in C.report(a)["facts"]}, {"test_data.Doors": "fail", "test_box.Outside": "untested", "run:clean": "fail"})
        a.write_text(json.dumps({**x, "all": False}))
        self.assertNotIn("run:clean", [f["name"] for f in C.report(a)["facts"]], "a part of the tests is not the whole test")

    def test_the_checkpoint_replaces_only_its_own_block(self):
        plan = self.dir / "PLAN.md"
        plan.write_text("before\n<!-- checkpoint:start -->\nold\n<!-- checkpoint:end -->\nafter\n")
        with mock.patch.object(C, "PLAN", plan):
            self.assertEqual(self.run_("checkpoint")[0], 0)
        t = plan.read_text()
        self.assertTrue(t.startswith("before\n") and t.endswith("\nafter\n") and "\nold\n" not in t)
        for w in (proof.program()[:12], "27", "Next"):
            self.assertIn(w, t)
