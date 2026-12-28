"""Original music and effects, written as code, then a measured mix. Nothing here is sampled from anyone."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np

from .speech import SR, envelope, write_wav

MOODS = {  # semitones from A2, one list per bar
    "night": ([[0, 7, 12, 15, 22], [-4, 3, 8, 12, 19], [3, 10, 15, 19, 26], [-2, 5, 10, 14, 21]], 84),
    "wonder": ([[0, 7, 11, 14, 19], [5, 12, 16, 19, 24], [-3, 4, 9, 12, 19], [-5, 2, 7, 11, 18]], 80),
    "pulse": ([[0, 7, 10, 15, 19], [0, 5, 8, 12, 17], [-2, 5, 9, 14, 17], [-5, 2, 7, 10, 14]], 96),
}


def _hz(semi: float) -> float:
    return 110.0 * 2 ** (semi / 12)


def _smooth(n: int, attack: float, release: float) -> np.ndarray:
    a, r = min(n // 2, int(attack * SR)), min(n // 2, int(release * SR))
    e = np.ones(n, np.float32)
    e[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    e[n - r:] = np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return e


def _lowpass(x: np.ndarray, cut: float) -> np.ndarray:
    """FFT low-pass with a soft shoulder."""
    f = np.fft.rfft(x)
    hz = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(f / (1 + (hz / cut) ** 4), len(x)).astype(np.float32)


def music(dur: float, seed: int, mood: str, cuts: list[float]) -> np.ndarray:
    rng = np.random.default_rng(seed)
    chords, bpm = MOODS[mood]
    beat = 60 / (bpm + int(rng.integers(-3, 4)))
    key, bar, n = int(rng.integers(-3, 4)), beat * 4, int(dur * SR)
    out = np.zeros((n + SR * 4, 2), np.float32)

    def add(t: float, x: np.ndarray, pan: float, g: float) -> None:
        i = int(t * SR)
        if i >= len(out) or i < 0:
            return
        x = x[: len(out) - i]
        out[i:i + len(x), 0] += x * g * np.cos((pan + 1) * np.pi / 4)
        out[i:i + len(x), 1] += x * g * np.sin((pan + 1) * np.pi / 4)

    bars = int(np.ceil(dur / bar)) + 1
    for b in range(bars):
        ch = [c + key for c in chords[b % len(chords)]]
        m = int((bar + 1.4) * SR)
        t = np.arange(m) / SR
        for k, c in enumerate(ch):  # pad: three detuned partials a voice, slowly breathing
            f, x = _hz(c + 12), 0
            for d in (-0.13, 0.0, 0.11):
                ph = rng.uniform(0, 2 * np.pi)
                w = 2 * np.pi * f * 2 ** (d / 12) * t + ph
                x = x + np.sin(w) + 0.32 * np.sin(2 * w + 0.4) + 0.10 * np.sin(3 * w)
            x = x * (1 + 0.15 * np.sin(2 * np.pi * (0.11 + 0.03 * k) * t + k)) * _smooth(m, 0.9, 1.3)
            add(b * bar, x.astype(np.float32), (k - 2) * 0.35, 0.018)
        t2 = np.arange(int(beat * 2 * SR)) / SR  # bass on one and three
        for h in (0, 2):
            f = _hz(ch[0] - (12 if ch[0] > -2 else 0))
            x = np.sin(2 * np.pi * f * t2) * np.exp(-t2 * 1.7) + 0.25 * np.sin(4 * np.pi * f * t2) * np.exp(-t2 * 3.5)
            add(b * bar + h * beat, (x * _smooth(len(t2), 0.012, 0.2)).astype(np.float32), 0, 0.17 if h == 0 else 0.10)
        t3 = np.arange(int(0.9 * SR)) / SR  # bell-like pluck
        for s in range(8):
            if rng.random() < (0.72 if b else 0.35):
                f = _hz(ch[int(rng.integers(1, len(ch)))] + 24)
                x = (np.sin(2 * np.pi * f * t3 + 1.1 * np.sin(2 * np.pi * f * 2.0 * t3) * np.exp(-t3 * 9))) * np.exp(-t3 * 5.2)
                add(b * bar + s * beat / 2, x.astype(np.float32), float(rng.uniform(-0.7, 0.7)), 0.030)
        if b:  # soft tick on the off beats
            t4 = np.arange(int(0.05 * SR)) / SR
            for h in range(4):
                add(b * bar + (h + 0.5) * beat, (rng.normal(0, 1, len(t4)) * np.exp(-t4 * 160)).astype(np.float32), 0.3, 0.012)
    # room: a short, quiet echo network
    wet = np.zeros_like(out)
    for d, g in ((0.031, .30), (0.047, .26), (0.071, .22), (0.113, .17), (0.171, .13), (0.253, .09)):
        k = int(d * SR)
        wet[k:] += out[:-k][:, ::-1] * g
    out = out + wet * 0.8
    for i, cut in enumerate(cuts):  # air at each scene change, a low hit on the first
        d = 0.55
        t = np.arange(int(d * SR)) / SR
        nz = _lowpass(rng.normal(0, 1, len(t)).astype(np.float32), 2600 + 500 * (i % 3))
        add(max(0, cut - 0.30), nz * np.sin(np.pi * t / d) ** 2.2, float(rng.uniform(-0.4, 0.4)), 0.085)
    t = np.arange(int(1.6 * SR)) / SR
    boom = np.sin(2 * np.pi * (38 * t + 26 * (1 - np.exp(-t * 7)) / 7)) * np.exp(-t * 2.9)
    add(0.0, boom.astype(np.float32), 0, 0.42)
    out = out[:n]
    fade = int(min(1.1, dur / 6) * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 1.5
    return out


def duck(bed: np.ndarray, voice: np.ndarray, depth_db: float = -9.5) -> np.ndarray:
    """Lower the music while someone speaks: quick down, slow up."""
    e = envelope(voice)
    on = (e > max(e.max() * 0.05, 1e-4)).astype(np.float32)
    g, lvl = np.empty_like(on), 0.0
    for i, v in enumerate(on):
        lvl += (v - lvl) * (0.22 if v > lvl else 0.035)
        g[i] = lvl
    gain = 10 ** (depth_db * np.interp(np.arange(len(bed)), np.arange(len(g)) * 441, g) / 20)
    return bed * gain[:, None].astype(np.float32)


def mix(voice: np.ndarray, bed: np.ndarray) -> np.ndarray:
    n = max(len(voice), len(bed))
    v, b = np.zeros(n, np.float32), np.zeros((n, 2), np.float32)
    v[: len(voice)] = voice / (np.sqrt((voice[np.abs(voice) > 0.01] ** 2).mean()) + 1e-9) * 0.13
    b[: len(bed)] = bed
    y = duck(b, v) * 0.75 + v[:, None]
    p = np.abs(y).max()
    return y / p * 0.89 if p > 0.89 else y


def _ff(args: list[str]) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("ffmpeg: " + r.stderr[-600:])
    return r.stderr


def loudness(path: Path) -> dict:
    """Loudness over the whole file and its highest true peak, by the broadcast method (ITU-R BS.1770)."""
    t = _ff(["-i", str(path), "-map", "0:a:0", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"]).rsplit("Summary:", 1)[-1]
    get = lambda k: max(-99.0, float(re.search(rf"{k}:\s*(-?[\d.]+|-inf|nan)", t)[1].replace("nan", "-inf")))
    return {"lufs": get("I"), "true_peak": get("Peak"), "lra": get("LRA")}


def _weigh(x: np.ndarray) -> np.ndarray:
    """What the ear gives weight to: the two filters of ITU-R BS.1770, applied to the spectrum. Only the energy matters here, not the phase."""
    z = np.exp(-2j * np.pi * np.arange(len(x) // 2 + 1) / len(x))
    k, q, v = np.tan(np.pi * 1681.974450955533 / SR), 0.7071752369554196, 10 ** (3.999843853973347 / 20)
    m = v ** 0.4996667741545416
    h = ((v + m * k / q + k * k) + 2 * (k * k - v) * z + (v - m * k / q + k * k) * z * z) / ((1 + k / q + k * k) + 2 * (k * k - 1) * z + (1 - k / q + k * k) * z * z)
    k, q = np.tan(np.pi * 38.13547087602444 / SR), 0.5003270373238773
    h *= (1 - z) ** 2 / (1 + 2 * (k * k - 1) / (1 + k / q + k * k) * z + (1 - k / q + k * k) / (1 + k / q + k * k) * z * z)
    return np.fft.irfft(np.fft.rfft(x, axis=0) * h[:, None], len(x), axis=0)


MS = SR // 1000  # samples in what is called a millisecond here


def weight(x: np.ndarray) -> np.ndarray:
    """How much of a stereo signal the ear hears in every millisecond."""
    e = (_weigh(x) ** 2).sum(1)
    return e[: len(e) // MS * MS].reshape(-1, MS).mean(1)


def level(e: np.ndarray) -> float:
    """Loudness of a whole signal from these weights: blocks of 0.4 s, and pauses do not count."""
    p, b, hop = np.concatenate([[0.0], np.cumsum(e)]), round(0.4 * SR / MS), round(0.1 * SR / MS)
    if len(e) < b:
        return -99.0
    e = (p[b::hop] - p[:-b:hop]) / b
    lufs = lambda q: -0.691 + 10 * np.log10(q + 1e-12)
    e = e[lufs(e) > -70]
    return float(lufs(e[lufs(e) > lufs(e.mean()) - 10].mean())) if len(e) else -99.0


def peaks(x: np.ndarray) -> np.ndarray:
    """The highest true peak in every millisecond: also between two samples, which is where a player overshoots."""
    top = 0
    for ch in x.T:
        f = np.abs(np.fft.irfft(np.fft.rfft(ch), 4 * len(ch)) * 4)
        top = np.maximum(top, f[: len(f) // (4 * MS) * 4 * MS].reshape(-1, 4 * MS).max(1))
    return top


def curve(pk: np.ndarray, gain: float, ceiling: float) -> np.ndarray:
    """The volume in every millisecond: louder, but no peak above the ceiling. It gives way a few milliseconds before a peak and comes back slowly."""
    w = 5
    need = np.minimum(1.0, ceiling / np.maximum(pk * gain, 1e-9))
    low, g = np.lib.stride_tricks.sliding_window_view(np.pad(need, w, constant_values=1.0), 2 * w + 1).min(1).tolist(), 1.0
    for i, q in enumerate(low):
        g = low[i] = min(q, g + (1 - g) * 0.02)
    k = np.hanning(2 * w + 3)[1:-1]
    return gain * np.convolve(np.pad(low, w, "edge"), k / k.sum(), "valid")


def limit(x: np.ndarray, pk: np.ndarray, gain: float, ceiling: float) -> np.ndarray:
    """Louder, and nothing is cut off."""
    v = curve(pk, gain, ceiling)
    return x * np.interp(np.arange(len(x)), (np.arange(len(v)) + 0.5) * MS, v)[:, None]


def raised(x: np.ndarray, heard: np.ndarray, pk: np.ndarray, aim: float, ceiling: float) -> np.ndarray:
    """The volume at which the limited signal has the wanted loudness. Limiting takes some of it away again, so each step learns from the one before.
    The volume changes slowly against what the ear weighs, so the weights of the untouched signal serve for every step; the encoded file is measured in any case."""
    gain, slope, last, n = aim - level(heard), 1.0, None, min(len(heard), len(pk))
    for _ in range(8):
        gain = min(40.0, gain)
        now = level(heard[:n] * curve(pk, 10 ** (gain / 20), 10 ** (ceiling / 20))[:n] ** 2)
        if abs(aim - now) < 0.05 or gain >= 40:
            break
        if last and abs(gain - last[0]) > 0.01:
            slope = min(1.0, max(0.15, (now - last[1]) / (gain - last[0])))
        last = (gain, now)
        gain += (aim - now) / slope
    return limit(x, pk, 10 ** (min(40.0, gain) / 20), 10 ** (ceiling / 20))


def master(x: np.ndarray, work: Path, out: Path, target: float = -14.0, ceiling: float = -1.8) -> dict:
    """Bring the mix to its target loudness, encode it, and measure the encoded file. What the encoder took away or lifted is allowed for in the next round."""
    pk, heard, aim = peaks(x), weight(x), target
    for _ in range(5):
        write_wav(work, raised(x, heard, pk, aim, ceiling))
        _ff(["-i", str(work), "-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(out)])
        r = loudness(out)
        if r["true_peak"] <= -1.2 and (abs(r["lufs"] - target) <= 0.2 or r["lufs"] < -60):
            break
        if r["true_peak"] > -1.2:
            ceiling -= max(0.3, r["true_peak"] + 1.4)
        aim += min(1.0, max(-1.0, target - r["lufs"]))
    return r


def soundtrack(voice: np.ndarray, timeline: dict, plan: dict, work: Path) -> dict:
    cuts = [b["t0"] for b in timeline["beats"]][1:]
    bed = music(len(voice) / SR, plan["music"]["seed"], plan["music"]["mood"], cuts)
    write_wav(work / "voice.wav", voice / max(1.0, float(np.abs(voice).max())))
    return master(mix(voice, bed), work / "mix.wav", work / "audio.m4a")
