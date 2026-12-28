"""Ranks what is rising. Every number in the reason can be recomputed from stored hourly counts, and gaps are part of the answer."""
from __future__ import annotations

import json
import math
from collections import defaultdict

from ..data import rights
from ..kernel.clock import DAY, HOUR, new_id
from ..kernel.db import J
from ..story.lang import MARKET
from .topics import LANGS, momentum

WINDOWS = {"hour": 1, "day": 24, "week": 168, "month": 720, "year": 8760}
METHOD = "attn.rank.v2"
FIT = {"space": 1.0, "science": 0.8, "weather": 0.7, "culture": 0.5, "technology": 0.45, "sport": 0.2, "other": 0.2, "politics": 0.0, "harm": 0.0}
MIN_OUTLETS, TOP = 3, 10
ANGLE = {"space": "Say what a viewer can see, when and in which direction, from their own city.", "science": "Show the one measurement behind the headline.",
         "weather": "Show the official probability next to the headline.", "technology": "Test the claim on one everyday example.",
         "culture": "Explain the date or custom from its calculation.", "sport": "Needs a source outside the match reports.", "other": "Needs a primary source before it can become a story."}
EXPIRY = {"space": 36, "weather": 18, "science": 120, "technology": 72, "culture": 240, "sport": 24, "other": 48}


def score(now: float, base: float, outlets: int, fit: float) -> dict:
    m = max(-2.0, min(6.0, momentum(now, base)))
    reach = math.log2(1 + now)
    sat = min(1.0, now / max(1.0, 0.25 * outlets))
    return {"momentum": round(m, 3), "reach": round(reach, 3), "saturation": round(sat, 3), "fit": fit, "score": round(fit * max(0.0, 0.55 * m + 0.45 * reach) * (1 - 0.5 * sat), 4)}


def pool(c, ws: str, source_id: str, lang: str, slot: int, hours: int, fits: dict, base_hours: int | None = None) -> tuple[list[dict], dict]:
    """The eligible pool for one language and window, and how much of the window we actually saw."""
    start = slot - hours * HOUR
    base_hours = base_hours or max(24, min(hours * 7, 24 * 28))
    cov = {r["hour"]: r for r in c.execute("SELECT * FROM coverage_hour WHERE workspace_id=? AND source_id=? AND hour>=? AND hour<?", (ws, source_id, start - base_hours * HOUR, slot))}
    good = lambda r: r["state"] in ("ok", "partial")
    seen, before = sum(1 for h, r in cov.items() if h >= start and good(r)), sum(1 for h, r in cov.items() if h < start and good(r))
    outlets = max([json.loads(r["langs"]).get(lang, {}).get("outlets", 0) for h, r in cov.items() if h >= start and good(r)] or [0])
    agg = defaultdict(lambda: {"now": 0, "articles": 0, "base": 0, "first": None, "hours": 0, "best": None, "cat": None})
    for r in c.execute("SELECT * FROM topic_hour WHERE workspace_id=? AND source_id=? AND lang=? AND hour>=? AND hour<?", (ws, source_id, lang, start - base_hours * HOUR, slot)):
        a = agg[r["key"]]
        if r["hour"] >= start:
            a["now"] += r["domains"]
            a["articles"] += r["articles"]
            a["hours"] += 1
            if a["best"] is None or (r["domains"], r["hour"]) > a["best"][:2]:
                a["best"], a["cat"] = (r["domains"], r["hour"], r["sample"]), r["category"]
        else:
            a["base"] += r["domains"]
        a["first"] = r["first_at"] if a["first"] is None else min(a["first"], r["first_at"])
    rows, dropped = [], defaultdict(int)
    for k, a in agg.items():
        if a["best"] is None:
            continue
        s, fit = json.loads(a["best"][2]), fits.get(a["cat"], 0.0)
        if not s:
            dropped["removed"] += 1
        elif fit <= 0:
            dropped["not for this channel"] += 1
        elif s.get("flagged"):
            dropped["looks like planted instructions"] += 1
        elif a["best"][0] < MIN_OUTLETS or s.get("headlines", 2) < 2:
            dropped["too few independent headlines"] += 1
        else:
            now, base = a["now"] / max(1, seen), a["base"] / max(1, before)
            rows.append({"key": k, "category": a["cat"], "peak": s.pop("outlets", a["best"][0]), "outlets": a["now"], "articles": a["articles"], "rate": round(now, 3), "base": round(base, 3), "first_at": a["first"], **s,
                         **score(now, base, outlets, fit)})
    rows.sort(key=lambda q: (-q["score"], -q["rate"], q["key"]))
    return rows, {"hours_seen": seen, "hours_wanted": hours, "baseline_hours": before, "outlets": outlets, "dropped": dict(dropped), "eligible": len(rows)}


def pairs(title: str) -> set[str]:
    """Neighbouring letters of a headline without case, spaces and signs. The same story keeps most of them, in every script."""
    s = "".join(ch for ch in title.lower() if ch.isalnum())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def distinct(rows: list[dict], n: int = TOP) -> list[dict]:
    """Drop a topic that repeats one already listed under another word or in nearly the same headline."""
    out, used = [], []
    for r in rows:
        w, t = {r["key"], *r.get("also", [])}, pairs(r["title"])
        parts = {p for x in w for p in x.split() if len(p) > 3}
        if any(w & u or (parts and len(parts & pu) >= 0.6 * len(parts)) for u, pu, _ in used) or any(len(t & q) >= 0.7 * max(1, len(t | q)) for _, _, q in used[:40]):
            continue
        used.append((w, parts, t))
        out.append(r)
        if len(out) >= n:
            break
    return out


def reason(r: dict, cov: dict, window: str, slot: int) -> dict:
    age = (slot - r["first_at"]) / HOUR
    times = 2 ** r["momentum"]
    return {"momentum": f"{r['rate']:.1f} separate reports an hour now, {r['base']:.1f} before. About {times:.1f} times its usual level." if cov["baseline_hours"] >= 6 else
            f"{r['rate']:.1f} separate reports an hour. Only {cov['baseline_hours']} earlier hours are stored, so its usual level is not known yet.",
            "saturation": f"In its busiest hour {r['peak']} of the {cov['outlets']} outlets read in this language carried it.",
            "fit": f"{r['category']}: fit {r['fit']:.0%} for this channel.", "unanswered": r.get("open", []), "angle": ANGLE.get(r["category"], ANGLE["other"]),
            "uncertainty": "high" if cov["baseline_hours"] < 24 or r["outlets"] < 6 else "medium" if cov["hours_seen"] < cov["hours_wanted"] else "low",
            "why_people_care": "Not measured. Any motive is a guess until a test supports it.", "first_seen_hours_ago": round(age, 1), "evidence": "lead", "ready": "Lead only. A primary source must confirm it before production.",
            "sample": {"title": r["title"], "domain": r.get("domain", ""), "url": r.get("url", "")}, "numbers": {k: r[k] for k in ("rate", "base", "momentum", "reach", "saturation", "fit", "score", "outlets", "articles")}}


def write(c, now: int, ws: str, slot: int, window: str, platform: str, lang: str, items: list[dict]) -> None:
    c.execute("DELETE FROM opportunity WHERE workspace_id=? AND slot_at=? AND window=? AND platform=? AND lang=? AND state='open' AND story_id IS NULL", (ws, slot, window, platform, lang))
    for i, o in enumerate(items, 1):
        c.execute("INSERT INTO opportunity(id,workspace_id,slot_at,window,platform,category,lang,market,rank,key,title,score,why,coverage,event_at,expires_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                  "ON CONFLICT DO UPDATE SET rank=excluded.rank,score=excluded.score,why=excluded.why,coverage=excluded.coverage,title=excluded.title",
                  (new_id("oy"), ws, slot, window, platform, o["category"], lang, MARKET[lang], i, o["key"], o["title"], o["score"], J(o["why"]), J(o["coverage"]), o.get("event_at"), o.get("expires_at"), now))


def news(core, c, ws: str, src, slot: int, fits: dict, langs=LANGS, windows=tuple(WINDOWS)) -> dict:
    out, now = {}, core.clock.now()
    ok, why = rights.check(c, now, ws, "source", src["key"], "analysis")
    if not ok:
        return {"blocked": why}
    for w in windows:
        for lang in langs:
            rows, cov = pool(c, ws, src["id"], lang, slot, WINDOWS[w], fits)
            every = distinct(rows, 10 ** 6)
            top = every[:TOP]
            cover = {**cov, "eligible": len(every), "listed": len(top), "source": src["name"], "method": METHOD, "window": w, "measured_to": slot,
                     "gap": None if cov["hours_seen"] >= cov["hours_wanted"] else f"Only {cov['hours_seen']} of {cov['hours_wanted']} hours are stored.",
                     "note": "Counts news outlets this monitor reads. It is a sample, not the whole world."}
            write(c, now, ws, slot, w, src["platform"], lang, [{"key": r["key"], "title": r["title"], "category": r["category"], "score": r["score"], "why": reason(r, cov, w, slot), "coverage": cover,
                                                                "event_at": r["first_at"], "expires_at": slot + EXPIRY.get(r["category"], 48) * HOUR} for r in top])
            out[f"{w}/{lang}"] = {**cover}
    return out


def official(core, c, ws: str, platform: str, source_name: str, slot: int, events: list[dict], langs=LANGS) -> int:
    """Primary-source events. They are ranked by how soon and how well documented they are, not by how loud they are."""
    now, n = core.clock.now(), 0
    for lang in langs:
        items = []
        for e in events:
            if e["expires"] <= now:
                continue
            days = max(0.0, (e["at"] - now) / DAY)
            s = round(FIT.get(e["category"], 0.2) * (3.2 / (1 + 0.25 * days)) * e.get("weight", 1.0), 4)
            cov = {"source": source_name, "method": METHOD, "window": "event", "measured_to": slot, "hours_seen": 1, "hours_wanted": 1, "gap": None, "note": "Read from the primary source itself."}
            why = {"momentum": "An official or computed event. It is listed before the news volume rises.", "saturation": e.get("saturation", "Not measured for this event."), "fit": f"{e['category']}: fit {FIT.get(e['category'], .2):.0%} for this channel.",
                   "unanswered": e.get("open", ["when", "where", "how likely"]), "angle": e.get("angle", ANGLE.get(e["category"], "")), "uncertainty": e.get("uncertainty", "low"), "why_people_care": "Not measured. Any motive is a guess until a test supports it.",
                   "evidence": "primary", "ready": e.get("ready", "Yes. A primary source is connected."), "story_kind": e.get("story_kind"), "sample": {"title": e["title"], "domain": source_name, "url": e.get("url", "")}, "numbers": {"days_until": round(days, 2), "score": s}}
            items.append({"key": e["key"], "title": e["title"], "category": e["category"], "score": s, "why": why, "coverage": cov, "event_at": e["at"], "expires_at": e["expires"]})
        items.sort(key=lambda q: (-q["score"], q["key"]))
        for w in WINDOWS:
            if w == "hour" or any(True for _ in items):
                write(c, now, ws, slot, w, platform, lang, items[:TOP])
        n = len(items[:TOP])
    return n
