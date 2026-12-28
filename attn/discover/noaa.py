"""Strict parsers for NOAA space weather bulletins. A layout we do not recognise is an error, never a guess."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from ..kernel.clock import HOUR
from ..kernel.errors import Permanent

BASE = "https://noaa-swpc-pds.s3.amazonaws.com/"
FILES = {"alerts": "products/alerts.json", "three_day": "text/3-day-forecast.txt", "geomag": "text/3-day-geomag-forecast.txt", "scales": "products/noaa-scales.json",
         "flares": "json/goes/primary/xray-flares-7-day.json", "kp": "json/planetary_k_index_1m.json"}
# The sunspot tables on the same server republish SILSO data under a non-commercial licence, so they are not read at all.
MON = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def _bad(what: str):
    return Permanent(f"NOAA changed the layout of its {what}. Nothing was read from it.", "source:noaa_swpc")


def _ms(y, mon, d, hhmm="0000") -> int:
    return int(datetime(int(y), MON[mon], int(d), int(hhmm[:2]), int(hhmm[2:4]), tzinfo=timezone.utc).timestamp() * 1000)


def _issued(text: str, what: str) -> int:
    m = re.search(r"^:Issued:\s*(\d{4}) (\w{3}) (\d{1,2}) (\d{4}) UTC", text, re.M)
    if not m:
        raise _bad(what)
    return _ms(*m.groups())


def _day(issued: int, mon: str, d: str) -> int:
    """'Dec 24' near an issue date, across New Year."""
    y = datetime.fromtimestamp(issued / 1000, timezone.utc).year
    c = [_ms(y + k, mon, d) for k in (-1, 0, 1)]
    return min(c, key=lambda t: abs(t - issued))


def three_day(body: bytes) -> dict:
    t = body.decode("utf-8", "replace")
    issued = _issued(t, "3-day forecast")
    head = re.search(r"^\s+((?:\w{3} \d{2}\s+){2}\w{3} \d{2})\s*$", t, re.M)
    rows = re.findall(r"^(\d{2})-(\d{2})UT\s+(.+)$", t, re.M)
    why = re.search(r"Rationale:\s*(.+?)\n\s*\n", t, re.S)
    if not head or len(rows) != 8 or not why:
        raise _bad("3-day forecast")
    days = [_day(issued, m, d) for m, d in re.findall(r"(\w{3}) (\d{2})", head[1])]
    kp = []
    for a, _, cells in rows:
        v = re.findall(r"(\d+\.\d+)(?:\s*\((G\d)\))?", cells)
        if len(v) != 3:
            raise _bad("3-day forecast")
        kp += [{"start": day + int(a) * HOUR, "end": day + (int(a) + 3) * HOUR, "kp": float(x), "g": g or ""} for day, (x, g) in zip(days, v)]
    kp.sort(key=lambda q: q["start"])
    rationale = re.sub(r"\s+", " ", why[1]).strip()
    return {"issued": issued, "days": days, "kp": kp, "rationale": rationale, "max_kp": max(q["kp"] for q in kp),
            "says_storm": False if re.search(r"\bNo G1\b[^.]*\bexpected\b", rationale) else True if re.search(r"\bG[1-5]\b[^.]*\b(expected|likely|possible|anticipated)\b", rationale) else None}


def geomag(body: bytes) -> dict:
    t = body.decode("utf-8", "replace")
    issued = _issued(t, "geomagnetic forecast")
    m = re.search(r"Probabilities (\d{1,2}) (\w{3})-(\d{1,2}) (\w{3})", t)
    rows = {k: re.search(rf"^{k}\s+(\d+)/(\d+)/(\d+)", t, re.M) for k in ("Active", "Minor storm", "Moderate storm", "Strong-Extreme storm")}
    if not m or not all(rows.values()):
        raise _bad("geomagnetic forecast")
    first = _day(issued, m[2], m[1])
    return {"issued": issued, "days": [{"day": first + i * 24 * HOUR, "active": int(rows["Active"][i + 1]), "minor": int(rows["Minor storm"][i + 1]),
                                        "moderate": int(rows["Moderate storm"][i + 1]), "strong": int(rows["Strong-Extreme storm"][i + 1])} for i in range(3)]}


def alerts(body: bytes) -> list[dict]:
    out = []
    for x in json.loads(body):
        m = x["message"]
        code, serial = re.search(r"Message Code:\s*(\w+)", m), re.search(r"Serial Number:\s*(\d+)", m)
        iss = re.search(r"Issue Time:\s*(\d{4}) (\w{3}) (\d{1,2}) (\d{4}) UTC", m)
        if not (code and serial and iss):
            raise _bad("alerts")
        issued = _ms(*iss.groups())
        a = {"code": code[1], "serial": int(serial[1]), "issued": issued, "text": m, "cancel": bool(re.search(r"^CANCEL", m, re.M))}
        w = re.search(r"Highest Storm Level Predicted by Day:\s*(.+)", m)
        if code[1].startswith("WATA") and w and not a["cancel"]:
            a["days"] = [{"day": _day(issued, mo, d), "level": int(g[1]) if (g := re.match(r"G(\d)", lv)) else 0}
                         for mo, d, lv in re.findall(r"(\w{3}) (\d{1,2}):\s+(None|G\d)", w[1])]
            cm = re.search(r"^Comment:\s*(.+)$", m, re.M)
            a["comment"] = cm[1].strip() if cm else ""
        out.append(a)
    return out


def watch(items: list[dict], now: int) -> dict | None:
    """The newest storm watch still in force: later watches replace earlier ones and cancellations end them."""
    cancelled, live = set(), None
    for a in sorted(items, key=lambda q: (q["issued"], q["serial"])):
        if a["cancel"] and (m := re.search(r"Cancel Serial Number:\s*(\d+)", a["text"])):
            cancelled.add(int(m[1]))
        elif a.get("days"):
            live = a
    if live is None or live["serial"] in cancelled or max(d["day"] for d in live["days"]) + 24 * HOUR <= now or not any(d["level"] for d in live["days"]):
        return None
    return live


def flares(body: bytes) -> list[dict]:
    f = lambda s: int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
    return [{"at": f(x["max_time"]), "class": x["max_class"]} for x in json.loads(body) if x.get("max_time") and x.get("max_class")]


def kp_minute(body: bytes) -> list[dict]:
    return [{"at": int(datetime.fromisoformat(x["time_tag"]).replace(tzinfo=timezone.utc).timestamp() * 1000), "kp": float(x["estimated_kp"])} for x in json.loads(body)]


def day_name(ms: int) -> str:
    return (datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(0)).strftime("%Y-%m-%d")
