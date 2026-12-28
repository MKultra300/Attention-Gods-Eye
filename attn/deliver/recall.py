"""Something we relied on is no longer good. Find every edition built from it, freeze what has not gone out, and see the rest through to a confirmed end."""
from __future__ import annotations

import json

from ..kernel import audit, events
from ..kernel.clock import HOUR, new_id
from ..kernel.db import J, ins
from ..kernel.errors import Conflict, NotFound
from ..kernel.incidents import close_item, open_item
from . import ops

ACTIVE = ("draft", "queued", "rendering", "held", "review", "approved")


def dependents(c, ws: str, claims=(), assets=(), sources=(), story: str = "") -> list:
    """Every edition whose recorded inputs include one of these. The record is written when the file is made, so nothing is guessed."""
    refs = [("claim", x) for x in claims] + [("asset", x) for x in assets] + [("source", x) for x in sources]
    seen = {}
    for k, r in refs:
        for e in c.execute("SELECT e.* FROM edition_dep d JOIN edition e ON e.id=d.edition_id WHERE d.kind=? AND d.ref=? AND e.workspace_id=?", (k, r, ws)):
            seen[e["id"]] = e
    for e in c.execute("SELECT * FROM edition WHERE story_id=? AND workspace_id=?", (story, ws)):
        seen[e["id"]] = e
    return sorted(seen.values(), key=lambda e: (e["story_id"], e["lang"], e["revision"]))


def _ops(c, eid: str) -> list[dict]:
    return [{"op": r["id"], "state": r["state"], "account": r["account_id"], "post": r["provider_ref"], "visibility": r["visibility"], "away": bool(r["away"])} for r in c.execute(f"SELECT *,{ops.AWAY} away FROM op WHERE edition_id=? AND kind='publish' ORDER BY created_at", (eid,))]


def open_recall(core, c, ws: str, cause_kind: str, cause_ref: str, reason: str, actor: str, claims=(), assets=(), sources=(), story: str = "") -> dict:
    now, items = core.clock.now(), []
    for e in dependents(c, ws, claims, assets, sources, story):
        mine = _ops(c, e["id"])
        if e["state"] not in ACTIVE and not any(o["away"] for o in mine):
            continue
        if e["state"] in ACTIVE:
            c.execute("UPDATE edition SET state='held',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (reason[:400], now, e["id"]))
            events.emit(c, now, ws, "editions", e["id"], {"state": "held", "lang": e["lang"]})
        c.execute("UPDATE approval SET revoked_at=?,revoke_reason=? WHERE edition_id=? AND revoked_at IS NULL", (now, f"recall: {reason}"[:200], e["id"]))
        for j in c.execute("SELECT id FROM job WHERE kind='edition.render' AND state='queued' AND json_extract(payload,'$.edition_id')=?", (e["id"],)).fetchall():
            core.jobs.cancel(c, ws, j["id"], "recalled")
        frozen = ops.release_edition(core, c, ws, e["id"], f"Recalled: {reason}", actor)
        items.append({"edition": e["id"], "story": e["story_id"], "lang": e["lang"], "revision": e["revision"], "was": e["state"], "frozen": frozen, "ops": _ops(c, e["id"]), "action": None})
    rid = ins(c, "recall", id=new_id("rl"), workspace_id=ws, cause_kind=cause_kind, cause_ref=cause_ref, reason=reason[:400], opened_at=now, items=items)
    audit.append(c, now, ws, actor, "recall.opened", rid, {"cause": f"{cause_kind}:{cause_ref}", "reason": reason[:300], "editions": [i["edition"] for i in items]})
    progress(core, c, ws)
    return view(c, ws, rid)


def _status(i: dict) -> str:
    out = [o for o in i["ops"] if o["away"]]
    asked = any(o["state"] == "ready" for o in out)  # a person has the film: only that person can say whether it is up
    return "done" if not out else "needs_action" if asked else "in_progress" if i["action"] or all(o["state"] in ("dispatching", "unknown") for o in out) else "needs_action"


def progress(core, c, ws: str) -> None:
    """Recompute every open recall from what the platforms confirmed. A recall closes only when nothing affected is still out."""
    from ..data import records
    from . import dispatch
    now = core.clock.now()
    for r in c.execute("SELECT * FROM recall WHERE workspace_id=? AND closed_at IS NULL", (ws,)).fetchall():
        items = json.loads(r["items"])
        for i in items:
            i["ops"] = _ops(c, i["edition"])
            a = i["action"]
            if a and a["kind"] == "correct" and not a.get("withdrawing"):
                fresh = c.execute("SELECT id FROM edition WHERE story_id=? AND lang=? AND revision>? ORDER BY revision DESC LIMIT 1", (i["story"], i["lang"], i["revision"])).fetchone()
                ready = fresh and c.execute("SELECT 1 FROM op WHERE edition_id=? AND kind='publish' AND (state=visibility OR state='told')", (fresh["id"],)).fetchone()
                if ready:  # the corrected post is confirmed: only now take the old one down
                    a["withdrawing"], a["edition"] = True, fresh["id"]
                    for o in i["ops"]:
                        if o["state"] in ops.OUT:
                            dispatch.ask_withdraw(core, c, ws, o["op"], a["by"], f"Replaced by a corrected version. {r['reason']}")
            i["status"] = _status(i)
        if items and J(items) == r["items"]:
            continue
        todo = [i for i in items if i["status"] == "needs_action"]
        done = all(i["status"] == "done" for i in items)
        c.execute("UPDATE recall SET items=?,closed_at=?,version=version+1 WHERE id=?", (J(items), now if done else None, r["id"]))
        key = f"recall:{r['id']}"
        if done:
            if r["cause_kind"] == "source" or c.execute("SELECT 1 FROM asset WHERE workspace_id=? AND key=? AND kind='video'", (ws, r["cause_ref"])).fetchone():  # the last post made from it is gone, so its film may go as well
                records.purge_films(core, c, ws, [i["edition"] for i in items], r["reason"])
            close_item(c, now, ws, key, f"All {len(items)} affected editions are frozen, corrected or withdrawn." if items else "No edition used it.", "system")
            audit.append(c, now, ws, "system", "recall.closed", r["id"], {"editions": len(items)})
        else:
            n = len(todo)
            open_item(c, now, ws, key, "recall", "recall", r["id"], "Posts that are already out need a decision" if n else "Withdrawals are being confirmed", r["reason"],
                      f"{len(items)} edition{'' if len(items) == 1 else 's'} affected; {sum(i['status'] == 'done' for i in items)} frozen or withdrawn; {n} waiting for you.", {"label": "Correct or withdraw", "view": "recall", "ref": r["id"]}, "critical", r["opened_at"] + 24 * HOUR)
        events.emit(c, now, ws, "recalls", r["id"], {"closed": done, "waiting": len(todo)})


def view(c, ws: str, rid: str) -> dict:
    r = c.execute("SELECT * FROM recall WHERE id=? AND workspace_id=?", (rid, ws)).fetchone()
    if r is None:
        raise NotFound("No such recall.")
    return {**dict(r), "items": json.loads(r["items"])}


def act(core, c, ws: str, rid: str, edition: str, action: str, actor: str, delete: bool = False) -> dict:
    """withdraw: take it down now. correct: make a corrected edition; the old post comes down once the new one is confirmed."""
    from ..produce import studio
    from . import dispatch
    r = view(c, ws, rid)
    i = next((x for x in r["items"] if x["edition"] == edition), None)
    if i is None or action not in ("withdraw", "correct"):
        raise NotFound("No such item in this recall.")
    if i["status"] == "done":
        raise Conflict("This edition is already settled.")
    i["action"] = {"kind": action, "by": actor, "at": core.clock.now()}
    if action == "withdraw":
        for o in i["ops"]:
            if o["state"] in (*ops.OUT, "unknown"):
                dispatch.ask_withdraw(core, c, ws, o["op"], actor, r["reason"], delete)
    else:
        newest = c.execute("SELECT id,state FROM edition WHERE story_id=? AND lang=? ORDER BY revision DESC LIMIT 1", (i["story"], i["lang"])).fetchone()
        if newest["id"] == edition or newest["state"] in ("withdrawn", "failed"):
            i["action"]["edition"] = studio.create(core, c, ws, i["story"], i["lang"], actor, reason=f"correction: {r['reason']}"[:200])
    c.execute("UPDATE recall SET items=? WHERE id=?", (J(r["items"]), rid))
    audit.append(c, core.clock.now(), ws, actor, f"recall.{action}", rid, {"edition": edition})
    progress(core, c, ws)
    return view(c, ws, rid)
