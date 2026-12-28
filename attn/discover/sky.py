"""Sky events computed here, twice, by two unrelated programs. If they disagree, the event is not used."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import astronomy as A
import ephem

from ..kernel.clock import DAY
from ..kernel.errors import NeedsDecision

AU = 149_597_870.7
ENGINES = f"Astronomy Engine {getattr(A, '__version__', '2.1')} and PyEphem {ephem.__version__}"


def _t(ms: int) -> A.Time:
    d = datetime.fromtimestamp(ms / 1000, timezone.utc)
    return A.Time.Make(d.year, d.month, d.day, d.hour, d.minute, d.second + d.microsecond / 1e6)


def _ms(d: datetime) -> int:
    return int(d.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _agree(what: str, a: float, b: float, tol: float) -> None:
    if abs(a - b) > tol:
        raise NeedsDecision(f"Two sky programs disagree about {what}: {a} and {b}.", "source:sky")


@lru_cache(64)
def full_moons(start_ms: int, count: int = 14) -> tuple[dict, ...]:
    out, t = [], _t(start_ms)
    for _ in range(count):
        f = A.SearchMoonPhase(180, t, 40)
        v = A.GeoMoon(f)
        km, at = math.sqrt(v.x ** 2 + v.y ** 2 + v.z ** 2) * AU, _ms(f.Utc())
        e = ephem.next_full_moon(ephem.Date(t.Utc()))
        _agree("the time of a full Moon (s)", at / 1000, _ms(e.datetime()) / 1000, 120)
        km2 = ephem.Moon(e).earth_distance * AU
        _agree("the distance of a full Moon (km)", km, km2, 60)
        out.append({"at": at, "km": round(km), "km2": round(km2)})
        t = f.AddDays(5)
    return tuple(out)


def new_moon(after_ms: int) -> int:
    f = A.SearchMoonPhase(0, _t(after_ms), 40)
    e = ephem.next_new_moon(ephem.Date(_t(after_ms).Utc()))
    _agree("the time of a new Moon (s)", _ms(f.Utc()) / 1000, _ms(e.datetime()) / 1000, 120)
    return _ms(f.Utc())


def solstice(year: int) -> int:
    t = _ms(A.Seasons(year).dec_solstice.Utc())
    _agree("the solstice (s)", t / 1000, _ms(ephem.next_winter_solstice(f"{year}/11/1").datetime()) / 1000, 180)
    return t


@lru_cache(4096)
def rise_set(body: str, lat: float, lon: float, zone: str, day: date, setting: bool = False) -> int:
    """First rise or set after local midnight of the given day, checked by both programs to 90 seconds."""
    tz = ZoneInfo(zone)
    s = datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(timezone.utc)
    r = A.SearchRiseSet(A.Body.Moon if body == "moon" else A.Body.Sun, A.Observer(lat, lon, 0), A.Direction.Set if setting else A.Direction.Rise, _t(int(s.timestamp() * 1000)), 1.2)
    o = ephem.Observer()
    o.lat, o.lon, o.horizon, o.pressure, o.date = str(lat), str(lon), "-0:34", 0, s.replace(tzinfo=None)
    b = ephem.Moon() if body == "moon" else ephem.Sun()
    e = o.next_setting(b) if setting else o.next_rising(b)
    _agree(f"{body}rise (s)", _ms(r.Utc()) / 1000, _ms(e.datetime()) / 1000, 90)
    return _ms(r.Utc())


def second_of_day(ms: int, zone: str) -> int:
    d = datetime.fromtimestamp(ms / 1000, ZoneInfo(zone))
    return d.hour * 3600 + d.minute * 60 + d.second


def latest_sunrise(lat: float, lon: float, zone: str, first: date, days: int = 75) -> tuple[date, int]:
    rows = [(second_of_day(rise_set("sun", lat, lon, zone, first + timedelta(k)), zone), first + timedelta(k)) for k in range(days)]
    s, d = max(rows)
    return d, rise_set("sun", lat, lon, zone, d)


def events(now: int, horizon_days: int = 60) -> list[dict]:
    """What the sky does next, with when it stops being news."""
    out, end = [], now + horizon_days * DAY
    y = datetime.fromtimestamp(now / 1000, timezone.utc).year
    year = [f for f in full_moons(_ms(datetime(y, 1, 1)), 14) if datetime.fromtimestamp(f["at"] / 1000, timezone.utc).year == y]
    near, far = min(year, key=lambda f: f["km"]), max(year, key=lambda f: f["km"])
    if now - DAY < near["at"] < end:
        out.append({"key": f"sky.moon.closest.{y}", "title": f"Closest full Moon of {y}", "at": near["at"], "expires": near["at"] + int(1.5 * DAY), "category": "space",
                    "facts": {"km": near["km"], "farthest_km": far["km"], "farthest_at": far["at"]}})
    s = solstice(y)
    if now - 30 * DAY < s < end:
        out.append({"key": f"sky.sunrise.latest.{y}", "title": "Mornings keep getting darker after the solstice", "at": s, "expires": s + 28 * DAY, "category": "space", "facts": {"solstice": s}})
    lny = lunar_new_year(y + 1 if now > _ms(datetime(y, 3, 1)) else y)
    if now < lny["at"] and lny["at"] - now < 75 * DAY and lny["differs"]:
        out.append({"key": f"sky.lunar_new_year.{lny['year']}", "title": f"Lunar New Year {lny['year']} falls on two dates", "at": lny["at"], "expires": lny["at"] + DAY, "category": "culture", "facts": lny})
    return out


def lunar_new_year(year: int) -> dict:
    """New Moon that starts the first month, dated on the calendars of Vietnam (UTC+7), China (UTC+8) and Korea (UTC+9)."""
    t = new_moon(_ms(datetime(year, 1, 20)))
    if datetime.fromtimestamp(t / 1000, timezone.utc) < datetime(year, 1, 20, 12, tzinfo=timezone.utc):
        t = new_moon(t + 5 * DAY)
    d = {k: datetime.fromtimestamp(t / 1000, timezone(timedelta(hours=h))) for k, h in (("vn", 7), ("cn", 8), ("kr", 9))}
    return {"year": year, "at": t, **{k: v.date().isoformat() for k, v in d.items()}, **{f"{k}_local": v.strftime("%H:%M") for k, v in d.items()},
            "differs": len({v.date() for v in d.values()}) > 1}
