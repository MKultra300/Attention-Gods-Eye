"""The clip maker itself, run with the media environment."""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv-media" / "bin" / "python"


class ClipMedia(unittest.TestCase):
    def run_(self, *names: str) -> None:
        p = subprocess.run([str(PY), "-m", "unittest", *(f"tests.clip_cases.{n}" for n in names)], cwd=ROOT, capture_output=True, text=True, timeout=400)
        self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-4000:])
        self.assertNotIn("Ran 0 tests", p.stderr)

    def test_moments_cuts_and_aim(self):
        self.run_("Sentences", "Pick", "Scenes", "Cut", "Aim", "Faces", "Look")

    def test_clips_are_cut_with_real_sound_and_pictures_and_pass_their_checks(self):
        self.run_("Film")


if __name__ == "__main__":
    unittest.main()
