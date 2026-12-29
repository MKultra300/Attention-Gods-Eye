"""One outside write, one row, one id. The id is computed from what is being sent where, so asking twice gives the same operation."""
from __future__ import annotations

import json

from ..kernel import audit, events
from ..kernel.files import stable, digest
from ..kernel.clock import new_id
from ..kernel.db import J, ins
from ..kernel.errors import Conflict, Invalid, NotFound

DONE = ("failed", "cancelled", "withdrawn")
OUT = ("uploaded", "processing", "scheduled", "told", "private", "unlisted", "public")
AWAY = f"(state IN{(*OUT, 'unknown', 'dispatching')} OR (state='ready' AND dispatched_at IS NOT NULL))"  # is, or may be, outside this computer
SEEN = {"uploaded", "processing", "scheduled", "private", "unlisted", "public", "withdrawn", "failed"}
FLOW = {"planned": {"held", "dispatching", "cancelled", "ready"},
        "held": {"planned", "cancelled"} | SEEN,
        "ready": {"planned", "held", "cancelled", "told", "withdrawn"},  # by hand: the person's turn
        "told": {"ready", "withdrawn"},  # a person said so; back when it was a slip
        "dispatching": {"held", "unknown", "cancelled", "planned"} | SEEN,  # back to planned only while nothing was sent
        "unknown": {"dispatching", "held"} | SEEN,
        "uploaded": {"unknown", "held"} | SEEN, "processing": {"unknown", "held"} | SEEN, "scheduled": {"unknown", "held"} | SEEN,
        "private": {"unknown"} | SEEN, "unlisted": {"unknown"} | SEEN, "public": {"unknown"} | SEEN,
        "failed": set(), "cancelled": set(), "withdrawn": set()}
SAY = {"planned": "Planned", "held": "On hold", "ready": "Ready for you to post", "told": "Posted by you", "dispatching": "Sending", "unknown": "Unknown: checking with the platform", "uploaded": "Uploaded", "processing": "Processing at the platform",
       "scheduled": "Scheduled at the platform", "private": "Private", "unlisted": "Unlisted", "public": "Public", "failed": "Failed", "cancelled": "Cancelled", "withdrawn": "Withdrawn"}


def get(c, op_id: str, ws: str | None = None) -> dict:
    r = c.execute("SELECT * FROM op WHERE id=?", (op_id,)).fetchone()
    if r is None or (ws and r["workspace_id"] != ws):
        raise NotFound("No such delivery.")
    return {**dict(r), "observed": json.loads(r["observed"]), "gate": json.loads(r["gate"]), "stop_epochs": json.loads(r["stop_epochs"])}


def log(c, now: int, op_id: str, a: str, b: str, detail: dict) -> None:
    n = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM op_event WHERE op_id=?", (op_id,)).fetchone()[0]
    c.execute("INSERT INTO op_event VALUES(?,?,?,?,?,?)", (op_id, n, now, a, b, J(detail)))


def history(c, op_id: str) -> list[dict]:
    return [{**dict(r), "detail": json.loads(r["detail"])} for r in c.execute("SELECT * FROM op_event WHERE op_id=? ORDER BY seq", (op_id,))]


def committed(c, op_id: str) -> bool:
    """We may have sent the piece that creates the post. From here on only the platform can say what exists."""
    return c.execute("SELECT 1 FROM op_event WHERE op_id=? AND json_extract(detail,'$.commit')='upload'", (op_id,)).fetchone() is not None


def plan(core, c, ws: str, e, account: dict, visibility: str, publish_at: int, actor: str, *, kind: str = "publish", replaces: str | None = None, observed: dict | None = None) -> dict:
    """Idempotent. The same request returns the same operation; a different one is refused while the first is active."""
    if not e["digest"]:
        raise Invalid("This edition has not been produced yet.")
    now = core.clock.now()
    tries = c.execute("SELECT count(*) FROM op WHERE account_id=? AND edition_id=? AND kind=? AND state IN('failed','cancelled')", (account["id"], e["id"], kind)).fetchone()[0]
    what = {"schema": "attn.op.v1", "workspace": ws, "kind": kind, "edition": e["id"], "digest": e["digest"], "account": account["id"], "visibility": visibility, "publish_at": publish_at, "try": tries}
    oid = "op_" + digest(stable(what))[:32]
    r = c.execute("SELECT id FROM op WHERE id=?", (oid,)).fetchone()
    if r:
        return get(c, oid)
    busy = c.execute("SELECT * FROM op WHERE account_id=? AND edition_id=? AND kind=? AND state NOT IN('failed','cancelled')", (account["id"], e["id"], kind)).fetchone()
    if busy:
        raise Conflict(f"This edition already has a delivery to this account ({SAY[busy['state']].lower()}).", "already_planned", op=busy["id"])
    ins(c, "op", id=oid, workspace_id=ws, kind=kind, edition_id=e["id"], digest=e["digest"], account_id=account["id"], visibility=visibility, publish_at=publish_at, state="planned",
        trace_id=c.execute("SELECT trace_id FROM edition WHERE id=?", (e["id"],)).fetchone()[0], created_at=now, updated_at=now, replaces=replaces, observed=observed or {})
    log(c, now, oid, "", "planned", {"by": actor})
    audit.append(c, now, ws, actor, "op.planned", oid, {k: what[k] for k in ("kind", "edition", "digest", "account", "visibility", "publish_at")})
    events.emit(c, now, ws, "ops", oid, {"state": "planned"})
    return get(c, oid)


def move(core, c, op_id: str, to: str, detail: dict | None = None, *, frm: tuple | None = None, **f) -> dict:
    """The only way an operation changes state. Refuses jumps that would hide something."""
    now, o = core.clock.now(), get(c, op_id)
    if frm and o["state"] not in frm:
        raise Conflict(f"This delivery is now {SAY[o['state']].lower()}.", "moved", state=o["state"])
    deeper = o["kind"] == "withdraw" and o["state"] == "withdrawn" and to == "planned"  # a hidden post may still be deleted; this never makes anything visible
    if to != o["state"] and not deeper and (to not in FLOW[o["state"]] or (to == "planned" and committed(c, op_id))):
        raise Conflict(f"A delivery cannot go from {SAY[o['state']].lower()} to {SAY[to].lower()}.", "bad_move")
    f = {k: J(v) if isinstance(v, (dict, list)) else v for k, v in f.items()}
    if to != "held":
        f.setdefault("hold_reason", None)
    sets = "".join(f",{k}=?" for k in f)
    c.execute(f"UPDATE op SET state=?,updated_at=?{sets} WHERE id=?", (to, now, *f.values(), op_id))
    if to != o["state"] or detail:
        log(c, now, op_id, o["state"], to, detail or {})
    if to != o["state"]:
        audit.append(c, now, o["workspace_id"], (detail or {}).get("by", "system"), f"op.{to}", op_id, {k: v for k, v in (detail or {}).items() if k in ("why", "by", "post", "visibility", "codes")})
    events.emit(c, now, o["workspace_id"], "ops", op_id, {"state": to})
    return get(c, op_id)


def receipt(core, c, o: dict, kind: str, environment: str, body: dict) -> str:
    """What the platform itself answered, reduced to what proves something. Tokens never get here; the audit refuses them."""
    audit.assert_clean(body)
    now = core.clock.now()
    b = {"schema": "attn.receipt.v1", "op": o["id"], "edition": o["edition_id"], "digest": o["digest"], "account": o["account_id"], "environment": environment, "kind": kind, "at": now, **body}
    h = digest(stable(b))
    rid = ins(c, "receipt", id=new_id("rc"), workspace_id=o["workspace_id"], op_id=o["id"], at=now, kind=kind, environment=environment, body=b, sha256=h)
    audit.append(c, now, o["workspace_id"], "system", "receipt", rid, {"op": o["id"], "kind": kind, "sha256": h})
    return rid


def enqueue(core, c, o: dict, not_before: int = 0) -> str:
    """Send or continue. One queue entry per operation and step, so a double click cannot start two."""
    n = c.execute("SELECT count(*) FROM job WHERE kind='op.dispatch' AND key LIKE ?", (f"dispatch:{o['id']}:%",)).fetchone()[0]
    live = c.execute("SELECT id FROM job WHERE kind='op.dispatch' AND key LIKE ? AND state='queued'", (f"dispatch:{o['id']}:%",)).fetchone()
    if live:
        c.execute("UPDATE job SET not_before=MIN(not_before,?) WHERE id=?", (not_before, live["id"]))
        return live["id"]
    return core.jobs.enqueue(c, o["workspace_id"], "op.dispatch", f"dispatch:{o['id']}:{n}", {"op_id": o["id"]}, priority=10, not_before=not_before, trace_id=o["trace_id"])[0]


def release_edition(core, c, ws: str, edition_id: str, why: str, actor: str) -> int:
    """An edition was replaced, recalled or withdrawn: nothing planned for it may go out."""
    n = 0
    for r in c.execute("SELECT id,state,dispatched_at FROM op WHERE workspace_id=? AND edition_id=? AND kind='publish' AND state IN('planned','held','ready')", (ws, edition_id)).fetchall():
        if committed(c, r["id"]) or r["state"] == "ready" and r["dispatched_at"]:
            continue  # the last bytes may have arrived, or a person has the film: only the platform or that person can say, so it stays visible
        move(core, c, r["id"], "cancelled", {"why": why, "by": actor})
        n += 1
    return n


def cancel(core, c, ws: str, op_id: str, actor: str, why: str = "Cancelled by a person") -> dict:
    o = get(c, op_id, ws)
    if o["state"] not in ("planned", "held", "ready"):
        raise Conflict(f"This delivery is {SAY[o['state']].lower()} and can no longer be cancelled here. Withdraw it instead.", "too_late")
    return move(core, c, op_id, "cancelled", {"why": why, "by": actor})


def in_flight(c, ws: str, account: str | None = None) -> list[dict]:
    """What a stop cannot call back by itself: bytes on the way, unknown outcomes, posts the platform will publish on its own, films a person has in hand."""
    q = "SELECT *,(SELECT json_extract(meta,'$.title') FROM edition WHERE id=op.edition_id) AS title FROM op WHERE workspace_id=? AND (state IN('dispatching','unknown','uploaded','processing','scheduled') OR (kind='publish' AND state='ready' AND dispatched_at IS NOT NULL))" + (" AND account_id=?" if account else "")
    return [{"op": r["id"], "state": r["state"], "say": "Opened by you, not confirmed" if r["state"] == "ready" else SAY[r["state"]], "account": r["account_id"], "edition": r["edition_id"], "title": r["title"] or "", "publish_at": r["publish_at"], "post": r["provider_ref"]} for r in c.execute(q, (ws, account) if account else (ws,))]
