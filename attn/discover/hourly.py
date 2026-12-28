"""One hour of discovery. Safe to run twice: the same hour gives the same rows."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from ..data import records, rights, sources
from ..kernel import events
from ..kernel.clock import DAY, HOUR, iso, new_id
from ..kernel.db import J, ins
from ..kernel.errors import AttnError, NeedsDecision, Permanent, Transient
from . import noaa, rank, sky, topics

EXPECTED_FILES = 8  # the monitor publishes about eight files an hour; fewer than half means partial
MIN_FILES = 4


def fits(core, ws: str) -> dict:
    return {**rank.FIT, **(core.store.setting(ws, "fit", {})[0] or {})}


def _log(core, c, ws, src, slot, t0, state, expected=None, got=None, items=None, detail="") -> None:
    ins(c, "fetch", id=new_id("fe"), workspace_id=ws, source_id=src["id"], slot_at=slot, started_at=t0, finished_at=core.clock.now(), state=state, expected=expected, got=got, items=items, detail=detail[:300])


def news_hour(core, net, ws: str, src, hour: int, slot: int, how: str = "live") -> dict:
    """Download, count and store one hour. Only counts and one sample headline per topic are kept; article text is not."""
    t0 = core.clock.now()
    get = lambda n: net.get(src["url"] + n, sources.HOSTS[src["key"]], src["key"])
    err, bodies = "", []
    with ThreadPoolExecutor(12) as ex:
        for f in [ex.submit(get, n) for n in topics.file_names(hour)]:
            try:
                b = f.result()
                if b is not None:
                    bodies.append(b)
            except (Transient, Permanent) as e:
                err = e.message
    rows = []
    for b in bodies:
        try:
            rows += topics.parse(b)
        except (OSError, EOFError) as e:
            err = f"A file was damaged ({type(e).__name__})."
    if not bodies and err:
        raise Transient(err, f"source:{src['key']}")
    want = [topics.count(rows, lang) for lang in topics.LANGS]
    langs = {lang: {"articles": sum(1 for r in rows if r["lang"] == lang), "outlets": len({r["domain"] for r in rows if r["lang"] == lang})} for lang in topics.LANGS}
    state = "failed" if not rows else "ok" if len(bodies) >= MIN_FILES and not err else "partial"
    with core.store.tx() as c:
        c.execute("DELETE FROM topic_hour WHERE workspace_id=? AND source_id=? AND hour=?", (ws, src["id"], hour))
        for lang, ts in zip(topics.LANGS, want):
            for t in ts:
                c.execute("INSERT INTO topic_hour VALUES(?,?,?,?,?,?,?,?,?,?)", (ws, src["id"], hour, lang, t["key"], t["category"], t["articles"], t["domains"], t["first_at"],
                          J({k: t[k] for k in ("title", "url", "domain", "outlets", "headlines", "also", "open", "flagged")})))
        c.execute("INSERT INTO coverage_hour VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET state=excluded.state,got=excluded.got,items=excluded.items,langs=excluded.langs,how=excluded.how,at=excluded.at",
                  (ws, src["id"], hour, state, EXPECTED_FILES, len(bodies), len(rows), J(langs), how, core.clock.now()))
        _log(core, c, ws, src, slot, t0, state, EXPECTED_FILES, len(bodies), len(rows), err)
        sources.mark(c, core.clock.now(), ws, src["key"], state != "failed", err or f"{len(rows)} articles in {len(bodies)} files for {iso(hour)[:13]}h.")
        if rows:
            c.execute("UPDATE source SET last_event_at=MAX(COALESCE(last_event_at,0),?) WHERE id=?", (max(r["at"] for r in rows), src["id"]))
    return {"state": state, "files": len(bodies), "articles": len(rows), "error": err}


def bulletins(core, net, ws: str, src, slot: int) -> dict:
    """NOAA files, kept as sealed revisions. Returns what changed."""
    t0, changed, errs, got = core.clock.now(), [], [], {}
    for name, path in noaa.FILES.items():
        try:
            b = net.get(noaa.BASE + path, sources.HOSTS[src["key"]], src["key"], cap=8 << 20)
            if b is None:
                errs.append(f"{name} is missing")
                continue
            got[name] = b
        except (Transient, Permanent) as e:
            errs.append(e.message)
    if not got:
        raise Transient(errs[0] if errs else "No bulletin could be read.", f"source:{src['key']}")
    with core.store.tx() as c:
        for name, b in got.items():
            try:
                at = event_time(name, b)
            except (AttnError, ValueError, KeyError) as e:
                errs.append(getattr(e, "message", f"{name} could not be read."))
                continue
            rid, out = records.ingest(core, c, ws, src, name, at, b)
            if out in ("new", "corrected", "late"):
                changed.append({"name": name, "record": rid, "outcome": out})
        state = "ok" if not errs else "partial"
        _log(core, c, ws, src, slot, t0, state, len(noaa.FILES), len(got), len(changed), "; ".join(errs))
        sources.mark(c, core.clock.now(), ws, src["key"], bool(got), "; ".join(errs) or f"{len(got)} bulletins read, {len(changed)} changed.")
    return {"state": state, "changed": changed, "errors": errs}


def event_time(name: str, b: bytes) -> int:
    if name == "three_day":
        return noaa.three_day(b)["issued"]
    if name == "geomag":
        return noaa.geomag(b)["issued"]
    if name == "alerts":
        return max(a["issued"] for a in noaa.alerts(b))
    if name == "flares":
        return max([f["at"] for f in noaa.flares(b)] or [0])
    if name == "kp":
        return max(k["at"] for k in noaa.kp_minute(b))
    d = json.loads(b)["0"]
    return noaa._ms(d["DateStamp"][:4], "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(d["DateStamp"][5:7]) - 1], d["DateStamp"][8:], d["TimeStamp"].replace(":", "")[:4])


def latest(core, ws: str, source_key: str, name: str) -> tuple[str, bytes, int] | None:
    r = core.store.one("SELECT r.id,r.arrived_at FROM record r JOIN source s ON s.id=r.source_id WHERE s.workspace_id=? AND s.key=? AND r.external_id=? AND r.purged_at IS NULL AND r.superseded_by IS NULL ORDER BY r.revision DESC LIMIT 1", ws, source_key, name)
    return (r["id"], records.read(core, r["id"]), r["arrived_at"]) if r else None


def primary_events(core, ws: str, slot: int) -> dict[str, list[dict]]:
    """Signals from the sources themselves, before the news volume rises."""
    now, out = core.clock.now(), {"official": [], "sky": []}
    a = latest(core, ws, "noaa_swpc", "alerts")
    if a and (w := noaa.watch(noaa.alerts(a[1]), now)):
        top = max(w["days"], key=lambda d: d["level"])
        out["official"].append({"key": f"noaa.watch.{w['serial']}", "title": f"Geomagnetic storm watch: G{top['level']} for {noaa.day_name(top['day'])}", "at": top["day"], "expires": top["day"] + DAY, "category": "space",
                                "url": "https://www.swpc.noaa.gov/products/3-day-forecast", "story_kind": "storm", "weight": 1 + 0.25 * (top["level"] - 1), "open": ["where", "how likely", "what the Moon does"], "uncertainty": "medium",
                                "angle": "Give the odds and the best hours in the viewer's own time, and say plainly where it cannot be seen."})
    f = latest(core, ws, "noaa_swpc", "flares")
    if f:
        d = [x for x in noaa.flares(f[1]) if x["at"] > now - 7 * DAY]
        if len(d) >= 5 and all(x["class"][0] in "AB" for x in d):
            out["official"].append({"key": f"noaa.quiet.{noaa.day_name(now)}", "title": f"A quiet Sun: {len(d)} flares in 7 days, none above class B", "at": now, "expires": now + 3 * DAY, "category": "space",
                                    "url": "https://www.swpc.noaa.gov/products/goes-x-ray-flux", "story_kind": "quiet_sun", "weight": 0.6, "open": ["why", "what it changes"], "uncertainty": "low"})
    for e in sky.events(now):
        kind = {"moon": "moon", "sunrise": "sunrise", "lunar_new_year": "new_year"}.get(e["key"].split(".")[1])
        out["sky"].append({**e, "story_kind": kind, "url": "https://github.com/cosinekitty/astronomy", "weight": {"moon": 1.0, "sunrise": 0.7, "new_year": 0.6}.get(kind, 0.5), "open": ["when", "where"]})
    return out


def run(core, net, ws: str, slot: int, schedule_id: str | None = None, job=None) -> dict:
    """Everything for one hourly slot. One failing source never stops the others."""
    report, bad = {}, []
    srcs = {r["key"]: r for r in core.store.all("SELECT * FROM source WHERE workspace_id=? AND kind<>'clips'", ws)}  # clips have an hour of their own: attn/viral
    for key, s in srcs.items():
        ok, why = rights.check(core.store.c, core.clock.now(), ws, "source", key, "access")
        if not s["enabled"] or not ok or s["adapter"] == "none":
            report[key] = {"state": "blocked" if s["status"] == "blocked" or not ok else "off", "why": why or s["status_detail"]}
            continue
        try:
            if s["adapter"] == "gdelt":
                hour = topics.hour_of(slot) - HOUR
                prev = core.store.one("SELECT state,got,how FROM coverage_hour WHERE workspace_id=? AND source_id=? AND hour=?", ws, s["id"], hour - HOUR)
                if prev is not None and (prev["state"] != "ok" or prev["got"] < 6) and prev["how"] == "live":
                    try:
                        news_hour(core, net, ws, s, hour - HOUR, slot, "late")  # files that arrived after we looked
                    except Transient:
                        pass
                report[key] = news_hour(core, net, ws, s, hour, slot)
            elif s["adapter"] == "noaa":
                report[key] = bulletins(core, net, ws, s, slot)
            elif s["adapter"] == "sky":
                sky.events(core.clock.now())
                with core.store.tx() as c:
                    sources.mark(c, core.clock.now(), ws, key, True, "Computed by two programs that agree.")
                    _log(core, c, ws, s, slot, core.clock.now(), "ok", 1, 1, 1)
                report[key] = {"state": "ok"}
            else:
                report[key] = {"state": "daily"}
        except (Transient, Permanent, NeedsDecision) as e:
            bad.append((key, e))
            report[key] = {"state": "failed", "error": e.message}
            with core.store.tx() as c:
                _log(core, c, ws, s, slot, core.clock.now(), "failed", detail=e.message)
                sources.mark(c, core.clock.now(), ws, key, False, e.message)
    ev = primary_events(core, ws, slot)
    with core.store.tx() as c:
        if srcs["gdelt"]["enabled"]:
            report["ranked"] = {k: v["listed"] for k, v in rank.news(core, c, ws, srcs["gdelt"], slot, fits(core, ws)).items() if isinstance(v, dict)}
        rank.official(core, c, ws, "official", "NOAA", slot, ev["official"])
        rank.official(core, c, ws, "sky", "Sky calendar", slot, ev["sky"])
        states = [r["state"] for r in report.values() if isinstance(r, dict) and r.get("state") in ("ok", "partial", "failed")]
        state = "failed" if states and all(s == "failed" for s in states) else "ok" if all(s == "ok" for s in states) else "partial"
        if schedule_id:
            core.slots.finish(c, schedule_id, slot, state, report)
        events.emit(c, core.clock.now(), ws, "opportunities", str(slot), {"state": state})
    return {"state": state, "sources": report, "retry": [k for k, e in bad if isinstance(e, Transient)]}
