"""Stands in for the media worker so that delivery and story tests run in milliseconds. It writes real files with the plan inside,
and a quality report that a perfect render would give. Tests that need a real picture or voice use the real worker."""
from __future__ import annotations

import json
from pathlib import Path


def spoken(plan: dict, i: int) -> tuple[str, str]:
    b = plan["beats"][i]
    j = "" if plan["lang"] in ("ja",) else " "
    return " ".join(j.join(p[0] for p in s) for s in b["say"]), " ".join(j.join(p[1] for p in s) for s in b["say"])


class Stub:
    """Call it like studio.worker. `spoil` may change the report or the files before they are written."""

    def __init__(self, spoil=None) -> None:
        self.runs, self.spoil, self.fail = [], spoil, None

    def __call__(self, args, cwd, limit_s, alive=lambda: True, keep=None) -> dict:
        if self.fail:
            raise self.fail
        if args[0] == "measure":  # out.json, then one or more images
            m = json.loads((Path(__file__).parent / "fixtures" / "goes" / "measure.json").read_text())
            Path(args[1]).write_text(json.dumps(m[-1:]))
            self.runs.append(("measure", Path(args[2]).stat().st_size))
            return {"ok": True}
        cmd, plan, out = args[0], json.loads(Path(args[1]).read_text("utf-8")), Path(args[2])
        self.runs.append((cmd, plan["lang"]))
        if cmd == "render":
            body = b"\x00\x00\x00\x18ftypmp42" + json.dumps(plan, ensure_ascii=False, sort_keys=True).encode() + bytes(9 << 20)
            (out / "video.mp4").write_bytes(body)
            (out / "cover.jpg").write_bytes(b"\xff\xd8\xff" + json.dumps(plan["cover"], ensure_ascii=False).encode())
            (out / "subtitles.srt").write_text("\n".join(f"{i + 1}\n00:00:0{i},000 --> 00:00:0{i + 1},000\n{spoken(plan, i)[0]}\n" for i in range(len(plan["beats"]))), "utf-8")
            (out / "timeline.json").write_text(json.dumps({"duration": 42.0, "beats": []}))
            (out / "render.json").write_text(json.dumps({"seconds": {}, "duration": 42.0}))
            return {"ok": True}
        q = {"container": {"duration": 42.0, "width": 1080, "height": 1920}, "sound": {"lufs": -14.5}, "picture": {}, "cover": {"contrast": 8.0}, "ear": "stub", "findings": [],
             "heard": [{"t0": float(i), "t1": float(i + 1), "beats": [b["id"]], "meant": spoken(plan, i)[0], "heard": spoken(plan, i)[0], "distance": 0.0} for i, b in enumerate(plan["beats"])]}
        if self.spoil:
            self.spoil(q, plan, out)
        (out / "qc.json").write_text(json.dumps(q, ensure_ascii=False))
        return {"ok": True}
