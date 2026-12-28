"""Turn stored records and sky computations into claims. One function per kind of story; each says what is missing instead of guessing."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..data import sources
from ..discover import noaa, sky
from ..discover.hourly import latest
from ..kernel.clock import DAY, HOUR
from . import claims as C
from . import lang as L

REF = json.loads((Path(__file__).parents[1] / "data" / "references.json").read_text("utf-8"))
NEW_YEAR_CITIES = {"hanoi": ("Asia/Ho_Chi_Minh", "vn"), "beijing": ("Asia/Shanghai", "cn"), "seoul": ("Asia/Seoul", "kr")}


class Missing(Exception):
    """A record this story needs is not here yet."""


class Gone(Missing):
    """The source took back what the story rests on. Claims whose key starts with `prefix` are no longer true."""

    def __init__(self, why: str, prefix: str) -> None:
        super().__init__(why)
        self.prefix = prefix


def _doc(core, ws, name, parse):
    r = latest(core, ws, "noaa_swpc", name)
    if r is None:
        raise Missing(f"NOAA bulletin “{name}” has not arrived yet.")
    s = sources.get(core.store.c, ws, "noaa_swpc")
    url = noaa.BASE + noaa.FILES[name]
    return parse(r[1]), lambda stance, value, locator="", note="", event_at=None: {
        "stance": stance, "value": value, "locator": locator, "note": note, "origin": f"NOAA SWPC, {name.replace('_', ' ')}", "url": url, "source_id": s["id"], "record_id": r[0], "retrieved_at": r[2], "event_at": event_at}


def _sky(value, what) -> list[dict]:
    a, b = sky.ENGINES.split(" and ")
    return [{"stance": "supports", "value": value, "origin": a, "url": "https://github.com/cosinekitty/astronomy", "locator": what, "method": "computed"},
            {"stance": "supports", "value": value, "origin": b, "url": "https://rhodesmill.org/pyephem/", "locator": what, "method": "computed"}]


def ref(core, c, ws, key):
    r = REF["claims"][key]
    at = int(datetime.fromisoformat(REF["checked"]).replace(tzinfo=timezone.utc).timestamp() * 1000)
    return C.put(core, c, ws, key, r["text"], "observation", {"says": r["evidence"][0]["says"]},
                 [{"stance": "supports", "value": e["says"], "origin": e["origin"], "url": e["url"], "locator": "summary of a search result, page not opened", "method": "secondhand", "retrieved_at": at} for e in r["evidence"]], at + REF["recheck_days"] * DAY)


def holes(core, ws, now, days=6) -> list[dict]:
    """Daily Sun images with their measurement, oldest first."""
    s, out = sources.get(core.store.c, ws, "noaa_goes"), []
    if not s:
        return out
    from ..data import records
    for r in core.store.all("SELECT * FROM record WHERE source_id=? AND external_id LIKE 'suvi195/%' AND external_id NOT LIKE '%#measure' AND superseded_by IS NULL AND purged_at IS NULL AND event_at>? ORDER BY event_at", s["id"], now - days * DAY):
        m = core.store.one("SELECT id FROM record WHERE source_id=? AND external_id=? AND superseded_by IS NULL AND purged_at IS NULL", s["id"], r["external_id"] + "#measure")
        if m:
            q = json.loads(records.read(core, m["id"]))
            if q.get("found") is not None:
                out.append({**q, "record": r["id"], "at": r["event_at"], "day": r["external_id"][8:18], "source": s["id"], "url": s["url"]})
    return out


def full_moon(core, c, ws, now) -> dict:
    y = datetime.fromtimestamp(now / 1000, timezone.utc).year
    a = sky.full_moons(int(datetime(y, 1, 1, tzinfo=timezone.utc).timestamp() * 1000), 50)
    year = [m for m in a if datetime.fromtimestamp(m["at"] / 1000, timezone.utc).year == y]
    near, far = min(year, key=lambda m: m["km"]), max(year, key=lambda m: m["km"])
    if min(year, key=lambda m: m["km2"])["at"] != near["at"] or max(year, key=lambda m: m["km2"])["at"] != far["at"]:
        raise Missing("The two sky programs do not agree on which full Moon is closest.")
    nxt = next((m for m in a if m["at"] > near["at"] and m["km"] < near["km"] and m["km2"] < near["km2"]), None)
    day = datetime.fromtimestamp(near["at"] / 1000, timezone.utc)
    v = {"at": near["at"], "km": near["km"], "year": y, "far_at": far["at"], "far_km": far["km"], "bigger": round((far["km"] / near["km"] - 1) * 100), "brighter": round(((far["km"] / near["km"]) ** 2 - 1) * 100),
         "next_at": nxt["at"] if nxt else None, "ratio": round(near["km"] / far["km"], 4)}
    return C.put(core, c, ws, f"moon.closest.{y}", f"The full Moon of {day:%d %b %Y} is the closest of {y}: {near['km']:,} km", "derived", v, _sky(v, "time and distance of every full Moon"), near["at"] + DAY)


def moonrise(core, c, ws, city, at) -> dict:
    """The moonrise nearest to the moment of the full Moon."""
    la, lo, z = L.CITY[city]
    d = datetime.fromtimestamp(at / 1000, ZoneInfo(z)).date()
    t = min((sky.rise_set("moon", la, lo, z, d + timedelta(days=k)) for k in (-1, 0, 1)), key=lambda x: abs(x - at))
    v = {"at": t, "city": city}
    return C.put(core, c, ws, f"moon.rise.{city}.{datetime.fromtimestamp(t / 1000, ZoneInfo(z)):%Y-%m-%d}", f"The Moon rises in {L.city_en(city)} at {datetime.fromtimestamp(t / 1000, ZoneInfo(z)):%H:%M} local time", "derived", v, _sky(v, "moonrise"), t + 8 * HOUR)


def storm(core, c, ws, now) -> dict:
    al, ea = _doc(core, ws, "alerts", noaa.alerts)
    td, et = _doc(core, ws, "three_day", noaa.three_day)
    gm, eg = _doc(core, ws, "geomag", noaa.geomag)
    w = noaa.watch(al, now)
    if not w:
        raise Gone("NOAA has no storm watch in force.", "noaa.watch.")
    top = max((d for d in w["days"]), key=lambda d: d["level"])
    day, tag = top["day"], noaa.day_name(top["day"])
    out, nice = [], datetime.fromtimestamp(day / 1000, timezone.utc).strftime("%-d %b")
    out.append(C.put(core, c, ws, f"noaa.watch.{tag}", f"NOAA has a level {top['level']} storm watch in force for {nice} (UTC)", "prediction", {"level": top["level"], "levels": 5, "day": day, "serial": w["serial"]},
                     [ea("supports", {"serial": w["serial"], "level": top["level"]}, f"serial {w['serial']}", event_at=w["issued"])], day + DAY))
    slots = [q for q in td["kp"] if day <= q["start"] < day + DAY]
    if not slots:
        raise Missing(f"The three-day forecast does not cover {nice} yet.")
    best = max(slots, key=lambda q: (q["kp"], -q["start"]))
    i = td["kp"].index(best)
    near = td["kp"][max(0, i - 2): max(0, i - 2) + 5]
    ev = [et("supports", {"kp": best["kp"], "g": best["g"]}, "Kp table", event_at=td["issued"])]
    if td["says_storm"] is False and best["kp"] >= 5:
        ev.append(et("contradicts", td["rationale"][:200], "Rationale", "the same bulletin’s text rules out a G1 storm.", td["issued"]))
    elif td["says_storm"]:
        ev.append(et("supports", td["rationale"][:200], "Rationale", event_at=td["issued"]))
    out.append(C.put(core, c, ws, f"noaa.window.{tag}", f"NOAA’s strongest forecast hours for {nice} are {datetime.fromtimestamp(best['start'] / 1000, timezone.utc):%H}–{datetime.fromtimestamp(best['end'] / 1000, timezone.utc):%H} UTC (Kp {best['kp']:g})", "prediction",
                     {"start": best["start"], "end": best["end"], "kp": best["kp"], "g": best["g"], "bars": near, "issued": td["issued"]}, ev, best["end"]))
    odds = next((d for d in gm["days"] if d["day"] == day), None)
    if not odds:
        raise Missing(f"The geomagnetic forecast does not cover {nice} yet.")
    out.append(C.put(core, c, ws, f"noaa.odds.{tag}", f"NOAA gives {nice} a {odds['minor']}% chance of a minor storm", "prediction", {"minor": odds["minor"], "issued": gm["issued"]}, [eg("supports", odds["minor"], "Minor storm row", event_at=gm["issued"])], day + DAY))
    out.append(C.put(core, c, ws, f"noaa.arrival.{tag}", f"NOAA expects fast wind from a coronal hole to arrive on {nice} (UTC)", "prediction", {"day": day}, [ea("supports", "coronal hole high speed stream", f"serial {w['serial']}, comment", event_at=w["issued"])], day + DAY))
    out.append(C.put(core, c, ws, f"noaa.where.{tag}", "NOAA expects the aurora poleward of 60° geomagnetic latitude, visible as far south as northern Michigan and Maine", "prediction",
                     {"geomagnetic_latitude": 60, "places": ["Northern Michigan", "Maine"]}, [ea("supports", "poleward of 60 degrees Geomagnetic Latitude; northern Michigan and Maine", f"serial {w['serial']}", event_at=w["issued"])], day + DAY))
    pics = [h for h in holes(core, ws, now) if h["found"]]
    face = min(pics, key=lambda h: abs(h["x"]), default=None)
    if not face or abs(face["x"]) > 0.25 or len(pics) < 2:
        raise Missing("Not enough Sun images yet to show when the hole faced Earth.")
    wide = 5 * round((face["low"] + face["high"]) / 2 / 5)
    img = lambda h, v: {"stance": "supports", "value": v, "origin": "NOAA GOES-19 SUVI", "url": h["url"], "locator": f"195 Å, {h['observed']}", "method": "measured by our program at five brightness limits", "source_id": h["source"], "record_id": h["record"], "event_at": h["at"]}
    out.append(C.put(core, c, ws, f"sun.hole.{face['day']}", f"The coronal hole was about {wide} Earths wide on {face['day']}", "derived", {"earths": wide, "low": face["low"], "high": face["high"], "at": face["at"], "images": [[h["day"], h["record"], h["x"]] for h in pics]},
                     [img(face, {"low": face["low"], "high": face["high"]})], day + 2 * DAY))
    out.append(C.put(core, c, ws, f"sun.facing.{face['day']}", f"The hole faced Earth on {face['day']}", "derived", {"at": face["at"], "x": face["x"]}, [img(h, {"x": h["x"]}) for h in pics], day + 2 * DAY))
    m = full_moon(core, c, ws, now)
    out.append(m)
    out += [moonrise(core, c, ws, city, m["value"]["at"]) for la in ("ko", "vi", "ja", "hi") for city in L.CITIES[la]]
    out += [ref(core, c, ws, k) for k in ("ref.moonlight", "ref.camera", "ref.gscale", "ref.hole_wind")]
    return {"title": f"A storm watch, a hole in the Sun and the closest full Moon ({nice})", "slug": f"storm-{tag}", "category": "space", "claims": out, "event_at": best["start"], "expires_at": best["end"],
            "angle": "The honest odds, and why the brightest Moon of the year is in the way", "needs_goes": True}


def moon(core, c, ws, now) -> dict:
    m = full_moon(core, c, ws, now)
    v = m["value"]
    if now > v["at"] + 16 * HOUR:
        raise Missing("The closest full Moon of the year has passed.")
    if not v["next_at"]:
        raise Missing("No closer full Moon found in the next years.")
    rises = [moonrise(core, c, ws, city, v["at"]) for la in L.CITIES for city in L.CITIES[la]]
    return {"title": f"The closest full Moon of {v['year']}", "slug": f"moon-{v['year']}", "category": "space", "claims": [m, *rises, ref(core, c, ws, "ref.hard_to_see")], "event_at": v["at"], "expires_at": v["at"] + 14 * HOUR,
            "angle": "What you can really see, and what you cannot"}


def sunrise(core, c, ws, now) -> dict:
    y = datetime.fromtimestamp(now / 1000, timezone.utc).year
    sol, out, late = sky.solstice(y), [], []
    if not sol - 5 * DAY <= now <= sol + 25 * DAY:
        raise Missing("This story only fits the weeks after the December solstice.")
    v = {"at": sol, "year": y}
    out.append(C.put(core, c, ws, f"sun.solstice.{y}", f"The December solstice of {y}", "derived", v, _sky(v, "solstice"), sol + 40 * DAY))
    for la, cs in L.CITIES.items():
        for city in cs:
            a, o, z = L.CITY[city]
            d0 = datetime(y, 12, 1).date()
            day, at = sky.latest_sunrise(a, o, z, d0, 75)
            noon = lambda d: (sky.second_of_day(sky.rise_set("sun", a, o, z, d), z) + sky.second_of_day(sky.rise_set("sun", a, o, z, d, True), z)) / 2
            v = {"at": at, "day": day.isoformat(), "city": city}
            if city == cs[0]:
                sets = [(sky.second_of_day(sky.rise_set("sun", a, o, z, d0 + timedelta(days=k - 20), True), z), k) for k in range(45)]
                e = d0 + timedelta(days=min(sets)[1] - 20)
                v["earliest_set"] = int(datetime(e.year, e.month, e.day, 12, tzinfo=ZoneInfo(z)).timestamp() * 1000)
                s = datetime.fromtimestamp(sol / 1000, ZoneInfo(z)).date()
                v["more"] = round((sky.second_of_day(at, z) - sky.second_of_day(sky.rise_set("sun", a, o, z, s), z)) / 60)
                v["drift"] = round((noon(s + timedelta(days=5)) - noon(s)) / 5)
                v["curve"] = [[(d0 + timedelta(days=k)).isoformat(), round(sky.second_of_day(sky.rise_set("sun", a, o, z, d0 + timedelta(days=k)), z) / 60, 2)] for k in range(0, 73, 4)]
            late.append(at)
            out.append(C.put(core, c, ws, f"sun.latest.{city}.{y}", f"The latest sunrise in {L.city_en(city)} is around {day:%d %b}", "derived", v, _sky(v, "daily sunrise and sunset"), at))
    return {"title": "Why mornings still get darker after the longest night", "slug": f"sunrise-{y}", "category": "space", "claims": out, "event_at": sol, "expires_at": min(late), "angle": "Evenings turn first; the clock and the Sun disagree"}


def quiet_sun(core, c, ws, now) -> dict:
    fl, ef = _doc(core, ws, "flares", noaa.flares)
    fl = [f for f in fl if f["at"] > now - 7 * DAY]
    if len(fl) < 5 or any(f["class"][0] not in "AB" for f in fl):
        raise Missing("The last seven days were not quiet.")
    flux = lambda k: {"A": 1e-8, "B": 1e-7}[k[0]] * float(k[1:])
    top, days = max(fl, key=lambda f: flux(f["class"])), {}
    last = max(f["at"] for f in fl)
    d1 = now // DAY * DAY
    for k in range(7):
        days[d1 - (6 - k) * DAY] = 0
    for f in fl:
        if f["at"] // DAY * DAY in days:
            days[f["at"] // DAY * DAY] += 1
    v = {"n": len(fl), "max": top["class"], "ratio": 5 * round(1e-4 / flux(top["class"]) / 5), "days": [[k, n] for k, n in days.items()], "upto": last}
    out = [C.put(core, c, ws, f"noaa.flares.{noaa.day_name(now)}", f"NOAA logged {len(fl)} flares in seven days; the strongest was {top['class']}", "observation", v, [ef("supports", {"n": len(fl), "max": top["class"]}, "7-day flare list", event_at=last)], now + 36 * HOUR),
           ref(core, c, ws, "ref.flare_scale"), ref(core, c, ws, "ref.hole_wind"), ref(core, c, ws, "ref.gscale")]
    pics = [h for h in holes(core, ws, now) if h["found"]]
    if not pics:
        raise Missing("No Sun image with a visible hole yet.")
    h = pics[-1]
    out.append(C.put(core, c, ws, f"sun.visible.{h['day']}", f"A coronal hole was visible on {h['day']}", "derived", {"at": h["at"], "images": [[h["day"], h["record"], h["x"]]]},
                     [{"stance": "supports", "value": {"x": h["x"], "low": h["low"], "high": h["high"]}, "origin": "NOAA GOES-19 SUVI", "url": h["url"], "locator": f"195 Å, {h['observed']}", "method": "measured by our program", "source_id": h["source"], "record_id": h["record"], "event_at": h["at"]}], now + 2 * DAY))
    return {"title": f"A quiet Sun: {len(fl)} weak flares in a week", "slug": f"quiet-{noaa.day_name(now)}", "category": "space", "claims": out, "event_at": last, "expires_at": now + 36 * HOUR, "angle": "Quiet is not the same as calm: the hole still blows", "needs_goes": True}


def new_year(core, c, ws, now) -> dict:
    y = datetime.fromtimestamp(now / 1000, timezone.utc).year + 1
    e = sky.lunar_new_year(y)
    d = {k: int(datetime.fromisoformat(e[k]).replace(hour=12, tzinfo=ZoneInfo(z)).timestamp() * 1000) for z, k in NEW_YEAR_CITIES.values()}
    if e["vn"] == e["kr"] or f"ref.new_year_{y}" not in REF["claims"]:
        raise Missing("The dates are the same this year, or official dates are not on file.")
    v = {"at": e["at"], "year": y, **d, "dates": {k: e[k] for k in ("vn", "cn", "kr")}}
    if now > min(d.values()):
        raise Missing("The new year has begun.")
    return {"title": f"Lunar New Year {y} falls on two different days", "slug": f"newyear-{y}", "category": "culture", "event_at": e["at"], "expires_at": min(d.values()) - 12 * HOUR, "angle": "One new Moon, midnight in between",
            "claims": [C.put(core, c, ws, f"moon.new_year.{y}", f"The new Moon of Lunar New Year {y} comes just before midnight in Beijing and just after midnight in Seoul", "derived", v, _sky(v, "time of the new Moon"), min(d.values())),
                       ref(core, c, ws, f"ref.new_year_{y}"), ref(core, c, ws, "ref.month_rule"), ref(core, c, ws, "ref.clocks")]}


KINDS = {"storm": storm, "moon": moon, "sunrise": sunrise, "quiet_sun": quiet_sun, "new_year": new_year}
