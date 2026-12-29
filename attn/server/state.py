"""One picture of the factory for every screen. The 2D workspace, the 3D view and Home read the same answer, so they cannot disagree.

Every number carries the ids it was counted from."""
from __future__ import annotations

import json
import zlib

from .. import clips, parts
from ..change.features import Features
from ..data import sources
from ..deliver import accounts, desk
from ..kernel import backup, events
from ..kernel.authority import ROLES
from ..kernel.clock import DAY, HOUR, MINUTE
from ..kernel.errors import NotFound
from ..story.lang import MARKET
from ..viral import board, costs, lines as sends

EVERY, KEEP = 10 * MINUTE, 7 * DAY
SAME = 7 * DAY  # two events of one kind that lie further apart are two events
WHERE = {"noaa_swpc": {"lat": 40.0, "lon": -105.3, "place": "Boulder, Colorado", "kind": "station"}, "noaa_goes": {"lat": 0.0, "lon": -75.2, "place": "GOES-19, 35,786 km above the equator", "kind": "satellite"},
         "gdelt": {"lat": None, "lon": None, "place": "News sites worldwide", "kind": "network"}, "sky": {"lat": None, "lon": None, "place": "Calculated on this computer", "kind": "local"}}


def workers(core) -> list[dict]:
    now, out = core.clock.now(), []
    for r in core.store.all("SELECT * FROM heartbeat ORDER BY name"):
        late = now - r["at"] > max(4 * r["every_ms"], 60_000)
        out.append({"name": r["name"], "kind": r["kind"], "at": r["at"], "ok": not late, "detail": json.loads(r["detail"])})
    return out


def editions(c, ws: str, story_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    titles: dict = {}
    for i in range(0, len(story_ids), 200):
        part = story_ids[i:i + 200]
        for e in c.execute(f"SELECT * FROM edition WHERE workspace_id=? AND story_id IN({','.join('?' * len(part))}) ORDER BY revision", (ws, *part)):
            q, m = json.loads(e["qc"]), json.loads(e["meta"])
            crit = [x["detail"] for x in q.get("findings", []) if x["level"] in ("critical", "hold")]
            v = json.loads(e["voice"]).get("asset")
            if v not in titles:
                titles[v] = (c.execute("SELECT title FROM asset WHERE workspace_id=? AND key=?", (ws, v)).fetchone() or [v])[0]
            old = out.setdefault(e["story_id"], {}).get(e["lang"])
            out[e["story_id"]][e["lang"]] = {
                "was": [*old["was"], old["id"]][-6:] if old else [], "id": e["id"], "story": e["story_id"], "lang": e["lang"], "market": MARKET.get(e["lang"], "*"), "state": e["state"], "why": e["hold_reason"] or "", "revision": e["revision"], "version": e["version"], "digest": e["digest"],
                "title": m.get("title", ""), "voice": v, "voice_title": titles[v], "verdict": q.get("verdict"), "problems": crit[:3], "duration_ms": e["duration_ms"], "made_ms": e["render_ms"], "updated_at": e["updated_at"],
                "reviewed": bool(e["digest"] and c.execute("SELECT 1 FROM review WHERE edition_id=? AND digest=? AND reviewer_kind='human' AND verdict='pass'", (e["id"], e["digest"])).fetchone())}
    return out


def ops_of(c, ws: str, since: int) -> list[dict]:
    q = c.execute("SELECT o.*,e.lang,e.story_id,e.meta,a.label,a.environment,a.adapter,a.platform FROM op o JOIN edition e ON e.id=o.edition_id JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND (o.updated_at>? OR o.state IN('planned','held','ready','dispatching','unknown','uploaded','processing','scheduled')) ORDER BY o.publish_at DESC LIMIT 400", (ws, since))
    return [{"id": o["id"], "kind": o["kind"], "edition": o["edition_id"], "story": o["story_id"], "lang": o["lang"], "account": o["account_id"], "to": o["label"], "environment": o["environment"], "adapter": o["adapter"], "platform": o["platform"], "state": o["state"], "visibility": o["visibility"],
             "publish_at": o["publish_at"], "why": o["hold_reason"] or "", "title": json.loads(o["meta"]).get("title", ""), "post": o["provider_ref"], "confirmed_at": o["confirmed_at"], "updated_at": o["updated_at"]} for o in q]


def opportunities(c, ws: str, window: str = "day", limit: int = 10, **f) -> dict:
    """The newest ranked hour for this window, up to ten per platform, category, language and market as asked."""
    slot = c.execute("SELECT MAX(slot_at) FROM opportunity WHERE workspace_id=? AND window=?", (ws, window)).fetchone()[0]
    if f.get("slot"):
        slot = f["slot"]
    if slot is None:
        return {"slot": None, "window": window, "items": []}
    where, args = "", []
    for k in ("platform", "category", "lang", "market"):
        if f.get(k) and f[k] != "*":
            where += f" AND {k}=?"
            args.append(f[k])
    rows = c.execute(f"SELECT * FROM opportunity WHERE workspace_id=? AND slot_at=? AND window=?{where} ORDER BY score DESC,key", (ws, slot, window, *args)).fetchall()
    items, seen = [], set()
    for r in rows:
        if r["key"] in seen or len(items) >= limit:
            continue
        seen.add(r["key"])
        items.append({**{k: r[k] for k in ("id", "platform", "category", "lang", "market", "key", "title", "score", "event_at", "expires_at", "state")}, "rank": len(items) + 1, "why": json.loads(r["why"]), "coverage": json.loads(r["coverage"])})
    _made(c, ws, items)
    return {"slot": slot, "window": window, "items": items, "eligible": len({r["key"] for r in rows})}


def _made(c, ws: str, items: list[dict]) -> None:
    """The story made of a rising topic: of the same kind, about the same event, and still open."""
    kinds = sorted({k for x in items if (k := x["why"].get("story_kind"))})
    rows = c.execute(f"SELECT id,kind,title,state,event_at FROM story WHERE workspace_id=? AND kind IN({','.join('?' * len(kinds))}) AND state IN('draft','verified','held') ORDER BY created_at DESC", (ws, *kinds)).fetchall() if kinds else []
    for x in items:
        x["story"] = next(({k: s[k] for k in ("id", "title", "state")} for s in rows if s["kind"] == x["why"].get("story_kind") and abs((s["event_at"] or 0) - (x["event_at"] or 0)) <= SAME), None)


def money_now(core, c, ws: str) -> dict:
    """What may be spent this month. Every month has a budget of its own, so what earlier ones cost does not count here."""
    return {"budgets": [costs.month(core, c, ws)]}


def build(core, ws: str, who: dict | None) -> dict:
    """Read inside one transaction, so the picture and its place in the change feed belong together."""
    c, now = core.store.c, core.clock.now()
    c.execute("BEGIN")
    try:
        w = c.execute("SELECT * FROM workspace WHERE id=?", (ws,)).fetchone()
        if w is None:
            raise NotFound("No such workspace.")
        acc, own = accounts.listing(c, ws), accounts.lines(c, ws)
        st = [dict(r) for r in c.execute("SELECT * FROM story WHERE workspace_id=? AND kind<>'clip' AND (updated_at>? OR state IN('verified','held')) ORDER BY COALESCE(event_at,updated_at) DESC LIMIT 80", (ws, now - 14 * DAY))]
        eds = editions(c, ws, [s["id"] for s in st])
        from_: dict[str, list] = {}
        for r in c.execute("SELECT DISTINCT k.story_id,s.key FROM story_claim k JOIN evidence e ON e.claim_id=k.claim_id JOIN source s ON s.id=e.source_id WHERE s.workspace_id=? ORDER BY s.key", (ws,)):
            from_.setdefault(r["story_id"], []).append(r["key"])
        films, made = clips.in_short(c, ws)
        ops = ops_of(c, ws, now - 14 * DAY)
        src = []
        for s in c.execute("SELECT * FROM source WHERE workspace_id=? ORDER BY name", (ws,)):
            h, why = sources.health(s, now)
            src.append({"key": s["key"], "name": s["name"], "kind": s["kind"], "health": h, "why": why, "last_ok_at": s["last_ok_at"], "last_event_at": s["last_event_at"], "enabled": bool(s["enabled"]), **WHERE.get(s["key"], {"lat": None, "lon": None, "place": "", "kind": s["kind"]})})
        box = desk.inbox(c, ws, now)
        inc = [{**{k: r[k] for k in ("id", "cause_key", "title", "severity", "state", "owner", "detected_at", "updated_at")}, "next_action": json.loads(r["next_action"]), "detail": json.loads(r["detail"]), "jobs": c.execute("SELECT count(*) FROM incident_job WHERE incident_id=?", (r["id"],)).fetchone()[0]}
               for r in c.execute("SELECT * FROM incident WHERE workspace_id=? AND state<>'resolved' ORDER BY detected_at", (ws,))]
        slot = c.execute("SELECT x.*,s.every_ms FROM slot x JOIN schedule s ON s.id=x.schedule_id WHERE s.workspace_id=? AND s.kind='discover.hour' ORDER BY x.slot_at DESC LIMIT 1", (ws,)).fetchone()
        depth = {r["kind"]: r["n"] for r in c.execute("SELECT kind,count(*) n FROM job WHERE workspace_id=? AND state IN('queued','leased') AND not_before<=? GROUP BY kind", (ws, now))}
        m = who and c.execute("SELECT role,langs FROM membership WHERE workspace_id=? AND principal_id=?", (ws, who["principal_id"])).fetchone()
        out = {"cursor": events.head(c), "now": now, "live": True, "me": {"role": m["role"], "langs": json.loads(m["langs"]), "can": sorted(ROLES[m["role"]])} if m else None, "workspace": {"id": ws, "name": w["name"], "tz": w["tz"], "practice": bool(w["practice"])}, "mode": backup.mode(c),
               "stop": core.stop.state(ws, [a["id"] for a in (*acc, *own)]), "lines": [{k: a[k] for k in ("id", "label", "adapter", "status", "environment")} for a in own],
               "stories": [{**{k: s[k] for k in ("id", "slug", "kind", "title", "category", "state", "event_at", "expires_at", "updated_at", "version", "trace_id")}, "why": s["hold_reason"] or "", "angle": json.loads(s["angle"]).get("text", ""), "sources": from_.get(s["id"], []), "editions": eds.get(s["id"], {})} for s in st],
               "accounts": [{k: a[k] for k in ("id", "platform", "label", "environment", "adapter", "status", "status_detail", "mode", "langs", "market", "tz", "quiet", "spacing_ms", "daily_cap", "visibility_max", "version", "external_id")} for a in acc],
               "films": films, "clips": made, "ops": ops, "sources": src, "inbox": box, "incidents": inc, "workers": workers(core), "queue": depth,
               "schedule": {"slot_at": slot["slot_at"], "state": slot["state"], "start": slot["start_kind"]} if slot else None,
               "rising": opportunities(c, ws), "money": money_now(core, c, ws), "costs": costs.how(core, ws), "features": Features(core).visible(ws, who["principal_id"]) if who and "feature.use" in ROLES[who["role"]] else []}
    finally:
        c.execute("COMMIT")
    out["parts"] = parts.status(core)
    out["care"] = care(c, ws, now)
    out["home"] = home(core, out)
    out["viral"] = board.in_short(core, ws)
    return out


def care(c, ws: str, now: int) -> dict:
    """What looks after itself: how many things repaired themselves in the last day, and where the second copy of the work lies (empty: not known yet)."""
    apart = dict(c.execute("SELECT k,v FROM meta WHERE k IN('backup_folder','backup_apart')").fetchall())
    return {"healed": c.execute("SELECT count(DISTINCT i.cause_key) FROM incident i JOIN inbox b ON b.dedupe='incident:'||i.id AND b.workspace_id=i.workspace_id WHERE i.workspace_id=? AND i.resolved_at>? AND b.resolved_by='system'", (ws, now - DAY)).fetchone()[0],
            "copy": "none" if "backup_folder" not in apart else {"1": "apart", "0": "same"}.get(apart.get("backup_apart", ""), "")}


def home(core, s: dict) -> dict:
    """Four questions, each answered in one sentence and one number."""
    now, r = s["now"], s["rising"]
    gaps = [x for x in s["sources"] if x["health"] != "live"]
    top = r["items"][0] if r["items"] else None
    rising = {"title": top["title"] if top else "Nothing is ranked yet", "n": len(r["items"]), "ids": [x["id"] for x in r["items"]],
              "text": (f"{len(r['items'])} eligible {'topics' if len(r['items']) != 1 else 'topic'} in the last day" + (f", read {max(0, round((now - r['slot']) / MINUTE))} minutes ago" if r["slot"] and now - r["slot"] < 3 * HOUR else ", from an earlier hour") + ".") if top else "The first hourly run fills this in.",
              "note": f"{len(gaps)} source{'s are' if len(gaps) != 1 else ' is'} not live. This is a sample, not the whole world." if gaps else "This is a sample of the connected sources, not the whole world."}
    plan = sorted([o for o in s["ops"] if o["kind"] == "publish" and o["state"] in ("planned", "scheduled", "dispatching")], key=lambda o: o["publish_at"])
    lines = [x for x in s["inbox"] if x["kind"] == "review"]  # the same videos as in the inbox
    post, wait = ([x for x in lines if (x["next_action"]["view"] == "post") == p] for p in (True, False))
    ready, wait = ([e for x in q for e in x["editions"]] for q in (post, wait))
    kind, waits = ("clip" if all(x["ref_kind"] == "film" for x in post) else "film") + ("" if len(ready) == 1 else "s"), f"{len(wait)} finished video{'s' if len(wait) != 1 else ''} wait{'s' if len(wait) == 1 else ''} for your review"
    held = [e for x in s["stories"] for e in x["editions"].values() if e["state"] == "held"]
    nxt, alone = plan[0] if plan else None, sorted((x for x in sends.view(core, s["workspace"]["id"]) if x["next"]), key=lambda x: x["next"])
    if alone and (nxt is None or alone[0]["next"] < nxt["publish_at"]):  # a network that takes the best clip by itself
        x = alone[0]
        nxt, plan = {"title": f"The best clip of the {sends.WHEN[x['when']][1]}", "publish_at": x["next"]}, []
    ships = {"title": nxt["title"] if nxt else f"{len(ready)} {kind} wait{'s' if len(ready) == 1 else ''} for your press" if ready else waits if wait else "Nothing is planned", "at": nxt["publish_at"] if nxt else None, "n": len(plan), "ids": [o["id"] for o in plan],
             "text": (f"To {nxt['to']} as {nxt['visibility']}." if plan else f"To {alone[0]['label']}, by itself.") if nxt else "Nothing goes out by itself." if ready else "Nothing ships until you approve it." if wait else "Zero posts is a fine outcome.",
             "note": " ".join(([f"{waits} as well."] if ready and wait and not nxt else []) + ([f"{len(held)} edition{'s are' if len(held) != 1 else ' is'} on hold."] if held else []))}
    d = s["inbox"]
    first = next((x for x in d if x["kind"] != "review" or x["next_action"]["view"] != "post"), None)  # the finished clips stand on Home themselves
    decide = {"title": first["title"] if first else "Only the finished clips" if d else "Nothing needs a decision", "n": len(d), "ids": [x["id"] for x in d], "deadline": first["deadline"] if first else None,
              "text": first["cause"] if first else "Watch each one, then post it or skip it." if d else "You can close the app; work goes on.", "note": f"{len(d) - 1} more in the inbox." if first and len(d) > 1 else ""}
    live = [a for a in s["accounts"] if a["environment"] == "live" and a["status"] == "connected" and a["adapter"] not in accounts.OWN]
    m, spent = s["money"], sum(b["spent"] for b in s["money"]["budgets"])
    views = core.store.one("SELECT COUNT(*) n, MAX(arrived_at) at FROM metric WHERE workspace_id=? AND mode='live'", s["workspace"]["id"])
    week = lambda n: core.store.val("SELECT count(DISTINCT url) FROM share WHERE workspace_id=? AND at>? AND at<=? AND state NOT IN('waiting','refused')", s["workspace"]["id"], core.clock.now() - 7 * n * DAY, core.clock.now() - 7 * (n - 1) * DAY)
    out, before = week(1), week(2)
    told = f"{out or 'No'} clip{'s' * (out != 1)} went out this week, {before or 'none'} the week before." if out or before else "No audience numbers yet."
    audience = f"{told} Views stand in each network’s own app." if not live else "No audience numbers have arrived yet." if not views["n"] else "Audience numbers are in."
    cur = m["budgets"][0]["currency"] if m["budgets"] else "USD"
    limit, name = sum(b["limit"] for b in m["budgets"]), costs.MODES[s["costs"]][0]
    note = "Set to Free: nothing can cost money." if s["costs"] == "free" else f"Set to {name}. " + (f"The limit is {limit / 1e6:,.2f} {cur}." if limit else "The limit is nothing, so the app itself spends nothing.")
    change = {"title": f"{spent / 1e6:,.2f} {cur} spent this month", "n": spent, "ids": [b["id"] for b in m["budgets"]], "text": audience, "note": note}
    return {"rising": rising, "ships": ships, "decide": decide, "change": change}


def remember(core) -> int:
    """Part of the worker's chores: keep what the screens showed, at most every ten minutes and only when something changed."""
    n, now = 0, core.clock.now()
    for w in core.store.all("SELECT id FROM workspace"):
        last = core.store.one("SELECT at FROM moment WHERE workspace_id=? ORDER BY at DESC LIMIT 1", w["id"])
        if last and now - last["at"] < EVERY:
            continue
        if last and core.store.val("SELECT 1 FROM event WHERE at>? AND (workspace_id=? OR workspace_id IS NULL) LIMIT 1", last["at"], w["id"]) is None:
            continue
        s = build(core, w["id"], None)
        s["live"] = False
        del s["viral"]  # numbers from other people's pages: shown while they are fresh, not kept
        b = zlib.compress(json.dumps(s, ensure_ascii=False, separators=(",", ":")).encode(), 6)
        with core.store.tx() as c:
            c.execute("INSERT OR IGNORE INTO moment VALUES(?,?,?)", (w["id"], now, b))
            c.execute("DELETE FROM moment WHERE workspace_id=? AND at<?", (w["id"], now - KEEP))
        n += 1
    return n


def moments(core, ws: str) -> list[int]:
    return [r["at"] for r in core.store.all("SELECT at FROM moment WHERE workspace_id=? ORDER BY at", ws)]


def recall_moment(core, ws: str, at: int) -> dict:
    r = core.store.one("SELECT * FROM moment WHERE workspace_id=? AND at<=? ORDER BY at DESC LIMIT 1", ws, at)
    if r is None:
        raise NotFound("Nothing is stored for that time.")
    return {**json.loads(zlib.decompress(r["body"])), "live": False, "at": r["at"]}
