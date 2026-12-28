"""Turn a plan into a finished vertical video: narration, sound, frames, cover, subtitles and a receipt of what was made."""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import subprocess
import time
from pathlib import Path

import skia

from . import plates, scenes, sound, speech
from .draw import H, W, Pen, Type

FPS = 30
CROSS = 0.30


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def make_plates(plan: dict, cache: Path, here: Path | None = None) -> dict:
    """Build each plate once. The name of a cached plate includes everything that shaped it."""
    cache.mkdir(parents=True, exist_ok=True)
    code, out = sha(Path(plates.__file__))[:12], {}
    want = {"moon": {"kind": "moon"}, **{k: {**q, "fits": str((here or Path.cwd()) / q["fits"])} if "fits" in q else q for k, q in plan.get("plates", {}).items()}}
    for name, q in want.items():
        src = sha(Path(q["fits"])) if q["kind"] == "sun" else ""
        key = hashlib.sha256(json.dumps([code, src, {k: v for k, v in q.items() if k not in ("fits", "record")}], sort_keys=True).encode()).hexdigest()[:20]
        png, meta = cache / f"{key}.png", cache / f"{key}.json"
        if not (png.exists() and meta.exists()):
            tmp = cache / f"{key}.{os.getpid()}.png"
            if q["kind"] == "sun":
                m = plates.sun_plate(Path(q["fits"]), tmp)
            elif q["kind"] == "map":
                m = plates.map_plate(tmp, q["lat0"], q["lon0"], q["radius"], tuple(q.get("size", (1080, 1500))), tuple(q.get("centre", (540, 760))), tuple(q.get("highlight", ())))
            else:
                m = plates.moon_plate(tmp)
            tmp.replace(png)
            m["file"] = str(png)
            meta.write_text(json.dumps(m))
        out[name] = json.loads(meta.read_text())
    return out


class Film:
    """Draws any moment of the video."""

    def __init__(self, plan: dict, tl: dict, meta: dict, zoom: float = 1.0) -> None:
        self.plan, self.tl, self.meta, self.lang = plan, tl, meta, plan["lang"]
        self.surface = skia.Surface(round(W * zoom), round(H * zoom))
        self.canvas = self.surface.getCanvas()
        self.canvas.scale(zoom, zoom)
        self.pen = Pen(self.canvas, Type(self.lang), self.lang)
        self.images = {k: skia.Image.open(m["file"]).makeRasterImage() if hasattr(skia.Image, "makeRasterImage") else skia.Image.open(m["file"]) for k, m in meta.items()}
        self.stage = scenes.Stage(self.pen, self.images, meta, self.lang, {})

    def _beat(self, b: dict, t: float, leaving: bool = False) -> None:
        sc = b["scene"]
        self.stage.style = {"headline": None if leaving else b.get("headline"), "accent": b.get("accent", "sun")}
        self.pen.beat = b["id"]
        dur = b["t1"] - b["t0"]
        params = {**sc, "note": b.get("note", "")}
        scenes.SCENES[sc["kind"]](self.stage, t - b["t0"], dur, params)

    def frame(self, t: float, captions: bool = True):
        self.stage.now = t
        c, beats = self.canvas, self.tl["beats"]
        c.clear(0xFF05070F)
        i = max((k for k, b in enumerate(beats) if b["t0"] <= t), default=0)
        b = beats[i]
        x = (t - b["t0"]) / CROSS
        if i and x < 1:
            probe, self.pen.probe = self.pen.probe, False
            self._beat(beats[i - 1], b["t0"], leaving=True)
            self.pen.probe = probe
            e = 1 - (1 - x) ** 3
            clip = skia.Path()
            clip.addCircle(540, 900, 40 + 1180 * e)
            c.save()
            c.clipPath(clip, True)
            self._beat(b, t)
            c.restore()
        else:
            self._beat(b, t)
        if captions:
            self.stage.style["accent"] = b.get("accent", "sun")
            scenes.captions(self.stage, t, self.tl["captions"])
        if self.plan.get("mark"):  # channel name and AI-voice disclosure, on every frame
            self.stage.label(self.plan["mark"], 72, 1524, 26, "mute", 0.85, "left", 700, "mark", 1, "bold", plate={"a": 0.45, "px": 12, "py": 4, "r": 10})
        return self.surface

    def bytes(self, t: float) -> bytes:
        return self.frame(t).makeImageSnapshot().tobytes()

    def layout(self) -> list[dict]:
        """Where every settled text block sits, once per beat and per caption."""
        self.pen.probe, self.pen.boxes = True, []
        for b in self.tl["beats"]:
            self.frame(b["t1"] - 0.05, captions=False)
        for cap in self.tl["captions"]:
            self.stage.now = cap["t0"]
            self.pen.beat = cap["beat"]
            scenes.captions(self.stage, (cap["t0"] + cap["t1"]) / 2, [cap])
        self.pen.probe = False
        return self.pen.boxes


def _segment(args) -> str:
    plan, tl, meta, a, b, path, crf = args
    film = Film(plan, tl, meta)
    p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
                          "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                          "-maxrate", "12M", "-bufsize", "18M", "-profile:v", "high", "-g", "60", "-x264-params", "open-gop=0:threads=2", "-colorspace", "bt709",
                          "-color_primaries", "bt709", "-color_trc", "bt709", "-an", path], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in range(a, b):
            p.stdin.write(film.bytes(f / FPS))
        p.stdin.close()
        err = p.stderr.read()
        if p.wait():
            raise RuntimeError(err.decode()[-500:])
    except BrokenPipeError:
        raise RuntimeError(p.stderr.read().decode()[-500:]) from None
    finally:
        if p.poll() is None:
            p.kill()
    return path


def subtitles(tl: dict) -> str:
    ts = lambda s: f"{int(s // 3600):02d}:{int(s // 60) % 60:02d}:{int(s % 60):02d},{int(s * 1000) % 1000:03d}"
    glue = "" if tl["lang"] == "ja" else " "
    return "\n".join(f"{i}\n{ts(c['t0'])} --> {ts(c['t1'])}\n{glue.join(w['text'] for w in c['words'])}\n" for i, c in enumerate(tl["captions"], 1))


def cover(plan: dict, tl: dict, meta: dict, path: Path) -> dict:
    """The cover is a frame of the video's own promise: hero image and at most a few words."""
    film = Film(plan, tl, meta)
    q = plan["cover"]
    film.stage.now = 2.0
    film.pen.probe, film.pen.boxes, film.pen.beat = True, [], "cover"
    film.canvas.clear(0xFF05070F)
    film.stage.style = {"headline": None}
    scenes.SCENES[q["scene"]["kind"]](film.stage, q.get("t", 2.2), 3.0, {**q["scene"], "note": ""})
    size = {"en": 168, "vi": 146, "ko": 170, "ja": 156, "hi": 142}[plan["lang"]]
    film.pen.text([(s, c, "display") for s, c in q["text"]], 72, 262, 936, size, "cover", "left", q.get("lines", 3), 1.0, ls=-3 if plan["lang"] in ("en", "vi") else 0, min_size=96)
    film.surface.makeImageSnapshot().save(str(path), skia.kJPEG, 92)
    return {"boxes": film.pen.boxes, "text": "".join(s for s, _ in q["text"])}


def render(plan: dict, out: Path, models: Path, cache: Path, workers: int = 4, here: Path | None = None) -> dict:
    t0 = time.time()
    out.mkdir(parents=True, exist_ok=True)
    marks = {}
    meta = make_plates(plan, cache / "plates", here)
    marks["plates"] = time.time() - t0
    voice = speech.Voice(models, cache / "speech", threads=workers)
    x, tl = speech.narrate(plan, voice)
    marks["speech"] = time.time() - t0
    loud = sound.soundtrack(x, tl, plan, out)
    marks["sound"] = time.time() - t0
    film = Film(plan, tl, meta)
    boxes = film.layout()
    cov = cover(plan, tl, meta, out / "cover.jpg")
    (out / "subtitles.srt").write_text(subtitles(tl), "utf-8")
    n = int(tl["duration"] * FPS)
    k = max(1, min(workers, n // 60))
    cuts = [round(n * i / k) for i in range(k + 1)]
    jobs = [(plan, tl, meta, a, b, str(out / f"seg{i}.mp4"), plan.get("crf", 20)) for i, (a, b) in enumerate(zip(cuts, cuts[1:]))]
    with mp.get_context("spawn").Pool(k) as pool:
        segs = pool.map(_segment, jobs, chunksize=1)
    (out / "segs.txt").write_text("".join(f"file '{Path(s).name}'\n" for s in segs))
    marks["frames"] = time.time() - t0
    final = out / "video.mp4"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(out / "segs.txt"), "-i", str(out / "audio.m4a"),
                        "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-map_metadata", "-1", "-t", f"{n / FPS:.3f}", "-movflags", "+faststart", str(final)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-600:])
    for s in segs + [str(out / "segs.txt"), str(out / "mix.wav")]:
        Path(s).unlink(missing_ok=True)
    (out / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False))
    marks["total"] = time.time() - t0
    rec = {"video": sha(final), "cover": sha(out / "cover.jpg"), "subtitles": sha(out / "subtitles.srt"), "duration": n / FPS, "frames": n, "fps": FPS, "size": [W, H], "bytes": final.stat().st_size,
           "loudness": loud, "boxes": boxes, "cover_layout": cov, "seconds": {a: round(b, 2) for a, b in marks.items()}, "workers": k,
           "plates": {a: {q: v for q, v in m.items() if q != "file"} for a, m in meta.items()}, "voice_model": speech.MODEL}
    (out / "render.json").write_text(json.dumps(rec, ensure_ascii=False))
    return rec
