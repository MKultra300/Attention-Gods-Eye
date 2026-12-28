"""Command line of the media worker: `python -m attn.produce render|inspect|frames plan.json out/`. The core starts this as a child process."""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from pathlib import Path


def main(argv: list[str]) -> int:
    if argv[0] == "measure":  # measure out.json a.fits b.fits ...
        from .plates import measure
        r = []
        for p in argv[2:]:
            try:
                r.append({"file": Path(p).name, **measure(Path(p))})
            except (ValueError, KeyError) as e:
                r.append({"file": Path(p).name, "error": str(e)[:200]})
        Path(argv[1]).write_text(json.dumps(r))
        return 0
    cmd, plan, out = argv[0], json.loads(Path(argv[1]).read_text("utf-8")), Path(argv[2])
    models = Path(os.environ.get("ATTN_MODELS") or Path(__file__).resolve().parents[2] / "models")
    cache = Path(os.environ.get("ATTN_MEDIA_CACHE", out / "cache"))
    workers = int(os.environ.get("ATTN_RENDER_WORKERS", os.cpu_count() or 2))
    if cmd in ("find", "clip"):  # a recording of the owner: its best moments, or one finished clip
        from . import clip
        try:
            if cmd == "find":
                r = clip.find(plan, out, models, workers)
                print(json.dumps({"ok": True, "needs": r["needs"]} if "needs" in r else {"ok": True, "moments": len(r["moments"]), "lang": r["lang"], "seconds": r["seconds"]}))
            else:
                r = clip.render(plan, out, workers)
                q = clip.inspect(out)
                print(json.dumps({"ok": True, "video": r["video"], "duration": r["duration"], "seconds": r["seconds"], "findings": len(q["findings"])}))
        except clip.Unreadable as e:
            print(json.dumps({"ok": False, "unreadable": str(e)}))
        return 0
    from . import video
    if cmd == "render":
        r = video.render(plan, out, models, cache, workers, Path(argv[1]).resolve().parent)
        print(json.dumps({"ok": True, "video": r["video"], "duration": r["duration"], "seconds": r["seconds"]}))
        return 0
    if cmd == "inspect":  # plan is unused here; argv[2] is a rendered folder
        from . import listen, qc
        r = qc.inspect(out, listen.Ear(models, workers) if "--no-ear" not in argv else None)
        print(json.dumps({"ok": True, "findings": len(r["findings"])}))
        return 0
    if cmd == "frames":  # a contact sheet for a person to look at
        import skia

        from . import speech
        from .draw import H, W
        out.mkdir(parents=True, exist_ok=True)
        meta = video.make_plates(plan, cache / "plates", Path(argv[1]).resolve().parent)
        _, tl = speech.narrate(plan, speech.Voice(models, cache / "speech", workers))
        film = video.Film(plan, tl, meta)
        times = [float(x) for x in argv[3].split(",")] if len(argv) > 3 else [b["t0"] + (b["t1"] - b["t0"]) * f for b in tl["beats"] for f in (0.35, 0.9)]
        cols, s = 5, 0.36
        rows = -(-len(times) // cols)
        sh = skia.Surface(int(W * s * cols), int(H * s * rows))
        for i, t in enumerate(times):
            im = film.frame(t).makeImageSnapshot()
            sh.getCanvas().drawImageRect(im, skia.Rect.MakeXYWH(i % cols * W * s, i // cols * H * s, W * s, H * s), skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear))
        sh.makeImageSnapshot().save(str(out / "sheet.png"), skia.kPNG)
        (out / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False))
        print(json.dumps({"ok": True, "duration": tl["duration"], "beats": [(b["id"], round(b["t0"], 1)) for b in tl["beats"]]}))
        return 0
    print("Use: render|inspect|frames|find|clip plan.json out/", file=sys.stderr)
    return 2


def beside(parent: int) -> None:
    """When the worker that started this program is killed, nobody waits for the film any more. It ends too, with every tool it started,
    instead of taking the computer's strength from the one that is started again."""
    while os.getppid() == parent:
        time.sleep(1)
    os.killpg(0, signal.SIGKILL)


if __name__ == "__main__":
    if who := os.environ.get("ATTN_PARENT"):
        threading.Thread(target=beside, args=(int(who),), daemon=True).start()
    raise SystemExit(main(sys.argv[1:]))
