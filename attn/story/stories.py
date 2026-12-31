"""Keep every story true. Each hour the sources are read again; what changed is traced to the editions that said it."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ..deliver import accounts, recall
from ..kernel import audit, events
from ..kernel.clock import DAY, HOUR, iso, new_id
from ..kernel.db import J, ins
from ..kernel.errors import Conflict, NotFound
from ..kernel.incidents import close_item, open_item
from ..kernel.words import cut
from . import claims as C
from . import gather
from .numbers import NAMES

ORDER = ("storm", "quiet_sun", "moon", "sunrise", "new_year")


def refresh_kind(core, ws: str, kind: str) -> dict:
    """Read the sources for one kind of story and bring story, claims and editions in line, in one transaction."""
    now = core.clock.now()
    with core.store.tx() as c:
        before = {r["id"]: r["revision"] for r in c.execute("SELECT id,revision FROM claim WHERE workspace_id=?", (ws,))}
        try:
            g = gather.KINDS[kind](core, c, ws, now)
        except gather.Missing as x:
            return _missing(core, c, ws, kind, x, before)
        s = c.execute("SELECT * FROM story WHERE workspace_id=? AND slug=?", (ws, g["slug"])).fetchone()
        if s is None:
            sid = ins(c, "story", id=new_id("st"), workspace_id=ws, slug=g["slug"], kind=kind, title=g["title"], category=g["category"], angle={"text": g["angle"]}, state="draft", event_at=g["event_at"], expires_at=g["expires_at"], trace_id=new_id("tr"), created_at=now, updated_at=now)
            audit.append(c, now, ws, "system", "story.found", sid, {"slug": g["slug"], "claims": len(g["claims"])})
        elif s["state"] in ("withdrawn", "expired"):
            return {"kind": kind, "story": s["id"], "state": s["state"]}
        else:
            sid = s["id"]
            c.execute("UPDATE story SET title=?,event_at=?,expires_at=?,updated_at=? WHERE id=?", (g["title"], g["event_at"], g["expires_at"], now, sid))
        had = {r[0] for r in c.execute("SELECT claim_id FROM story_claim WHERE story_id=?", (sid,))}
        have = {q["id"] for q in g["claims"]}
        c.executemany("INSERT OR IGNORE INTO story_claim(story_id,claim_id) VALUES(?,?)", [(sid, q) for q in sorted(have)])
        for gone in had - have:
            c.execute("DELETE FROM story_claim WHERE story_id=? AND claim_id=?", (sid, gone))
        return _settle(core, c, ws, sid, [q["id"] for q in g["claims"] if before.get(q["id"], q["revision"]) != q["revision"]])


def _missing(core, c, ws, kind, x, before) -> dict:
    """Something this story needs is not there. If the source took it back, the claim is refuted. If we simply could not
    read it, the claims stay until they expire, and the gate refuses forecasts it has not been able to re-read."""
    now, out = core.clock.now(), {"kind": kind, "state": "missing", "why": str(x)}
    for s in c.execute("SELECT * FROM story WHERE workspace_id=? AND kind=? AND state IN('draft','verified','held')", (ws, kind)).fetchall():
        mine = C.of_story(c, s["id"])
        if isinstance(x, gather.Gone):
            for k, q in mine.items():
                if k.startswith(x.prefix) and q["status"] in ("supported", "disputed") and C.usable({**q, "status": "supported"}, now) is None:
                    C.set_status(core, c, ws, k, "refuted", str(x), "system")
        changed = [r["id"] for r in c.execute("SELECT c.id,c.revision FROM claim c JOIN story_claim s ON s.claim_id=c.id WHERE s.story_id=?", (s["id"],)) if before.get(r["id"], r["revision"]) != r["revision"]]
        out = {**out, **_settle(core, c, ws, s["id"], changed), "why": str(x)}
    return out


def _settle(core, c, ws: str, sid: str, changed: list[str]) -> dict:
    from .. import flow
    now, s = core.clock.now(), c.execute("SELECT * FROM story WHERE id=?", (sid,)).fetchone()
    if s["expires_at"] is not None and s["expires_at"] <= now:
        return expire(core, c, ws, sid)
    bad = [w for w in (C.usable(q, now) for q in C.of_story(c, sid).values()) if w]
    state, why = ("held", " ".join(bad)[:500]) if bad else ("verified", None)
    if (state, why) != (s["state"], s["hold_reason"]):
        c.execute("UPDATE story SET state=?,hold_reason=?,version=version+1,updated_at=? WHERE id=?", (state, why, now, sid))
        audit.append(c, now, ws, "system", f"story.{state}", sid, {"why": why or ""})
        events.emit(c, now, ws, "stories", sid, {"state": state})
    if state == "held" and (flow.makes(c, ws, s["kind"]) or c.execute("SELECT 1 FROM edition WHERE story_id=?", (sid,)).fetchone()):
        open_item(c, now, ws, f"story:{sid}", "story", "story", sid, f"On hold: {cut(s['title'], 90)}", why, "No edition of this story is made or sent until the sources agree. Other stories continue.", {"label": "See both sides", "view": "story", "ref": sid}, "high", s["expires_at"])
    else:
        close_item(c, now, ws, f"story:{sid}", "The sources agree again." if state != "held" else "No film of it is made here.", "system")
    out = {"kind": s["kind"], "story": sid, "state": state, "changed": len(changed), "remade": [], "recall": None}
    if changed:
        out.update(_follow(core, c, ws, sid, changed, state))
    return out


def _follow(core, c, ws: str, sid: str, changed: list[str], state: str) -> dict:
    """A claim got a new revision. Unreleased editions are made again; released ones become a recall."""
    from .. import flow
    from ..deliver import ops
    from ..produce import studio
    texts = [r[0] for r in c.execute(f"SELECT text FROM claim WHERE id IN({','.join('?' * len(changed))})", changed)]
    reason = "Corrected by the source: " + "; ".join(texts)[:300]
    remade, out = [], [e for e in recall.dependents(c, ws, claims=changed) if any(o["away"] for o in recall._ops(c, e["id"]))]
    r = recall.open_recall(core, c, ws, "claim", ",".join(changed)[:200], reason, "system", claims=changed)["id"] if out else None
    for e in c.execute("SELECT e.* FROM edition e WHERE e.story_id=? AND e.revision=(SELECT MAX(revision) FROM edition x WHERE x.story_id=e.story_id AND x.lang=e.lang)", (sid,)).fetchall():
        if e["state"] not in studio.LIVE_STATES or e["id"] in {x["id"] for x in out} or e["hold_reason"] == flow.ASIDE:
            continue  # one that was put aside reads the claims of the day when it comes back
        if state == "verified":
            remade.append(studio.create(core, c, ws, sid, e["lang"], "system", reason=reason[:200]))
        elif e["state"] in ("queued", "rendering", "review", "approved"):
            c.execute("UPDATE edition SET state='held',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (reason[:400], core.clock.now(), e["id"]))
            c.execute("UPDATE approval SET revoked_at=?,revoke_reason=? WHERE edition_id=? AND revoked_at IS NULL", (core.clock.now(), reason[:200], e["id"]))
            ops.release_edition(core, c, ws, e["id"], reason, "system")
            events.emit(c, core.clock.now(), ws, "editions", e["id"], {"state": "held", "lang": e["lang"]})
    return {"remade": remade, "recall": r}


def expire(core, c, ws: str, sid: str) -> dict:
    """The moment has passed. Unsent editions are closed; zero posts is a fine outcome."""
    from ..deliver import ops
    now = core.clock.now()
    s = c.execute("SELECT * FROM story WHERE id=?", (sid,)).fetchone()
    c.execute("UPDATE story SET state='expired',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (f"Over since {iso(s['expires_at'])[:16].replace('T', ' ')} UTC.", now, sid))
    n = 0
    for e in c.execute("SELECT id,state FROM edition WHERE story_id=? AND state IN('draft','queued','rendering','held','review','approved')", (sid,)).fetchall():
        n += ops.release_edition(core, c, ws, e["id"], "The story is over.", "system")
        if not c.execute(f"SELECT 1 FROM op WHERE edition_id=? AND {ops.AWAY}", (e["id"],)).fetchone():
            c.execute("UPDATE edition SET state='withdrawn',hold_reason='The story ended before this was sent.',version=version+1,updated_at=? WHERE id=?", (now, e["id"]))
    close_item(c, now, ws, f"story:{sid}", "The story is over.", "system")
    audit.append(c, now, ws, "system", "story.expired", sid, {"cancelled": n})
    events.emit(c, now, ws, "stories", sid, {"state": "expired"})
    return {"kind": s["kind"], "story": sid, "state": "expired"}


def history(c, ws: str) -> dict[str, dict]:
    """What was put into production so far: {story: {kind, at, langs{language: when}, gone}}. `gone` is the moment from which nothing of it counts any more."""
    out: dict[str, dict] = {}
    for e in c.execute("SELECT e.story_id,e.lang,e.created_at,e.state,e.updated_at,s.kind FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=? ORDER BY e.created_at,e.revision", (ws,)):
        m = out.setdefault(e["story_id"], {"kind": e["kind"], "at": e["created_at"], "langs": {}, "last": {}})
        m["langs"].setdefault(e["lang"], e["created_at"])
        m["last"][e["lang"]] = e["updated_at"] if e["state"] in ("withdrawn", "failed") else None
    for m in out.values():
        last = m.pop("last").values()
        m["gone"] = None if None in last else max(last)
    return out


def soon(gap: int, made: dict, kind: str, story: str, now: int) -> bool:
    """Fatigue: another story of the same kind was made less than this many milliseconds ago."""
    return any(now - m["at"] < gap for i, m in made.items() if m["kind"] == kind and i != story and (m["gone"] is None or m["gone"] > now))


def choose(r: dict, taking: set[str], tz: str, now: int, live: list[dict], made: dict) -> list[tuple[dict, list[str]]]:
    """Which verified stories go into production now, best first, and in which languages. It reads and writes nothing,
    so that production, a preview and a replay of last week all use this one decision."""
    from .. import flow
    out: list[tuple[dict, list[str]]] = []
    if not flow.within(r["hours"], tz, now):
        return out
    made, kept, rank = dict(made), 0, {k: i for i, k in enumerate(ORDER)}
    begun = sum(now - DAY < m["at"] for m in made.values())
    for s in sorted(live, key=lambda s: (rank.get(s["kind"], 9), s["expires_at"] or 0, s["created_at"])):
        k, have = r["kinds"].get(s["kind"]), made.get(s["id"], {}).get("langs", {})
        if k is None or (s["expires_at"] is not None and s["expires_at"] <= now + HOUR):
            continue
        if s["state"] == "held":
            kept += not have  # a more important story is waiting for its sources: keep its place for today
            continue
        new = [x for x in NAMES if x in k["langs"] and x not in have and taking & set(r["langs"][x]["to"])]
        if not new or (not have and (begun + kept >= r["stories_per_day"] or soon(k["gap_h"] * HOUR, made, s["kind"], s["id"], now))):
            continue
        begun += not have
        made[s["id"]] = made.get(s["id"]) or {"kind": s["kind"], "at": now, "langs": dict.fromkeys(new, now), "gone": None}
        out.append((s, new))
    return out


def pending(core, c, ws: str, r: dict) -> list[tuple[dict, list[str]]]:
    """What these rules would put into production at this moment."""
    from .. import flow
    live = [dict(s) for s in c.execute("SELECT * FROM story WHERE workspace_id=? AND kind<>'clip' AND state IN('verified','held')", (ws,))]
    return choose(r, flow.taking(c, ws, r), c.execute("SELECT tz FROM workspace WHERE id=?", (ws,)).fetchone()[0], core.clock.now(), live, history(c, ws))


def produce(core, ws: str) -> list[str]:
    """Put verified stories into production as the workflow says. Respects editions people already touched."""
    from .. import flow
    from ..produce import studio
    with core.store.tx() as c:
        return [studio.create(core, c, ws, s["id"], x, "system", reason="new story") for s, langs in pending(core, c, ws, flow.read(c, ws)) for x in langs]


def refresh(core, job) -> dict:
    """The `story.refresh` job."""
    ws, out = job["workspace_id"], []
    for kind in ORDER:
        out.append(refresh_kind(core, ws, kind))
    made = produce(core, ws)
    return {"stories": out, "made": len(made), "at": datetime.fromtimestamp(core.clock.now() / 1000, timezone.utc).isoformat()}


def withdraw(core, c, ws: str, sid: str, actor: str, why: str) -> dict:
    """A person drops the story. Everything unsent is closed; what is out becomes a recall."""
    s = c.execute("SELECT * FROM story WHERE id=? AND workspace_id=?", (sid, ws)).fetchone()
    if s is None:
        raise NotFound("No such story.")
    if s["state"] in ("withdrawn", "expired"):
        raise Conflict("This story is already closed.")
    now = core.clock.now()
    c.execute("UPDATE story SET state='withdrawn',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (why[:300], now, sid))
    ids = [r[0] for r in c.execute("SELECT claim_id FROM story_claim WHERE story_id=?", (sid,))]
    r = recall.open_recall(core, c, ws, "story", sid, f"Story withdrawn: {why}", actor, claims=[x for x in ids if c.execute("SELECT count(*) FROM story_claim WHERE claim_id=?", (x,)).fetchone()[0] == 1], story=sid)
    audit.append(c, now, ws, actor, "story.withdrawn", sid, {"why": why[:300]})
    events.emit(c, now, ws, "stories", sid, {"state": "withdrawn"})
    return r


__all__ = ["refresh", "refresh_kind", "produce", "pending", "choose", "history", "expire", "withdraw", "J"]
