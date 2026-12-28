"""The film itself. Plans come from the story desk; the media environment draws them, stands in for the voice or uses the real one, and inspects the result."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from attn.story import gather, write
from tests.story_support import StoryCase

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv-media" / "bin" / "python"


class Films(StoryCase):
    lang = ""

    def folder(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="attn-film-"))
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def plans(self, lang: str) -> dict[str, dict]:
        out, now = {}, self.clock.now()
        for kind, fn in gather.KINDS.items():
            with self.core.store.tx() as c:
                g = fn(self.core, c, self.ws, now)
                cl = {x["key"]: {**x, "evidence": [dict(r) for r in c.execute("SELECT origin,url FROM evidence WHERE claim_id=?", (x["id"],))]} for x in g["claims"]}
            out[kind] = write.build(kind, lang, cl, 1146, {"sid": 6})["plan"]
        return out

    def media(self, *args) -> str:
        p = subprocess.run([str(PY), "-m", "tests.media_cases", *map(str, args)], cwd=ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout[-3000:] + p.stderr[-3000:])
        return p.stdout

    def sweep(self, lang: str) -> None:
        d, plans = self.folder(), self.plans(lang)
        self.assertEqual(len(plans), 5)
        for k, p in plans.items():
            (d / f"{k}.{lang}.plan.json").write_text(json.dumps(p, ensure_ascii=False), "utf-8")
        self.assertEqual(self.media("sweep", d).strip(), "ok")


class English(Films):
    def test_every_scene_from_its_first_frame(self):
        self.sweep("en")


class Korean(Films):
    def test_every_scene_from_its_first_frame(self):
        self.sweep("ko")


class Vietnamese(Films):
    def test_every_scene_from_its_first_frame(self):
        self.sweep("vi")


class Japanese(Films):
    def test_every_scene_from_its_first_frame(self):
        self.sweep("ja")


class Hindi(Films):
    def test_every_scene_from_its_first_frame(self):
        self.sweep("hi")


class Listening(Films):
    def test_comparison_and_final_volume(self):
        self.assertEqual(self.media("logic", self.folder()).strip(), "ok")


class Planted(Films):
    def test_a_clean_film_passes_and_each_planted_defect_is_found(self):
        d, p = self.folder(), self.plans("en")["storm"]
        p["beats"] = p["beats"][:3]
        (d / "short.plan.json").write_text(json.dumps(p), "utf-8")
        m = Path(os.environ.get("ATTN_MODELS") or ROOT / "models")
        if not any(m.glob("sherpa-onnx-supertonic-3*")):
            self.skipTest(f"The voice model is not in {m}. Set ATTN_MODELS.")
        self.assertEqual(self.media("real", d, m).strip().splitlines()[-1], "ok")


del Films  # only its languages are test classes

if __name__ == "__main__":
    unittest.main()
