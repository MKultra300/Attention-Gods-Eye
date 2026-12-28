"""What people do with a finished edition: judge the language, approve an exact version for an exact place, or send it back."""
from __future__ import annotations

import json

from ..kernel import audit, events
from ..kernel.clock import HOUR, new_id
from ..kernel.db import ins, row
from ..kernel.errors import Conflict, Denied, Invalid
from ..kernel.words import cut
from .. import flow
from . import accounts, gate, ops

SCORES = ("originality", "accuracy", "promise", "payoff", "pronunciation", "naturalness", "timing", "readability")
APPROVAL_MS = 72 * HOUR


def waiting(c, ws: str, now: int) -> list[dict]:
    """Finished videos nobody has decided on, one line per story, in the shape of an inbox line. It is worked out from the editions each time, so it cannot be older than they are."""
    from ..produce.studio import NAMES
    from . import hand
    out: dict[str, list] = {}
    for e in c.execute("SELECT e.id,e.lang,e.files,e.updated_at,s.id sid,s.title,s.expires_at,s.kind,s.angle FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=? AND e.state='review' AND s.kind<>'clip' AND s.state='verified' AND COALESCE(s.expires_at,?+1)>? ORDER BY e.updated_at", (ws, now, now)):
        if json.loads(e["files"]).get("video"):
            out.setdefault(e["sid"], []).append(e)
    for e in hand.stack(c, ws):  # clips, and films that somebody has begun to post by hand
        out.setdefault(json.loads(e["angle"]).get("film") or e["story_id"], []).append({"id": e["id"], "lang": e["lang"], "updated_at": e["updated_at"], "sid": e["story_id"], "title": e["stitle"], "expires_at": None, "kind": "clip" if e["kind"] == "clip" else "hand"})
    if not out:
        return []
    read = {x for r in c.execute("SELECT m.langs FROM membership m JOIN principal p ON p.id=m.principal_id WHERE m.workspace_id=? AND p.disabled_at IS NULL", (ws,)) for x in json.loads(r["langs"])}
    lines = []
    for sid, es in out.items():
        if es[0]["kind"] in ("clip", "hand"):  # all clips of one recording are one line
            n, clip = len(es), es[0]["kind"] == "clip"
            of = c.execute("SELECT title FROM film WHERE id=?", (sid,)).fetchone()[0] if clip else es[0]["title"]
            lines.append({"id": f"review:{sid}", "workspace_id": ws, "dedupe": f"review:{sid}", "kind": "review", "ref_kind": "film" if clip else "story", "ref": sid, "title": f"{f'{n} clip' + ('' if n == 1 else 's') if clip else 'A film'} ready to post: {cut(of, 80)}",
                          "cause": "Finished. Nothing goes out before you have watched it and pressed Post." if clip else "You said yes to it. It goes out when you post it.", "impact": "It waits as long as you like. Other work continues.", "next_action": {"label": "Watch and post", "view": "post", "ref": es[0]["id"], "needs": "operator"},
                          "severity": "normal", "deadline": None, "cost_micro": None, "opened_at": max(e["updated_at"] for e in es), "resolved_at": None, "resolution": None, "resolved_by": None, "editions": [e["id"] for e in es],
                          "making": c.execute("SELECT count(*) FROM edition e JOIN story s ON s.id=e.story_id WHERE s.kind='clip' AND s.workspace_id=? AND json_extract(s.angle,'$.film')=? AND e.state IN('draft','queued','rendering')", (ws, sid)).fetchone()[0]})
            continue
        say = lambda ls: " and ".join([", ".join(ls[:-1]), ls[-1]] if len(ls) > 1 else ls)  # noqa: E731
        langs, alone = [NAMES[e["lang"]] for e in es], [NAMES[e["lang"]] for e in es if e["lang"] not in read]
        cause = f"Finished in {say(langs)}. Nothing goes out before a person has watched it and said yes." + (f" Nobody here is listed as a reader of {say(alone)}, so {'that one stays' if len(alone) == 1 else 'those stay'} in review." if alone else "")
        lines.append({"id": f"review:{sid}", "workspace_id": ws, "dedupe": f"review:{sid}", "kind": "review", "ref_kind": "edition" if len(es) == 1 else "story", "ref": es[0]["id"] if len(es) == 1 else sid,
                      "title": f"Ready for your yes: {cut(es[0]['title'], 90)}", "cause": cause, "impact": "If nobody decides, the story ends without a post. Other work continues.",
                      "next_action": {"label": "Watch the video" if len(es) == 1 else "Watch the videos", "view": "edition" if len(es) == 1 else "story", "ref": es[0]["id"] if len(es) == 1 else sid, "needs": "operator"},
                      "severity": "high" if es[0]["expires_at"] and es[0]["expires_at"] - now < 3 * HOUR else "normal", "deadline": es[0]["expires_at"], "cost_micro": None, "opened_at": es[0]["updated_at"], "resolved_at": None, "resolution": None, "resolved_by": None,
                      "editions": [e["id"] for e in es], "making": c.execute("SELECT count(*) FROM edition WHERE story_id=? AND state IN('draft','queued','rendering')", (sid,)).fetchone()[0]})
    return lines


def inbox(c, ws: str, now: int) -> list[dict]:
    """Everything that needs a person, the most urgent first. The page, Home, and the alerts read this one list."""
    from . import hand
    box = [{**dict(r), "next_action": json.loads(r["next_action"])} for r in c.execute("SELECT * FROM inbox WHERE workspace_id=? AND resolved_at IS NULL", (ws,))] + waiting(c, ws, now) + hand.waiting(c, ws)
    return sorted(box, key=lambda x: (("critical", "high", "normal").index(x["severity"]) if x["severity"] in ("critical", "high", "normal") else 3, x["deadline"] or 9e18, x["opened_at"], x["id"]))


def _there(e) -> None:
    """Nobody can judge a film that is gone, and no signature may stand under one."""
    if not json.loads(e["files"]).get("video"):
        raise Conflict("The film of this edition was deleted, because something it was made from may no longer be used. Make it again first.", "film_deleted")


def review(core, c, ws: str, edition_id: str, digest: str, reviewer: str, verdict: str, scores: dict, note: str = "") -> str:
    """A person who reads this language has watched this exact file."""
    e, now = row(c, "edition", ws, edition_id), core.clock.now()
    m = c.execute("SELECT langs,role FROM membership WHERE workspace_id=? AND principal_id=?", (ws, reviewer)).fetchone()
    if m is None or e["lang"] not in json.loads(m["langs"]) and not gate.wordless(e):
        raise Denied("Only someone listed as a competent reader of this language can review it.", "language", lang=e["lang"], own=bool(m) and m["role"] == "owner")
    if e["digest"] != digest:
        raise Conflict("This edition changed while you were reviewing. Watch the new version.", "changed", digest=e["digest"])
    if e["state"] not in ("review", "approved"):
        raise Conflict(f"This edition is {e['state']} and cannot be reviewed now.")
    _there(e)
    if verdict not in ("pass", "fail"):
        raise Invalid("Choose pass or send back.")
    plain = not scores and json.loads(e["script"]).get("kind") == "clip"  # people speak for themselves in a clip: whoever posts it has watched it, and there is no translation or computer voice to score
    if not plain and (set(scores) != set(SCORES) or not all(isinstance(v, int) and 1 <= v <= 5 for v in scores.values())):
        raise Invalid("Score all eight points from 1 to 5.")
    if verdict == "pass" and not plain and min(scores[k] for k in ("accuracy", "promise", "pronunciation", "readability")) < 3:
        raise Invalid("Accuracy, promise, pronunciation and readability need at least 3 to pass.")
    if verdict == "fail" and len(note.strip()) < 5:
        raise Invalid("Say what should change.")
    rid = ins(c, "review", id=new_id("rv"), workspace_id=ws, edition_id=edition_id, digest=digest, reviewer=reviewer, reviewer_kind="human", lang=e["lang"], verdict=verdict, scores=scores, note=note[:1000], at=now)
    if verdict == "fail":
        c.execute("UPDATE edition SET state='held',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (f"Sent back by the reviewer: {note[:300]}", now, edition_id))
        revoke(core, c, ws, edition_id, "sent back in review", reviewer)
    audit.append(c, now, ws, reviewer, "edition.reviewed", edition_id, {"digest": digest, "verdict": verdict, "scores": scores})
    events.emit(c, now, ws, "editions", edition_id, {"review": verdict})
    return rid


def revoke(core, c, ws: str, edition_id: str, why: str, actor: str) -> None:
    c.execute("UPDATE approval SET revoked_at=?,revoke_reason=? WHERE edition_id=? AND revoked_at IS NULL", (core.clock.now(), why[:200], edition_id))
    ops.release_edition(core, c, ws, edition_id, why, actor)


def approve(core, c, ws: str, edition_id: str, digest: str, account_id: str, visibility: str, actor: str, *, publish_at: int | None = None, at_platform: bool = False, policy: str = "person", replaces: str | None = None) -> dict:
    """Bind a decision to one file, one account, one visibility and an end date. Then plan the delivery."""
    e, a, now = row(c, "edition", ws, edition_id), accounts.get(c, ws, account_id), core.clock.now()
    if visibility not in accounts.ADAPTERS[a["adapter"]]["visibility"]:
        raise Invalid(f"{a['label']} does not support {visibility}.")
    if e["digest"] != digest:
        raise Conflict("This edition changed after you watched it. Watch the new version before approving.", "changed", digest=e["digest"])
    if e["state"] not in ("review", "approved"):
        raise Conflict(f"This edition is {e['state']} and cannot be approved. {e['hold_reason'] or ''}".strip())
    _there(e)
    if json.loads(e["qc"]).get("verdict") not in ("clean", "look"):
        raise Conflict("The quality checks have not passed.")
    if policy == "person" and gate.language_reviewed(c, ws, e) is None:
        raise Denied("Someone who reads this language must pass this exact version first.", "language_review")
    st = c.execute("SELECT * FROM story WHERE id=?", (e["story_id"],)).fetchone()
    end = min(now + APPROVAL_MS, st["expires_at"] or now + APPROVAL_MS)
    if publish_at is None and (t := flow.usual(c, ws, a, now)) < end:
        publish_at = t  # the usual time of this destination; a story that ends sooner goes now
    if end <= now or (publish_at and publish_at >= end):
        raise Conflict("The story is over before this could go out.")
    c.execute("UPDATE approval SET revoked_at=?,revoke_reason='approved again' WHERE edition_id=? AND account_id=? AND visibility=? AND revoked_at IS NULL", (now, edition_id, account_id, visibility))
    ap = ins(c, "approval", id=new_id("ap"), workspace_id=ws, edition_id=edition_id, digest=digest, account_id=account_id, visibility=visibility, policy=policy, by_principal=actor, at=now, expires_at=end)
    if e["state"] != "approved":
        c.execute("UPDATE edition SET state='approved',hold_reason=NULL,version=version+1,updated_at=? WHERE id=?", (now, edition_id))
    audit.append(c, now, ws, actor, "edition.approved", edition_id, {"approval": ap, "digest": digest, "account": account_id, "visibility": visibility, "until": end, "policy": policy})
    events.emit(c, now, ws, "editions", edition_id, {"state": "approved", "lang": e["lang"]})
    platform = {"at_platform": True} if at_platform and publish_at else {}
    r = c.execute("SELECT id FROM op WHERE edition_id=? AND account_id=? AND kind='publish' AND state='held' AND provider_ref IS NULL", (edition_id, account_id)).fetchone()
    if r and not ops.committed(c, r["id"]):  # it waited and was never sent: it goes on as it is approved now, instead of standing in its own way
        old = ops.get(c, r["id"])["observed"]
        o = ops.move(core, c, r["id"], "planned", {"by": actor, "why": "Approved again"}, digest=digest, visibility=visibility, publish_at=publish_at or now, observed={**{k: v for k, v in old.items() if k != "at_platform"}, **platform}, **({"replaces": replaces} if replaces else {}))
    else:
        o = ops.plan(core, c, ws, c.execute("SELECT * FROM edition WHERE id=?", (edition_id,)).fetchone(), a, visibility, publish_at or now, actor, replaces=replaces, observed=platform)
    ops.enqueue(core, c, o)
    return o


def unapprove(core, c, ws: str, edition_id: str, actor: str) -> None:
    e = row(c, "edition", ws, edition_id)
    if e["state"] != "approved":
        raise Conflict("There is no approval to take back.")
    revoke(core, c, ws, edition_id, "approval taken back", actor)
    c.execute("UPDATE edition SET state='review',version=version+1,updated_at=? WHERE id=?", (core.clock.now(), edition_id))
    audit.append(c, core.clock.now(), ws, actor, "edition.unapproved", edition_id, {})
    events.emit(c, core.clock.now(), ws, "editions", edition_id, {"state": "review"})


def autopilot(core, c, ws: str, edition_id: str) -> list[dict]:
    """For destinations on Autopilot: the service may approve a clean edition, but only inside a grant the owner signed for it and only in languages the owner opened."""
    e, out = row(c, "edition", ws, edition_id), []
    svc = core.auth.service(ws)
    for a in accounts.listing(c, ws):
        if a["mode"] != "autopilot" or e["lang"] not in a["langs"] or a["status"] != "connected":
            continue
        why = []
        if json.loads(e["qc"]).get("verdict") != "clean":
            why.append("The checks want a person to look at this edition.")
        if not flow.opened(c, ws, e["lang"]) and gate.language_reviewed(c, ws, e) is None:
            why.append("This language is not open for Autopilot yet.")
        for act in ("approve", "publish"):
            d = core.auth.check(c, ws=ws, principal=svc, action=act, account=a["id"], environment=a["environment"], visibility=a["visibility_max"], lang=e["lang"])
            why += d.reasons[:1] if not d.ok else []
        if why:
            out.append({"account": a["id"], "left_for_review": why})
            continue
        o = approve(core, c, ws, edition_id, e["digest"], a["id"], a["visibility_max"], svc, policy="autopilot")
        out.append({"account": a["id"], "op": o["id"]})
    return out
