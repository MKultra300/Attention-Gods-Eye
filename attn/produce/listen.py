"""An independent ear: a different model writes down what it hears in the finished file."""
from __future__ import annotations

import platform
import re
import subprocess
import unicodedata
from pathlib import Path

import numpy as np

EAR = "sherpa-onnx-whisper-turbo"
HZ = 16000
EXACT = Path(__file__).parents[1] / "data" / "exact.cfg"
PROCESSOR = Path("/proc/cpuinfo")


def audio(path: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(HZ), "-f", "f32le", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        raise RuntimeError("Could not read the sound: " + r.stderr.decode()[-300:])
    return np.frombuffer(r.stdout, np.float32)


def runs_over() -> bool:
    """Whether this processor loses words in the fast 8-bit arithmetic: those of Intel and AMD do without VNNI. One that cannot be asked counts as such."""
    if platform.machine().lower() not in ("x86_64", "amd64"):
        return False
    try:
        return not re.search(r"\bavx(512)?_vnni\b", PROCESSOR.read_text())
    except OSError:
        return True


def ear(models: Path, threads: int = 4):
    """The model that listens. It takes about two gigabytes, so one serves every language: each recording says which one it is in."""
    import sherpa_onnx as so
    d = Path(models) / EAR
    return so.OfflineRecognizer.from_whisper(encoder=str(d / "turbo-encoder.int8.onnx"), decoder=str(d / "turbo-decoder.int8.onnx"), tokens=str(d / "turbo-tokens.txt"), num_threads=threads,
                                             language="", task="transcribe", enable_segment_timestamps=True, provider=f"cpu:{EXACT}" if runs_over() else "cpu")


def heard(r, x: np.ndarray, lang: str):
    s = r.create_stream()
    s.set_option("language", lang)  # empty: it finds out by itself
    s.set_option("max_tokens_per_second", "40")  # the default of 6 ends in the middle of a sentence in Hindi, Vietnamese and Japanese
    s.accept_waveform(HZ, x)
    r.decode_stream(s)
    return s.result


class Ear:
    def __init__(self, models: Path, threads: int = 4) -> None:
        self._r = ear(models, threads)

    def hear(self, x: np.ndarray, lang: str) -> str:
        try:
            return heard(self._r, np.concatenate([x, np.zeros(HZ // 4, np.float32)]), lang).text.strip()
        except UnicodeDecodeError:
            return ""


def transcript(video: Path, tl: dict, ear: Ear, window: float | None = None) -> list[dict]:
    """What was meant and what was heard, in windows of whole sentences."""
    x, lang = audio(video), tl["lang"]
    window = window or {"hi": 7.0}.get(lang, 12.0)
    out, cur = [], []

    def flush():
        if cur:
            a, b = max(0, cur[0]["t0"] - 0.12), cur[-1]["t1"] + 0.15
            out.append({"t0": cur[0]["t0"], "t1": cur[-1]["t1"], "beats": sorted({q["beat"] for q in cur}), "meant": " ".join(q["text"] for q in cur), "tokens": [t for q in cur for t in q.get("tokens", [[q["text"], q["text"]]])],
                        "heard": ear.hear(x[int(a * HZ):int(b * HZ)], lang)})
            cur.clear()
    for q in tl["spoken"]:
        if cur and q["t1"] - cur[0]["t0"] > window:
            flush()
        cur.append(q)
    flush()
    return out


def letters(s: str, lang: str = "") -> str:
    """Only what is spoken: no spaces, no punctuation, no spelling habits that sound the same."""
    s = unicodedata.normalize("NFKC", s.lower())
    if lang == "hi":  # the dot below and the moon over a vowel are often left out in writing
        s = unicodedata.normalize("NFD", s).replace("\u093c", "").replace("\u0901", "\u0902")
    elif lang == "ko":  # compare sounds, not whole syllable blocks
        s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch)[0] in "LNM")


def _rows(cost: np.ndarray, start: np.ndarray, a: str, vb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Edit distance of `a` against every stretch of the heard text, continuing from `cost`. `start` remembers where each stretch began."""
    for ch in a:
        c, s = cost + 1, start.copy()
        sub = cost[:-1] + (vb != ch)
        better = sub < c[1:]
        c[1:][better], s[1:][better] = sub[better], start[:-1][better]
        for j in range(1, len(c)):  # letters that were heard in addition
            if c[j - 1] + 1 < c[j]:
                c[j], s[j] = c[j - 1] + 1, s[j - 1]
        cost, start = c, s
    return cost, start


def compare(tokens: list[list[str]], heard: str, lang: str) -> tuple[float, list[dict]]:
    """How far the transcript is from the script, and which words were heard differently.

    A listener may write "14 %" or "fourteen percent"; each token counts in the form that fits best."""
    h = letters(heard, lang)
    vb = np.array(list(h), dtype="<U1") if h else np.array([], dtype="<U1")
    n = len(h) + 1
    cost, total, back = np.concatenate([[0], np.full(n - 1, 10 ** 6)]).astype(int), np.zeros(n, int), []
    for shown, said in tokens:
        forms = list(dict.fromkeys(x for x in (letters(shown, lang), letters(said, lang)) if x)) or [""]
        done = [_rows(cost, np.arange(n), f, vb) for f in forms]
        pick = np.argmin([c for c, _ in done], axis=0)
        cost = np.min([c for c, _ in done], axis=0)
        start = np.array([done[k][1][j] for j, k in enumerate(pick)])
        size = np.array([len(f) for f in forms])[pick]
        total = total[start] + size
        back.append((pick, start, forms, shown))
    j, wrong = n - 1, []
    d = float(cost[j]) / max(1, int(total[j]))
    for pick, start, forms, shown in reversed(back):
        i, f = int(start[j]), forms[int(pick[j])]
        got = h[i:j]
        if f and f != got:
            row = _rows(np.concatenate([[0], np.full(len(got), 10 ** 6)]).astype(int), np.arange(len(got) + 1), f, np.array(list(got), dtype="<U1"))[0]
            wrong.append({"meant": shown, "heard": unicodedata.normalize("NFC", got), "off": round(float(row[-1]) / len(f), 2)})
        j = i
    return d, wrong[::-1]
