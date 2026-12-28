"""Ten programs start at the same moment on an empty computer. They must agree on one key, one number and one record of decisions."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from attn.core import Core

ROOT = Path(__file__).resolve().parents[1]
ONE = """
import json, sys, time
from pathlib import Path
from attn.core import Core
n, home, at = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3])
time.sleep(max(0, at - time.time()))
c = Core(home)
c.vault.put_secret("ws", "s" + n, "value " + n)
print(json.dumps([c.backup.host()["host"], c.anchor.problem(c.store.c), c.store.schema_version()]))
"""


class Together(unittest.TestCase):
    def test_ten_programs_one_installation(self):
        for _ in range(4):
            home = Path(tempfile.mkdtemp(prefix="attn-first-"))
            self.addCleanup(shutil.rmtree, home, True)
            at = time.time() + 1.6
            ps = [subprocess.Popen([sys.executable, "-c", ONE, str(i), str(home / "h"), str(at)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(10)]
            out = [p.communicate(timeout=60) for p in ps]
            self.assertEqual([e[-300:] for _, e in out if e], [])
            self.assertEqual(len({o for o, _ in out}), 1, out)
            self.assertIsNone(json.loads(out[0][0])[1])
            c = Core(home / "h")
            try:
                self.assertEqual([c.vault.get_secret("ws", f"s{i}") for i in range(10)], [f"value {i}" for i in range(10)])
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
