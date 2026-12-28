"""Claims, what supports them and what speaks against them. A change to a claim is a new revision that every edition can be traced from."""
from __future__ import annotations

import json

from ..kernel import audit, events
from ..kernel.files import stable, digest
from ..kernel.clock import new_id
from ..kernel.db import J, ins
from ..kernel.errors import NotFound


def sha(x) -> str:
    return digest(stable(x))


def judge(ev: list[dict]) -> tuple[str, str]:
    """News and clips are leads: they can point to a claim and never support it."""
    good = [e for e in ev if e["stance"] == "supports" and e.get("method") != "lead"]
    bad = [e for e in ev if e["stance"] == "contradicts"]
    if bad and good:
        return "disputed", f"{bad[0]['origin']} also says otherwise: {bad[0].get('note') or json.dumps(bad[0]['value'], ensure_ascii=False)[:160]}"
    if bad:
        return "refuted", "The sources say otherwise."
    if not good:
        return "unverified", "Only leads so far. No primary source supports it."
    return "supported", ""


def put(core, c, ws: str, key: str, text: str, kind: str, value, ev: list[dict], expires_at: int | None = None, actor: str = "system") -> dict:
    """Record what we now believe and why. Same value and status: no new revision, only new evidence."""
    now, (status, why) = core.clock.now(), judge(ev)
    r = c.execute("SELECT * FROM claim WHERE workspace_id=? AND key=?", (ws, key)).fetchone()
    v, changed = J(value), False
    if r is None:
        cid, rev, changed = ins(c, "claim", id=new_id("cl"), workspace_id=ws, key=key, text=text, kind=kind, value=v, status=status, resolution=why, expires_at=expires_at, created_at=now, updated_at=now), 1, True
    else:
        cid, rev = r["id"], r["revision"]
        if (r["value"], r["status"], r["text"]) != (v, status, text) and r["status"] != "withdrawn":
            rev, changed = rev + 1, True
            why = why or (f"Resolved: the sources agree again. Before: {r['resolution']}" if r["status"] == "disputed" else "")
            c.execute("UPDATE claim SET text=?,kind=?,value=?,status=?,resolution=?,expires_at=?,revision=?,updated_at=? WHERE id=?", (text, kind, v, status, why, expires_at, rev, now, cid))
        elif expires_at != r["expires_at"]:
            c.execute("UPDATE claim SET expires_at=? WHERE id=?", (expires_at, cid))
    if changed:
        c.execute("INSERT INTO claim_history VALUES(?,?,?,?,?,?,?)", (cid, rev, now, v, status, why, actor))
        audit.append(c, now, ws, actor, "claim.changed", cid, {"key": key, "revision": rev, "status": status, "value_sha": sha(value)})
        events.emit(c, now, ws, "claims", cid, {"key": key, "status": status})
    for e in ev:
        h = sha([e["url"], e["stance"], e["value"], e.get("locator", ""), e.get("event_at")])
        if c.execute("SELECT 1 FROM evidence WHERE claim_id=? AND sha256=? AND claim_revision=?", (cid, h, rev)).fetchone() is None:
            ins(c, "evidence", id=new_id("ev"), claim_id=cid, claim_revision=rev, source_id=e.get("source_id"), record_id=e.get("record_id"), url=e["url"], locator=e.get("locator", ""), stance=e["stance"],
                origin=e["origin"], value=J(e["value"]), method=e.get("method", "read"), retrieved_at=e.get("retrieved_at", now), event_at=e.get("event_at"), sha256=h)
    return {"id": cid, "key": key, "revision": rev, "status": status, "resolution": why, "changed": changed, "value": value, "kind": kind, "expires_at": expires_at}


def set_status(core, c, ws: str, key: str, status: str, why: str, actor: str, value=None) -> dict:
    """A person corrects or withdraws a claim."""
    r = c.execute("SELECT * FROM claim WHERE workspace_id=? AND key=?", (ws, key)).fetchone()
    if r is None:
        raise NotFound("No such claim.")
    now, rev, v = core.clock.now(), r["revision"] + 1, J(value) if value is not None else r["value"]
    c.execute("UPDATE claim SET status=?,resolution=?,value=?,revision=?,updated_at=? WHERE id=?", (status, why[:300], v, rev, now, r["id"]))
    c.execute("INSERT INTO claim_history VALUES(?,?,?,?,?,?,?)", (r["id"], rev, now, v, status, why[:300], actor))
    audit.append(c, now, ws, actor, "claim.changed", r["id"], {"key": key, "revision": rev, "status": status, "why": why[:300]})
    events.emit(c, now, ws, "claims", r["id"], {"key": key, "status": status})
    return {"id": r["id"], "revision": rev, "status": status}


def confirm(core, c, ws: str, cid: str, url: str, says: str, actor: str, name: str) -> dict:
    """A person opened the page that a search only summarised. Their reading is new evidence; the claim itself stays as it is."""
    r = c.execute("SELECT * FROM claim WHERE id=? AND workspace_id=?", (cid, ws)).fetchone()
    e = r and c.execute("SELECT * FROM evidence WHERE claim_id=? AND claim_revision=? AND url=? AND stance='supports' ORDER BY retrieved_at LIMIT 1", (cid, r["revision"], url)).fetchone()
    if e is None:
        raise NotFound("This page is not part of the evidence for this claim.")
    now = core.clock.now()
    h = sha([url, "supports", "read by a person", says])
    ins(c, "evidence", id=new_id("ev"), claim_id=cid, claim_revision=r["revision"], source_id=e["source_id"], record_id=None, url=url, locator=says[:400], stance="supports", origin=e["origin"], value=e["value"], method="read by a person", retrieved_at=now, event_at=e["event_at"], sha256=h)
    audit.append(c, now, ws, actor, "claim.page_read", cid, {"url": url, "says": says[:400], "by": name})
    events.emit(c, now, ws, "claims", cid, {"key": r["key"], "status": r["status"]})
    return {"claim": cid, "url": url}


def of_story(c, story_id: str) -> dict[str, dict]:
    return {r["key"]: {**dict(r), "value": json.loads(r["value"])} for r in c.execute("SELECT c.* FROM claim c JOIN story_claim s ON s.claim_id=c.id WHERE s.story_id=?", (story_id,))}


def usable(cl: dict, now: int) -> str | None:
    """Why this claim may not be published now, or None."""
    if cl["status"] != "supported":
        return f"“{cl['text']}” is {cl['status']}. {cl['resolution']}".strip()
    if cl["expires_at"] is not None and cl["expires_at"] <= now:
        return f"“{cl['text']}” has expired."
    return None
