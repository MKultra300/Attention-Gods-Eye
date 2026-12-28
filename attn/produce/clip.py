"""Clips from a recording the owner may use: listen to it, find the moments that stand on their own, cut out the silence, frame them for a phone and write the words into the picture.

Nothing is invented here. Every word on the screen was said in the recording, and each choice comes with its reasons.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

import numpy as np
import skia

from . import faces, qc, scenes, sound, speech
from .draw import H, W, Pen, Type
from .spoken import BACK, LANGS, clean, has, headline, opening, short, swears  # noqa: F401

HZ = 16000
SHORT, LONG, SHORTEST = 12.0, 58.0, 5.0  # seconds a clip may last, and how long a film must be to be one by itself
BLOCK = 28.0  # the listener takes at most thirty seconds at a time
BUDGET = 20 * 60  # of a long recording, this much is listened to: the liveliest parts of every section
KNOWN = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm", "avi", "mpegts", "mpeg", "mp3", "wav", "flac", "ogg", "aac"}
FILE = ["-protocol_whitelist", "file,pipe", "-i"]  # a playlist inside a file may never fetch anything
BAND = (1236, 312)  # where captions are drawn: top edge and height
CHANGE = 10.0  # so different are two pictures of different scenes, on average, from 0 to 255
WHOLE = "it is made of whole scenes"
FEW = 12  # so few words in a whole recording, and hardly one in a second: more likely growls or music than speech

SHORTFORMS = {"mr.", "mrs.", "ms.", "dr.", "st.", "vs.", "e.g.", "i.e.", "no.", "etc.", "prof.", "u.s."}
NOISE = re.compile(r"[\[(（【♪*][^\])）】♪*]{0,60}[\])）】♪*]|[♪♫]+")


class Unreadable(ValueError):
    """The file is not a recording this program can open."""


# --- the file -------------------------------------------------------------------------------------------------

def probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
    try:
        j = json.loads(r.stdout or "{}")
    except ValueError:
        j = {}
    kinds = set(str(j.get("format", {}).get("format_name", "")).split(","))
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic") and s.get("width")), None)
    a = next((s for s in j.get("streams", []) if s.get("codec_type") == "audio"), None)
    try:
        d = float(j["format"]["duration"])
    except (KeyError, ValueError):
        d = 0.0
    if not kinds & KNOWN or not (v or a) or d <= 0:
        raise Unreadable("This file cannot be read as a video or a sound recording. Use MP4, MOV, MKV, WebM, MP3, M4A or WAV.")
    out = {"duration": round(d, 3), "sound": bool(a), "picture": bool(v), "w": 0, "h": 0, "fps": 30, "hdr": False}
    if v:
        turn = next((x.get("rotation") for x in v.get("side_data_list", []) if "rotation" in x), v.get("tags", {}).get("rotate", 0))
        w, h = int(v["width"]), int(v["height"])
        sar = v.get("sample_aspect_ratio") or "1:1"
        p, q = (int(x) for x in sar.split(":")) if re.fullmatch(r"\d+:\d+", sar) else (1, 1)
        w = round(w * p / q / 2) * 2 if p and q else w
        w, h = (h, w) if abs(int(float(turn or 0))) % 180 == 90 else (w, h)
        try:
            f = float(Fraction(v.get("avg_frame_rate") or "30"))
        except (ValueError, ZeroDivisionError):
            f = 30.0
        out.update(w=w, h=h, fps=24 if 22 < f <= 24.5 else 25 if 24.5 < f <= 25.5 or 49 < f < 51 else 30, hdr=v.get("color_transfer") in ("smpte2084", "arib-std-b67"))
    return out


def hearing(path: Path, work: Path) -> np.ndarray:
    """The sound as the listener needs it. It stays on the disk, so that two hours fit into a small computer."""
    raw = work / "sound.s16"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *FILE, str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(HZ), "-f", "s16le", str(raw)], capture_output=True, text=True)
    if r.returncode or not raw.exists() or raw.stat().st_size < 2:
        raise Unreadable("The sound of this file cannot be read.")
    return np.memmap(raw, "<i2", "r")


def loudly(x: np.ndarray) -> np.ndarray:
    """Loudness in dB for every tenth of a second."""
    n, k = HZ // 10, max(1, len(x) // (HZ // 10))
    out = np.empty(k + 1)
    for i in range(0, k, 6000):
        part = np.asarray(x[i * n:min(k, i + 6000) * n], np.float32).reshape(-1, n) / 32768 if len(x) >= n else np.zeros((1, 1), np.float32)
        out[i:i + len(part)] = 10 * np.log10((part ** 2).mean(1) + 1e-9)
    out[k] = out[k - 1]
    return out


# --- what is said ---------------------------------------------------------------------------------------------

def voices(x: np.ndarray, models: Path) -> list[tuple[float, float]]:
    """Where somebody speaks."""
    import sherpa_onnx as so
    c = so.VadModelConfig()
    c.silero_vad.model = str(Path(models) / "silero" / "silero_vad.onnx")
    c.silero_vad.min_silence_duration, c.silero_vad.min_speech_duration, c.silero_vad.max_speech_duration, c.sample_rate = 0.25, 0.2, 20.0, HZ
    v, out, n = so.VoiceActivityDetector(c, buffer_size_in_seconds=90), [], c.silero_vad.window_size

    def take():
        while not v.empty():
            out.append((v.front.start / HZ, (v.front.start + len(v.front.samples)) / HZ))
            v.pop()
    for i in range(0, len(x) - n + 1, n):
        v.accept_waveform(np.asarray(x[i:i + n], np.float32) / 32768)
        take()
    v.flush()
    take()
    return out


def blocks(speech_: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Stretches of speech the listener takes in one go, cut at pauses."""
    out: list[list[float]] = []
    for a, b in speech_:
        if out and b - out[-1][0] <= BLOCK and not (a - out[-1][1] > 1.5 and out[-1][1] - out[-1][0] > 8):
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def liveliest(bl: list[tuple[float, float]], loud: np.ndarray, budget: float) -> list[tuple[float, float]]:
    """Of a long recording, the parts where the voice moves most, taken from every sixth of it."""
    if sum(b - a for a, b in bl) <= budget:
        return bl
    life = lambda q: float(np.std(loud[int(q[0] * 10):int(q[1] * 10) + 1]) + 0.5 * (np.percentile(loud[int(q[0] * 10):int(q[1] * 10) + 1], 90) - np.median(loud)))
    end, keep_ = bl[-1][1], []
    for k in range(6):
        part, used = sorted((q for q in bl if k * end / 6 <= q[0] < (k + 1) * end / 6), key=life, reverse=True), 0.0
        for q in part:
            if used >= budget / 6:
                break
            keep_.append(q)
            used += q[1] - q[0]
    return sorted(keep_)


class Listener:
    def __init__(self, models: Path, threads: int = 4) -> None:
        import sherpa_onnx as so
        from .listen import EAR
        d = Path(models) / EAR
        self._make = lambda la: so.OfflineRecognizer.from_whisper(encoder=str(d / "turbo-encoder.int8.onnx"), decoder=str(d / "turbo-decoder.int8.onnx"), tokens=str(d / "turbo-tokens.txt"), num_threads=threads, language=la, enable_segment_timestamps=True)
        self._r: dict = {}

    def hear(self, x: np.ndarray, t0: float, lang: str) -> tuple[str, list[dict]]:
        r = self._r.get(lang) or self._r.setdefault(lang, self._make(lang))
        s = r.create_stream()
        s.set_option("max_tokens_per_second", "40")
        s.accept_waveform(HZ, np.asarray(x, np.float32) / 32768)
        r.decode_stream(s)
        q = s.result
        try:
            parts = [{"t0": t0 + a, "t1": t0 + min(a + d, len(x) / HZ), "text": w} for a, d, w in zip(q.segment_timestamps, q.segment_durations, q.segment_texts)]
        except UnicodeDecodeError:  # a syllable was cut in half at the end of the stretch
            parts = []
        return q.lang, parts


def _split(text: str, lang: str) -> list[str]:
    if lang == "ja":
        import budoux
        return [p for p in budoux.load_default_japanese_parser().parse(re.sub(r"\s+", "", text)) if p]
    return text.split()


def sentences(parts: list[dict], x: np.ndarray, lang: str) -> list[dict]:
    """Whole sentences with the time of every word. The listener gives the time of each part; inside it, words take the time they need to be said and move to the nearest pause."""
    words, glue = [], "" if lang == "ja" else " "
    for p in parts:
        text = NOISE.sub(" ", p["text"]).strip()
        toks = _split(text, lang) if re.search(r"\w", text) else []
        if not toks or p["t1"] - p["t0"] < 0.08 or len(text) / (p["t1"] - p["t0"]) > 45:  # nobody speaks that fast: invented by the listener
            continue
        y = np.asarray(x[int(p["t0"] * HZ):int(p["t1"] * HZ)], np.float32)
        y = y / 32768 if x.dtype == np.int16 else y
        for cap in speech.align(y, [[w, w] for w in toks], lang, HZ) if len(y) > HZ // 5 else [{"words": [{"text": w, "t0": i * 0.05, "t1": i * 0.05 + 0.05} for i, w in enumerate(toks)]}]:
            words += [{"text": w["text"], "t0": p["t0"] + w["t0"], "t1": p["t0"] + w["t1"]} for w in cap["words"]]
    out, cur = [], []

    def close():
        if cur:
            out.append({"t0": cur[0]["t0"], "t1": cur[-1]["t1"], "text": glue.join(w["text"] for w in cur), "words": list(cur)})
            cur.clear()
    for w in words:
        if cur and (w["t0"] - cur[-1]["t1"] > 1.4 or len(cur) > (60 if lang == "ja" else 40)):
            close()
        w["t0"] = max(w["t0"], cur[-1]["t1"] if cur else out[-1]["t1"] if out else 0.0)
        w["t1"] = max(w["t1"], w["t0"] + 0.01)
        cur.append(w)
        if speech.END.search(w["text"]) and w["text"].lower() not in SHORTFORMS and not re.fullmatch(r"[A-Z]\.", w["text"]):
            close()
    close()
    return out


# --- which moments --------------------------------------------------------------------------------------------

def pick(s: list[dict], loud: np.ndarray, lang: str, n: int, topics=()) -> list[dict]:
    """The best moments that stand on their own. `topics` are words that are rising now, each with a weight from 0 to 1."""
    if not s:
        return []
    at = lambda q: loud[int(q["t0"] * 10):max(int(q["t0"] * 10) + 1, int(q["t1"] * 10))]
    mean = np.array([at(q).mean() if len(at(q)) else -60 for q in s])
    lift = np.clip((mean - np.median(mean)) / 9, -0.6, 1.0)
    size = np.array([max(1, len(q["text"]) if lang == "ja" else len(q["text"].split())) for q in s])
    dur = np.array([max(0.2, q["t1"] - q["t0"]) for q in s])
    usual = float(np.median(size / dur))
    still = max(float(np.median(mean)) - 20, -52.0)
    hole = [0.0] + [_left(a["t1"], b["t0"], loud, still) for a, b in zip(s, s[1:])]  # what stays between two sentences after the silence is cut out
    open_ = [opening(q["text"], lang) for q in s]
    back = [bool(has(q["text"], BACK[lang], lang, True)) for q in s]
    names = [(t, w, [bool(re.search(rf"(?<!\w){re.escape(t.lower())}", q["text"].lower())) if lang != "ja" else t.lower() in q["text"].lower() for q in s]) for t, w in topics if len(t) > 1]
    found = []
    for i in range(len(s)):
        spoken = 0.0
        for j in range(i, len(s)):
            spoken += dur[j] + (hole[j] if j > i else 0)
            if spoken > LONG or (j > i and (hole[j] > 4 or s[j]["t0"] - s[j - 1]["t1"] > 12)):  # a long stretch without a word belongs to another scene
                break
            if spoken < SHORT:
                continue
            whole = bool(speech.END.search(s[j]["text"]))
            rest = s[j + 1]["t0"] - s[j]["t1"] if j + 1 < len(s) else 9.0
            live = float(max(0, np.average(lift[i:j + 1], weights=dur[i:j + 1])) * 0.7 + max(0, lift[i:j + 1].max()) * 0.3)
            pace = float(np.clip((size[i:j + 1].sum() / spoken / usual - 0.75) / 0.6, 0, 1))
            facts = min(1.0, sum(bool(re.search(r"\d", q["text"])) for q in s[i:j + 1]) / 3)
            up = [(w, t) for t, w, k in names if any(k[i:j + 1])]
            good = [(0.34 * open_[i][0], open_[i][1]), (0.24 * live, "the voice gets stronger here"), (0.10 * whole + 0.04 * min(1.0, rest / 0.6), "ends on a finished thought" if whole else ""),
                    (0.08 * pace, ""), (0.06 * facts, "")] + ([(0.22 + 0.12 * max(up)[0], f"mentions “{max(up)[1]}”, which is rising now")] if up else [])
            value = (sum(v for v, _ in good) - 0.34 * back[i]) * (1 - 0.22 * min(1.0, abs(spoken - 30) / 30))
            found.append((value, i, j, [w for v, w in sorted(good, key=lambda g: -g[0]) if w and v > 0.055][:3], spoken))
    found.sort(key=lambda q: (-q[0], q[1]))
    out: list[dict] = []
    for value, i, j, why, spoken in found:
        t0 = max(0.0, s[i]["t0"] - 0.15, s[i - 1]["t1"] if i else 0.0)
        t1 = min(s[j]["t1"] + 0.3, s[j + 1]["t0"] if j + 1 < len(s) else s[j]["t1"] + 0.3)
        hook = headline(s[i:j + 1], lang)
        if any(min(t1, q["t1"]) - max(t0, q["t0"]) > 0.4 or q["hook"] == hook for q in out):
            continue
        out.append({"t0": round(t0, 3), "t1": round(t1, 3), "score": round(float(value), 3), "why": why, "hook": hook, "text": ("" if lang == "ja" else " ").join(q["text"] for q in s[i:j + 1]), "from": i, "to": j + 1, "seconds": round(float(spoken), 1)})
        if len(out) >= n:
            break
    return out


def glance(path: Path, duration: float) -> list[tuple[float, float, float]]:
    """The key pictures of a film: when each stands, how bright it is, and how much changed since the one before (both 0 to 255). Encoders put them where a
    new scene begins, and reading only these takes seconds, not minutes. A film with hardly any of them is read at one picture a second, if it is short enough."""
    def read(before: list[str], how: str) -> list[tuple[float, float, float]]:
        try:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *before, *FILE, str(path), "-map", "0:v:0", "-an", "-vf", f"{how}scale=64:36:flags=area,format=gray,showinfo", "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True, timeout=240)
        except subprocess.TimeoutExpired:
            return []
        at = [float(x) for x in re.findall(rb"pts_time:([0-9.]+)", r.stderr)]
        g = np.frombuffer(r.stdout, np.uint8)[:len(r.stdout) // 2304 * 2304].reshape(-1, 2304).astype(np.float32)[:len(at)]
        d = np.abs(np.diff(g, axis=0)).mean(1) if len(g) > 1 else []
        return [(round(t, 3), round(float(x.mean()), 1), round(float(c), 1)) for t, x, c in zip(at, g, [0.0, *d])]
    seen = read(["-skip_frame", "nokey"], "")
    return seen if len(seen) >= max(3, duration / 15) or duration > 600 else read([], "fps=1,") or seen


def cut_at(path: Path, t: float, back: float, ahead: float) -> float | None:
    """The exact picture with which a new scene begins: the one nearest to a moment."""
    a = max(0.0, t - back)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{a:.3f}", "-t", f"{t - a + ahead:.3f}", *FILE, str(path), "-map", "0:v:0", "-an", "-vf", "scale=64:36:flags=area,format=gray,showinfo", "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True)
    at = [a + float(x) for x in re.findall(rb"pts_time:([0-9.]+)", r.stderr)]
    g = np.frombuffer(r.stdout, np.uint8)[:len(r.stdout) // 2304 * 2304].reshape(-1, 2304).astype(np.float32)[:len(at)]
    if len(g) < 3:
        return None
    d = np.abs(np.diff(g, axis=0)).mean(1)
    return min((at[i + 1] for i in np.flatnonzero(d >= max(CHANGE, 4 * float(np.median(d)) + 3))), key=lambda x: abs(x - t), default=None)


def action(loud: np.ndarray, duration: float, n: int, seen: list[tuple[float, float, float]] = (), said: list[tuple[float, float]] = (), length: float = 20.0) -> list[dict]:
    """Moments of a recording that the words do not decide: where the sound rises and much happens in the picture. Each is made of whole scenes, and nobody is cut off while speaking."""
    def moment(a: float, b: float, score: float, why: list[str]) -> dict:
        return {"t0": round(a, 3), "t1": round(b, 3), "score": round(float(np.clip(score, 0.01, 1)), 3), "why": why, "hook": "", "text": "", "from": 0, "to": 0, "seconds": round(b - a, 1), "tight": False}
    if duration < SHORTEST:
        return []
    if duration <= length + 4:
        return [moment(0.0, min(duration, LONG), 0.2, ["the whole recording, it is short enough"])]
    m = int(duration * 2) + 1
    sound_, picture = np.zeros(m), np.zeros(m)
    k = np.clip(np.convolve(np.pad(loud, 10, "edge"), np.ones(21) / 21, "valid")[: len(loud)] - np.median(loud), 0, 24)
    if len(k) and k.max() >= 3:
        k = k[::5][:m] / 12
        sound_[:len(k)] = np.minimum(1, k)
    for (t0, _, _), (t1, _, c) in zip(seen, seen[1:]):
        picture[int(t0 * 2):max(int(t0 * 2) + 1, int(t1 * 2))] = min(1.0, c / 45) * min(1.0, 4 / max(0.5, t1 - t0))
    parts = [x for x in (sound_, picture) if x.any()]
    life = sum(parts) / len(parts) if parts else np.zeros(m)
    # black at the beginning and what comes after the last black (names, logos) are not the film
    dark = [t for t, light, _ in seen if light < 10]
    begun = max((t for t in dark if t <= 0.08 * duration), default=None)
    lo = next((t for t, light, _ in seen if begun is not None and t > begun and light >= 10), 0.0)
    hi = min((t for t in dark if t >= 0.85 * duration), default=duration)
    cuts = {t for t, _, c in seen if c >= CHANGE and lo <= t <= hi} | {lo, hi}
    free = {round(lo + 2.0 * i, 3) for i in range(int((hi - lo) / 2) + 1)}  # a place without a cut serves as well, but a cut is better
    starts = sorted(cuts | free | {round(max(lo, a - 0.15), 3) for a, _ in said if lo <= a <= hi})
    ends = np.array(sorted(cuts | free | {round(min(hi, b + 0.25), 3) for _, b in said if lo <= b <= hi}))
    total = np.concatenate([[0.0], np.cumsum(life)])
    mean = lambda a, b: float(total[min(m, max(int(a * 2) + 1, int(b * 2)))] - total[int(a * 2)]) / max(1, min(m, max(int(a * 2) + 1, int(b * 2))) - int(a * 2))  # noqa: E731
    much = lambda a, b: mean(a, b) * min(1.0, (b - a) / length)  # noqa: E731  # half of a good moment is worth half

    def rough(t: float) -> float:
        """What it costs to begin or end here: nothing at a cut, a little in a long scene, much right beside a cut, most in the middle of somebody's words."""
        near = min(abs(t - x) for x in cuts)
        return (0.0 if near < 0.01 else 0.12 if near < 6 else 0.03) + (0.35 if any(a + 0.1 < t < b - 0.1 for a, b in said) else 0.0)
    edge, all_ = {float(t): rough(float(t)) for t in {*starts, *ends.tolist()}}, []
    for a in starts:
        for b in ends[np.searchsorted(ends, a + SHORT):np.searchsorted(ends, a + 1.7 * length, "right")].tolist():
            third = (b - a) / 3
            all_.append((round(much(a, b) + 0.12 * mean(a, a + 3) + 0.08 * (mean(b - third, b) - mean(a, a + third)) - 0.004 * abs(b - a - length) - edge[a] - edge[b] - (0.5 if any(a < t < b for t in dark) else 0), 6), a, b))
    out: list[dict] = []
    for s, a, b in sorted(all_, key=lambda q: (-q[0], q[1], q[2])):
        if len(out) >= n or (out and (mean(a, b) < 0.08 or s < 0.2 * best)):
            break
        if any(min(b, q["t1"]) - max(a, q["t0"]) > 0.4 for q in out):
            continue
        best = s if not out else best
        why = [w for w, x in (("the sound rises here", sound_), ("much happens in the picture", picture)) if x[int(a * 2):int(b * 2)].mean() >= 0.3]
        whole = a in cuts and b in cuts and len(cuts) > 2
        out.append(moment(a, b, much(a, b), [*(why or ["more happens here than elsewhere" if mean(a, b) >= 0.08 else "nothing stands out in this recording, so this is how it begins"]), *([WHOLE] if whole else [])]))
    return out


def exact(path: Path, moments: list[dict], seen: list[tuple[float, float, float]], fps: int) -> list[dict]:
    """Put each edge that is a cut on the very picture where the new scene begins, so that nothing of the neighbour flashes up."""
    at = [t for t, _, _ in seen]
    gaps = np.diff(at) if len(at) > 3 else np.zeros(1)
    even, wide = float(np.mean(np.abs(gaps - np.median(gaps)) < 0.12)) > 0.8, float(np.median(gaps))  # key pictures at fixed distances only say that a scene began somewhere before them

    def where(t: float) -> float | None:
        if not even or len(at) < 2:
            return t if t in at[1:] and seen[at.index(t)][2] >= CHANGE else None
        return cut_at(path, t, min(10.5, wide + 0.3), 2.5) if 0.5 < t < at[-1] + 5 else None
    edges = sorted({q[k] for q in moments for k in ("t0", "t1")})
    with ThreadPoolExecutor(4) as ex:
        found = dict(zip(edges, ex.map(where, edges)))
    out: list[dict] = []
    for q in moments:
        a, b = found[q["t0"]], found[q["t1"]]
        t0 = q["t0"] if a is None else float(np.ceil((a + 0.3 / fps) * fps - 1e-6)) / fps
        t1 = q["t1"] if b is None else float(np.floor((b - 0.3 / fps) * fps + 1e-6)) / fps
        if t1 - t0 < SHORT * 0.7 or any(min(t1, x["t1"]) - max(t0, x["t0"]) > 0.4 for x in out):
            t0, t1, a, b = q["t0"], q["t1"], None, None
        out.append({**q, "t0": round(t0, 3), "t1": round(t1, 3), "seconds": round(t1 - t0, 1), "why": [w for w in q["why"] if w != WHOLE] + ([WHOLE] if a is not None and b is not None else [])})
    return out


# --- cutting --------------------------------------------------------------------------------------------------

def _still(a: float, b: float, loud: np.ndarray, still: float) -> tuple[float, float] | None:
    """The longest silence between two spoken stretches, without the breath before and after it."""
    run = best = end = 0
    for i, v in enumerate([*(loud[int(np.ceil(a * 10)):int(b * 10)] < still), False]):
        run = run + 1 if v else 0
        best, end = (run, i + 1) if run > best else (best, end)
    r0, r1 = np.ceil(a * 10) / 10 + (end - best) / 10 + 0.12, np.ceil(a * 10) / 10 + end / 10 - 0.12
    return (float(r0), float(r1)) if r1 - r0 >= 0.3 else None


def _left(a: float, b: float, loud: np.ndarray, still: float) -> float:
    r = _still(a, b, loud, still) if b > a else None
    return max(0.0, b - a) - (r[1] - r[0] if r else 0.0)


def keep(t0: float, t1: float, speech_: list, loud: np.ndarray, fps: int, tight: bool = True) -> list[tuple[float, float]]:
    """The pieces that stay. Only real silence between two spoken stretches goes; laughter, music and noise stay."""
    snap = lambda t: round(t * fps) / fps
    t0, t1 = snap(t0), snap(t1)
    if not tight:
        return [(t0, t1)]
    said = [(max(a, t0), min(b, t1)) for a, b in speech_ if b > t0 and a < t1]
    if not said:
        return [(t0, t1)]
    voice = np.median(np.concatenate([loud[int(a * 10):max(int(a * 10) + 1, int(b * 10))] for a, b in said]))
    still, out, start = max(voice - 20, -52.0), [], t0
    for (_, a), (b, _) in zip(said, said[1:]):
        r = _still(a, b, loud, still)
        if r:
            out.append((start, snap(r[0])))
            start = snap(r[1])
    return [q for q in [*out, (start, t1)] if q[1] > q[0]]


def retime(words: list[dict], pieces: list) -> list[dict]:
    """Where each word is after the cut. A word inside a cut goes with it."""
    out, base = [], 0.0
    for a, b in pieces:
        for w in words:
            m = (w["t0"] + w["t1"]) / 2
            if a <= m < b:
                out.append({**w, "t0": round(base + max(w["t0"], a) - a, 3), "t1": round(base + min(w["t1"], b) - a, 3)})
        base += b - a
    return out


# --- framing --------------------------------------------------------------------------------------------------

def aim(f: np.ndarray, share: float) -> list[dict]:
    """For each shot: how many pictures it has and where to look, from 0 (left) to 1 (right). What moves and what is sharp attracts the eye."""
    g = f.astype(np.float32)
    n, h, w = g.shape
    d = np.abs(np.diff(g, axis=0)) if n > 1 else np.zeros((0, h, w), np.float32)
    jump = d.mean((1, 2)) if len(d) else np.zeros(0)
    usual = float(np.median(jump)) if len(jump) else 0.0
    cuts, last = [0], 0
    for i, v in enumerate(jump, 1):
        if v > max(16.0, 5 * usual + 5) and i - last >= 6:
            cuts.append(i)
            last = i
    cuts.append(n)
    out, k = [], max(1, round(share * w))
    for a, b in zip(cuts, cuts[1:]):
        still = g[a:b].mean(0)
        move = d[a:b - 1].mean(0) if b - a > 1 else np.zeros((h, w), np.float32)
        edge = np.abs(np.diff(still, axis=1, prepend=still[:, :1])) + np.abs(np.diff(still, axis=0, prepend=still[:1]))
        col = (move + 0.12 * edge)[int(h * 0.06):int(h * 0.92)].sum(0)
        col = np.clip(col - np.median(col) * 1.1, 0, None)
        if col.sum() < h * 0.5:
            out.append({"n": b - a, "x": 0.5, "sure": 0.0})
            continue
        run = np.convolve(col, np.ones(k), "valid")
        i = int(run.argmax())
        mid = float((np.arange(i, i + k) * col[i:i + k]).sum() / max(1e-6, col[i:i + k].sum()) + 0.5) / w
        out.append({"n": b - a, "x": round(min(1 - share / 2, max(share / 2, mid)), 4) if share < 1 else 0.5, "sure": round(float(run.max() / col.sum()), 3)})
    return out


def stills(shots: list[dict], total: int, fps: int) -> list[int]:
    """Which pictures are looked at closely: about one in a second, and one of every shot at least."""
    step, out, at = max(fps, total / 45), set(), 0
    for q in shots or [{"n": total}]:
        k = max(1, round(q["n"] / step))
        out |= {at + int((i + 0.5) * q["n"] / k) for i in range(k)}
        at += q["n"]
    return sorted(i for i in out if i < total)


def _inside(x: float, f: tuple, share: float) -> bool:
    """Is this face whole in a picture that looks at x? A little air on both sides belongs to it, except when it fills everything."""
    return abs(f[1] + f[3] / 2 - x) + f[3] / 2 <= share / 2 - min(0.12 * f[3], max(0.0, (share - f[3]) / 4)) or f[3] > 0.8 * share and abs(f[1] + f[3] / 2 - x) < 0.1 * share


def follow(shots: list[dict], seen: list[int], found: list[list], share: float, fps: int) -> list[dict]:
    """Faces come before movement. The view of a shot stays where most of the faces are, the largest first; somebody who walks out of it is followed, and the far side of a wide picture is reached by a cut."""
    fit, mid, weight = lambda x: min(1 - share / 2, max(share / 2, x)), lambda f: f[1] + f[3] / 2, lambda f: f[0] * f[3] * f[4]
    out, at = [], 0
    for q in shots:
        mine = [(i - at, f) for i, f in zip(seen, found) if at <= i < at + q["n"] and f]
        at += q["n"]
        if not mine:
            out.append(q)
            continue
        every = [f for _, fs in mine for f in fs]
        spots = {round(fit(mid(f)), 3) for f in every} | {round(fit((mid(a) + mid(b)) / 2), 3) for _, fs in mine for a in fs for b in fs}
        x = max(sorted(spots), key=lambda x: sum(weight(f) for f in every if _inside(x, f, share)))
        there = [f for f in every if _inside(x, f, share)]
        if there and (y := fit((min(f[1] for f in there) + max(f[1] + f[3] for f in there)) / 2)) and all(_inside(y, f, share) for f in there):
            x = y
        if sum(_inside(x, max(fs, key=weight), share) for _, fs in mine) >= 0.75 * len(mine):
            out.append({**q, "x": round(x, 4), "sure": 1.0})
            continue
        way, one, k0 = [], None, 0  # the view as a line in time: it rests until the face leaves it
        for k, fs in mine:
            f = max(fs, key=lambda f: weight(f) * (1.6 if one is not None and abs(mid(f) - one) < 0.15 else 1))
            one = mid(f)
            if not way:
                way = [(0, fit(one))]
            elif not _inside(way[-1][1], f, share):
                far = abs(fit(one) - way[-1][1]) > 0.9 * share
                way += [((k0 + k) // 2, way[-1][1]), ((k0 + k) // 2, fit(one))] if far else [(k0, way[-1][1]), (k, fit(one))]
            k0 = k
        way.append((q["n"], way[-1][1]))
        for (a, x), (b, y) in zip(way, way[1:]):
            if b > a:
                out.append({"n": b - a, "x": round(x, 4), "sure": 1.0, **({"to": round(y, 4)} if abs(x - y) > 0.002 else {})})
    return out


def view(shots: list[dict], k: int) -> float:
    """Where the clip looks at picture k."""
    for q in shots:
        if k < q["n"]:
            s = k / q["n"]
            return q["x"] + (q.get("to", q["x"]) - q["x"]) * s * s * (3 - 2 * s)
        k -= q["n"]
    return shots[-1]["x"] if shots else 0.5


def where(shots: list[dict], px) -> str:
    """The view as a formula of the picture number."""
    at, out = 0, []
    for k, q in enumerate(shots):
        a, b, last = px(q["x"]), px(q.get("to", q["x"])), k == len(shots) - 1
        go = f"({a}+{b - a}*pow((n-{at})/{q['n']},2)*(3-2*(n-{at})/{q['n']}))" if a != b else str(a)
        out.append(f"{f'gte(n,{at})' if last else f'between(n,{at},{at + q["n"] - 1})'}*{go}")
        at += q["n"]
    return added(out)


def added(parts: list[str]) -> str:
    """Added up in groups. A film may have hundreds of cuts, and FFmpeg refuses a formula that is about a hundred steps deep, which one long chain would be."""
    while len(parts) > 1:
        parts = [f"({'+'.join(parts[i:i + 8])})" for i in range(0, len(parts), 8)]
    return parts[0] if parts else "0"


def striking(pics: np.ndarray, found: list[list], look: list[float], share: float) -> int:
    """Which of these pictures makes somebody stop? A large face before everything else; then light, colour, contrast and sharpness, of which a little is enough."""
    (_, h, w, _), v = pics.shape, []
    for g, fs, x in zip(pics, found, look):
        a = max(0, min(w - round(share * w), round((x - share / 2) * w)))
        k = g[:, a:a + max(8, round(share * w))].astype(np.float32)
        y, rg, yb = k.mean(2), k[..., 2] - k[..., 1], (k[..., 2] + k[..., 1]) / 2 - k[..., 0]
        face, f = max(((f[0] * min(1.0, f[4] / 0.25), f) for f in fs if _inside(x, f, share)), default=(0.0, None))
        z = g[max(0, int(f[2] * h)):int((f[2] + f[4]) * h) + 2, max(0, int(f[1] * w)):int((f[1] + f[3]) * w) + 2].astype(np.float32).mean(2) if f else y  # of a person, the face has to be sharp
        sharp, light = float(np.abs(np.diff(z, axis=0)).mean() + np.abs(np.diff(z, axis=1)).mean()), min(1.0, float(y.mean()) / 60) * min(1.0, (255 - float(y.mean())) / 40)
        colour, deep = min(1.0, float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean())) / 45), min(1.0, float(y.std()) / 50)
        good = sharp / (sharp + 4) * light * (0.5 + 0.5 * colour) * (0.5 + 0.5 * deep) * (1 - 0.15 * len(v) / len(pics))
        v.append(good * (1 + face) + 1.5 * face)
    return int(np.argmax(v))


def pieces(plan: dict) -> dict:
    """A plan that names only where the moment begins and ends gets its cuts here."""
    if "pieces" in plan:
        return plan
    lead = np.full(int(plan["t0"] * 10), -99.0)
    loud = np.concatenate([lead, plan["loud"], [-99.0, -99.0]]) if plan.get("loud") else even_(plan["t1"])
    return {**plan, "pieces": keep(plan["t0"], plan["t1"], plan.get("speech") or [], loud, plan["fps"], plan.get("tight", True))}


def even_(t1: float) -> np.ndarray:
    return np.zeros(int(t1 * 10) + 2)


def _grid(plan: dict) -> tuple[float, float, list[tuple[int, int]], int]:
    """Start and length of the stretch to read, the pictures that stay (counted from its start) and how many they are."""
    fps, p = plan["fps"], plan["pieces"]
    a0 = p[0][0]
    n = [(round((a - a0) * fps), round((b - a0) * fps)) for a, b in p]
    return a0, p[-1][1] - a0, n, sum(b - a for a, b in n)


def _at(n: list[tuple[int, int]], only: list[int]) -> list[int]:
    """Where the pictures of the finished clip stand in the stretch that is read."""
    out, k = [], 0
    for a, b in n:
        out += [a + i - k for i in only if k <= i < k + b - a]
        k += b - a
    return out


def _pictures(plan: dict, size: tuple[int, int], only: list[int] | None = None, tone: str = "") -> np.ndarray:
    """The pictures of the clip, small: all of them in grey, or only some of them in colour."""
    a0, d, n, total = _grid(plan)
    sel = added([f"between(n,{a},{b - 1})" for a, b in n])
    if only is not None:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{a0:.4f}", "-t", f"{d + 0.5:.3f}", *FILE, plan["file"], "-map", "0:v:0", "-vf",
                            f"fps={plan['fps']}:start_time=0,select='{added([f'eq(n,{k})' for k in _at(n, only)])}',{tone}scale={size[0]}:{size[1]}:flags=area,format=bgr24", "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True)
        return np.frombuffer(r.stdout, np.uint8)[: len(r.stdout) // (size[0] * size[1] * 3) * size[0] * size[1] * 3].reshape(-1, size[1], size[0], 3)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{a0:.4f}", "-t", f"{d + 0.5:.3f}", *FILE, plan["file"], "-map", "0:v:0", "-vf", f"fps={plan['fps']}:start_time=0,select='{sel}',scale={size[0]}:{size[1]}:flags=area,format=gray",
                        "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8)[: len(r.stdout) // (size[0] * size[1]) * size[0] * size[1]].reshape(-1, size[1], size[0])


def _sound(plan: dict, has: bool, out: Path) -> dict:
    a0, d, n, total = _grid(plan)
    fps, SR = plan["fps"], speech.SR
    x = np.zeros((round(total * SR / fps), 2), np.float32)
    if has:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{a0:.4f}", "-t", f"{d + 0.2:.3f}", *FILE, plan["file"], "-map", "0:a:0", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True)
        y, at = np.frombuffer(r.stdout, np.float32).reshape(-1, 2), 0
        for a, b in n:
            i, j = round(at * SR / fps), round((at + b - a) * SR / fps)
            part = y[round(a * SR / fps):round(a * SR / fps) + j - i].copy()
            k = min(len(part) // 2, int(0.006 * SR))
            if k:  # a hard cut in the sound clicks
                part[:k] *= np.linspace(0, 1, k)[:, None]
                part[-k:] *= np.linspace(1, 0, k)[:, None]
            x[i:i + len(part)] = part
            at += b - a
    return sound.master(np.nan_to_num(x), out / "mix.wav", out / "audio.m4a")


# --- drawing --------------------------------------------------------------------------------------------------

class Words:
    """Captions and headline on a transparent picture, drawn with the same pen as our own films."""

    def __init__(self, lang: str) -> None:
        self.surface = skia.Surface(W, H)
        self.canvas = self.surface.getCanvas()
        self.pen = Pen(self.canvas, Type(lang), lang)
        self.stage = scenes.Stage(self.pen, {}, {}, lang, {"accent": "sun"})

    def band(self, t: float, caps: list) -> bytes:
        self.canvas.clear(0)
        self.stage.now = t
        scenes.captions(self.stage, t, caps)
        return np.asarray(self.surface.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType))[BAND[0]:BAND[0] + BAND[1]].tobytes()

    def top(self, hook: str, credit: str, frame: str, under: int, path: Path) -> list[dict]:
        """The headline above the picture, and the credit a licence asks for."""
        self.canvas.clear(0)
        self.pen.probe, self.pen.boxes, self.pen.beat = True, [], "clip"
        size = {"en": 78, "vi": 70, "ko": 80, "ja": 74, "hi": 72}[self.pen.lang]
        if hook.strip():
            plate = {"c": "night", "a": 0.78, "px": 30, "py": 18, "r": 24} if frame == "fill" else None
            self.pen.text([(clean(hook, self.pen.lang), "white", "display")], 84, 296, 880, size if len(hook) < 40 else 64, "headline", "center", 2 if len(hook) < 40 else 3, 1.0, min_size=60, plate=plate, anchor="middle")
        if credit.strip():
            self.pen.text([(credit, "moon", "bold")], 84, under, 832, 25, "mark", "left", 1, 0.9, min_size=25, plate={"c": "night", "a": 0.5, "px": 12, "py": 5, "r": 10})
        self.pen.probe = False
        self.surface.makeImageSnapshot().save(str(path), skia.kPNG)
        return self.pen.boxes


def captions(plan: dict) -> tuple[list[dict], list[dict]]:
    """What is on the screen and when, and the sentences behind it, in the time of the clip."""
    lang, words = plan["lang"], retime([{**w, "i": i} for i, w in enumerate(plan["words"])], plan["pieces"])
    glue, caps, spoken = "" if lang == "ja" else " ", [], []
    for a, b in plan["sentences"]:
        q = [w for w in words if a <= w["i"] < b]
        if not q:
            continue
        spoken.append({"beat": "clip", "text": glue.join(w["text"] for w in q), "tokens": [[w["text"], w["text"]] for w in q], "t0": q[0]["t0"], "t1": q[-1]["t1"]})
        group = [{"t0": q[g[0]]["t0"], "t1": q[g[-1]]["t1"], "words": [{"text": clean(w["text"], lang), "t0": w["t0"], "t1": w["t1"]} for w in (q[i] for i in g)]} for g in speech.chunks([[w["text"], w["text"]] for w in q], lang)]
        caps += [{"beat": "clip", **c} for c in speech.relax(group, lang)]
    end, i = sum(b - a for a, b in plan["pieces"]), 0
    size = lambda q: len(glue.join(w["text"] for w in q["words"]))
    while i + 1 < len(caps):  # two very short lines said in one breath stand together
        a, b = caps[i], caps[i + 1]
        if min(a["t1"] - a["t0"], b["t1"] - b["t0"]) < 0.6 and b["t0"] - a["t1"] < 0.35 and size(a) + size(b) < speech.MAX_CHARS[lang] * 1.6:
            caps[i:i + 2] = [{"beat": "clip", "t0": a["t0"], "t1": b["t1"], "words": a["words"] + b["words"]}]
        else:
            i += 1
    for a, b in zip(caps, caps[1:]):  # no flicker between two captions; a short one stays until the next begins
        a["t1"] = b["t0"] if b["t0"] - a["t1"] < 0.45 else min(a["t1"] + 0.25, b["t0"])
    if caps:
        caps[-1]["t1"] = min(end, caps[-1]["t1"] + 0.3)
    return caps, spoken


def cover(plan: dict, words: Words, path: Path, shots: list[dict], src: dict, seen: list[int], pics: np.ndarray, found: list[list]) -> dict:
    """The most striking picture of the clip, cut to the phone's shape, with the promise on it. The words stay off the eyes and the mouth."""
    lang, fps, (a0, _, n, _), face = plan["lang"], plan["fps"], _grid(plan), None
    words.canvas.clear(0xFF0B1630)
    if len(seen):
        share, k = min(1.0, src["h"] * 9 / 16 / src["w"]), min(max(W / src["w"], H / src["h"]) if src["h"] * 9 < src["w"] * 16 else W / src["w"], 40)
        fit, big = lambda x: min(1 - share / 2, max(share / 2, x)), lambda f: f[0] * f[3] * f[4]
        look = [view(shots, i) if plan.get("x") is not None or not f else fit(max(f, key=big)[1] + max(f, key=big)[3] / 2) for i, f in zip(seen, found)]
        i = striking(pics, found, look, share)
        x, t = look[i], a0 + _at(n, [seen[i]])[0] / fps
        dim = float(pics[i][:, int(max(0, x - share / 2) * pics.shape[2]):max(1, int((x + share / 2) * pics.shape[2]))].mean())
        lift = min(1.6, max(1.0, np.log(max(dim, 8) / 255) / np.log(85 / 255)))  # among other covers a night scene is only a dark patch
        png, cw = path.with_suffix(".png"), 2 * round(src["w"] * share / 2)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-ss", f"{t:.3f}", *FILE, plan["file"], "-map", "0:v:0", "-frames:v", "1", "-vf",
                        f"{_tone(src)}scale={src['w']}:{src['h']},setsar=1,crop={cw}:{src['h']}:{round(min(max(0, x * src['w'] - cw / 2), src['w'] - cw))}:0,scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},eq=gamma={lift:.2f}:saturation={1 + 0.25 * (lift - 1):.2f}", str(png)], capture_output=True)
        im = skia.Image.open(str(png)) if png.exists() else None
        png.unlink(missing_ok=True)
        if im is not None:
            words.canvas.drawImage(im, 0, 0)
            if there := [f for f in found[i] if _inside(x, f, share)]:
                f, k = max(there, key=big), max(H / src["h"], W / cw)
                face = [(f[2] + f[4] * s) * src["h"] * k - (src["h"] * k - H) / 2 for s in (0.28, 0.92)]  # from the eyes to the mouth
    words.pen.probe, words.pen.boxes, words.pen.beat = True, [], "cover"
    size, ls = {"en": 150, "vi": 130, "ko": 156, "ja": 146, "hi": 132}[lang], -2 if lang in ("en", "vi") else 0
    if line := clean(short(plan["cover"], lang), lang):
        runs, fits = [(line, "white", "display")], []
        for s in (size, 0.86 * size, 0.74 * size, 96):
            tall = words.pen.fit(runs, s, 936, 4, "left", 1.0, 96, ls)[0].Height
            fits += [(round(max(0.0, min(y + tall, face[1]) - max(y, face[0]))) if face else 0, len(fits) // 2, y, s, tall) for y in (262, 1650 - tall)]
        _, _, y, size, tall = min(fits, key=lambda q: q[:2])
        low, p = y != 262, skia.Paint()
        dark = (H - y if low else y + tall) / 0.62  # the shadow reaches as far as the words, and fades
        p.setShader(skia.GradientShader.MakeLinear([skia.Point(0, H if low else 0), skia.Point(0, H - dark if low else dark)], [0xEE050912, 0xB8050912, 0x00050912], [0, 0.6, 1]))
        words.canvas.drawRect(skia.Rect.MakeXYWH(0, H - dark if low else 0, W, dark), p)
        words.pen.text(runs, 72, y, 936, size, "cover", "left", 4, 1.0, ls=ls, min_size=96)
    words.pen.probe = False
    words.surface.makeImageSnapshot().save(str(path), skia.kJPEG, 92)
    return {"boxes": words.pen.boxes, "text": line, "face": face is not None}


def _tone(src: dict) -> str:
    """Phones record in high brightness; without this the colours look washed out everywhere else."""
    return "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p," if src["hdr"] else ""


def render(plan: dict, out: Path, workers: int = 4) -> dict:
    """The finished clip: video.mp4, cover.jpg, subtitles.srt and what was made."""
    t_, marks, plan = time.time(), {}, pieces(plan)
    out.mkdir(parents=True, exist_ok=True)
    src = probe(Path(plan["file"]))
    a0, d, n, total = _grid(plan)
    fps, lang = plan["fps"], plan["lang"]
    frame = "sound" if not src["picture"] else "fill" if src["h"] >= 1.55 * src["w"] else plan["frame"]
    loud = _sound(plan, src["sound"], out)
    marks["sound"] = time.time() - t_
    caps, spoken = captions(plan)
    pen = Words(lang)
    cw, ch = (2 * round(src["h"] * 9 / 32), src["h"]) if frame == "fill" else (src["h"], src["h"]) if frame == "square" else (src["w"], src["h"])
    if frame == "fill" and cw > src["w"]:
        cw, ch = src["w"], 2 * round(src["w"] * 8 / 9)
    cw, ch = min(cw, src["w"]) // 2 * 2, min(ch, src["h"]) // 2 * 2
    share, seen, pics, found = min(1.0, cw / src["w"]), [], None, []
    shots = aim(_pictures(plan, (96, 54)), share) if src["picture"] and cw < src["w"] else []
    if src["picture"]:
        k = 320 / max(src["w"], src["h"])
        pics = _pictures(plan, (2 * round(src["w"] * k / 2), 2 * round(src["h"] * k / 2)), stills(shots, total, fps), _tone(src))
        seen, found = stills(shots, total, fps)[:len(pics)], faces.Faces().find(pics)
    if plan.get("x") is not None:  # a person has chosen where to look
        shots = [{"n": total, "x": float(plan["x"]), "sure": 1.0}]
    elif shots:
        shots = follow(shots, seen, found, share, fps)
    marks["look"] = time.time() - t_
    tall = 2 * round(W * ch / cw / 2) if frame in ("square", "whole") else H if frame == "fill" else 0
    top = 0 if frame in ("fill", "sound") else max(400, 930 - tall // 2)
    boxes = pen.top(plan.get("hook", ""), plan.get("credit", ""), frame, 1500 if frame in ("fill", "sound") else min(1500, top + tall + 14), out / "top.png")
    px = lambda x: round(min(max(0, x * src["w"] - cw / 2), src["w"] - cw))
    left = where(shots, px) if shots else str((src["w"] - cw) // 2)
    sel = added([f"between(n,{a},{b - 1})" for a, b in n])
    base = f"fps={fps}:start_time=0,select='{sel}',setpts=N/({fps}*TB),{_tone(src)}scale={src['w']}:{src['h']},setsar=1"
    blur = f"scale=162:288:force_original_aspect_ratio=increase,crop=162:288,gblur=sigma=7,eq=brightness=-0.14:saturation=0.85,scale={W}:{H}:flags=bicubic"
    shown = "enable='lt(t,3)'" if frame == "fill" else "enable='1'"
    if frame == "sound":
        graph = (f"[0:a]aresample=44100,showwaves=s={W}x360:mode=cline:rate={fps}:colors=0xF4C95D|0x8FB8DE:scale=sqrt[w];color=c=0x0B1630:s={W}x{H}:r={fps}[c];[c][w]overlay=0:760[a]")
    elif frame == "fill":
        graph = f"[0:v]{base},crop={cw}:{ch}:'{left}':{(src['h'] - ch) // 2},scale={W}:{H}:flags=lanczos[a]"
    else:
        graph = f"[0:v]{base},split=2[p][q];[p]{blur}[b];[q]crop={cw}:{ch}:'{left}':{(src['h'] - ch) // 2},scale={W}:{tall}:flags=lanczos[f];[b][f]overlay=0:{top}[a]"
    graph += f";[a][2:v]overlay=0:0:{shown}[c1];[c1][1:v]overlay=0:{BAND[0]}:alpha=premultiplied:eof_action=pass,format=yuv420p[v]"
    first = ["-i", str(out / "audio.m4a")] if frame == "sound" else ["-ss", f"{a0:.4f}", "-t", f"{d + 0.5:.3f}", *FILE, plan["file"]]
    p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *first, "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{BAND[1]}", "-r", str(fps), "-i", "pipe:0", "-loop", "1", "-r", str(fps), "-i", str(out / "top.png"),
                          "-i", str(out / "audio.m4a"), "-filter_complex", graph, "-map", "[v]", "-map", "3:a:0", "-frames:v", str(total), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", "12M", "-bufsize", "18M", "-profile:v", "high",
                          "-g", str(2 * fps), "-threads", str(workers), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:a", "copy", "-map_metadata", "-1", "-t", f"{total / fps:.4f}", "-movflags", "+faststart", str(out / "video.mp4")],
                         stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    empty, was, data = bytes(W * BAND[1] * 4), None, b""
    try:
        for i in range(total):
            t = i / fps
            c = next((k for k, q in enumerate(caps) if q["t0"] <= t < q["t1"]), None)
            key = None if c is None else (c, max((k for k, w in enumerate(caps[c]["words"]) if w["t0"] <= t), default=0), min(5, int((t - caps[c]["t0"]) * fps)))
            if key != was or not data:
                was, data = key, empty if key is None else pen.band(t, [caps[c]])
            p.stdin.write(data)
        p.stdin.close()
        err = p.stderr.read()
        if p.wait():
            raise RuntimeError(err.decode()[-600:])
    except BrokenPipeError:
        err = p.stderr.read().decode()[-600:]
        if p.wait():
            raise RuntimeError(err) from None
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        p.stderr.close()
    marks["frames"] = time.time() - t_
    pen.pen.probe, pen.pen.boxes, pen.pen.beat = True, [], "clip"
    for q in caps:
        scenes.captions(pen.stage, (q["t0"] + q["t1"]) / 2, [q])
    boxes += pen.pen.boxes
    pen.pen.probe = False
    cov = cover(plan, pen, out / "cover.jpg", shots, src, seen, pics, found)
    tl = {"lang": lang, "duration": total / fps, "beats": [{"id": "clip", "t0": 0.0, "t1": total / fps}], "captions": caps, "spoken": spoken}
    (out / "subtitles.srt").write_text(_srt(tl), "utf-8")
    (out / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False))
    for name in ("top.png", "mix.wav", "audio.m4a"):
        (out / name).unlink(missing_ok=True)
    from .video import sha
    marks["total"] = time.time() - t_
    rec = {"clip": True, "video": sha(out / "video.mp4"), "cover": sha(out / "cover.jpg"), "subtitles": sha(out / "subtitles.srt"), "duration": total / fps, "frames": total, "fps": fps, "size": [W, H], "bytes": (out / "video.mp4").stat().st_size,
           "loudness": loud, "boxes": boxes, "cover_layout": cov, "seconds": {k: round(v, 2) for k, v in marks.items()}, "frame": frame, "shots": shots, "pieces": len(n), "source": {k: src[k] for k in ("w", "h", "duration")}, "silent": not src["sound"]}
    (out / "render.json").write_text(json.dumps(rec, ensure_ascii=False))
    return rec


def _srt(tl: dict) -> str:
    from .video import subtitles
    return subtitles(tl) if tl["captions"] else ""


def inspect(out: Path) -> dict:
    """The same checks as for our own films, judged as a recording: we did not make its sound and picture, so a flaw in them is shown and does not block."""
    rec, tl, f = json.loads((out / "render.json").read_text()), json.loads((out / "timeline.json").read_text()), []
    path = out / "video.mp4"
    r = {"container": qc.container(path, f)}
    r["sound"] = qc.sound(path, tl, f) if tl["spoken"] and not rec["silent"] else rec["loudness"]
    r["picture"] = qc.picture(path, f)
    r["cover"] = qc.cover(out / "cover.jpg", rec, tl["lang"], f) if rec["cover_layout"]["text"] else {}  # a scene without a name has a cover without words
    qc.layout(rec, tl, f)
    if tl["spoken"]:
        qc.script_language(tl, f)
    soft = {"sound.clipping": "major", "picture.black": "minor", "picture.frozen": "minor", "sound.gap": "minor", "sound.cut": "minor", "cover.language": "minor", "cover.long": "minor", "sound.opening": "minor", "text.language": "major"}
    f = [{**x, "level": soft.get(x["code"], x["level"])} for x in f if x["code"] != "container.length" or not 5 <= rec["duration"] <= 60]
    if rec["silent"]:
        f = [x for x in f if not x["code"].startswith("sound.")] + [{"code": "sound.none", "level": "minor", "detail": "This recording has no sound.", "at": None}]
    if rec["source"]["h"] and min(rec["source"]["w"], rec["source"]["h"]) < 480:
        f.append({"code": "picture.small", "level": "minor", "detail": f"The recording is small ({rec['source']['w']}×{rec['source']['h']}) and will look soft.", "at": None})
    r["findings"] = f
    (out / "qc.json").write_text(json.dumps(r, ensure_ascii=False))
    return r


# --- the whole search -----------------------------------------------------------------------------------------

def find(req: dict, out: Path, models: Path, threads: int = 4) -> dict:
    """Listen to a recording and name its best moments. Progress is written while it runs. Without the part that listens, a recording with speech
    in it cannot be judged: the answer then names that part and nothing else."""
    from ..parts import lacks
    t_, path = time.time(), Path(req["file"])
    out.mkdir(parents=True, exist_ok=True)

    def say(done: float, step: str) -> None:
        tmp = out / "progress.tmp"
        tmp.write_text(json.dumps({"done": round(done, 3), "step": step}))
        tmp.replace(out / "progress.json")
    say(0.01, "Opening the file")
    src = probe(path)
    res = {"schema": "attn.heard.v1", "source": src, "lang": req.get("lang") or "", "sentences": [], "moments": [], "speech": [], "listened_s": 0.0, "spoken_s": 0.0}
    n = req.get("n") or min(8, 2 + int(src["duration"] // 120))
    if src["sound"]:
        x = hearing(path, out)
        loud = loudly(x)
        say(0.06, "Looking for voices")
        res["speech"] = [(round(a, 2), round(b, 2)) for a, b in voices(x, models)]
        bl = blocks(res["speech"])
        res["spoken_s"] = round(sum(b - a for a, b in bl), 1)
        if res["spoken_s"] >= 8 and lacks("listen", at=models):
            (out / "sound.s16").unlink(missing_ok=True)
            return {"needs": "listen"}
        if res["spoken_s"] >= 8:
            todo, ear, lang, parts = liveliest(bl, loud, req.get("budget_s") or BUDGET), Listener(models, threads), res["lang"], []
            if not lang:  # the longest stretch tells which language it is
                a, b = max(todo, key=lambda q: q[1] - q[0])
                lang, _ = ear.hear(x[int(a * HZ):int(b * HZ)], a, "")
            res["lang"] = lang
            if lang in LANGS:
                all_ = sum(b - a for a, b in todo)
                for a, b in todo:
                    a, b = max(0.0, a - 0.15), b + 0.2
                    parts += ear.hear(x[int(a * HZ):int(b * HZ)], a, lang)[1]
                    res["listened_s"] += b - a
                    say(0.08 + 0.88 * min(1.0, res["listened_s"] / all_), "Listening")
                res["sentences"] = sentences(parts, x, lang)
                words = sum(len(q["words"]) for q in res["sentences"])
                if words < FEW and words < 0.7 * res["spoken_s"]:
                    res.update(sentences=[], lang=req.get("lang") or "", spoken_s=0.0)
                res["moments"] = pick(res["sentences"], loud, lang, n, [tuple(q) for q in req.get("topics", {}).get(lang, [])])
        if not res["moments"]:
            say(0.96, "Looking for the liveliest scenes")
            seen = glance(path, src["duration"]) if src["picture"] else []
            res["moments"] = exact(path, action(loud, src["duration"], n, seen, res["speech"] if res["spoken_s"] >= 8 else []), seen, src["fps"])
        res["loud"] = [round(float(v), 1) for v in loud]
        del x
        (out / "sound.s16").unlink(missing_ok=True)
    elif src["duration"] >= SHORTEST:
        say(0.3, "Looking for the liveliest scenes")
        seen = glance(path, src["duration"])
        res["moments"] = exact(path, action(np.full(int(src["duration"] * 10) + 1, -60.0), src["duration"], n, seen), seen, src["fps"])
    res["listened_s"], res["seconds"] = round(res["listened_s"], 1), round(time.time() - t_, 1)
    (out / "heard.json").write_text(json.dumps(res, ensure_ascii=False))
    say(1.0, "Done")
    return res
