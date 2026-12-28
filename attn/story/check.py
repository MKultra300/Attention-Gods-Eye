"""Editorial checks. `script` reads the text before anything is rendered; `media` compares the finished file with what was meant."""
from __future__ import annotations

import difflib
import re
from functools import lru_cache

from ..data import quarantine
from . import lang as L
from .claims import usable
from .facts import MARK
from .numbers import ko_native, words
from .text import AIVOICE, T
from .write import MAKE, Src

VERSION = "attn.checks.v1"
# what every edition of a story must say, whatever the market
CORE = {"storm": ("sun.hole", "noaa.watch", "noaa.window", "moon.closest"), "moon": ("moon.closest", "ref.hard_to_see", "moon.rise"), "sunrise": ("sun.latest", "sun.solstice"), "quiet_sun": ("noaa.flares", "ref.flare_scale"),
        "new_year": ("moon.new_year", "ref.new_year", "ref.month_rule")}
NEGATIVE = {"storm": {"noon"}, "new_year": set(), "moon": {"honest"}, "sunrise": set(), "quiet_sun": {"out"}}  # beats whose point is a "no"


def add(f, code, level, detail, beat=None):
    f.append({"code": code, "level": level, "detail": detail, "at": beat})


@lru_cache(8)
def number_words(lang: str) -> tuple[str, ...]:
    w = {words(n, lang) for n in range(11, 101)} | {words(n * 100, lang) for n in range(2, 10)}
    if lang in ("en", "hi"):
        w |= {words(n, lang) for n in range(3, 11)}
    if lang == "ko":
        w |= {ko_native(n) for n in range(20, 100, 10)}
    return tuple(sorted((x for x in w if len(x) > 1), key=len, reverse=True))


def _written(text: str, lang: str) -> set[str]:
    t = " " + re.sub(r"[^\w\s]", " ", text.lower()) + " "
    glue = "" if lang in ("ko", "ja") else " "
    return {w for w in number_words(lang) if glue + w.lower() + glue in t}


def norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", re.sub(r"\{[^}]*\}", "#", s).lower())


def script(b: dict, claims: dict[str, dict], now: int, others: list[dict] = ()) -> list[dict]:
    """b: result of write.build. others: [{"title", "cover", "story"}] already released in this language."""
    f, s, la, kind = [], b["script"], b["meta"]["language"], b["script"]["kind"]
    base, src = T[kind][la], Src(claims, la)
    for k in b["claims"]:
        why = usable(claims[k], now)
        if why:
            add(f, "claim.unusable", "hold", why)
    fields = [(x["id"], q, x[q], base[x["id"]].get(w, "")) for x in s["beats"] for q, w in (("headline", "h"), ("say", "s"))] + [(None, k, s[k], base[k]) for k in ("title", "cover", "about")]
    for beat, name, text, was in fields:
        bare = MARK.sub("", text)
        if re.search(r"\d", bare.split("|")[0] if name != "say" else " ".join(w.split("|")[0] for w in bare.split())):
            add(f, "number.typed", "critical", f"A number is typed by hand in “{text[:80]}”. Insert the fact instead, so it stays linked to its source.", beat)
        new = _written(bare, la) - _written(MARK.sub("", was), la)
        if new and text != was:
            add(f, "number.typed", "critical", f"“{sorted(new)[0]}” is a number written by hand. Insert the fact instead.", beat)
        flags = quarantine.clean(text, 5000)[1]
        if flags:
            add(f, "text.unsafe", "critical", f"The text {' and '.join(flags)}: “{text[:80]}”.", beat)
    neg = NEGATIVE.get(kind, set())
    for x, read in zip(s["beats"], s["read"]):
        said = read + " " + x["headline"]
        if any(claims[k]["kind"] == "prediction" for k in x["claims"]) and not L.says(L.HEDGE[la], said, la):
            add(f, "meaning.certain", "critical", f"This part presents a forecast as a certainty: “{read[:90]}”.", x["id"])
        if x["id"] in neg and not L.says(L.NOT[la], said, la):
            add(f, "meaning.reversed", "critical", f"This part should say what will not happen, but no negative word is left: “{read[:90]}”.", x["id"])
    said = {k for x in s["beats"] for k in x["claims"]}
    for need in CORE[kind]:
        if not any(k.startswith(need) for k in said):
            add(f, "meaning.missing", "critical", f"This edition no longer says what the others say about “{need}”.")
    facts = MAKE[kind](src, la)[0]
    for where in ("title", "cover"):
        for m in MARK.finditer(s[where]):
            if m[1] in facts and facts[m[1]].claim not in said:
                add(f, "promise.unpaid", "critical", f"The {where} promises something the video never explains.")
    seen = set()
    for x in s["beats"]:
        for q in re.split(r"\s+/\s+", x["say"]):
            k = norm(q)
            if len(k) > 6 and k in seen:
                add(f, "repeat.sentence", "critical", f"The same sentence is said twice: “{q[:80]}”.", x["id"])
            seen.add(k)
    for o in others:
        for k in ("title", "cover"):
            a, c = norm(b["meta"][k]), norm(o[k])
            if a and difflib.SequenceMatcher(None, a, c).ratio() > 0.92:
                add(f, "repeat.release", "critical", f"The {k} is almost the same as an earlier release: “{o[k][:70]}”.")
    m = b["meta"]
    if len(m["title"]) > 100 or not m["title"].strip():
        add(f, "meta.title", "critical", f"The title has {len(m['title'])} characters. YouTube allows 100.")
    if len(m["description"].encode()) > 4900:
        add(f, "meta.description", "critical", "The description is longer than YouTube allows.")
    if re.search(r"[<>]", m["title"] + m["description"]):
        add(f, "meta.characters", "critical", "Titles and descriptions may not contain < or >.")
    if AIVOICE[la] not in b["plan"].get("mark", "") or not m["disclosures"].get("ai_voice") or m["disclosures"]["text"] not in m["description"]:
        add(f, "disclosure.missing", "critical", "The AI-voice disclosure is missing.")
    if m["disclosures"]["real_images"] and not any("NOAA" in e["origin"] for e in m["sources"]):
        add(f, "credit.missing", "critical", "The Sun images are not credited to NOAA.")
    return f


def values(text: str, lang: str) -> set[float]:
    """Every number written in a transcript, as numbers."""
    t = text.replace("，", ",")
    if lang == "vi":  # "mười bốn" (ten four) is fourteen, and a listener sometimes writes it as 10-4; nobody counts a range downwards
        t = re.sub(r"\b([1-9]0)-([1-9])\b(?!\d)", lambda m: str(int(m[1]) + int(m[2])), t)
    out = set()
    for m in re.finditer(r"(\d+)\s*[만万]\s*(?:(\d+)\s*([천千])?)?", t):
        out.add(int(m[1]) * 10000 + (int(m[2]) * (1000 if m[3] else 1) if m[2] else 0))
    t = re.sub(r"(\d+)\s*[만万]\s*(?:(\d+)\s*([천千])?)?", " ", t)
    t = re.sub(r"(?<=\d)\.(?=\d{3}\b)" if lang == "vi" else r"(?<=\d),(?=\d{2,3}\b)", "", t)
    for m in re.finditer(r"\d+(?:[.,]\d+)?", t):
        out.add(float(m[0].replace(",", ".")))
    return out


def media(qc: dict, b: dict) -> list[dict]:
    """Findings of the finished file: the technical ones, and whether an independent listener heard the numbers that were meant."""
    f, la = [dict(x) for x in qc["findings"]], b["meta"]["language"]
    if "heard" not in qc:
        add(f, "ear.missing", "major", "No independent listener has checked the voice.")
        return f
    by: dict[str, list] = {}
    for n in b["numbers"]:
        by.setdefault(n["beat"], []).append(n)
    used = set()
    for w in qc["heard"]:
        want = []
        for beat in w["beats"]:
            if beat in used and sum(beat in q["beats"] for q in qc["heard"]) == 1:
                continue
            want += by.get(beat, [])
            used.add(beat)
        got, flat = values(w["heard"], la), norm(w["heard"])
        meant_flat = norm(w["meant"])
        known = {float(x) for n in b["numbers"] for x in n["forms"] if re.fullmatch(r"\d+(\.\d+)?", x)} | values(w["meant"], la)
        extra = {x for x in got if x not in known and x > 2}
        for n in want:
            shown = norm(n["forms"][0])
            if shown and shown not in meant_flat and not any(norm(x) in meant_flat for x in n["forms"]):
                continue  # this number belongs to another window of the same beat
            nums = {float(x) for x in n["forms"] if re.fullmatch(r"\d+(\.\d+)?", x)}
            if nums & got or any(len(norm(x)) > 1 and norm(x) in flat for x in n["forms"]):
                continue
            if extra:
                add(f, "voice.number", "critical", f"The script says {n['forms'][0]}, but a listener hears {', '.join(f'{x:g}' for x in sorted(extra))}.", w["t0"])
            else:
                add(f, "voice.unclear", "major", f"A listener could not confirm the number {n['forms'][0]}.", w["t0"])
        if w["distance"] > 0.5:
            add(f, "voice.meaning", "critical", f"A listener hears something else: “{w['heard'][:80]}” instead of “{w['meant'][:80]}”.", w["t0"])
        elif w["distance"] > 0.28:
            add(f, "voice.unclear", "major", f"Hard to understand: “{w['heard'][:80]}” instead of “{w['meant'][:80]}”.", w["t0"])
        odd = [x for x in w.get("differs", ()) if x["off"] >= 0.5 and len(norm(x["meant"])) > 2]
        if odd:  # one wrong word can hide in a passage that is clear as a whole; spelling habits look the same, so a person decides
            add(f, "voice.words", "minor", "Listen here. Heard differently: " + ", ".join(f"“{x['heard'] or 'nothing'}” for “{x['meant']}”" for x in odd[:4]) + ".", w["t0"])
        if set(w["beats"]) & NEGATIVE.get(b["script"]["kind"], set()) and L.says(L.NOT[la], w["meant"], la) and not L.says(L.NOT[la], w["heard"], la):
            add(f, "voice.meaning", "critical", f"The script says “no” here, but a listener does not hear it: “{w['heard'][:80]}”.", w["t0"])
    return f


def verdict(findings: list[dict]) -> str:
    lv = {x["level"] for x in findings}
    return "hold" if "hold" in lv else "blocked" if "critical" in lv else "look" if "major" in lv else "clean"
