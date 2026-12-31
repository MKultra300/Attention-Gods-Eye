"""The runner itself is a checker: it must find what it was asked for, and nothing else may stand in its way."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from checks import number
from gateway.releases import PARTS

ROOT = Path(__file__).resolve().parents[1]


class Number(unittest.TestCase):
    """An installation takes over a program only when its number is higher. So a change without a higher number would reach nobody."""

    def test_a_changed_program_needs_a_higher_number(self):
        for old, new, changed, good in (("1.0.1", "1.0.1", ["attn/work.py"], False), ("1.0.9", "1.0.10", ["attn/work.py", "VERSION"], True), ("1.0.10", "1.0.9", ["web/style.css"], False),
                                        ("1.0.1", "1.0.1", ["README.md", "install.sh", ".github/workflows/check.yml", ""], True), ("1.0.1", "1.0.1", ["VERSION"], True), ("1.0.1", "1.0.1", ["checks/evidence.json", "docs/PLAN.md"], True), ("1.0.1", "1.0.1", ["checks/evidence.json", "checks/scope.json"], False), ("1.9.0", "2.0.0", ["docs/OPERATOR.md"], True)):
            self.assertEqual(not number.problem(old, new, changed, PARTS), good, (old, new, changed))

    def test_it_knows_what_belongs_to_the_program(self):
        self.assertEqual(number.parts(), PARTS)


class Runner(unittest.TestCase):
    def setUp(self) -> None:
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.at = Path(t.name)
        (self.at / "tests").mkdir()
        shutil.copy(ROOT / "tests/run.py", self.at / "tests/run.py")
        (self.at / "tests/__init__.py").touch()
        self.put("test_one", "class A(unittest.TestCase):\n    def test_x(self): pass\n\nclass B(unittest.TestCase):\n    def test_y(self): pass\n")
        self.put("test_one_more", "class C(unittest.TestCase):\n    def test_z(self): pass\n")

    def put(self, name: str, code: str) -> None:
        (self.at / f"tests/{name}.py").write_text("import unittest\n\n" + code)

    def go(self, *names: str) -> tuple[int, str]:
        r = subprocess.run([sys.executable, "-m", "tests.run", "-j", "2", *names], cwd=self.at, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def test_a_failure_can_be_read_beside_the_change(self):
        self.put("test_red", "class R(unittest.TestCase):\n    def test_r(self): self.assertEqual('100 %', 'two\\nlines')\n")
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            code, out = self.go("test_red", "test_one.A")
        notes = [x for x in out.split("\n") if x.startswith("::")]
        self.assertEqual((code, len(notes)), (1, 1), out)
        self.assertTrue(notes[0].startswith("::error title=tests.test_red.R::"))
        self.assertIn("100 %25", notes[0])
        self.assertIn("%0A", notes[0])

    def test_the_results_can_be_kept_as_a_file(self):
        for names, all_ in (((), True), (("test_one.A",), False)):
            code, out = self.go("--out", str(self.at / "r.json"), *names)
            r = json.loads((self.at / "r.json").read_text())
            self.assertEqual((code, r["all"], len(r["classes"])), (0, all_, 3 if all_ else 1), out)
        self.assertEqual({k: r["classes"][0][k] for k in ("name", "ok", "tests", "skipped")}, {"name": "tests.test_one.A", "ok": True, "tests": 1, "skipped": 0})

    def test_a_broken_neighbour_does_not_stand_in_the_way(self):
        self.put("test_other", "import not_there_at_all\n")
        for names, n in ((["test_one"], 3), (["test_one.A"], 1), (["test_one.A", "test_one_more"], 2)):
            code, out = self.go(*names)
            self.assertEqual((code, out.strip().split("\n")[-1].split(" ")[0]), (0, str(n)), (names, out))
        for names in ([], ["test_other"], ["A"]):
            code, out = self.go(*names)
            self.assertNotEqual(code, 0, names)
            self.assertIn("test_other", out)

    def test_a_group_that_stands_still_says_where(self):
        """A check on a real Mac stood still for fifteen minutes and left two letters behind (31 December 2026)."""
        self.put("test_stuck", "import threading\n\nclass S(unittest.TestCase):\n    def test_it_waits_for_nobody(self): threading.Event().wait()\n")
        code, out = self.go("--limit", "2", "test_stuck", "test_one.A")
        self.assertEqual((code, out.strip().split("\n")[-1].split(". ")[-1]), (1, "FAILED: tests.test_stuck.S"), out)
        self.assertRegex(out, r"Not finished after 2 seconds[^\x00]*test_stuck\.py\", line 6 in test_it_waits_for_nobody")

    def test_nothing_found_is_a_failure(self):
        for names in (["test_none"], ["test_one.Nobody"]):
            self.assertNotEqual(self.go(*names)[0], 0, names)

    def test_every_name_has_to_find_something(self):
        code, out = self.go("test_one.A", "test_one.Renamed")
        self.assertNotEqual(code, 0, "a protected test that was renamed away must not vanish quietly")
        self.assertIn("test_one.Renamed", out)


if __name__ == "__main__":
    unittest.main()
