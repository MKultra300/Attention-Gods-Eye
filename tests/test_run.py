"""The runner itself is a checker: it must find what it was asked for, and nothing else may stand in its way."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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

    def test_a_broken_neighbour_does_not_stand_in_the_way(self):
        self.put("test_other", "import not_there_at_all\n")
        for names, n in ((["test_one"], 3), (["test_one.A"], 1), (["test_one.A", "test_one_more"], 2)):
            code, out = self.go(*names)
            self.assertEqual((code, out.strip().split("\n")[-1].split(" ")[0]), (0, str(n)), (names, out))
        for names in ([], ["test_other"], ["A"]):
            code, out = self.go(*names)
            self.assertNotEqual(code, 0, names)
            self.assertIn("test_other", out)

    def test_nothing_found_is_a_failure(self):
        for names in (["test_none"], ["test_one.Nobody"]):
            self.assertNotEqual(self.go(*names)[0], 0, names)

    def test_every_name_has_to_find_something(self):
        code, out = self.go("test_one.A", "test_one.Renamed")
        self.assertNotEqual(code, 0, "a protected test that was renamed away must not vanish quietly")
        self.assertIn("test_one.Renamed", out)


if __name__ == "__main__":
    unittest.main()
