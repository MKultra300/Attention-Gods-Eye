"""Carry one operation to a confirmed end. Every step can be interrupted and repeated: the row says how far we got, the
platform is asked before anything is sent twice, and Stop is checked in the same transaction as each point of no return.

Two points of no return: the last piece of the upload (it creates a private post) and the visibility change (it makes the
post visible). Everything before them can be abandoned without a trace.
"""
from __future__ import annotations

import json

from ..kernel import audit
from ..kernel.clock import HOUR, MINUTE, SECOND, iso
from ..kernel.errors import AttnError, Conflict, Denied, NeedsDecision, Permanent, StaleLease, Transient
from ..kernel.incidents import close_item, open_item
from ..kernel.words import cut
from . import accounts, gate, ops
from .net import NoAnswer

PROVIDER_QUOTA = "provider:youtube:quota"
LOOK_AGAIN = [5 * SECOND, 15 * SECOND, 30 * SECOND, MINUTE, 2 * MINUTE, 5 * MINUTE, 10 * MINUTE]
GIVE_UP = 6 * HOUR


class Halt(Exception):
    """Stop or a recall got there first."""


def provider(core, account: dict):
    if account["adapter"] == "youtube":
        from .youtube import YouTube
        return YouTube(core, account)
    from .export import Export
    return Export(core, account)


def _load(core, op_id: str):
    o = ops.get(core.store.c, op_id)
    e = core.store.one("SELECT * FROM edition WHERE id=?", o["edition_id"])
    return o, e, accounts.get(core.store.c, o["workspace_id"], o["account_id"]), core.store.one("SELECT * FROM story WHERE id=?", e["story_id"])


def handle(core, job) -> dict:
    """The `op.dispatch` job."""
    op_id = job["payload"]["op_id"]
    if job["payload"].get("unschedule"):
        o, e, a, _ = _load(core, op_id)
        return unschedule(core, o, a, json.loads(e["meta"])) if o["state"] == "scheduled" else {"state": o["state"]}
    first = core.store.val("SELECT id FROM job WHERE kind='op.dispatch' AND key LIKE ? AND state='leased' ORDER BY rowid LIMIT 1", f"dispatch:{op_id}:%")
    if first and first != job["id"]:  # someone else is on it: look again shortly
        return again(core, op_id, 5 * SECOND)
    steps = 0
    while steps < 12:
        steps += 1
        o, e, a, st = _load(core, op_id)
        if o["state"] in ("held", "ready", "told", *ops.DONE):
            return {"state": o["state"]}
        if a["adapter"] == "hand":
            from . import hand
            with core.store.tx() as c:
                return {"state": hand.turn(core, c, ops.get(c, op_id))["state"]}
        try:
            r = withdraw(core, o, e, a) if o["kind"] == "withdraw" else export(core, o, e, a, st) if a["adapter"] == "export" else step(core, job, o, e, a)
        except Denied as x:
            if x.code != "consent_revoked":
                raise
            with core.store.tx() as c:
                accounts.set_status(c, core.clock.now(), a["workspace_id"], a["id"], "revoked", x.message)
            r = held(core, o, [{"code": "account.revoked", "text": x.message, "fix": {"label": "Connect the account", "view": "destinations"}}])
        except NeedsDecision as x:
            if x.cause != PROVIDER_QUOTA:
                raise
            return quota(core, op_id, x.message)
        except NoAnswer as x:
            with core.store.tx() as c:
                if ops.get(c, op_id)["state"] == "dispatching" and ops.committed(c, op_id):
                    ops.move(core, c, op_id, "unknown", {"why": str(x)})
            raise Transient(f"{x}. The outcome is checked before anything is repeated.", f"provider:{a['adapter']}") from None
        if r is not None:
            return r
    return again(core, op_id, 5 * SECOND)


def again(core, op_id: str, ms: int, text: str | None = None) -> dict:
    with core.store.tx() as c:
        o = ops.get(c, op_id)
        if text and o["state"] == "planned":
            c.execute("UPDATE op SET hold_reason=? WHERE id=?", (text[:300], op_id))
        ops.enqueue(core, c, o, core.clock.now() + ms)
    return {"state": o["state"], "again_in_ms": ms}


def quota(core, op_id: str, text: str) -> dict:
    """The platform's daily allowance is used up. Nothing is lost: it continues by itself after the platform's midnight."""
    now = core.clock.now()
    at = gate.day_start(gate.day_start(now, gate.PROJECT_DAY) + 26 * HOUR, gate.PROJECT_DAY) + 5 * MINUTE
    with core.store.tx() as c:
        o = ops.get(c, op_id)
        if o["state"] == "dispatching" and not ops.committed(c, op_id):
            o = ops.move(core, c, op_id, "planned", {"why": text}, hold_reason=text)
        else:
            c.execute("UPDATE op SET hold_reason=? WHERE id=?", (text, op_id))
        ops.enqueue(core, c, o, at)
    return {"state": o["state"], "wait": at}


def held(core, o: dict, reasons: list[dict]) -> dict:
    """Stop here and say why. What is already at the platform stays as it is."""
    text = " ".join(r["text"] for r in reasons)[:600]
    with core.store.tx() as c:
        now_ = ops.get(c, o["id"])["state"]
        o = _hold(core, c, o["id"], reasons, text, now_ if now_ in ("private", "unlisted", "public", "scheduled") else "held")
    return {"state": o["state"], "held": [r["code"] for r in reasons]}


def _hold(core, c, op_id: str, reasons: list[dict], text: str, state: str = "held") -> dict:
    now, o = core.clock.now(), ops.get(c, op_id)
    e = c.execute("SELECT * FROM edition WHERE id=?", (o["edition_id"],)).fetchone()
    where = "Nothing was sent." if not o["provider_ref"] else "The upload stays private at the platform."
    o = ops.move(core, c, op_id, state, {"why": text, "codes": [r["code"] for r in reasons]}, hold_reason=text, gate={**o["gate"], "hold": reasons, "at": now})
    exp = c.execute("SELECT expires_at FROM story WHERE id=?", (e["story_id"],)).fetchone()[0]
    fix = next((r["fix"] for r in reasons if r["fix"]), {"label": "Open the delivery", "view": "deliveries"})
    if not all(r["code"] == "stopped" for r in reasons):  # a stop is one decision, not one line per post
        open_item(c, now, o["workspace_id"], f"op:{op_id}", "delivery", "op", op_id, f"Not sent: {cut(json.loads(e['meta']).get('title', ''), 90)}", text, where, {**fix, "ref": op_id}, "high", exp)
    return o


def _alone(core, c, op_id: str, job) -> None:
    """The worker that lost its lease must not write any more."""
    if c.execute("SELECT 1 FROM job WHERE id=? AND fence=? AND state='leased'", (job["id"], job["fence"])).fetchone() is None:
        raise StaleLease("Another worker took over this delivery.")


def step(core, job, o, e, a) -> dict | None:
    if o["state"] == "planned":
        return start(core, o, e, a, job)
    if not o["provider_ref"]:
        return push(core, job, o, e, a)
    if not o["observed"].get("verified"):
        return settle(core, o, e, a)
    if o["state"] == "scheduled" and o["publish_at"] <= core.clock.now():
        return arrived(core, o, a)
    if o["state"] == o["visibility"] or o["state"] == "scheduled":
        return finish(core, o, e, a)
    return release(core, job, o, e, a)


def start(core, o, e, a, job) -> dict | None:
    with core.store.tx() as c:
        o = ops.get(c, o["id"])
        if o["state"] != "planned":
            return None
        at_platform = o["observed"].get("at_platform")
        e = c.execute("SELECT * FROM edition WHERE id=?", (o["edition_id"],)).fetchone()
        g = gate.check(core, c, ws=o["workspace_id"], e=e, account=accounts.get(c, o["workspace_id"], o["account_id"]), visibility=o["visibility"], publish_at=None if at_platform else o["publish_at"], op=o)
        if g["hold"]:
            _hold(core, c, o["id"], g["hold"], " ".join(h["text"] for h in g["hold"])[:600])
            return {"state": "held", "held": [h["code"] for h in g["hold"]]}
        now = core.clock.now()
        if g["wait"]:
            c.execute("UPDATE op SET hold_reason=?,gate=?,updated_at=? WHERE id=?", (f"Waiting until {iso(g['wait'])[:16].replace('T', ' ')} UTC. {' '.join(g['notes'][-1:])}", json.dumps(g), now, o["id"]))
            ops.enqueue(core, c, o, g["wait"])
            return {"state": "planned", "wait": g["wait"]}
        b = c.execute("SELECT id FROM budget WHERE workspace_id=? AND ends_at>? ORDER BY ends_at DESC LIMIT 1", (o["workspace_id"], now)).fetchone()
        if b:  # YouTube charges nothing per upload; the ledger still shows that it was considered
            r = core.budget.reserve(c, b["id"], o["id"], f"Delivery to {a['label']}", 0)
            if r["state"] == "held":
                _hold(core, c, o["id"], [{"code": "budget", "text": r["reason"], "fix": {"label": "Review the budget", "view": "money"}}], r["reason"])
                return {"state": "held", "held": ["budget"]}
        close_item(c, now, o["workspace_id"], f"op:{o['id']}", "Sent", "system")
        ops.move(core, c, o["id"], "dispatching", {"grant": g["grant_id"]}, attempts=o["attempts"] + 1, fence=job["fence"], stop_epochs=g["epochs"], gate=g, dispatched_at=o["dispatched_at"] or now)
    return None


def _halted(core, o, text: str) -> dict:
    return held(core, o, [{"code": "stopped", "text": text, "fix": {"label": "Check again and send", "do": "op.retry"}}])


def push(core, job, o, e, a) -> dict | None:
    """Upload, or find out what became of the last try."""
    from ..produce import studio
    p, ws, vault = provider(core, a), o["workspace_id"], core.vault
    meta, video = json.loads(e["meta"]), studio.blob(core, json.loads(e["files"])["video"]["sha256"])
    size, name = video.stat().st_size, f"session:{o['id']}"
    committed = ops.committed(core.store.c, o["id"])
    here = None
    if o["session_ref"]:
        here = p.ask(vault.get_secret(ws, name), size)
        if here["state"] == "gone":
            seen = p.find(o["id"])
            if seen:
                here = {"state": "done", "post": seen["post"]}
            elif committed:
                looks = core.store.val("SELECT count(*) FROM op_event WHERE op_id=? AND detail LIKE '%\"looked\"%'", o["id"])
                if looks < 3:
                    with core.store.tx() as c:
                        ops.move(core, c, o["id"], "unknown", {"looked": looks + 1, "why": "The platform forgot this upload and the post is not listed yet."})
                    return again(core, o["id"], (looks + 1) * MINUTE)
                return held(core, o, [{"code": "unknown", "text": "The platform forgot this upload after we sent all of it, and the post does not show up. Look at the channel before sending again.", "fix": {"label": "I checked: send again", "do": "op.resend", "needs": "owner"}}])
            else:
                here = None  # it never had the whole file, so no post can exist
    if here is None:
        with core.store.tx() as c:
            _alone(core, c, o["id"], job)
            blocked, why, _ = core.stop.blocked(c, ws, a["id"])
        if blocked:
            return _halted(core, o, f"{why} Nothing was sent.")
        r = before_first(core, p, o)
        if r is not None:
            return r
        s = p.begin(o, e, meta, size)
        vault.put_secret(ws, name, s)
        with core.store.tx() as c:
            _alone(core, c, o["id"], job)
            ops.move(core, c, o["id"], "dispatching", {"session": "opened"}, session_ref="vault")
        here = {"state": "partial", "next": 0}
    if here["state"] == "partial":
        if o["state"] == "unknown":
            with core.store.tx() as c:
                ops.move(core, c, o["id"], "dispatching", {"why": f"The platform has {here['next']} of {size} bytes. Continuing there."})

        def before(last: bool) -> None:
            with core.store.tx() as c:
                _alone(core, c, o["id"], job)
                blocked, why, epochs = core.stop.blocked(c, ws, a["id"])
                now_ = ops.get(c, o["id"])
                ap = c.execute("SELECT state,digest FROM edition WHERE id=?", (o["edition_id"],)).fetchone()
                if blocked or epochs != now_["stop_epochs"]:
                    raise Halt(why or "A stop happened while this was uploading.")
                if now_["state"] != "dispatching" or ap["state"] != "approved" or ap["digest"] != o["digest"]:
                    raise Halt("The edition was recalled or replaced while it was uploading.")
                if last:
                    ops.log(c, core.clock.now(), o["id"], "dispatching", "dispatching", {"commit": "upload"})
        try:
            here = p.send(vault.get_secret(ws, name), video, here["next"], size, before)
        except Halt as x:
            return _halted(core, o, f"{x} The upload was cut off before it was complete, so no post exists.")
        if here["state"] != "done":
            return again(core, o["id"], 5 * SECOND)
    with core.store.tx() as c:
        ops.move(core, c, o["id"], "uploaded", {"post": here["post"]}, provider_ref=here["post"], observed={**o["observed"], "post": here["post"]})
        ops.receipt(core, c, o, "accepted", a["environment"], {"platform": a["platform"], "provider_account": a["external_id"], "post": here["post"], "note": "The platform has the whole file. This does not prove who can see it."})
    vault.delete_secret(ws, name)
    return None


def before_first(core, p, o) -> dict | None:
    """Two questions before a first upload. Does the other disk know that we are about to send? Is this edition already on the
    channel, sent by an operation we no longer remember (a lost disk, an old copy)? Neither may end in a second post."""
    try:
        core.backup.flush()
    except OSError as x:
        return held(core, o, [{"code": "backup.unreachable", "text": f"The backup disk did not take the record of this delivery ({type(x).__name__}). Nothing was sent.", "fix": {"label": "Choose the backup folder", "view": "recovery"}}])
    ours = {p.tag(r[0]) for r in core.store.all("SELECT id FROM op WHERE account_id=?", o["account_id"])}
    for v in p.recent():
        if p.tag(o["id"]) in v["marks"]:  # we did send it, and forgot
            with core.store.tx() as c:
                ops.move(core, c, o["id"], "uploaded", {"post": v["post"], "why": "Found on the channel."}, provider_ref=v["post"], observed={**o["observed"], "post": v["post"]})
            return again(core, o["id"], 0)
        if p.film(o["digest"]) in v["marks"] and not ours & set(v["marks"]) and not o["observed"].get("twin_ok"):
            return held(core, o, [{"code": "already_posted", "text": f"This exact edition is already on the channel ({p.link(v['post'])}, {v['visibility']}), sent by an operation this installation does not know. Nothing was sent.",
                                   "fix": {"label": "Open recovery", "view": "recovery"}}])
    return None


def settle(core, o, e, a) -> dict | None:
    """Wait for processing, then compare what the platform shows with what was approved."""
    p, meta = provider(core, a), json.loads(e["meta"])
    v, n = p.look(o["provider_ref"]), core.store.val("SELECT count(*) FROM op_event WHERE op_id=? AND detail LIKE '%\"poll\"%'", o["id"])
    if v is None or v["state"] == "processing":
        if core.clock.now() - (o["dispatched_at"] or 0) > GIVE_UP:
            raise Permanent("The platform has been processing this for six hours.", "provider:youtube:processing")
        with core.store.tx() as c:
            ops.move(core, c, o["id"], "processing", {"poll": n + 1})
        return again(core, o["id"], LOOK_AGAIN[min(n, len(LOOK_AGAIN) - 1)])
    if v["state"] == "failed":
        with core.store.tx() as c:
            ops.move(core, c, o["id"], "failed", {"why": f"The platform rejected the video: {v['why'] or 'no reason given'}."}, observed={**o["observed"], **v})
            open_item(c, core.clock.now(), o["workspace_id"], f"op:{o['id']}", "delivery", "op", o["id"], f"Rejected: {cut(meta['title'], 90)}", f"The platform rejected the video ({v['why'] or 'no reason given'}).", "Nobody can see it. Other posts continue.", {"label": "Open the delivery", "view": "deliveries", "ref": o["id"]}, "high")
        return {"state": "failed"}
    wrong = [w for w, bad in (("it is on another channel", v["account"] != a["external_id"]), ("the title differs", v["title"] != meta["title"]), ("our mark is missing", not v["marked"])) if bad]
    if v["visibility"] != "private":
        p.show(o["provider_ref"], "private", meta)
        v = p.look(o["provider_ref"]) or v
        with core.store.tx() as c:
            core.incidents.report(c, o["workspace_id"], f"rights:visibility:{a['id']}", "The platform showed a post more widely than we asked. It was set back to private.", None, {"op": o["id"]})
        if v["visibility"] != "private":
            wrong.append(f"it is {v['visibility']} although we asked for private")
    if wrong:
        with core.store.tx() as c:
            o2 = _hold(core, c, o["id"], [{"code": "mismatch", "text": f"The post at the platform is not what was approved: {', '.join(wrong)}.", "fix": {"label": "Open the delivery", "view": "deliveries"}}], f"The post at the platform is not what was approved: {', '.join(wrong)}.")
        return {"state": o2["state"], "held": ["mismatch"]}
    extra, (stopped, why, _) = {}, core.stop.blocked(core.store.c, o["workspace_id"], a["id"])
    if stopped:
        extra = {"note": f"Cover and captions were not attached. {why}"}
    elif not o["observed"].get("extras"):
        files = json.loads(e["files"])
        from ..produce import studio
        try:
            extra = {"cover": p.cover(o["provider_ref"], studio.blob(core, files["cover"]["sha256"])), "subtitles": p.subtitles(o["provider_ref"], studio.blob(core, files["subtitles"]["sha256"]), e["lang"])}
        except (AttnError, NoAnswer) as x:
            extra = {"note": f"Cover or captions not attached: {x}"}
    with core.store.tx() as c:
        ops.move(core, c, o["id"], "private", {"visibility": "private", "post": o["provider_ref"]}, observed={**o["observed"], **v, "extras": extra or o["observed"].get("extras"), "verified": True}, confirmed_at=core.clock.now())
        ops.receipt(core, c, o, "private", a["environment"], {"platform": a["platform"], "provider_account": v["account"], "post": v["post"], "visibility": "private", "status": v["state"], "synthetic_label": v["synthetic"], "extras": extra,
                                                              "note": "Seen on the platform as private. This proves a private post only."})
    return None


def finish(core, o, e, a) -> dict:
    """Reached the approved visibility. Close what this replaces and tell a recall that is waiting for it."""
    from . import recall
    with core.store.tx() as c:
        if a["environment"] == "live" or a["adapter"] == "youtube":
            b = c.execute("SELECT 1 FROM reservation WHERE op_key=? AND state='reserved'", (o["id"],)).fetchone()
            if b:
                core.budget.settle(c, o["id"], 0, note="No charge")
        close_item(c, core.clock.now(), o["workspace_id"], f"op:{o['id']}", "Delivered", "system")
        recall.progress(core, c, o["workspace_id"])
    return {"state": o["state"], "post": o["provider_ref"]}


def release(core, job, o, e, a) -> dict | None:
    """Make it visible, after asking every question again."""
    p, meta, at_platform = provider(core, a), json.loads(e["meta"]), o["observed"].get("at_platform") and o["publish_at"] > core.clock.now()
    if o["state"] == "unknown":  # the last change got no answer: look first
        v = p.look(o["provider_ref"])
        if v and (v["visibility"] == o["visibility"] or (v["publish_at"] and at_platform)):
            return shown(core, o, a, v)
    with core.store.tx() as c:
        _alone(core, c, o["id"], job)
        e = c.execute("SELECT * FROM edition WHERE id=?", (o["edition_id"],)).fetchone()
        g = gate.check(core, c, ws=o["workspace_id"], e=e, account=accounts.get(c, o["workspace_id"], o["account_id"]), visibility=o["visibility"], op=o, phase="release")
        if g["hold"]:
            text = " ".join(h["text"] for h in g["hold"])[:600]
            if o["state"] == "unknown":
                ops.move(core, c, o["id"], "private", {"why": "Looked again: still private."})
            _hold(core, c, o["id"], g["hold"], text, "private")
            return {"state": "private", "held": [h["code"] for h in g["hold"]]}
        ops.log(c, core.clock.now(), o["id"], o["state"], o["state"], {"commit": "release", "visibility": o["visibility"]})
        c.execute("UPDATE op SET stop_epochs=? WHERE id=?", (json.dumps(g["epochs"]), o["id"]))
    try:
        p.show(o["provider_ref"], o["visibility"], meta, o["publish_at"] if at_platform else None)
    except NoAnswer as x:
        with core.store.tx() as c:
            ops.move(core, c, o["id"], "unknown", {"why": f"{x}. The visibility may have changed."})
        return None
    v = p.look(o["provider_ref"])
    if v and (v["visibility"] == o["visibility"] or (at_platform and v["publish_at"])):
        return shown(core, o, a, v)
    raise Transient("The platform has not confirmed the new visibility yet.", f"provider:{a['adapter']}")


def shown(core, o, a, v) -> None:
    state = "scheduled" if v["publish_at"] and v["visibility"] == "private" else v["visibility"]
    p = provider(core, a)
    with core.store.tx() as c:
        ops.move(core, c, o["id"], state, {"visibility": state, "post": v["post"]}, observed={**o["observed"], **v, "link": p.link(v["post"])}, confirmed_at=core.clock.now())
        ops.receipt(core, c, o, state, a["environment"], {"platform": a["platform"], "provider_account": v["account"], "post": v["post"], "visibility": v["visibility"], "publish_at": v["publish_at"], "status": v["state"], "link": p.link(v["post"]), "synthetic_label": v["synthetic"]})
    return None


def export(core, o, e, a, st) -> dict | None:
    with core.store.tx() as c:
        o = ops.get(c, o["id"])
        if o["state"] not in ("planned", "dispatching"):
            return {"state": o["state"]}
        g = gate.check(core, c, ws=o["workspace_id"], e=e, account=a, visibility="private", op=o)
        if g["hold"]:
            _hold(core, c, o["id"], g["hold"], " ".join(h["text"] for h in g["hold"])[:600])
            return {"state": "held", "held": [h["code"] for h in g["hold"]]}
        if o["state"] == "planned":
            ops.move(core, c, o["id"], "dispatching", {}, attempts=o["attempts"] + 1, stop_epochs=g["epochs"], gate=g, dispatched_at=core.clock.now())
        src = [r[0] for r in c.execute("SELECT s.key FROM edition_dep d JOIN source s ON s.id=d.ref WHERE d.edition_id=? AND d.kind='source' ORDER BY s.key", (e["id"],))]
    r = provider(core, a).deliver(o, e, st, g["notes"], src)
    with core.store.tx() as c:
        ops.move(core, c, o["id"], "private", {"folder": o["id"]}, provider_ref=r["post"], observed={"verified": True, "bytes": r["bytes"], "package": True}, confirmed_at=core.clock.now())
        ops.receipt(core, c, o, "package", "live", {"platform": "export", "post": o["id"], "bytes": r["bytes"], "note": "A folder on this computer. Nothing was posted anywhere."})
    return {"state": "private", "package": o["id"]}


def arrived(core, o, a) -> dict | None:
    """The platform was to publish this by itself. Ask whether it did."""
    v = provider(core, a).look(o["provider_ref"])
    if v and v["visibility"] == o["visibility"]:
        shown(core, o, a, v)
        return None
    if core.clock.now() - o["publish_at"] > HOUR:
        return held(core, o, [{"code": "late", "text": "The platform has not published this at the planned time.", "fix": {"label": "Open the delivery", "view": "deliveries"}}])
    return again(core, o["id"], MINUTE)


def unschedule(core, o, a, meta) -> dict:
    """Stop takes back what the platform would otherwise publish by itself. It only ever makes a post less visible."""
    p = provider(core, a)
    v = p.look(o["provider_ref"])
    if v and v["visibility"] == "private" and v["publish_at"]:
        p.show(o["provider_ref"], "private", meta)
        v = p.look(o["provider_ref"])
    with core.store.tx() as c:
        if v and v["visibility"] == "private" and not v["publish_at"]:
            ops.move(core, c, o["id"], "private", {"why": "Stopped: the platform confirmed that the schedule is cancelled."}, observed={**o["observed"], **v}, hold_reason="Stopped. The platform’s schedule is cancelled; the post stays private.")
            ops.receipt(core, c, o, "schedule_cancelled", a["environment"], {"platform": a["platform"], "post": v["post"], "visibility": "private", "publish_at": None})
            return {"state": "private"}
        if v and v["visibility"] == "public":
            ops.move(core, c, o["id"], "public", {"why": "It was already public when the stop reached the platform."}, observed={**o["observed"], **v})
            return {"state": "public"}
    raise Transient("The platform has not confirmed that the schedule is cancelled.", f"provider:{a['adapter']}")


def on_stop(core, ws: str, account: str | None = None) -> int:
    """After a stop commits: ask the platform to cancel every scheduled post it holds for us."""
    n = 0
    for r in core.store.all("SELECT * FROM op WHERE workspace_id=? AND state='scheduled'" + (" AND account_id=?" if account else ""), *((ws, account) if account else (ws,))):
        with core.store.tx() as c:
            core.jobs.enqueue(c, ws, "op.dispatch", f"unschedule:{r['id']}:{core.clock.now()}", {"op_id": r["id"], "unschedule": True}, priority=1, trace_id=r["trace_id"])
        n += 1
    return n


def withdraw(core, o, e, a) -> dict | None:
    """Take a post down. Allowed during a stop, because it only reduces what people can see. Needs its own authority."""
    from . import recall
    src = ops.get(core.store.c, o["replaces"])
    who, delete = o["observed"].get("by"), bool(o["observed"].get("delete"))
    if o["state"] == "planned":
        with core.store.tx() as c:
            d = core.auth.check(c, ws=o["workspace_id"], principal=who, action="withdraw", account=a["id"], environment=a["environment"], visibility="private", lang=e["lang"])
            if not d.ok and a["adapter"] != "export":
                _hold(core, c, o["id"], [{"code": "authority", "text": d.reasons[0], "fix": {"label": "Ask the owner to authorize", "view": "destinations", "needs": "owner"}}], d.reasons[0])
                return {"state": "held", "held": ["authority"]}
            ops.move(core, c, o["id"], "dispatching", {"grant": d.grant_id}, attempts=o["attempts"] + 1, dispatched_at=core.clock.now())
        return None
    p, post = provider(core, a), src["provider_ref"]
    if a["adapter"] == "export":
        if not p.remove(src["id"]):
            raise Transient("The package could not be removed.", "disk")
        proof = {"platform": "export", "post": src["id"], "note": "The folder was removed from this computer. Copies made by hand are not known."}
    else:
        v = p.look(post)
        if v and (delete or v["visibility"] != "private" or v["publish_at"]):
            p.remove(post) if delete else p.show(post, "private", json.loads(e["meta"]))
            v = p.look(post)
        if v and (delete or v["visibility"] != "private"):
            raise Transient("The platform has not confirmed the withdrawal yet.", f"provider:{a['adapter']}")
        proof = {"platform": a["platform"], "provider_account": a["external_id"], "post": post, "visibility": "deleted" if v is None else "private"}
    with core.store.tx() as c:
        ops.move(core, c, o["id"], "withdrawn", {"by": who}, provider_ref=post, confirmed_at=core.clock.now(), observed={**o["observed"], **proof})
        ops.move(core, c, src["id"], "withdrawn", {"by": who, "why": o["observed"].get("why", ""), "visibility": proof.get("visibility", "removed")}, observed={**src["observed"], "visibility": proof.get("visibility", "removed")})
        ops.receipt(core, c, src, "withdrawn", a["environment"], proof)
        close_item(c, core.clock.now(), o["workspace_id"], f"op:{src['id']}", "Withdrawn", who or "system")
        recall.progress(core, c, o["workspace_id"])
    return {"state": "withdrawn"}


def ask_withdraw(core, c, ws: str, op_id: str, actor: str, why: str, delete: bool = False) -> dict:
    """Hide a post, or delete it for good. Asking again after it was hidden can still delete it."""
    src = ops.get(c, op_id, ws)
    hidden = src["state"] == "withdrawn" and src["observed"].get("visibility") == "private"
    if src["state"] not in ops.OUT and src["state"] != "unknown" and not (delete and hidden):
        raise Conflict("There is nothing at the platform to withdraw.")
    e = c.execute("SELECT * FROM edition WHERE id=?", (src["edition_id"],)).fetchone()
    a = accounts.get(c, ws, src["account_id"])
    want = {"by": actor, "why": why[:300], "delete": delete}
    open_ = c.execute("SELECT id,state,observed FROM op WHERE replaces=? AND kind='withdraw' AND state NOT IN('failed','cancelled')", (op_id,)).fetchone()
    if open_:
        o = ops.get(c, open_["id"])
        want["delete"] = delete or bool(o["observed"].get("delete"))
        o = ops.move(core, c, o["id"], "planned" if o["state"] in ("held", "withdrawn") else o["state"], {"by": actor, "delete": want["delete"]}, observed={**o["observed"], **want})  # authority may have arrived since
    else:
        o = ops.plan(core, c, ws, e, a, "private", 0, actor, kind="withdraw", replaces=op_id, observed=want)
    if a["adapter"] == "hand":  # the app has no key to that account: the person who posted takes it down
        return ops.move(core, c, o["id"], "ready", {"by": actor}) if o["state"] == "planned" else o
    ops.enqueue(core, c, o)
    return o


def retry(core, c, ws: str, op_id: str, actor: str) -> dict:
    """A person says: check again and send. Everything is asked again; nothing is assumed."""
    o = ops.get(c, op_id, ws)
    if o["state"] == "held":
        n = "dispatching" if o["provider_ref"] else "planned"
        if n == "planned":
            o = ops.move(core, c, op_id, "planned", {"by": actor})
        else:
            o = ops.move(core, c, op_id, "private", {"by": actor})
    ops.enqueue(core, c, o)
    audit.append(c, core.clock.now(), ws, actor, "op.retry", op_id, {})
    return o


def resend(core, c, ws: str, op_id: str, actor: str) -> dict:
    """The owner looked at the channel and found no post. Only then may the file be sent under a new operation."""
    o = ops.get(c, op_id, ws)
    if o["state"] not in ("held", "unknown") or o["provider_ref"]:
        raise Conflict("Only a delivery with an unknown outcome can be sent again this way.")
    e = c.execute("SELECT * FROM edition WHERE id=?", (o["edition_id"],)).fetchone()
    ops.move(core, c, op_id, "failed", {"by": actor, "why": "The owner checked the channel: no post exists."})
    n = ops.plan(core, c, ws, e, accounts.get(c, ws, o["account_id"]), o["visibility"], o["publish_at"], actor, replaces=o["replaces"])
    ops.enqueue(core, c, n)
    return n


def sweep(core) -> int:
    """Nothing stays in between for long: unfinished deliveries without a next step are looked at again, and scheduled posts are confirmed.
    A delivery whose tries are used up is left to the person who owns the incident."""
    from . import recall
    now, n = core.clock.now(), 0
    for r in core.store.all("SELECT * FROM op WHERE (state IN('dispatching','unknown','uploaded','processing') AND updated_at<?) OR (state='scheduled' AND publish_at<? AND updated_at<?)", now - 10 * MINUTE, now, now - 5 * MINUTE):
        last = core.store.val("SELECT state FROM job WHERE kind='op.dispatch' AND json_extract(payload,'$.op_id')=? ORDER BY rowid DESC LIMIT 1", r["id"])
        if last not in ("queued", "leased", "failed", "held"):
            with core.store.tx() as c:
                c.execute("UPDATE op SET updated_at=? WHERE id=?", (now, r["id"]))
                ops.enqueue(core, c, dict(r))
            n += 1
    for w in core.store.all("SELECT DISTINCT workspace_id w FROM recall WHERE closed_at IS NULL"):
        with core.store.tx() as c:
            recall.progress(core, c, w["w"])
    return n


def reconcile(core, job) -> dict:
    """Compare what we believe with what the platforms show. Differences become decisions, not silent fixes."""
    ws, seen, odd = job["workspace_id"], 0, 0
    for r in core.store.all("SELECT * FROM op WHERE workspace_id=? AND kind='publish' AND state IN('scheduled','private','unlisted','public') AND provider_ref IS NOT NULL AND json_extract(observed,'$.verified') ORDER BY confirmed_at DESC LIMIT 50", ws):
        a = accounts.get(core.store.c, ws, r["account_id"])
        if a["adapter"] in accounts.OWN or a["status"] != "connected":
            continue
        o, v = ops.get(core.store.c, r["id"]), None
        try:
            v = provider(core, a).look(r["provider_ref"])
        except NoAnswer as x:
            raise Transient(str(x), f"provider:{a['adapter']}") from None
        seen += 1
        now_ = "withdrawn" if v is None else "scheduled" if v["publish_at"] and v["visibility"] == "private" else v["visibility"]
        if now_ != o["state"]:
            odd += 1
            with core.store.tx() as c:
                expected = o["state"] == "scheduled" and now_ == "public"
                ops.move(core, c, o["id"], now_, {"why": "Published by the platform at the scheduled time." if expected else "Changed at the platform, not by this app."}, observed={**o["observed"], **(v or {"visibility": "deleted"})})
                ops.receipt(core, c, o, now_, a["environment"], {"platform": a["platform"], "provider_account": a["external_id"], "post": r["provider_ref"], "visibility": (v or {}).get("visibility", "deleted")})
                if not expected:
                    open_item(c, core.clock.now(), ws, f"drift:{o['id']}", "delivery", "op", o["id"], "A post changed outside this app", f"We had it as {ops.SAY[o['state']].lower()}; the platform shows {ops.SAY[now_].lower()}.", "The record now matches the platform.", {"label": "Open the delivery", "view": "deliveries", "ref": o["id"]}, "high")
    return {"looked": seen, "different": odd}


