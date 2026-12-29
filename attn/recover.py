"""After a copy was brought back: what the owner has to look at, and the way back to normal work.

Everything is read-only until the owner finishes. Finishing gives nothing back by itself: authorizations stay suspended until
the owner signs them again, and Stop stays on until the owner resumes.
"""
from __future__ import annotations

import json

from .deliver import accounts, dispatch, ops
from .deliver.net import NoAnswer
from .kernel import audit, events
from .kernel.backup import mode, set_meta
from .kernel.clock import new_id
from .kernel.db import ins
from .kernel.errors import AttnError, Conflict, Denied, NotFound
from .kernel.words import cut

OPEN = "('planned','held','ready','dispatching','unknown','uploaded','processing')"


def _meta(core, k: str) -> dict:
    return json.loads(core.store.val("SELECT v FROM meta WHERE k=?", k) or "{}")


def survey(core, ws: str) -> dict:
    """The recovery page of one workspace: facts first, then what is left to do."""
    s, c = core.store, core.store.c
    now, back, looked = core.clock.now(), _meta(core, "restored"), _meta(core, f"looked:{ws}")
    chan = [dict(r) for r in s.all("SELECT id,label,platform,status,adapter FROM account WHERE workspace_id=? AND adapter NOT IN('export','hand')", ws) if r["adapter"] not in accounts.LINES]
    strangers = [x for x in looked.get("strangers", []) if not x.get("settled")]
    money = [core.budget.summary(c, r["id"]) | {"name": r["name"]} for r in s.all("SELECT id,name FROM budget WHERE workspace_id=?", ws)]
    out = {"mode": mode(c), "restored": back or None, "history": core.anchor.problem(c), "backup": core.backup.status(),
           "authorizations": [{"id": r["id"], "action": r["action"], "account": r["account_id"], "expires_at": r["expires_at"], "who": r["name"], "suspended": r["epoch"] != core.auth.epoch(c)} for r in
                              s.all("SELECT g.*,p.name FROM grant_ g JOIN principal p ON p.id=g.principal_id WHERE g.workspace_id=? AND g.revoked_at IS NULL AND g.expires_at>? ORDER BY g.issued_at", ws, now)],
           "people": [dict(r) for r in s.all("SELECT p.name,m.role FROM membership m JOIN principal p ON p.id=m.principal_id WHERE m.workspace_id=? AND p.kind='human' ORDER BY m.role", ws)],
           "revoked": {"authorizations": s.val("SELECT count(*) FROM grant_ WHERE workspace_id=? AND revoked_at IS NOT NULL", ws), "sources": [r[0] for r in s.all("SELECT name FROM source WHERE workspace_id=? AND revoked_at IS NOT NULL", ws)],
                       "consents": s.val("SELECT count(*) FROM consent WHERE workspace_id=? AND withdrawn_at IS NOT NULL", ws), "deleted_records": s.val("SELECT count(*) FROM record WHERE workspace_id=? AND purged_at IS NOT NULL", ws)},
           "money": money, "reserved": [dict(r) for r in s.all("SELECT r.op_key,r.purpose,r.max_micro,r.state FROM reservation r JOIN budget b ON b.id=r.budget_id WHERE b.workspace_id=? AND r.state='reserved'", ws)],
           "deliveries": [{"id": r["id"], "state": r["state"], "say": ops.SAY[r["state"]], "why": r["hold_reason"], "account": r["account_id"], "edition": r["edition_id"]} for r in
                          s.all(f"SELECT * FROM op WHERE workspace_id=? AND kind='publish' AND state IN{OPEN} ORDER BY updated_at DESC", ws)],
           "scheduled": [{"id": r["id"], "publish_at": r["publish_at"]} for r in s.all("SELECT id,publish_at FROM op WHERE workspace_id=? AND state='scheduled'", ws)],
           "channels": [{**a, "looked": looked.get("channels", {}).get(a["id"])} for a in chan], "strangers": strangers}
    todo = []
    if out["mode"] == "recovering":
        since = back.get("at", 0)
        for a in out["channels"]:
            if a["status"] == "connected" and (a["looked"] or {}).get("at", 0) < since:
                todo.append({"do": "recovery.look", "text": f"Ask {a['label']} which posts it really has."})
        for x in strangers:
            todo.append({"do": "recovery.settle", "ref": x["post"], "text": f"“{cut(x['title'], 70)}” is on the channel, but this copy does not know who sent it. Say what it is."})
        if out["history"]:
            todo.append({"do": "recovery.history", "text": out["history"]})
    return out | {"todo": todo, "ready": out["mode"] == "recovering" and not todo}


def look(core, ws: str, actor: str) -> dict:
    """Ask every connected channel for its newest posts and compare the marks we leave on them with what this copy remembers."""
    now, found, strangers, chan = core.clock.now(), 0, [], {}
    before = {x["post"]: x for x in _meta(core, f"looked:{ws}").get("strangers", [])}
    for a in accounts.listing(core.store.c, ws):
        if a["adapter"] in accounts.OWN or a["status"] != "connected":
            continue
        try:
            p = dispatch.provider(core, a)
            posts = p.recent()
        except (NoAnswer, AttnError) as x:
            chan[a["id"]] = {"at": 0, "problem": getattr(x, "message", None) or str(x)}
            continue
        mine = {p.tag(r["id"]): r["id"] for r in core.store.all("SELECT id FROM op WHERE account_id=? AND kind='publish'", a["id"])}
        seen = set()
        for v in posts:
            if not v["marks"]:
                continue  # posted by hand or by another tool: none of our business
            oid = next((mine[m] for m in v["marks"] if m in mine), None)
            if oid is None:
                strangers.append(before.get(v["post"]) or {"account": a["id"], "post": v["post"], "title": v["title"], "visibility": v["visibility"], "marks": v["marks"], "link": p.link(v["post"]), "published_at": v["published_at"]})
                continue
            seen.add(oid)
            with core.store.tx() as c:
                o = ops.get(c, oid)
                state = "scheduled" if v["publish_at"] and v["visibility"] == "private" else v["visibility"] if v["state"] == "ready" else "processing"
                if o["provider_ref"] == v["post"] and o["state"] == state:
                    continue
                if o["state"] in ops.DONE:  # we called it over, but it is there: treat it like a post we do not know
                    strangers.append(before.get(v["post"]) or {"account": a["id"], "post": v["post"], "title": v["title"], "visibility": v["visibility"], "marks": v["marks"], "link": p.link(v["post"]), "published_at": v["published_at"], "op": oid})
                    continue
                ops.move(core, c, oid, state, {"why": "Found on the channel after the recovery.", "post": v["post"], "visibility": v["visibility"], "by": actor}, provider_ref=v["post"], observed={**o["observed"], **v, "verified": v["account"] == a["external_id"], "link": p.link(v["post"])}, confirmed_at=now)
                ops.receipt(core, c, o, v["visibility"], a["environment"], {"platform": a["platform"], "provider_account": v["account"], "post": v["post"], "visibility": v["visibility"], "note": "Found on the channel after a recovery."})
                found += 1
        chan[a["id"]] = {"at": now, "posts": len(posts), "ours": len(seen)}
    left = sum(not x.get("settled") for x in strangers)
    with core.store.tx() as c:
        set_meta(c, f"looked:{ws}", json.dumps({"at": now, "channels": chan, "strangers": strangers}, ensure_ascii=False))
        audit.append(c, now, ws, actor, "recovery.looked", "", {"found": found, "unknown_posts": left})
        events.emit(c, now, ws, "mode", "", {})
    return {"found": found, "strangers": left, "channels": chan}


def settle(core, ws: str, post: str, actor: str) -> dict:
    """The owner says what an unknown post is. If we still have its edition, it is recorded as delivered, so it can never be sent again."""
    d = _meta(core, f"looked:{ws}")
    x = next((x for x in d.get("strangers", []) if x["post"] == post and not x.get("settled")), None)
    if x is None:
        raise NotFound("This post is not waiting for an answer.")
    now, op = core.clock.now(), None
    with core.store.tx() as c:
        a = accounts.get(c, ws, x["account"])
        p = dispatch.provider(core, a)
        e = next((e for e in c.execute("SELECT * FROM edition WHERE workspace_id=? AND digest IS NOT NULL", (ws,)) if p.film(e["digest"]) in x["marks"]), None)
        busy = e and c.execute("SELECT * FROM op WHERE account_id=? AND edition_id=? AND kind='publish' AND state NOT IN('failed','cancelled')", (a["id"], e["id"])).fetchone()
        if busy and busy["state"] in ("planned", "held") and not ops.committed(c, busy["id"]):
            ops.move(core, c, busy["id"], "cancelled", {"why": "This edition is already on the channel.", "by": actor})
            busy = None
        if e and not busy:
            op = ins(c, "op", id=new_id("op"), workspace_id=ws, kind="publish", edition_id=e["id"], digest=e["digest"], account_id=a["id"], visibility=x["visibility"], publish_at=now, state=x["visibility"], provider_ref=post,
                     observed={"post": post, "visibility": x["visibility"], "verified": True, "link": x["link"], "marks": x["marks"]}, trace_id=e["trace_id"], created_at=now, updated_at=now, confirmed_at=now)
            ops.log(c, now, op, "", x["visibility"], {"why": "Sent before the recovery by an operation that was lost with the old computer.", "by": actor})
            ops.receipt(core, c, ops.get(c, op), x["visibility"], a["environment"], {"platform": a["platform"], "provider_account": a["external_id"], "post": post, "visibility": x["visibility"], "note": "Found on the channel after a recovery. Its first operation is lost."})
        x["settled"] = {"at": now, "by": actor, "op": op}
        set_meta(c, f"looked:{ws}", json.dumps(d, ensure_ascii=False))
        audit.append(c, now, ws, actor, "recovery.settled", post, {"edition": e["id"] if e else None, "op": op})
        events.emit(c, now, ws, "mode", "", {})
    return {"post": post, "edition": e["id"] if e else None, "op": op}


def finish(core, token: str, ws: str) -> dict:
    """End the read-only state. Only the owner, only when nothing is left to look at in any workspace of theirs."""
    s = core.auth.require(token, ws, "restore")
    if mode(core.store.c) == "replaced":
        raise Denied("Another computer has taken over this installation. This copy stays read-only.", "replaced")
    if mode(core.store.c) != "recovering":
        raise Conflict("There is no recovery to finish.")
    left = [t["text"] for r in core.store.all("SELECT workspace_id FROM membership WHERE principal_id=? AND role='owner'", s["principal_id"]) for t in survey(core, r[0])["todo"]]
    if left:
        raise Conflict("Not finished yet. " + " ".join(left[:3]), "recovery_open", left=left)
    now = core.clock.now()
    with core.store.tx() as c:
        set_meta(c, "mode", "normal")
        audit.append(c, now, ws, s["principal_id"], "recovery.finished", "", {})
        events.emit(c, now, None, "mode", "", {"mode": "normal"})
    core.backup.flush(True)
    return {"mode": "normal"}


def accept_history(core, token: str, ws: str) -> dict:
    """The anchor file is missing or disagrees with the database: an older copy may have been put in place. The owner may go on
    with it, but as after a restore: every authorization is suspended, everyone else is signed out, publishing is stopped."""
    s = core.auth.require(token, ws, "restore")
    problem = core.anchor.problem(core.store.c)
    if not problem:
        raise Conflict("The history agrees with its anchor. There is nothing to accept.")
    v = audit.verify(core.store.c)
    if not v["ok"]:
        raise Conflict(f"The history itself is damaged at decision {v['bad_seq']}. Bring back a backup instead.", "history_damaged")
    core.stop.stop("install", s["principal_id"], s["device"], "The history was accepted by hand. Look at the recovery page, then resume.")
    with core.store.tx() as c:
        core.auth.bump_epoch(c, "History accepted by hand")
        c.execute("UPDATE session SET revoked_at=? WHERE revoked_at IS NULL AND id_hash<>?", (core.clock.now(), s["id"]))
        set_meta(c, "mode", "recovering")
        set_meta(c, "restored", json.dumps({"at": core.clock.now(), "by_hand": True, "why": problem}))
        audit.append(c, core.clock.now(), ws, s["principal_id"], "history.accepted", "", {"problem": problem, "decisions": v["count"]})
    core.anchor.accept(core.store.c)
    return {"decisions": v["count"], "was": problem}
