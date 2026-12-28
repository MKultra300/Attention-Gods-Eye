"""A workspace with recordings of its own. A stand-in listens and cuts: it answers like the real media worker and writes real files."""
from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

from attn import clips, install, work
from attn.produce import studio
from tests.media_stub import Stub
from tests.support import CoreCase

LINES = {"en": ("Why does nobody talk about this?", "I lost forty thousand dollars in one afternoon.", "And the worst part is that I knew better.", "So here is what I changed.", "I never trade before ten in the morning.", "That one rule saved my year."),
         "ko": ("왜 아무도 이 이야기를 하지 않을까요?", "저는 하루 만에 사천만 원을 잃었습니다.", "그래서 규칙을 하나 만들었어요."), "ja": ("どうして誰もこの話をしないのでしょうか？", "一日で四百万円を失いました。", "だからルールを一つ決めました。")}


def spoken(lines, t: float = 10.0, pace: float = 0.3, gap: float = 0.25) -> list[dict]:
    """Sentences with a time for every word, as the listener writes them down."""
    out = []
    for q in lines:
        ws = []
        for w in q.split(" "):
            ws.append({"text": w, "t0": round(t, 2), "t1": round(t + pace, 2)})
            t += pace
        out.append({"t0": ws[0]["t0"], "t1": ws[-1]["t1"], "text": q, "words": ws})
        t += gap
    return out


def heard(lang: str = "en", moments: int = 2, seconds: float = 300.0) -> dict:
    s = spoken(LINES.get(lang, ()), pace=1.8 if lang == "ja" else 0.3)
    ms = [{"t0": s[a]["t0"], "t1": s[b - 1]["t1"], "score": round(0.9 - 0.1 * k, 2), "why": ["opens with a question"], "hook": s[a]["text"], "text": " ".join(q["text"] for q in s[a:b]), "from": a, "to": b, "seconds": 9.0}
          for k, (a, b) in enumerate(((0, 3), (3, 6)) if len(s) > 3 else ((0, len(s)),))][:moments] if s else [{"t0": 20.0, "t1": 40.0, "score": 0.5, "why": ["the liveliest part"], "hook": "", "text": "", "from": 0, "to": 0, "seconds": 20.0}]
    return {"schema": "attn.heard.v1", "source": {"duration": seconds, "sound": True, "picture": True, "w": 1920, "h": 1080, "fps": 30, "hdr": False}, "lang": lang, "sentences": s, "moments": ms,
            "speech": [[s[0]["t0"], s[-1]["t1"]]] if s else [], "loud": [-20.0] * int(seconds * 10), "listened_s": 60.0, "spoken_s": 60.0, "seconds": 5.0}


class Cutter(Stub):
    def __init__(self) -> None:
        super().__init__()
        self.heard, self.unreadable, self.steps, self.plans, self.findings = heard(), "", [], [], []

    def __call__(self, args, cwd, limit_s, alive=lambda: True, keep=None) -> dict:
        if args[0] not in ("find", "clip"):
            return super().__call__(args, cwd, limit_s, alive, keep)
        if self.fail:
            raise self.fail
        plan, out = json.loads(Path(args[1]).read_text("utf-8")), Path(args[2])
        out.mkdir(parents=True, exist_ok=True)
        self.runs.append((args[0], plan.get("lang", "")))
        self.plans.append(plan)
        assert Path(plan["file"]).is_file(), plan["file"]
        if self.unreadable:
            return {"ok": False, "unreadable": self.unreadable}
        if args[0] == "find":
            for done, step in self.steps:
                (out / "progress.json").write_text(json.dumps({"done": done, "step": step}))
                assert alive()
            (out / "heard.json").write_text(json.dumps(self.heard, ensure_ascii=False), "utf-8")
            return {"ok": True, "moments": len(self.heard["moments"]), "lang": self.heard["lang"], "seconds": 5.0}
        (out / "video.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + json.dumps(plan, ensure_ascii=False, sort_keys=True).encode())
        (out / "cover.jpg").write_bytes(b"\xff\xd8\xff" + plan["cover"].encode())
        (out / "subtitles.srt").write_text(" ".join(w["text"] for w in plan["words"]), "utf-8")
        (out / "timeline.json").write_text(json.dumps({"duration": 9.0, "beats": []}))
        (out / "render.json").write_text(json.dumps({"seconds": {}, "duration": 9.0}))
        (out / "qc.json").write_text(json.dumps({"container": {"duration": 9.0, "width": 1080, "height": 1920}, "sound": {"lufs": -14.0}, "picture": {}, "cover": {}, "findings": self.findings}))
        return {"ok": True, "findings": 0}


class ClipCase(CoreCase):
    def setUp(self) -> None:
        super().setUp()
        install.workspace(self.core, self.ws)
        self.cut = Cutter()
        p = mock.patch.object(studio, "worker", self.cut)
        p.start()
        self.addCleanup(p.stop)

    def file(self, name: str = "surf.mp4", body: bytes = b"") -> Path:
        d = self.core.home / "work" / "uploads"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"in-{name}"
        p.write_bytes(body or b"film " + name.encode() * 50)
        return p

    def take(self, name: str = "surf.mp4", body: bytes = b"", **k) -> str:
        k = {"mine": True} | k
        return clips.take(self.core, self.ws, self.owner, self.file(name, body), name, **k)["film"]

    def jobs(self, *kinds) -> list[str]:
        out = []
        while s := work.one(self.core, "test", list(kinds) or ["clip.find", "edition.render"]):
            out.append(s)
            assert len(out) < 60, "the queue does not drain"
        return out

    def film(self, fid: str):
        return self.core.store.one("SELECT * FROM film WHERE id=?", fid)

    def path(self, fid: str) -> Path:
        return clips.path(self.core, self.film(fid))

    def made(self, fid: str) -> list:
        """The newest version of every clip of this recording, the best first."""
        return self.core.store.all("SELECT e.* FROM edition e JOIN story s ON s.id=e.story_id WHERE s.kind='clip' AND json_extract(s.angle,'$.film')=? AND e.revision=(SELECT max(revision) FROM edition WHERE story_id=s.id) "
                                   "ORDER BY json_extract(s.angle,'$.score') DESC", fid)

    def ready(self, name: str = "surf.mp4", **k) -> tuple[str, list]:
        f = self.take(name, **k)
        self.jobs()
        return f, self.made(f)

    def change(self, e, **edits):
        with self.core.store.tx() as c:
            clips.change(self.core, c, self.ws, e["id"], self.owner, edits, e["version"])
        self.jobs()
        return self.core.store.one("SELECT * FROM edition WHERE story_id=? ORDER BY revision DESC LIMIT 1", e["story_id"])
