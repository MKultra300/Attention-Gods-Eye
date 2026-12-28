"""Narration, and the timing that captions follow.

A sentence is a list of tokens: what is shown and what is said. "357,000 km" is one token that is said as words.
Speech is made one sentence at a time so its rhythm stays natural. Caption changes are placed by speech length, then
moved to the nearest real pause in the audio.
"""
from __future__ import annotations

import hashlib
import json
import re
import wave
from pathlib import Path

import numpy as np

SR = 44100
MODEL = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
FILES = ("duration_predictor.int8.onnx", "text_encoder.int8.onnx", "vector_estimator.int8.onnx", "vocoder.int8.onnx",
         "tts.json", "unicode_indexer.bin", "voice.bin")
MAX_CHARS = {"en": 30, "vi": 30, "hi": 28, "ko": 16, "ja": 14}
READ = {"en": 24, "vi": 25, "ko": 14, "ja": 13, "hi": 22}  # characters a second that can still be read comfortably
END = re.compile(r"[.!?。！？।…]$")
SOFT = re.compile(r"[,;:、，–—-]$")


class Voice:
    def __init__(self, models: Path, cache: Path, threads: int = 4) -> None:
        self.dir, self.cache, self.threads, self._tts = Path(models) / MODEL, Path(cache), threads, None
        missing = [f for f in FILES if not (self.dir / f).is_file()]
        if missing:
            raise FileNotFoundError(f"The voice model is incomplete: {missing}")
        self.cache.mkdir(parents=True, exist_ok=True)

    def _load(self):
        import sherpa_onnx as so
        p = lambda f: str(self.dir / f)
        self._tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
            supertonic=so.OfflineTtsSupertonicModelConfig(duration_predictor=p(FILES[0]), text_encoder=p(FILES[1]), vector_estimator=p(FILES[2]),
                                                          vocoder=p(FILES[3]), tts_json=p(FILES[4]), unicode_indexer=p(FILES[5]), voice_style=p(FILES[6])),
            num_threads=self.threads, provider="cpu")))
        self._so = so

    def say(self, text: str, lang: str, sid: int, speed: float, steps: int = 10) -> np.ndarray:
        key = hashlib.sha256(json.dumps([MODEL, text, lang, sid, speed, steps], ensure_ascii=False).encode()).hexdigest()
        f = self.cache / f"{key}.npy"
        if f.exists():
            return np.load(f)
        if self._tts is None:
            self._load()
        g = self._so.GenerationConfig()
        g.sid, g.num_steps, g.speed = sid, steps, speed
        g.extra["lang"] = lang
        a = self._tts.generate(text, g)
        x = np.array(a.samples, dtype=np.float32)
        if a.sample_rate != SR or len(x) < SR * 0.15:
            raise RuntimeError(f"Speech failed for {text[:40]!r}: {len(x)} samples at {a.sample_rate} Hz.")
        x = trim(x)
        tmp = f.with_suffix(".tmp.npy")
        np.save(tmp, x)
        tmp.replace(f)
        return x


def envelope(x: np.ndarray, hop: int = 441) -> np.ndarray:
    n = len(x) // hop
    e = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(1) + 1e-12)
    k = np.ones(3) / 3
    return np.convolve(e, k, "same")


def trim(x: np.ndarray, pad: float = 0.04) -> np.ndarray:
    e = envelope(x)
    on = np.nonzero(e > max(e.max() * 0.02, 1e-4))[0]
    if len(on) == 0:
        return x
    a, b = max(0, on[0] * 441 - int(pad * SR)), min(len(x), (on[-1] + 1) * 441 + int(pad * SR))
    y = x[a:b].copy()
    f = min(len(y) // 4, int(0.012 * SR))
    y[:f] *= np.linspace(0, 1, f)
    y[-f:] *= np.linspace(1, 0, f)
    return y


def weight(say: str, lang: str) -> float:
    """Rough speaking time of a token."""
    t = re.sub(r"[^\w]", "", say)
    if lang == "ja":
        return sum(2.0 if "\u4e00" <= ch <= "\u9fff" else 1.0 for ch in t) or 0.5
    if lang == "vi":
        return max(1.0, len(say.split())) * 2.2 + (1.2 if END.search(say) or SOFT.search(say) else 0)
    w = float(len(t)) or 0.5
    return w + (2.0 if SOFT.search(say) else 0)


WEAK = {  # a caption should not end on these
    "en": set("the a an of in to and or at is it for with that this by from on as its are be than about into your you no not".split()),
    "vi": set("và của là ở trong một các những có từ đến cho với không sẽ thì mà để bị được rất hơn vào khi".split()),
    "hi": set("का की के में से और या पर है को ने यह वह एक तक भी नहीं इस उस".split()),
    "ko": set("그 이 저 더 안 못 수 한 두 세 약".split()), "ja": set()}


def chunks(tokens: list[list[str]], lang: str) -> list[list[int]]:
    """Group tokens into captions that read at a glance: break at punctuation, balance the rest, avoid weak endings."""
    limit, glue, n = MAX_CHARS[lang], 0 if lang == "ja" else 1, len(tokens)
    size = [len(t[0]) for t in tokens]
    best = [(0.0, 0)] + [(float("inf"), 0)] * n
    for j in range(1, n + 1):
        length = -glue
        for i in range(j - 1, -1, -1):
            length += size[i] + glue
            if length > limit * 1.15 and i < j - 1:
                break
            end = tokens[j - 1][0]
            cost = 1.0 + ((length - limit * 0.8) / limit) ** 2 * 3
            if j < n:
                cost += 0.0 if END.search(end) or SOFT.search(end) else 0.55
                cost += 1.2 if end.lower().strip(".,") in WEAK[lang] else 0
            cost += sum(1.1 for k in range(i, j - 1) if END.search(tokens[k][0]) or SOFT.search(tokens[k][0]))
            if best[i][0] + cost < best[j][0]:
                best[j] = (best[i][0] + cost, i)
    out, j = [], n
    while j:
        i = best[j][1]
        out.append(list(range(i, j)))
        j = i
    return out[::-1]


def align(x: np.ndarray, tokens: list[list[str]], lang: str, sr: int = SR) -> list[dict]:
    """Captions with word times for one sentence, in seconds from its start."""
    dur, e = len(x) / sr, envelope(x, sr // 100)
    w = np.array([weight(s, lang) for _, s in tokens])
    edge = np.concatenate([[0], np.cumsum(w) / w.sum()]) * dur
    groups, cuts = chunks(tokens, lang), [0.0]
    for g in groups[:-1]:
        t = edge[g[-1] + 1]
        reach = 0.42 if (END.search(tokens[g[-1]][0]) or SOFT.search(tokens[g[-1]][0])) else 0.16
        lo, hi = max(cuts[-1] + 0.25, t - reach), min(dur - 0.2, t + reach)
        if hi > lo:
            a, b = int(lo * 100), max(int(hi * 100), int(lo * 100) + 1)
            seg = e[a:b]
            if len(seg):
                quiet = np.nonzero(seg <= seg.min() * 1.6 + 1e-5)[0]
                t = (a + int(quiet[len(quiet) // 2])) / 100
        cuts.append(max(t, cuts[-1] + 0.2))
    cuts.append(dur)
    out = []
    for g, t0, t1 in zip(groups, cuts, cuts[1:]):
        ww = w[g]
        ed = t0 + np.concatenate([[0], np.cumsum(ww) / ww.sum()]) * (t1 - t0)
        out.append({"t0": float(t0), "t1": float(t1), "words": [
            {"text": tokens[i][0], "t0": float(ed[k]), "t1": float(ed[k + 1])} for k, i in enumerate(g)]})
    return out


def relax(caps: list[dict], lang: str) -> list[dict]:
    """Join a caption that would flash by with its shorter neighbour of the same sentence, as long as two lines can hold both."""
    glue = 0 if lang == "ja" else 1
    size = lambda q: sum(len(w["text"]) + glue for w in q["words"]) - glue
    while len(caps) > 1:
        i, worst = None, 1.0
        for k, q in enumerate(caps):
            d = q["t1"] - q["t0"]
            hurry = max(size(q) / max(d, 0.01) / (READ[lang] * 1.08), 0.62 / max(d, 0.01))
            if hurry > worst:
                near = [j for j in (k - 1, k + 1) if 0 <= j < len(caps) and size(q) + size(caps[j]) + glue <= MAX_CHARS[lang] * 1.6]
                if near:
                    i, worst = (k, min(near, key=lambda j: size(caps[j]))), hurry
        if i is None:
            return caps
        a, b = sorted(i)
        caps[a:b + 1] = [{"t0": caps[a]["t0"], "t1": caps[b]["t1"], "words": caps[a]["words"] + caps[b]["words"]}]
    return caps


def join(words: list[str], lang: str) -> str:
    return ("" if lang == "ja" else " ").join(words)


def narrate(plan: dict, voice: Voice) -> tuple[np.ndarray, dict]:
    """The whole narration, and a timeline of beats and captions."""
    lang, v = plan["lang"], plan["voice"]
    parts, t, beats, caps, spoken = [], 0.0, [], [], []

    def put(a):
        nonlocal t
        parts.append(a)
        t += len(a) / SR

    put(np.zeros(int(plan.get("lead_s", 0.12) * SR), np.float32))
    for bi, b in enumerate(plan["beats"]):
        t0 = 0.0 if bi == 0 else t
        for si, sent in enumerate(b["say"]):
            text = join([s for _, s in sent], lang)
            x = voice.say(text, lang, v["sid"], v["speed"], v.get("steps", 10))
            for cap in relax(align(x, sent, lang), lang):
                caps.append({"beat": b["id"], "t0": t + cap["t0"], "t1": t + cap["t1"],
                             "words": [{**q, "t0": t + q["t0"], "t1": t + q["t1"]} for q in cap["words"]]})
            spoken.append({"beat": b["id"], "text": text, "tokens": sent, "t0": t, "t1": t + len(x) / SR})
            put(x)
            if si < len(b["say"]) - 1:
                put(np.zeros(int(b.get("gap_s", 0.16) * SR), np.float32))
        put(np.zeros(int(b.get("after_s", 0.26) * SR), np.float32))
        beats.append({"id": b["id"], "t0": t0, "t1": t, "scene": b["scene"], "headline": b.get("headline", []), "note": b.get("note", ""),
                      "accent": b.get("accent", "moon")})
    put(np.zeros(int(plan.get("tail_s", 0.7) * SR), np.float32))
    beats[-1]["t1"] = t
    for a, b in zip(caps, caps[1:]):  # no flicker between captions of the same thought; the next words may show a moment early
        gap = b["t0"] - a["t1"]
        if 0 < gap < 0.3:
            a["t1"] = b["t0"] = b["t0"] - (min(gap, 0.12) if a["beat"] == b["beat"] else 0)
    x = np.concatenate(parts)
    return x, {"lang": lang, "duration": t, "beats": beats, "captions": caps, "spoken": spoken}


def write_wav(path: Path, x: np.ndarray) -> None:
    """Mono or stereo float in [-1, 1] to 16-bit PCM."""
    y = np.clip(x, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if y.ndim == 1 else y.shape[1])
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((y * 32767).astype("<i2").tobytes())


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        a = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        return a.reshape(-1, w.getnchannels()), w.getframerate()
