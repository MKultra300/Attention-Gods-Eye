"""Checks that need the media environment. tests/test_media.py starts this file with that Python: `python -m tests.media_cases sweep|logic|real folder`."""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import skia

from attn.produce import listen, qc, sound, speech, video

PACE = {"en": 15.0, "vi": 14.0, "ko": 7.5, "ja": 8.5, "hi": 12.5}  # letters a second, close to the real voice


class Hum:
    """A stand-in voice: the right length for each sentence, with a pause after every few words."""

    def say(self, text, lang, sid, speed, steps=10):
        n = int(len(text) / PACE[lang] * speech.SR)
        t = np.arange(n) / speech.SR
        x = 0.2 * np.sin(2 * np.pi * 180 * t) * (np.sin(2 * np.pi * 1.1 * t) > -0.93)
        return x.astype(np.float32)


def talk(seconds: float, seed: int, crest: float) -> np.ndarray:
    """Speech-like sound: syllables with sharp starts, pauses, and now and then a hard consonant."""
    r, n = np.random.default_rng(seed), int(seconds * speech.SR)
    t, env, at = np.arange(n) / speech.SR, np.zeros(n), 0.1
    while at < seconds - 0.4:
        d = r.uniform(0.09, 0.22)
        i, k = int(at * speech.SR), int(d * speech.SR)
        env[i:i + k] = np.exp(-np.arange(k) / (k / 3)) * r.uniform(0.5, 1)
        at += d + (r.uniform(0.25, 0.6) if r.random() < 0.15 else 0.02)
    x = env * (np.sin(2 * np.pi * 140 * t) + 0.5 * np.sin(2 * np.pi * 420 * t) + 0.3 * r.normal(0, 1, n)) * 0.3
    for i in r.integers(speech.SR // 2, n - speech.SR // 2, int(seconds * 1.5)):
        x[i:i + 60] += crest * np.hanning(60) * r.choice([-1, 1])
    return x.astype(np.float32)


def fake_sun(path: Path) -> None:
    """A Sun with one dark region, in the file format of the real source."""
    n = 1280
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    d = np.hypot(x - 620, y - 650)
    a = np.where(d < 390, 60 + 25 * np.sin(x / 23) * np.cos(y / 31), 60 * np.exp(-(d - 390) / 60))
    a = np.where(np.hypot((x - 600) / 90, (y - 700) / 130) < 1, 6, a)
    cards = {"SIMPLE": "T", "BITPIX": "-32", "NAXIS": "2", "NAXIS1": str(n), "NAXIS2": str(n), "BSCALE": "1.0", "BZERO": "0.0", "CRPIX1": "621.0", "CRPIX2": "651.0", "CDELT1": "2.5", "CDELT2": "2.5", "RSUN": "975.0",
             "DIAM_SUN": "1950.0", "DATE-OBS": "'2026-12-21T12:00:27.000'", "SCI_OBJ": "'Fe_XII_195.1A_long_exposure'", "CMD_EXP": "1.0"}
    h = "".join(f"{k:<8}= {v:>20}".ljust(80) for k, v in cards.items()) + "END".ljust(80)
    body = a.astype(">f4").tobytes()
    path.write_bytes(h.ljust(-(-len(h) // 2880) * 2880).encode() + body + bytes(-len(body) % 2880))


def sweep(folder: Path) -> list[str]:
    """Every scene at its awkward moments, and no passage where the picture stands still."""
    bad, frames = [], 0
    small, how = skia.Surface(135, 240), skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)

    def shot(f, t):
        small.getCanvas().drawImageRect(f.frame(t).makeImageSnapshot(), skia.Rect.MakeWH(135, 240), how)  # frames are drawn at a quarter of their size
        return small.makeImageSnapshot().toarray()[..., :3].astype(np.float32)
    for p in sorted(folder.glob("*.plan.json")):
        plan = json.loads(p.read_text("utf-8"))
        for q in plan.get("plates", {}).values():
            if "fits" in q and not (folder / q["fits"]).exists():
                (folder / q["fits"]).parent.mkdir(parents=True, exist_ok=True)
                fake_sun(folder / q["fits"])
        _, tl = speech.narrate(plan, Hum())
        film = video.Film(plan, tl, video.make_plates(plan, folder / "plates", folder), 0.25)
        for b in tl["beats"]:
            for t in (b["t0"], b["t0"] + 1 / 30, b["t0"] + 0.12, b["t0"] + 0.3, b["t0"] + 0.46, b["t0"] + 0.8, b["t1"] - 1 / 30):
                try:
                    film.frame(t)
                    frames += 1
                except Exception as e:
                    bad.append(f"{p.stem} {b['id']} +{t - b['t0']:.2f}s: {e!r}")
        ts = np.arange(0.2, tl["duration"] - 0.1, 0.7)
        s = [shot(film, t) for t in ts]
        frames += len(s)
        for i in range(len(ts) - 2):
            if max(np.abs(s[i] - s[i + 1]).mean(), np.abs(s[i] - s[i + 2]).mean()) < 0.45:
                bad.append(f"{p.stem}: hardly any movement at {ts[i]:.1f}s")
        out: list[dict] = []
        qc.layout({"boxes": film.layout()}, tl, out)
        qc.script_language(tl, out)
        bad += [f"{p.stem}: {x['code']} {x['detail']}" for x in out if x["level"] == "critical"]
        c = video.cover(plan, tl, film.meta, folder / "c.jpg")
        out = []
        qc.cover(folder / "c.jpg", {"cover_layout": c}, plan["lang"], out)
        bad += [f"{p.stem} cover: {x['code']} {x['detail']}" for x in out if x["level"] == "critical"]
    if frames < 200:
        bad.append(f"Only {frames} frames were looked at.")
    return bad


def logic(folder: Path) -> list[str]:
    """The listener's comparison and the final volume step, without a model."""
    bad: list[str] = []
    ok = lambda name, was, want: None if want(was) else bad.append(f"{name}: {was}")
    far = lambda toks, heard, la: listen.compare(toks, heard, la)[0]
    en = [["The", "The"], ["Moon", "Moon"], ["is", "is"], ["221,700", "two hundred twenty-one thousand seven hundred"], ["miles", "miles"], ["away.", "away."]]
    ok("digits instead of words", far(en, "The Moon is 221,700 miles away.", "en"), lambda d: d == 0)
    ok("words instead of digits", far(en, "the moon is two hundred twenty one thousand seven hundred miles away", "en"), lambda d: d == 0)
    d, off = listen.compare(en, "The Moon is 221,700 smiles away.", "en")
    ok("one added letter", (round(d, 2), [x["meant"] for x in off]), lambda q: 0 < q[0] < 0.1 and len(q[1]) == 1)
    d, off = listen.compare(en, "The Sun is 91,400 miles away.", "en")
    ok("another subject and number", (round(d, 2), [x["meant"] for x in off]), lambda q: q[0] > 0.2 and q[1] == ["Moon", "221,700"])
    ok("nothing heard", far(en, "", "en"), lambda d: d == 1)
    ok("half of it missing", far(en, "The Moon is", "en"), lambda d: d > 0.5)
    ok("something else", far(en, "Buy my trading course now and follow me for more", "en"), lambda d: d > 0.6)
    ok("said twice", far(en, "The Moon is 221,700 miles away. The Moon is 221,700 miles away.", "en"), lambda d: d > 0.6)
    hi = [["पाँच", "पाँच"], ["में", "में"], ["से", "से"], ["स्तर", "स्तर"], ["एक,", "एक,"], ["सबसे", "सबसे"], ["हल्का।", "हल्का।"]]
    ok("Hindi spelling habits", far(hi, "पांच में से स्तर एक सबसे हल्का", "hi"), lambda d: d < 0.05)
    ok("Hindi cut in the middle", far(hi, "पांच में से", "hi"), lambda d: d > 0.38)
    ko = [["지구에서", "지구에서"], ["35만", "삼십오만"], ["km", "킬로미터"], ["떨어져", "떨어져"], ["있습니다.", "있습니다."]]
    ok("Korean digits", far(ko, "지구에서 35만 킬로미터 떨어져 있습니다", "ko"), lambda d: d == 0)
    ok("Korean opposite", far(ko, "지구에 부딪힙니다", "ko"), lambda d: d > 0.38)
    ja = [["月は", "月は"], ["近い。", "近い。"]]
    ok("Japanese", far(ja, "月は近い", "ja"), lambda d: d == 0)

    both = lambda x: np.repeat(np.asarray(x, np.float32)[:, None], 2, 1)
    for seconds, seed, crest in ((9, 1, 0.85), (13, 2, 0.5), (42, 3, 0.0)):  # sharp consonants, short and long
        t0, r = time.monotonic(), sound.master(both(talk(seconds, seed, crest)), folder / "a.wav", folder / "a.m4a")
        ok(f"final volume of {seconds} s with peaks of {crest}", (r["lufs"], r["true_peak"]), lambda q: abs(q[0] + 14) <= 0.3 and q[1] <= -1.2)
        ok(f"time for {seconds} s", time.monotonic() - t0, lambda s: s < 20)
    x = both(talk(13, 5, 0.5))
    speech.write_wav(folder / "a.wav", x)
    m = sound.loudness(folder / "a.wav")
    ok("our own meter agrees with the reference", (sound.level(sound.weight(x)), m["lufs"]), lambda q: abs(q[0] - q[1]) < 0.15)
    ok("so do the peaks", (20 * np.log10(sound.peaks(x).max()), m["true_peak"]), lambda q: abs(q[0] - q[1]) < 0.3)
    y = sound.limit(x, sound.peaks(x), 4.0, 0.5)
    ok("nothing above the ceiling, nothing cut flat", (np.abs(y).max(), qc.flat_tops(y[:, 0]), qc.flat_tops(np.clip(x[:, 0] * 4, -0.5, 0.5))), lambda q: q[0] <= 0.505 and q[1] < 2 < q[2])
    ok("silence ends", sound.master(np.zeros((speech.SR * 2, 2), np.float32), folder / "a.wav", folder / "a.m4a")["lufs"], lambda q: q < -60)
    was, was_limit, high, ceilings = sound.loudness, sound.limit, [-0.74, -0.95, -1.35], []
    sound.limit = lambda x, pk, gain, ceiling: ceilings.append(ceiling) or was_limit(x, pk, gain, ceiling)
    sound.loudness = lambda p: {**was(p), "true_peak": high[min(len(set(ceilings)), 3) - 1]}
    try:
        r = sound.master(both(talk(6, 4, 0.0)), folder / "a.wav", folder / "a.m4a")
    finally:
        sound.limit, sound.loudness = was_limit, was
    weighed, was = [], sound._weigh
    sound._weigh = lambda x: weighed.append(1) or was(x)
    try:
        sound.master(both(talk(6, 6, 0.0)), folder / "a.wav", folder / "a.m4a")
    finally:
        sound._weigh = was
    ok("the whole sound is weighed once, however long the search takes", len(weighed), lambda n: n == 1)
    ok("the encoder lifts a peak twice", (sorted(set(ceilings), reverse=True), r["true_peak"]), lambda q: len(q[0]) == 3 and ceilings == sorted(ceilings, reverse=True) and q[1] == -1.35)
    return bad


def real(folder: Path, models: Path) -> list[str]:
    """One short real film, then the same film with one planted defect at a time. Each defect has to be found; the clean film has to pass."""
    bad: list[str] = []
    good, ear = folder / "good", listen.Ear(models, 4)
    plan = json.loads((folder / "short.plan.json").read_text("utf-8"))
    for q in plan.get("plates", {}).values():
        if "fits" in q:
            (folder / q["fits"]).parent.mkdir(parents=True, exist_ok=True)
            fake_sun(folder / q["fits"])
    video.render(plan, good, models, folder / "cache", 4, folder)
    codes = lambda r: {x["code"] for x in r["findings"] if x["level"] in ("critical", "major")}
    r = qc.inspect(good, ear)
    if codes(r) != {"container.length"} or max(w["distance"] for w in r["heard"]) > 0.2:  # a clip of three passages is rightly called too short, and nothing else
        bad.append(f"The clean film was refused: {codes(r)} {[w['distance'] for w in r['heard']]}")
    tl = json.loads((good / "timeline.json").read_text())

    def spoil(name, want, change, hear=False):
        d = folder / name
        shutil.copytree(good, d)
        change(d)
        r = qc.inspect(d, ear if hear else None)
        got = codes(r) | ({"heard.far"} if hear and max(w["distance"] for w in r["heard"]) > 0.2 else set())
        if want not in got:
            bad.append(f"{name}: expected {want}, found {sorted(got)}")
    ff = lambda d, *a: subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(good / "video.mp4"), *a, str(d / "video.mp4")], check=True)
    spoil("clipped", "sound.clipping", lambda d: ff(d, "-c:v", "copy", "-af", "volume=14dB,alimiter=limit=1:level=false,volume=-6dB,asoftclip=type=hard:threshold=0.35,volume=6dB", "-c:a", "aac", "-b:a", "192k"))
    spoil("quiet", "sound.loudness", lambda d: ff(d, "-c:v", "copy", "-af", "volume=-9dB", "-c:a", "aac"))
    spoil("frozen", "picture.frozen", lambda d: ff(d, "-vf", "trim=0:2,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=60", "-t", f"{tl['duration']:.2f}", "-c:a", "copy", "-c:v", "libx264", "-preset", "ultrafast"))
    spoil("black", "picture.black", lambda d: ff(d, "-vf", "drawbox=t=fill:color=black:enable='between(t,1,2)'", "-c:a", "copy", "-c:v", "libx264", "-preset", "ultrafast"))
    spoil("cut", "sound.cut", lambda d: ff(d, "-t", f"{tl['spoken'][-1]['t1'] - 0.4:.2f}", "-c", "copy"))

    def pale(d):
        s = skia.Surface(1080, 1920)
        s.getCanvas().clear(0xFFF4F4F4)
        s.makeImageSnapshot().save(str(d / "cover.jpg"), skia.kJPEG, 90)
    spoil("pale cover", "cover.contrast", pale)

    def other_words(d):  # the captions promise something the voice does not say
        t = json.loads((d / "timeline.json").read_text())
        lie = "The forecast has been cancelled and nobody expects any storm at all this year."
        t["spoken"] = [{**s, "text": lie, "tokens": [[w, w] for w in lie.split()]} for s in t["spoken"]]
        (d / "timeline.json").write_text(json.dumps(t))
    spoil("other words", "heard.far", other_words, hear=True)

    def one_word(d):  # a single word that the voice does not say is named, even though the passage as a whole is clear
        t = json.loads((d / "timeline.json").read_text())
        k = next(i for i, w in enumerate(t["spoken"][0]["tokens"]) if len(w[1]) > 5)
        t["spoken"][0]["tokens"][k] = ["volcano", "volcano"]
        (d / "timeline.json").write_text(json.dumps(t))
        words.append(k)
    words: list[int] = []
    d = folder / "one word"
    shutil.copytree(good, d)
    one_word(d)
    if "volcano" not in {x["meant"] for w in qc.inspect(d, ear)["heard"] for x in w["differs"]}:
        bad.append("A single wrong word was not named.")
    return bad


if __name__ == "__main__":
    what, where = sys.argv[1], Path(sys.argv[2])
    found = sweep(where) if what == "sweep" else logic(where) if what == "logic" else real(where, Path(sys.argv[3]))
    print("\n".join(found) or "ok")
    raise SystemExit(1 if found else 0)
