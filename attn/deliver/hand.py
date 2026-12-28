"""Posting by hand. TikTok, Instagram and Facebook take no posts from a small app, but everybody may post there from their own account.
The app does all of it except the last press: it says yes once for one exact film, has the text and the film ready, and names the page
where the network takes them. What the person says afterwards is kept as what the person said, never as what the network confirmed."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..kernel import audit, events
from ..kernel.clock import DAY, new_id
from ..kernel.db import J, ins, row
from ..kernel.errors import Conflict, Denied, Invalid
from ..kernel.incidents import close_item
from ..kernel.words import cut
from . import accounts, desk, gate, ops, recall

# Where each network takes a film from a computer, and what is special there. The addresses stand only here.
# TikTok and YouTube: asked on 28 December 2026, both answer with their upload page (after signing in). Instagram and Facebook could not be
# asked from the machine this was built on, so their steps name the button as well.
NETWORKS = {
    "tiktok": {"name": "TikTok", "address": "https://www.tiktok.com/tiktokstudio/upload", "steps": ["Drop the film in, or choose it from your Downloads.", "Clear the description and paste the text.", "Press Post."]},
    "instagram": {"name": "Instagram", "address": "https://www.instagram.com/", "steps": ["Press Create (the plus sign) and choose the film from your Downloads.", "Keep the tall 9:16 shape, then paste the text.", "Press Share."]},
    "youtube": {"name": "YouTube", "address": "https://www.youtube.com/upload", "steps": ["Drop the film in, or choose it from your Downloads. Its name becomes the title.", "Paste the text as the description.", "Choose Public at the end, then Publish."]},
    "facebook": {"name": "Facebook", "address": "https://www.facebook.com/reels/create", "steps": ["Add the film from your Downloads. If another page opens, press Reel first.", "Paste the text as the description.", "Press Publish."]},
}
LABEL = "The voice in this film is made by a computer: switch on the label for AI-made content before you post."
MOST = 2200  # letters in one text: the shortest limit among TikTok, Instagram and Facebook
SHOWN = 60
NOTE = "A person said that this is posted. The platform has not confirmed it."
GONE = "A person said that this post is gone. The platform has not confirmed it."


def seed(c, now: int, ws: str) -> int:
    """One destination per network, there from the first minute. Running it again adds only what is missing."""
    test = c.execute("SELECT practice FROM workspace WHERE id=?", (ws,)).fetchone()[0]
    here = {r[0] for r in c.execute("SELECT platform FROM account WHERE workspace_id=? AND adapter='hand'", (ws,))}
    new = [k for k in NETWORKS if k not in here]
    for k in new:
        ins(c, "account", id=new_id("ac"), workspace_id=ws, platform=k, label=NETWORKS[k]["name"], environment="test" if test else "live", adapter="hand", status="connected",
            status_detail="You post there yourself. The app gets the film and the text ready.", visibility_max="public", spacing_ms=0, daily_cap=50, created_at=now)
    if new:
        audit.append(c, now, ws, "system", "account.created", "by hand", {"platforms": new})
        events.emit(c, now, ws, "accounts", "", {})
    return len(new)


# what goes along ----------------------------------------------------------------------------------------------------------------
def filename(title: str) -> str:
    """The title as a file name: YouTube takes it over as the title of the video."""
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title)
    return f"{' '.join(t.split()).strip('. ')[:100].strip('. ') or 'clip'}.mp4"


def _fit(text: str) -> str:
    """Too long for the network: the longest paragraph gets shorter, so the maker's name and the marks stay whole."""
    ps = text.split("\n\n")
    while (over := len("\n\n".join(ps)) - MOST) > 0 and len(max(ps, key=len)) > 80:
        i = ps.index(max(ps, key=len))
        ps[i] = cut(ps[i], max(80, len(ps[i]) - over))
    return "\n\n".join(ps)


def words(e) -> dict[str, str]:
    """The text to paste, for each network."""
    m = json.loads(e["meta"])
    return {k: m["description"] or m["title"] if k == "youtube" else _fit("\n\n".join(x for x in (m["title"], m["description"]) if x)) for k in NETWORKS}


# the places ---------------------------------------------------------------------------------------------------------------------
def places(c, ws: str) -> list[dict]:
    """The networks to choose from. Where a channel is connected, the app posts there itself, and doing it by hand is no longer offered."""
    test = "test" if c.execute("SELECT practice FROM workspace WHERE id=?", (ws,)).fetchone()[0] else "live"
    every = accounts.listing(c, ws)
    auto = [a for a in every if a["adapter"] not in accounts.OWN and a["status"] == "connected" and a["environment"] == test]
    order = list(NETWORKS)
    own = [a for a in every if a["adapter"] == "hand" and a["platform"] not in {x["platform"] for x in auto}]
    return sorted([*own, *auto], key=lambda a: order.index(a["platform"]) if a["platform"] in order else len(order))


def off(core, ws: str) -> list[str]:
    """What the person switched off last time. Everything else is on, so a new network needs no setting."""
    return (core.store.setting(ws, "post_to", {})[0] or {}).get("off", [])


def choose(core, c, ws: str, to: str, on: bool, actor: str, eid: str = "") -> None:
    """One network on or off, for everything that comes, and for the clip that is being posted."""
    accounts.get(c, ws, to)
    v, version = core.store.setting(ws, "post_to", {})
    no = set((v or {}).get("off", []))
    if (to in no) == on:
        core.store.put_setting(c, ws, "post_to", {"off": sorted(no - {to} if on else no | {to})}, version, actor)
    if eid and not on and (o := _open(c, eid, to)) and o["state"] in ("planned", "held", "ready") and not o["dispatched_at"]:
        leave(core, c, ws, o["id"], actor)


def _open(c, eid: str, aid: str) -> dict | None:
    r = c.execute("SELECT id FROM op WHERE edition_id=? AND account_id=? AND kind='publish' AND state NOT IN('failed','cancelled')", (eid, aid)).fetchone()
    return ops.get(c, r[0]) if r else None


def _refused(g: dict) -> Conflict:
    return Conflict(" ".join(h["text"] for h in g["hold"])[:600], "gate", reasons=g["hold"])


# saying yes, and the film -------------------------------------------------------------------------------------------------------------
def turn(core, c, o: dict) -> dict:
    """Is everything in order, right now? Then it is the person's turn. Otherwise the reasons are written down where they can be put right."""
    from . import dispatch
    if o["kind"] == "withdraw":  # taking something down is always allowed
        return ops.move(core, c, o["id"], "ready", {})
    e, a = row(c, "edition", o["workspace_id"], o["edition_id"]), accounts.get(c, o["workspace_id"], o["account_id"])
    g = gate.check(core, c, ws=o["workspace_id"], e=e, account=a, visibility=o["visibility"], publish_at=o["publish_at"], op=o)
    if g["hold"]:
        return dispatch._hold(core, c, o["id"], g["hold"], " ".join(h["text"] for h in g["hold"])[:600])
    if g["wait"]:
        ops.enqueue(core, c, o, g["wait"])
        return o
    return ops.move(core, c, o["id"], "ready", {}, gate=g, stop_epochs=g["epochs"])


def give(core, c, ws: str, eid: str, digest: str, to: str, every: list[str], actor: str, watched: int | None = None) -> dict:
    """One press: yes to exactly this film for the chosen networks, and the film for the first of them. Everything or nothing."""
    e, here = row(c, "edition", ws, eid), {a["id"]: a for a in places(c, ws)}
    if to not in every or not every or any(x not in here for x in every):
        raise Invalid("Choose a network from the list.", field="to")
    if far := [here[x]["label"] for x in every if here[x]["adapter"] != "hand" and e["lang"] not in here[x]["langs"]]:
        raise Invalid(f"{far[0]} does not take this language.", "language_off")
    if (o := _open(c, eid, to)) and o["state"] in (*ops.OUT, "withdrawn"):
        raise Conflict(f"This film is already on {here[to]['label']}.", "already")
    if e["digest"] == digest and e["state"] in ("review", "approved") and gate.language_reviewed(c, ws, e) is None:
        if json.loads(e["script"]).get("kind") != "clip":
            raise Conflict("Somebody who reads this language has to go through the eight points first.", "review", edition=eid)
        desk.review(core, c, ws, eid, digest, actor, "pass", {}, "Said yes to the finished clip." + (f" {watched} % of it was played before." if watched is not None else ""))
    first = None
    for aid in sorted(every, key=lambda x: x != to):
        a, o, own = here[aid], _open(c, eid, aid), here[aid]["adapter"] == "hand"
        if o and o["state"] not in ("planned", "held", "ready"):
            if aid == to:
                raise Conflict(f"The app is sending it to {a['label']} already.", "already")
            continue
        if o and not own and aid != to:
            continue  # on its way, or on hold for a reason that a press for another network does not change
        o = desk.approve(core, c, ws, eid, digest, aid, "public" if own else a["visibility_max"], actor, publish_at=o["publish_at"] if o else None)
        o = turn(core, c, o) if own else o
        if aid != to:
            continue
        if not own or o["state"] != "ready":
            g = gate.check(core, c, ws=ws, e=row(c, "edition", ws, eid), account=a, visibility=o["visibility"], publish_at=o["publish_at"], op=o)
            if g["hold"] or own:
                raise _refused(g)
        first = ops.move(core, c, o["id"], "ready", {"by": actor, "handed": True}, dispatched_at=o["dispatched_at"] or core.clock.now(), attempts=o["attempts"] + 1) if own else o
    return first


def film(core, ws: str, op: str) -> tuple[Path, str]:
    """The file itself. Every rule is asked once more: a stop, a recall or a newer version after the press still counts."""
    from ..produce import studio
    c = core.store.c
    o = ops.get(c, op, ws)
    e, a = row(c, "edition", ws, o["edition_id"]), accounts.get(c, ws, o["account_id"])
    if a["adapter"] != "hand" or o["kind"] != "publish" or o["state"] not in ("ready", "told") or not o["dispatched_at"]:
        raise Conflict("Press Post first.", "not_given")
    g = gate.check(core, c, ws=ws, e=e, account=a, visibility=o["visibility"], op=o)
    if g["hold"]:
        raise _refused(g)
    return studio.blob(core, json.loads(e["files"])["video"]["sha256"]), filename(json.loads(e["meta"])["title"])


# what the person says ------------------------------------------------------------------------------------------------------------------
def up(core, c, ws: str, op: str, actor: str) -> dict:
    """“Yes, it is up”, or “yes, it is gone”. A fact, so it is taken down in writing even while everything is stopped."""
    now, o = core.clock.now(), ops.get(c, op, ws)
    a = accounts.get(c, ws, o["account_id"])
    if a["adapter"] != "hand":
        raise Conflict("The platform itself says what became of this delivery.", "not_by_hand")
    said = {"by": actor, "told_at": now}
    if o["kind"] == "withdraw":
        src = ops.get(c, o["replaces"])
        ops.move(core, c, o["id"], "withdrawn", {"by": actor}, frm=("ready",), observed={**o["observed"], **said})
        ops.move(core, c, src["id"], "withdrawn", {"by": actor, "why": o["observed"].get("why", "")}, observed={**src["observed"], "visibility": "deleted", "gone_at": now})
        ops.receipt(core, c, src, "withdrawn", a["environment"], {"platform": a["platform"], "by": actor, "note": GONE})
        close_item(c, now, ws, f"op:{src['id']}", "Taken down", actor)
        recall.progress(core, c, ws)
        return ops.get(c, op)
    if o["state"] == "told":
        return o  # said twice
    if not o["dispatched_at"]:
        raise Conflict("Press Post first.", "not_given")
    o = ops.move(core, c, op, "told", {"by": actor}, frm=("ready",), observed={**o["observed"], **said})
    ops.receipt(core, c, o, "told", a["environment"], {"platform": a["platform"], "by": actor, "note": NOTE})
    recall.progress(core, c, ws)
    return o


def back(core, c, ws: str, op: str, actor: str) -> dict:
    """The yes was a slip: it is not up after all."""
    o = ops.move(core, c, ops.get(c, op, ws)["id"], "ready", {"by": actor, "why": "It is not up after all."}, frm=("told",))
    recall.progress(core, c, ws)
    return o


def leave(core, c, ws: str, op: str, actor: str) -> dict:
    """Not there, for this clip. Or: the film was handed out, but never posted."""
    o = ops.cancel(core, c, ws, op, actor, "Not posted there.")
    recall.progress(core, c, ws)
    return o


def enough(core, c, ws: str, eid: str, actor: str) -> bool:
    """No further network for this film. True when nothing of it is out, so that it may be put away as a whole."""
    rows = [ops.get(c, r[0]) for r in c.execute("SELECT o.id FROM op o JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND o.edition_id=? AND o.kind='publish' AND (a.adapter='hand' AND o.state IN('planned','held','ready') OR a.adapter NOT IN('hand','export') AND o.state='held' AND o.provider_ref IS NULL)", (ws, eid))]
    if asked := [o for o in rows if o["state"] == "ready" and o["dispatched_at"]]:
        raise Conflict(f"Say first whether it is up on {accounts.get(c, ws, asked[0]['account_id'])['label']}.", "asked", op=asked[0]["id"])
    for o in rows:
        leave(core, c, ws, o["id"], actor)
    return c.execute("SELECT 1 FROM op WHERE edition_id=? AND kind='publish' AND state NOT IN('failed','cancelled')", (eid,)).fetchone() is None


def reads(core, c, ws: str, actor: str, lang: str) -> None:
    """The owner says about themselves: I understand this language. For everybody else the owner decides."""
    from ..produce.studio import NAMES
    m = c.execute("SELECT * FROM membership WHERE workspace_id=? AND principal_id=?", (ws, actor)).fetchone()
    if m is None or m["role"] != "owner":
        raise Denied("Ask the owner to list you as a reader of this language.", "role")
    if lang not in NAMES:
        raise Invalid("Choose a language from the list.", field="lang")
    have = json.loads(m["langs"])
    if lang not in have:
        c.execute("UPDATE membership SET langs=? WHERE workspace_id=? AND principal_id=?", (J([*have, lang]), ws, actor))
        audit.append(c, core.clock.now(), ws, actor, "member.reads", actor, {"lang": lang})
        events.emit(c, core.clock.now(), ws, "people", actor, {})


# the page Post ------------------------------------------------------------------------------------------------------------------------
STACK = ("SELECT e.*,s.angle,s.kind,s.title stitle,s.created_at made FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=? AND s.state='verified' AND e.files LIKE '%\"video\"%' "
         "AND e.revision=(SELECT max(revision) FROM edition WHERE story_id=e.story_id AND lang=e.lang) AND (s.kind='clip' AND e.state='review' OR e.state='approved' AND ({}))")
# approved: a delivery by hand is still open, or a clip is on hold for a connected channel; or it is on its way nowhere, because every network was left out
STILL = ("EXISTS(SELECT 1 FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id=e.id AND o.kind='publish' AND (a.adapter='hand' AND o.state IN('planned','held','ready') OR s.kind='clip' AND a.adapter NOT IN('hand','export') AND o.state='held' AND o.provider_ref IS NULL)) "
         "OR s.kind='clip' AND NOT EXISTS(SELECT 1 FROM op o WHERE o.edition_id=e.id AND o.kind='publish' AND o.state NOT IN('failed','cancelled'))")


def stack(c, ws: str) -> list:
    """Finished films that wait for a person's hand: what is already started first, then the newest recording, its best moment first."""
    rows = c.execute(STACK.format(STILL), (ws,)).fetchall()
    begun = {r[0] for r in c.execute("SELECT DISTINCT o.edition_id FROM op o JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND a.adapter='hand' AND o.kind='publish' AND o.dispatched_at IS NOT NULL AND o.state<>'cancelled'", (ws,))}
    newest: dict[str, int] = {}
    for e in rows:
        f = json.loads(e["angle"]).get("film") or e["story_id"]
        newest[f] = max(newest.get(f, 0), e["made"])
    key = lambda e: (a := json.loads(e["angle"]), a.get("film") or e["story_id"])[1]
    return sorted(rows, key=lambda e: (e["id"] not in begun, -newest[key(e)], key(e), -json.loads(e["angle"]).get("score", 0), e["id"]))


def _line(r, **more) -> dict:
    return {"op": r["id"], "edition": r["edition_id"], "title": json.loads(r["meta"]).get("title", ""), "lang": r["lang"], "platform": r["platform"], "to": r["label"], "how": "hand" if r["adapter"] == "hand" else "auto", "state": r["state"], **more}


def listing(core, c, ws: str, who: str = "") -> dict:
    """Everything the page Post and Home show: the networks, the films that wait, what needs an answer, and what is out."""
    now, no = core.clock.now(), off(core, ws)
    here = places(c, ws)
    last = {r[0]: r[1] for r in c.execute("SELECT account_id,max(dispatched_at) FROM op WHERE workspace_id=? AND kind='publish' AND state IN('told','private','unlisted','public') GROUP BY account_id", (ws,))}
    nets = [{"account": a["id"], "platform": a["platform"], "name": a["label"], "how": "hand" if a["adapter"] == "hand" else "auto", "practice": a["environment"] == "test", "on": a["id"] not in no, "langs": a["langs"], "visibility": a["visibility_max"], "last_at": last.get(a["id"]),
             "address": NETWORKS[a["platform"]]["address"] if a["adapter"] == "hand" and a["environment"] == "live" else "", "steps": NETWORKS[a["platform"]]["steps"] if a["adapter"] == "hand" else []} for a in here]
    m = c.execute("SELECT langs,role FROM membership WHERE workspace_id=? AND principal_id=?", (ws, who)).fetchone() if who else None
    read = json.loads(m["langs"]) if m else []
    rows, first = stack(c, ws), next((a for a in here if a["adapter"] == "hand"), None)
    films = {r["id"]: r["title"] for r in c.execute("SELECT id,title FROM film WHERE workspace_id=?", (ws,))}
    clips = []
    for i, e in enumerate(rows[:SHOWN]):
        s, meta, a = json.loads(e["script"]), json.loads(e["meta"]), json.loads(e["angle"])
        g = gate.check(core, c, ws=ws, e=e, account=first, visibility="public", phase="preview", files=False) if first and i < 12 else {"hold": []}
        mine = {r["platform"] if r["adapter"] == "hand" else r["account_id"]: {"op": r["id"], "account": r["account_id"], "state": r["state"], "why": r["hold_reason"] or "", "handed": bool(r["dispatched_at"]), "at": json.loads(r["observed"]).get("told_at")} for r in
                c.execute("SELECT o.*,a.platform,a.adapter FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id=? AND o.kind='publish' AND o.state NOT IN('failed','cancelled') ORDER BY o.rowid", (e["id"],))}
        left = {r["platform"]: r["state"] for r in c.execute("SELECT o.state,a.platform FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id=? AND o.kind='publish' AND a.adapter='hand' ORDER BY o.created_at,o.rowid", (e["id"],))}
        before = {r["account_id"]: r["dispatched_at"] for r in c.execute(f"SELECT o.account_id,max(o.dispatched_at) dispatched_at FROM op o JOIN edition x ON x.id=o.edition_id WHERE x.story_id=? AND x.lang=? AND x.id<>? AND o.kind='publish' AND o.state IN{ops.OUT} GROUP BY o.account_id", (e["story_id"], e["lang"], e["id"]))}
        clips.append({"id": e["id"], "digest": e["digest"], "version": e["version"], "state": e["state"], "kind": e["kind"], "title": meta["title"], "film": films.get(a.get("film"), ""), "film_id": a.get("film"), "lang": e["lang"], "duration_ms": e["duration_ms"], "made_at": e["updated_at"],
                      "why": a.get("why", []), "name": filename(meta["title"]), "text": words(e), "label": LABEL if meta.get("disclosures", {}).get("ai_voice") else "", "reads": gate.wordless(e) or e["lang"] in read, "ops": mine, "older": before, "left": [k for k, v in left.items() if v == "cancelled" and k not in mine],
                      "hold": [h for h in g["hold"] if h["code"] not in ("language.review", "edition.state")]})
    line = "SELECT o.*,e.meta,e.lang,a.platform,a.label,a.adapter FROM op o JOIN edition e ON e.id=o.edition_id JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND "
    shown = {e["id"] for e in rows}
    asked = [_line(r) for r in c.execute(line + "a.adapter='hand' AND o.kind='publish' AND o.state='ready' AND o.dispatched_at IS NOT NULL ORDER BY o.dispatched_at", (ws,)) if r["edition_id"] not in shown]
    down = [_line(r, why=json.loads(r["observed"]).get("why", ""), link=json.loads((c.execute("SELECT observed FROM op WHERE id=?", (r["replaces"],)).fetchone() or ["{}"])[0]).get("link", "")) for r in c.execute(line + "a.adapter='hand' AND o.kind='withdraw' AND o.state='ready' ORDER BY o.created_at", (ws,))]
    out = [_line(r, at=(json.loads(r["observed"]).get("told_at") or r["confirmed_at"] or r["dispatched_at"]), link=json.loads(r["observed"]).get("link", "")) for r in
           c.execute(line + f"a.adapter<>'export' AND o.kind='publish' AND o.state IN{ops.OUT} ORDER BY coalesce(json_extract(o.observed,'$.told_at'),o.confirmed_at,o.dispatched_at) DESC,o.rowid DESC LIMIT 50", (ws,))]
    making = c.execute("SELECT count(*) FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=? AND s.kind='clip' AND e.state IN('draft','queued','rendering')", (ws,)).fetchone()[0]
    return {"networks": nets, "clips": clips, "more": max(0, len(rows) - SHOWN), "asked": asked, "down": down, "posted": out, "making": making, "now": now}


def waiting(c, ws: str) -> list[dict]:
    """Lines for the inbox: what only a person can finish, because the app never signs in at a network."""
    out = []
    for r in c.execute("SELECT o.*,e.meta,a.label FROM op o JOIN edition e ON e.id=o.edition_id JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND a.adapter='hand' AND o.kind='withdraw' AND o.state='ready' ORDER BY o.created_at", (ws,)):
        out.append({"id": f"down:{r['id']}", "workspace_id": ws, "dedupe": f"down:{r['id']}", "kind": "delivery", "ref_kind": "op", "ref": r["id"], "title": f"Take it down on {r['label']}: {cut(json.loads(r['meta']).get('title', ''), 80)}",
                    "cause": json.loads(r["observed"]).get("why") or "You asked for it.", "impact": "The post stays up until you delete it there. The app has no key to your account.", "next_action": {"label": "Take it down", "view": "post", "ref": r["id"], "needs": "operator"},
                    "severity": "high", "deadline": r["created_at"] + DAY, "cost_micro": None, "opened_at": r["created_at"], "resolved_at": None, "resolution": None, "resolved_by": None})
    return out
