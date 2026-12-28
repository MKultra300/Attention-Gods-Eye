"""Checks on the finished file itself. Findings only: what a finding means for release is decided in the core."""
from __future__ import annotations

import json
import re
import struct
import subprocess
from pathlib import Path

import numpy as np

from .draw import BUTTONS, SAFE
from .speech import READ

SCRIPT = {"ko": r"[\uac00-\ud7a3]", "ja": r"[\u3040-\u30ff\u4e00-\u9fff]", "hi": r"[\u0900-\u097f]", "vi": r"[a-zA-Zà-ỹÀ-ỸđĐ]", "en": r"[a-zA-Z]"}


def _run(args: list[str]) -> str:
    r = subprocess.run(args, capture_output=True, text=True)
    return r.stdout + r.stderr


def add(f, code, level, detail, at=None):
    f.append({"code": code, "level": level, "detail": detail, "at": at})


def container(path: Path, f: list) -> dict:
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True).stdout or "{}")
    v = next((s for s in j.get("streams", []) if s["codec_type"] == "video"), None)
    a = next((s for s in j.get("streams", []) if s["codec_type"] == "audio"), None)
    if not v or not a:
        add(f, "container.streams", "critical", "The file does not hold one picture track and one sound track.")
        return {}
    d = float(j["format"]["duration"])
    if (v["width"], v["height"]) != (1080, 1920) or v["codec_name"] != "h264" or v["pix_fmt"] != "yuv420p":
        add(f, "container.video", "critical", f"Picture is {v['width']}x{v['height']} {v['codec_name']} {v['pix_fmt']}.")
    if a["codec_name"] != "aac" or int(a["sample_rate"]) != 48000:
        add(f, "container.audio", "critical", f"Sound is {a['codec_name']} at {a['sample_rate']} Hz.")
    if abs(float(v.get("duration", d)) - float(a.get("duration", d))) > 0.25:
        add(f, "container.sync", "critical", "Picture and sound have different lengths.")
    if not 15 <= d <= 60:
        add(f, "container.length", "major", f"The video lasts {d:.1f} seconds. The target is 30 to 60.")
    elif d < 30:
        add(f, "container.length", "minor", f"The video lasts {d:.1f} seconds, shorter than the 30 second target.")
    with open(path, "rb") as fh:  # the index must come before the media so playback can start at once
        order, pos, end = [], 0, path.stat().st_size
        while pos < end and len(order) < 8:
            fh.seek(pos)
            h = fh.read(16)
            if len(h) < 8:
                break
            n, k = struct.unpack(">I4s", h[:8])
            order.append(k.decode("latin1"))
            pos += struct.unpack(">Q", h[8:16])[0] if n == 1 else n or end
    if "moov" in order and "mdat" in order and order.index("moov") > order.index("mdat"):
        add(f, "container.faststart", "minor", "Playback cannot start until the whole file has loaded.")
    return {"duration": d, "video": v["codec_name"], "audio": a["codec_name"], "bit_rate": int(j["format"]["bit_rate"])}


def channels(path: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-ac", "2", "-ar", "48000", "-f", "f32le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2)


def flat_tops(x: np.ndarray) -> float:
    """Loud samples thin out smoothly in a clean recording. Clipping piles them up at one level, and that survives a lower volume."""
    a = np.abs(x)
    p = np.percentile(a, 99.9)
    if p < 1e-4:
        return 0.0
    h = np.convolve(np.histogram(a, bins=np.linspace(0, 1.3 * p, 131))[0], np.ones(5) / 5, "same")
    return max((float(h[i] / h[int(i * 0.8)]) for i in range(45, 120) if h[int(i * 0.8)] > 30), default=0.0)


def sound(path: Path, tl: dict, f: list) -> dict:
    from .listen import HZ, audio
    from .sound import loudness
    m = loudness(path)
    if not -15.5 <= m["lufs"] <= -12.5:
        add(f, "sound.loudness", "major", f"Loudness is {m['lufs']} LUFS. The target is -14.")
    if m["true_peak"] > -0.9:
        add(f, "sound.peak", "critical", f"Peaks reach {m['true_peak']} dBTP and will distort after upload.")
    x = audio(path)
    pile = max(flat_tops(c) for c in channels(path).T)
    if pile > 1.1:
        add(f, "sound.clipping", "critical", f"The sound is clipped: loud peaks are cut flat (pile-up {pile:.1f}, clean speech stays below 0.9).")
    lvl = lambda a, b: float(np.sqrt((x[int(a * HZ):int(b * HZ)] ** 2).mean() + 1e-12))
    if lvl(0, 0.5) < 0.004:
        add(f, "sound.opening", "major", "The first half second is silent.", 0)
    last = tl["spoken"][-1]["t1"]
    if last > len(x) / HZ - 0.12:
        add(f, "sound.cut", "critical", "The last sentence is cut off.", last)
    for a, b in zip(tl["spoken"], tl["spoken"][1:]):
        if b["t0"] - a["t1"] > 1.6:
            add(f, "sound.gap", "minor", f"Nobody speaks for {b['t0'] - a['t1']:.1f} seconds.", a["t1"])
    return m


def picture(path: Path, f: list) -> dict:
    o = _run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-vf", "scale=270:480,blackdetect=d=0.12:pix_th=0.06:pic_th=0.985,freezedetect=n=-58dB:d=1.4", "-an", "-f", "null", "-"])
    for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", o):
        add(f, "picture.black", "critical" if float(a) < 3 else "major", f"The picture is black from {float(a):.1f} to {float(b):.1f} seconds.", float(a))
    for a in re.findall(r"freeze_start: ([\d.]+)", o):
        add(f, "picture.frozen", "major", f"The picture stops moving at {float(a):.1f} seconds.", float(a))
    return {}


def layout(rec: dict, tl: dict, f: list) -> None:
    by = {}
    for b in rec["boxes"]:
        x, y, w, h = b["box"]
        if b["overflow"]:
            add(f, "text.overflow", "critical", f"Text does not fit its space: “{b['text'][:60]}”.")
        if x < SAFE[0] - 26 or y < SAFE[1] - 4 or x + w > SAFE[2] + 24 or y + h > SAFE[3]:
            add(f, "text.outside", "critical", f"Text leaves the visible area: “{b['text'][:60]}”.")
        if x + w > BUTTONS[0] + 14 and y + h > BUTTONS[1] and b["role"] in ("caption", "figure"):
            add(f, "text.covered", "major", f"Player buttons would cover “{b['text'][:60]}”.")
        least = {"caption": 44, "headline": 60, "figure": 30}.get(b["role"], 25)
        if b["size"] < least:
            add(f, "text.small", "major", f"Text is too small to read on a phone: “{b['text'][:60]}” at {b['size']:.0f}.")
        by.setdefault(b["beat"], []).append(b)
    for beat, bs in by.items():
        caps, rest = [b for b in bs if b["role"] == "caption"], [b for b in bs if b["role"] != "caption"]
        for c in caps:
            for q in rest:
                (x, y, w, h), (X, Y, WW, HH) = c["box"], q["box"]
                if min(x + w, X + WW) - max(x, X) > 4 and min(y + h, Y + HH) - max(y, Y) > 4:
                    add(f, "text.collision", "critical", f"The caption “{c['text'][:40]}” covers “{q['text'][:40]}”.")
    glue = "" if tl["lang"] == "ja" else " "
    for c in tl["captions"]:
        s, d = glue.join(w["text"] for w in c["words"]), c["t1"] - c["t0"]
        if d < 0.35 or len(s) / d > READ[tl["lang"]]:
            add(f, "text.fast", "minor" if len(s) / max(d, .01) < READ[tl["lang"]] * 1.4 else "major", f"“{s}” is on screen for {d:.2f} seconds.", round(c["t0"], 2))


def cover(img: Path, rec: dict, lang: str, f: list) -> dict:
    import skia
    im = skia.Image.open(str(img))
    a = np.asarray(im.toarray(colorType=skia.kRGBA_8888_ColorType))[..., :3].astype(float) / 255
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    Y = lin @ np.array([0.2126, 0.7152, 0.0722])
    lay = rec["cover_layout"]
    text = lay["text"]
    boxes = [b for b in lay["boxes"] if b["role"] == "cover"]
    ratio = 0.0
    if not boxes or not text.strip():
        add(f, "cover.text", "critical", "The cover has no text.")
    for b in boxes:
        x, y, w, h = (int(v) for v in b["box"])
        p = Y[max(y, 0):y + h, max(x, 0):x + w]
        hi, lo = np.percentile(p, 97), np.percentile(p, 30)
        ratio = float((hi + 0.05) / (lo + 0.05))
        if ratio < 4.5:
            add(f, "cover.contrast", "critical", f"Cover text has a contrast of {ratio:.1f}. It needs 4.5.")
        if b["size"] < 96 or b["overflow"]:
            add(f, "cover.small", "critical", "Cover text is too small or does not fit.")
    if not re.search(SCRIPT[lang], text):
        add(f, "cover.language", "critical", "The cover is not in the language of this edition.")
    if len(text.split()) > 9 or len(text) > 44:
        add(f, "cover.long", "major", "The cover has too many words to read at a glance.")
    return {"contrast": round(ratio, 1)}


def script_language(tl: dict, f: list) -> None:
    text = " ".join(q["text"] for q in tl["spoken"])
    alnum = re.findall(r"\w", text)
    share = len(re.findall(SCRIPT[tl["lang"]], text)) / max(1, len([c for c in alnum if not c.isdigit()]))
    if share < 0.6:
        add(f, "text.language", "critical", f"Only {share:.0%} of the script is written in the language of this edition.")


def inspect(folder: Path, ear=None) -> dict:
    """All checks on one rendered folder."""
    f, rec, tl = [], json.loads((folder / "render.json").read_text()), json.loads((folder / "timeline.json").read_text())
    path = folder / "video.mp4"
    out = {"container": container(path, f), "sound": sound(path, tl, f), "picture": picture(path, f), "cover": cover(folder / "cover.jpg", rec, tl["lang"], f)}
    layout(rec, tl, f)
    script_language(tl, f)
    if ear is not None:
        from .listen import EAR, compare, transcript
        tr = transcript(path, tl, ear)
        for w in tr:
            d, w["differs"] = compare(w.pop("tokens"), w["heard"], tl["lang"])
            w["distance"] = round(d, 3)
        out["heard"], out["ear"] = tr, EAR
    out["findings"] = f
    (folder / "qc.json").write_text(json.dumps(out, ensure_ascii=False))
    return out
