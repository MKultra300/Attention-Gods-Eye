"""Claims in, script and media plan out. Nothing here can state a number that is not a claim."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ..kernel.clock import DAY
from ..kernel.errors import Invalid
from . import lang as L
from .facts import Fact, compose, plain, runs, used
from .text import AIVOICE, BRAND, COMPUTED, DRAWN, ENDS, HOW, NOSCALE, REAL, SOURCES, SUNPIC, T, TRUE_SIZE, WORDS

EARTH_RATIO = 0.00917                 # Earth's diameter / the Sun's
POLE = (80.87, -72.84)                # geomagnetic pole, IGRF-14, 2026.98
SPEED = {"en": 1.05, "ko": 1.08, "vi": 1.15, "ja": 1.08, "hi": 1.04}
PLACE = {"Northern Michigan": (46.55, -87.4, -300, 26), "Maine": (46.86, -68.0, -60, 24)}


def ring(glat: float, n: int = 181) -> list[list[float]]:
    """A line of equal geomagnetic latitude over North America."""
    out, th = [], math.radians(90 - glat)
    la0, lo0 = math.radians(POLE[0]), math.radians(POLE[1])
    for i in range(n):
        az = math.radians(110 + 140 * i / (n - 1))
        la = math.asin(math.sin(la0) * math.cos(th) + math.cos(la0) * math.sin(th) * math.cos(az))
        lo = lo0 + math.atan2(math.sin(az) * math.sin(th) * math.cos(la0), math.cos(th) - math.sin(la0) * math.sin(la))
        out.append([round(math.degrees(la), 2), round((math.degrees(lo) + 540) % 360 - 180, 2)])
    return sorted(out, key=lambda q: q[1])


class Src:
    """The claims of a story, found by the start of their key."""

    def __init__(self, claims: dict[str, dict], lang: str) -> None:
        self.all, self.lang = claims, lang

    def key(self, start: str) -> str:
        k = [k for k in self.all if k == start or k.startswith(start + ".")]
        if not k:
            raise KeyError(f"No claim {start}")
        return sorted(k)[-1]

    def v(self, start: str) -> dict:
        return self.all[self.key(start)]["value"]

    def fact(self, start: str, kind: str, value, zone: str | None = None) -> Fact:
        return Fact(self.key(start), kind, value, zone)


def W(key: str, lang: str):
    return WORDS[key][lang]


def short(ms: int, lang: str, zone=None) -> str:
    d = datetime.fromtimestamp(ms / 1000, zone or ZoneInfo(L.TZ[lang]))
    return {"en": f"{L.MONTHS['en'][d.month - 1][:3]} {d.day}", "ko": f"{d.month}월 {d.day}일", "vi": f"{d.day}/{d.month}", "ja": f"{d.month}月{d.day}日", "hi": f"{d.day} {L.MONTHS['hi'][d.month - 1]}"}[lang]


def axis(a: int, b: int, lang: str) -> str:
    x, y = (datetime.fromtimestamp(t / 1000, ZoneInfo(L.TZ[lang])) for t in (a, b))
    p, q = L.hour_axis(x, lang), L.hour_axis(y, lang)
    if lang == "en":
        return f"{p.split()[0]}–{q.split()[0]}\n{q.split()[1]}" if p.split()[1] == q.split()[1] else f"{p}–\n{q}"
    if lang == "hi":
        return f"{p}–\n{q}"
    return f"{p.rstrip('시時h')}–{q}"


def suns(s: Src) -> list[tuple[str, str]]:
    for k in ("sun.hole", "sun.visible"):
        try:
            return [(d, r) for d, r, _ in s.v(k)["images"]]
        except KeyError:
            continue
    return []


def full_of(s: Src, F: dict) -> dict:
    """Facts shared by every story that shows the closest full Moon."""
    m, c, la = s.v("moon.closest"), "moon.closest", s.lang
    F.update(year=s.fact(c, "year", m["year"]), km=s.fact(c, "km", m["km"]), farkm=s.fact(c, "km", m["far_km"]), farmonth=s.fact(c, "month", m["far_at"]), bigger=s.fact(c, "percent", m["bigger"]),
             brighter=s.fact(c, "percent", m["brighter"]), full=s.fact(c, "clock", m["at"]), fullday=s.fact(c, "day", m["at"]), moonday=s.fact(c, "weekday", m["at"]))
    if m["next_at"]:
        F["next"] = s.fact(c, "month", m["next_at"])
    try:
        r = "moon.rise." + L.CITIES[la][0]
        F.update(rise=s.fact(r, "clock", s.v(r)["at"]), riseday=s.fact(r, "day", s.v(r)["at"]))
    except KeyError:
        pass
    return F


def moon_beats(s: Src, F: dict, la: str) -> dict:
    m = s.v("moon.closest")
    far, near = (Fact("", "km", x).render(la)[0] for x in (m["far_km"], m["km"]))
    rises = []
    for city in L.CITIES[la]:
        try:
            rises.append({"left": L.CITY_NAME[la][city], "right": Fact("", "clock", s.v("moon.rise." + city)["at"], L.CITY[city][2]).render(la)[0], "hot": not rises})
        except KeyError:
            continue
    return {"compare": ({"kind": "compare", "ratio": m["ratio"], "left": W("far", la), "left_sub": far, "right": W("near", la), "right_sub": near, "figure": "+" + F["bigger"].render(la)[0]}, TRUE_SIZE[la], ["moon.closest"]),
            "rise": ({"kind": "rows", "rows": rises, "moon": True}, COMPUTED[la], ["moon.rise"]),
            "big": {"kind": "moon", "figure": near, "figure_sub": plain(W("closest", la), F, la)}}


# one function per story: (facts, beats in order, cover scene, plates, extra)
def storm(s: Src, la: str):
    w, win, hole, face = s.v("noaa.watch"), s.v("noaa.window"), s.v("sun.hole"), s.v("sun.facing")
    F = {"hole": s.fact("sun.hole", "num", hole["earths"]), "face": s.fact("sun.facing", "weekday", face["at"]), "level": s.fact("noaa.watch", "num", w["level"]), "levels": s.fact("noaa.watch", "num", w["levels"]),
         "arrive": s.fact("noaa.arrival", "day", w["day"] + DAY // 2, "UTC"), "window": s.fact("noaa.window", "span", [win["start"], win["end"]]), "night": s.fact("noaa.window", "night", win["start"]),
         "issued": s.fact("noaa.window", "stamp", win["issued"]), "odds": s.fact("noaa.odds", "percent", s.v("noaa.odds")["minor"]), "oddsissued": s.fact("noaa.odds", "stamp", s.v("noaa.odds")["issued"])}
    full_of(s, F)
    mb, pics = moon_beats(s, F, la), suns(s)[-3:]
    facing = next(i for i, (d, _) in enumerate(pics) if d == s.key("sun.facing")[11:])
    plate = f"s{facing}"
    sun = {"kind": "sun", "plate": plate, "earths": hole["earths"], "earths_at": 1.6, "earth_ratio": EARTH_RATIO, "earths_label": W("earths", la)}
    days = [int(datetime.fromisoformat(d).replace(hour=12, tzinfo=timezone.utc).timestamp() * 1000) for d, _ in pics]
    wd = lambda t: L.DAYS_SHORT[la][datetime.fromtimestamp(t / 1000, timezone.utc).weekday()]
    dates = [f"{wd(t)}, {short(t, la)}" if la in ("en", "vi", "hi") else f"{short(t, la)} ({wd(t)})" for t in days]
    top = math.ceil(max(q["kp"] for q in win["bars"])) + 1
    bars = {"kind": "bars", "max": top, "threshold": {"v": 5, "label": W("storm", la)},
            "bars": [{"label": axis(q["start"], q["end"], la), "v": q["kp"], **({"hot": True, "value": q["g"] or f"Kp {q['kp']:g}"} if q["start"] == win["start"] else {})} for q in win["bars"]]}
    n = len(pics)
    B = [("hole", sun, REAL[la], ["sun.hole"], "sun"),
         ("turn", {"kind": "sun_turn", "plates": [f"s{i}" for i in range(n)], "dates": dates, "facing": facing, "steps": [0, 0.12, 0.86] if n == 3 else [i / n for i in range(n)]}, REAL[la], ["sun.facing"], "aurora"),
         ("wind", {"kind": "wind", "plate": plate, "to": W("earth", la), "big": W("days3", la)}, NOSCALE[la], ["ref.hole_wind", "noaa.arrival"], "sun"),
         ("scale", {"kind": "scale", "levels": w["levels"], "value": w["level"], "prefix": "G", "names": W("levels", la), "tag": W("this", la)}, "", ["noaa.watch", "ref.gscale"], "aurora")]
    if la == "en":
        pins = [{"lat": PLACE[p][0], "lon": PLACE[p][1], "label": p, "at": 1.6 + 0.6 * i, "dx": PLACE[p][2], "dy": PLACE[p][3]} for i, p in enumerate(s.v("noaa.where")["places"])]
        k = round(s.v("noaa.odds")["minor"] / 10)
        B += [("window", bars, None, ["noaa.window"], "aurora"),
              ("where", {"kind": "globe", "plate": "na", "line": ring(s.v("noaa.where")["geomagnetic_latitude"]), "pins": pins}, None, ["noaa.where"], "aurora"),
              ("moon", {**mb["big"], "aurora": True, "drown_at": 1.6}, DRAWN[la], ["moon.closest", "ref.moonlight"], "sun"),
              ("tips", {"kind": "tips", "items": [{"icon": i, "text": x, "at": a} for i, x, a in zip(("roof", "north", "phone"), T["storm"]["en"]["tips"]["items"], (0.3, 2.4, 4.4))]}, DRAWN[la], ["ref.moonlight", "ref.camera"], "aurora"),
              ("odds", {"kind": "dots", "n": 10, "k": k, "figure": F["odds"].render(la)[0], "sub": W("minor", la)}, None, ["noaa.odds", "moon.closest"], "aurora")]
    else:
        B += [("noon", bars, None, ["noaa.window"], "sun"), ("moon", mb["big"], DRAWN[la], ["moon.closest"], "sun"), ("compare", *mb["compare"], "sun"), ("rise", *mb["rise"], "sun"),
              ("out", {"kind": "outro", "brand": BRAND, "sub": ENDS[la]}, "", ["moon.closest"], "sun")]
    cover = {"scene": {**sun, "earths_at": 0}, "t": 2.4}
    plates = {f"s{i}": {"kind": "sun", "record": r, "fits": f"sun-{d}.fits"} for i, (d, r) in enumerate(pics)}
    if la == "en":
        plates["na"] = {"kind": "map", "lat0": 52, "lon0": -84, "radius": 1330, "size": [1080, 1920], "centre": [540, 970], "highlight": ["United States of America"]}
    return F, B, cover, plates, "night"


def moon(s: Src, la: str):
    F = full_of(s, {})
    mb, m = moon_beats(s, F, la), s.v("moon.closest")
    B = [("open", mb["big"], COMPUTED[la], ["moon.closest"], "sun"), ("compare", *mb["compare"], "sun"),
         ("honest", {"kind": "moon", "r": 150, "y1": 860}, DRAWN[la], ["ref.hard_to_see"], "sun"),
         ("bright", {"kind": "figure", "figure": "+" + F["brighter"].render(la)[0], "sub": plain(T["moon"][la]["bright"]["k"], F, la), "back": "moon"}, COMPUTED[la], ["moon.closest", "ref.hard_to_see"], "sun"),
         ("rise", *mb["rise"], "sun"), ("next", {"kind": "outro", "brand": BRAND, "sub": ENDS[la]}, COMPUTED[la], ["moon.closest"], "sun")]
    return F, B, {"scene": {"kind": "compare", "ratio": m["ratio"], "left": "", "left_sub": "", "right": "", "right_sub": "", "y": 1130, "r": 300}, "t": 2.4}, {}, "wonder"


def sunrise(s: Src, la: str):
    cs = L.CITIES[la]
    late = {c: s.v("sun.latest." + c) for c in cs}
    a, sol, key = late[cs[0]], s.v("sun.solstice"), "sun.latest." + cs[0]
    z = L.CITY[cs[0]][2]
    F = {"solstice": s.fact("sun.solstice", "day", sol["at"]), "latest": s.fact(key, "day", a["at"], z), "latestmonth": s.fact(key, "month", a["at"], z), "earliest": s.fact(key, "day", a["earliest_set"], z),
         "drift": s.fact(key, "num", a["drift"]), "more": s.fact(key, "num", a["more"]), "latest3": s.fact("sun.latest." + cs[2], "day", late[cs[2]]["at"], L.CITY[cs[2]][2])}
    if la in ("ko", "ja"):
        F["latestmonth"] = s.fact(key, "word", {la: f"{datetime.fromtimestamp(a['at'] / 1000, ZoneInfo(z)).month}{'월' if la == 'ko' else '月'}"})
    elif la == "hi":
        F["latestmonth"] = s.fact(key, "word", {la: L.MONTHS["hi"][datetime.fromtimestamp(a["at"] / 1000, ZoneInfo(z)).month - 1]})
    cv = a["curve"]
    v = [q[1] for q in cv]
    ms = lambda d: int(datetime.fromisoformat(d).replace(hour=12, tzinfo=ZoneInfo(z)).timestamp() * 1000)
    hm = lambda x: Fact("", "clock", int(datetime.fromisoformat(cv[0][0]).replace(hour=int(x // 60), minute=int(x % 60), tzinfo=ZoneInfo(z)).timestamp() * 1000), z).render(la)[0]
    i = v.index(max(v))
    lab = ["" for _ in v]
    lab[2], lab[i], lab[-3] = short(ms(cv[2][0]), la), short(a["at"], la), short(ms(cv[-3][0]), la)
    X, row = T["sunrise"][la], lambda ms_, zone: short(ms_, la, ZoneInfo(zone))
    B = [("open", {"kind": "dawn"}, DRAWN[la], [key], "sun"),
         ("line", {"kind": "line", "values": v, "max": max(v) + 4, "min": min(v) - 6, "labels": lab, "marks": [[i, hm(max(v))]]}, COMPUTED[la], [key], "sun"),
         ("evening", {"kind": "rows", "rows": [{"left": X["evening"]["k1"], "right": row(a["earliest_set"], z), "hot": True}, {"left": X["evening"]["k2"], "right": row(sol["at"], z)}, {"left": X["evening"]["k3"], "right": row(a["at"], z)}]}, COMPUTED[la], [key, "sun.solstice"], "sun"),
         ("why", {"kind": "figure", "figure": f"+{a['drift']}", "sub": X["why"]["k"], "back": "sun"}, COMPUTED[la], [key], "sun"),
         ("rows", {"kind": "rows", "rows": [{"left": L.CITY_NAME[la][c], "right": row(late[c]["at"], L.CITY[c][2]), "hot": c == cs[2]} for c in cs]}, COMPUTED[la], ["sun.latest." + c for c in cs], "sun"),
         ("out", {"kind": "dawn", "late": True, "brand": BRAND, "sub": ENDS[la]}, DRAWN[la], [key], "sun")]
    return F, B, {"scene": {"kind": "dawn"}, "t": 2.4}, {}, "wonder"


def quiet_sun(s: Src, la: str):
    q, pics = s.v("noaa.flares"), suns(s)
    c = "noaa.flares"
    F = {"flares": s.fact(c, "num", q["n"]), "upto": s.fact(c, "day", q["upto"]), "maxclass": s.fact(c, "word", {la: q["max"]}), "ten": s.fact("ref.flare_scale", "num", 10), "ratio": s.fact(c, "num", q["ratio"])}
    X, top = T["quiet_sun"][la], max(n for _, n in q["days"])
    B = [("open", {"kind": "sun", "plate": "s0", "ring_at": 99}, REAL[la], [c], "sun"),
         ("bars", {"kind": "bars", "max": top + 1, "hot_color": "sun", "bars": [{"label": short(d, la, timezone.utc), "v": n, "value": str(n), "color": "sun"} for d, n in q["days"]]}, "NOAA GOES", [c], "sun"),
         ("scale", {"kind": "scale", "levels": 5, "value": 2, "prefix": "", "letters": ["A", "B", "C", "M", "X"], "names": ["", "", "", "", ""], "tag": W("week", la)}, "", ["ref.flare_scale", c], "aurora"),
         ("strong", {"kind": "figure", "figure": F["ratio"].render(la)[0], "sub": X["strong"]["k"], "back": "sun"}, "NOAA GOES", [c], "sun"),
         ("hole", {"kind": "sun", "plate": "s0"}, REAL[la], ["sun.visible"], "sun"),
         ("wind", {"kind": "wind", "plate": "s0", "to": W("earth", la), "big": W("days3", la)}, NOSCALE[la], ["ref.hole_wind", "ref.gscale"], "sun"),
         ("out", {"kind": "outro", "plate": "s0", "brand": BRAND, "sub": ENDS[la]}, REAL[la], ["ref.hole_wind"], "sun")]
    return F, B, {"scene": {"kind": "sun", "plate": "s0", "ring_at": 99}, "t": 2.4}, {"s0": {"kind": "sun", "record": pics[-1][1], "fits": f"sun-{pics[-1][0]}.fits"}}, "pulse"


def new_year(s: Src, la: str):
    k, v = "moon.new_year", s.v("moon.new_year")
    zone = {"vn": "Asia/Ho_Chi_Minh", "cn": "Asia/Shanghai", "kr": "Asia/Seoul"}
    F = {"year": s.fact(k, "year", v["year"]), **{q: s.fact(k, "day", v[q], zone[q]) for q in zone}, "hanoi": s.fact(k, "clock", v["at"], zone["vn"]), "beijing": s.fact(k, "clock", v["at"], zone["cn"]), "seoul": s.fact(k, "clock", v["at"], zone["kr"])}
    rel = lambda z: (lambda d: d.hour * 60 + d.minute - (1440 if d.hour > 12 else 0))(datetime.fromtimestamp(v["at"] / 1000, ZoneInfo(z)))
    marks = lambda hot: [{"name": W(n, la), "time": F[n].render(la)[0], "minutes": rel(zone[q]), "hot": n == hot} for n, q in (("hanoi", "vn"), ("beijing", "cn"), ("seoul", "kr"))]
    strip = lambda hot: {"kind": "midnight", "left": short(v["vn"], la, ZoneInfo(zone["vn"])), "right": short(v["kr"], la, ZoneInfo(zone["kr"])), "marks": marks(hot)}
    B = [("open", {"kind": "moon", "new": True, "y1": 860}, DRAWN[la], ["ref.new_year_" + str(v["year"])], "sun"),
         ("dates", {"kind": "rows", "rows": [{"left": W(q, la), "right": short(v[q], la, ZoneInfo(zone[q])), "hot": q == "kr"} for q in ("vn", "cn", "kr")]}, "", ["ref.new_year_" + str(v["year"]), k], "sun"),
         ("rule", {"kind": "moon", "new": True, "y0": 860, "y1": 860, "r": 230}, DRAWN[la], ["ref.month_rule"], "sun"),
         ("clocks", strip(""), COMPUTED[la], [k], "sun"), ("late", strip("seoul"), COMPUTED[la], [k, "ref.clocks"], "sun"),
         ("out", {"kind": "outro", "new": True, "brand": BRAND, "sub": ENDS[la]}, "", [k], "sun")]
    return F, B, {"scene": {"kind": "moon", "new": True, "y0": 1080, "y1": 1080, "r": 330}, "t": 2.4}, {}, "wonder"


MAKE = {"storm": storm, "moon": moon, "sunrise": sunrise, "quiet_sun": quiet_sun, "new_year": new_year}


def valid_edits(kind: str, la: str, ed: dict) -> None:
    """Refuse a change that would silently do nothing."""
    X, size = T[kind][la], {"title": 160, "cover": 80, "about": 1200, "h": 120, "s": 900, "n": 160, "k": 60}
    flat = [((k,), v) for k, v in ed.items() if k != "beats"] + [((b, k), v) for b, q in (ed.get("beats") or {}).items() for k, v in q.items()]
    for path, v in flat:
        known = path[0] in ("title", "cover", "about") if len(path) == 1 else isinstance(X.get(path[0]), dict) and path[1] in ("h", "s", "n", "k") and path[1] in X[path[0]]
        if not known:
            raise Invalid(f"This edition has no part called “{'.'.join(path)}”.")
        if not isinstance(v, str) or not v.strip():
            raise Invalid("A text cannot be empty.")
        if len(v) > size[path[-1]]:
            raise Invalid(f"This text is too long ({len(v)} of {size[path[-1]]} characters).")


def build(kind: str, la: str, claims: dict[str, dict], seed: int, voice: dict, edits: dict | None = None) -> dict:
    """{'plan', 'script', 'meta', 'claims', 'numbers'}. `edits` holds a person's changes: {"title": …, "beats": {"hole": {"s": …}}}."""
    s, X, ed = Src(claims, la), T[kind][la], edits or {}
    F, B, cover, plates, mood = MAKE[kind](s, la)
    beats, script, deps, numbers, texts = [], [], set(), [], []
    for bid, scene, note, on, accent in B:
        t = {**X[bid], **ed.get("beats", {}).get(bid, {})}
        note = plain(t["n"], F, la) if note is None or "n" in ed.get("beats", {}).get(bid, {}) else note
        sents = compose(t["s"], F, la)
        keys = sorted({s.key(k) for k in on} | {F[u].claim for u in used(t["h"] + t["s"] + t.get("n", "") + t.get("k", ""))})
        deps |= set(keys)
        beats.append({"id": bid, "headline": runs(t["h"], F, la, accent), "note": note, "accent": accent, "scene": scene, "say": [q["tokens"] for q in sents], **({"gap_s": 0.12} if la == "ja" else {})})
        numbers += [{"beat": bid, "sentence": i, **n} for i, q in enumerate(sents) for n in q["numbers"]]
        script.append({"id": bid, "scene": scene["kind"], "headline": t["h"], "say": t["s"], "note": note, "claims": keys})
        texts.append(" / ".join(" ".join(a for a, _ in q["tokens"]) for q in sents))
    f = lambda k: ed.get(k, X.get(k, ""))
    for k in ("title", "cover", "about"):
        deps |= {F[u].claim for u in used(f(k))}
    evid, seen = [], set()
    for k in sorted(deps):
        for e in claims[k].get("evidence", []):
            if e["url"] not in seen:
                seen.add(e["url"])
                evid.append({"origin": e["origin"], "url": e["url"]})
    real = any(p["kind"] == "sun" for p in plates.values())
    how = HOW[la] + (" " + SUNPIC[la] if real else "")
    tags = ["#" + t for t in X["tags"]]
    about = plain(f("about"), F, la)
    desc = f"{about}\n\n{SOURCES[la]}:\n" + "\n".join(f"• {e['origin']} – {e['url']}" for e in evid) + f"\n\n{how}\n\n{' '.join(tags)}"
    meta = {"title": plain(f("title"), F, la), "description": desc, "tags": X["tags"], "language": la, "cover": plain(f("cover"), F, la).replace("*", ""), "disclosures": {"ai_voice": True, "synthetic": False, "illustrated": True, "real_images": real, "text": how},
            "sources": evid, "made_for_kids": False, "category": "28"}
    plan = {"lang": la, "voice": {"sid": voice["sid"], "speed": SPEED[la], "steps": voice.get("steps", 10)}, "music": {"seed": seed, "mood": mood}, "mark": f"{BRAND} · {AIVOICE[la]}", "plates": plates,
            "cover": {**cover, "text": runs(f("cover"), F, la, "ice" if kind == "storm" else "sun")}, "beats": beats}
    return {"plan": plan, "script": {"kind": kind, "beats": script, "title": f("title"), "cover": f("cover"), "about": f("about"), "edits": ed, "read": texts}, "meta": meta, "claims": sorted(deps), "numbers": numbers}
