"""Networks that take the link of a clip from the app itself: one press sends to all of them at once, or the best clip goes out by itself, day and night.

Somebody connects a place once and signs for it: links of clips, at this one place, so many a day, for ninety days. From then on one rule stands above the
others: rather one post too few than one twice. Before anything leaves, its row says `sending` and the backup has it. What is unclear after that is not tried
again by itself, unless the network knows our mark and takes the same post only once."""
from __future__ import annotations

import json
import re

from ..deliver import accounts, open as nets
from ..kernel import audit, events
from ..kernel.clock import DAY, HOUR, MINUTE, new_id
from ..kernel.db import J, bump, ins, row
from ..kernel.errors import Conflict, Invalid, Wait
from ..kernel.incidents import close_item, open_item
from . import board, costs, pen, share

# (every, out of which list, how it is called)
WHEN = {"press": (0, "", "Only when I press Share"), "hour": (HOUR, "hour", "Every hour, the best of the hour"), "3h": (3 * HOUR, "day", "Every 3 hours, the best of the day"), "6h": (6 * HOUR, "day", "Every 6 hours, the best of the day"),
        "day": (DAY, "day", "Once a day, the best of the day"), "week": (7 * DAY, "week", "Once a week, the best of the week")}
DAYS, A_DAY = 90, 50  # one signature holds for ninety days and fifty posts a day; 90 times 50 is also the total that it names
OLD, FRESH, SLACK, SOON = 6 * HOUR, 2 * HOUR, 10 * MINUTE, 7 * DAY
HOLD = 8_000  # so long a press waits, so that Undo is in time
MARK = {"bluesky": OLD, "buffer": OLD, "mastodon": 55 * MINUTE}  # so long a network that knows our mark still knows it, or lets us look whether the post is there


# what may leave ------------------------------------------------------------------------------------------------------------
def when(a: dict) -> str:
    return next((k for k, w in WHEN.items() if w[0] == a["spacing_ms"]), "day") if a["mode"] == "autopilot" else "press"


def _grant(core, c, ws: str, aid: str):
    """The permission that counts, as (until, suspended), or nothing."""
    g = c.execute("SELECT * FROM grant_ WHERE workspace_id=? AND account_id=? AND revoked_at IS NULL ORDER BY issued_at DESC,rowid DESC LIMIT 1", (ws, aid)).fetchone()
    return g and (g["expires_at"], g["epoch"] != core.auth.epoch(c))


def why_not(core, c, ws: str, a: dict, sid: str = "") -> str:
    """Why nothing leaves for this place right now, or nothing. `sid` is the post in question, when there is one."""
    if a["status"] != "connected":
        return a["status_detail"] or "It is not connected."
    stopped, why, _ = core.stop.blocked(c, ws, a["id"])
    if stopped:
        return why.split(":")[0].rstrip(".") + "."
    if no := costs.bar(core, c, ws, a, sid):
        return no
    if not core.vault.has_secret(ws, f"line:{a['id']}"):
        return "Its key is not on this computer. Connect it again."
    d = core.auth.check(c, ws=ws, principal=core.auth.service(ws), action="publish", account=a["id"], environment="live", visibility="public", lang="*")
    return "" if d.ok else d.reasons[0]


# connecting ------------------------------------------------------------------------------------------------------------------
def _choice(w: str, langs: list) -> None:
    if w not in WHEN:
        raise Invalid("Choose how often from the list.", field="when")
    if any(la not in share.LANG for la in langs):
        raise Invalid("Choose languages from the list.", field="langs")


def _sign(core, token: str, phrase: str, ws: str, aid: str) -> None:
    """One narrow permission for the app at this one place. An older one ends with it."""
    now = core.clock.now()
    g = core.auth.issue_grant(token, phrase, ws, core.auth.service(ws), "publish", aid, environment="live", visibility=["public"], languages=["*"], limits={"per_day": A_DAY, "total": A_DAY * DAYS}, starts_at=now, expires_at=now + DAYS * DAY)
    _take_back(core, token, ws, aid, "A newer one took its place.", g["id"])


def _take_back(core, token: str, ws: str, aid: str, why: str, but: str = "") -> None:
    for r in core.store.all("SELECT id FROM grant_ WHERE workspace_id=? AND account_id=? AND revoked_at IS NULL AND id<>?", ws, aid, but):
        core.auth.revoke_grant(token, ws, r["id"], why)


_who = lambda label: re.sub(r"^(?:X|Facebook|LinkedIn|Threads|Bluesky|Mastodon) ", "", label).strip("@").lower()  # the account itself, whichever door it stands behind


def _elsewhere(core, ws: str, p: dict, kind: str) -> str:
    """Through which other door the app serves this very account already, or nothing."""
    a = next((a for a in accounts.lines(core.store.c, ws) if a["adapter"] != kind and a["platform"] == p["platform"] and _who(a["label"]) == _who(p["label"])), None)
    return "" if a is None else "through Buffer" if a["adapter"] == "buffer" else "directly"


def too_often(kind: str, a_month: int, w: str) -> bool:
    """More than Buffer's free plan takes in a month: it would go well for some days and then stand still for the rest."""
    return kind == "buffer" and not a_month and bool(WHEN[w][0]) and DAY // WHEN[w][0] > costs.takes(False)


def connect(core, token: str, phrase: str, ws: str, kind: str, form: dict, w: str = "press", langs: list | tuple = ()) -> dict:
    """Try the key, sign, lock the key away. The same place connected again is the same place: what is there already does not go there twice. One key of Buffer opens several places, and each gets a signature of its own."""
    if kind not in nets.KINDS:
        raise Invalid("Choose a network from the list.", field="kind")
    _choice(w, langs)
    who = core.auth.require(token, ws, "account.write", step_up=False)["principal_id"]
    if core.store.val("SELECT practice FROM workspace WHERE id=?", ws):
        raise Invalid("A practice workspace never reaches a real network. Use your own workspace for that.", "practice")
    a_post, a_month = costs.typed(kind, form)
    costs.may(core, ws, kind, a_month)
    places = costs.look(core, ws, kind, lambda: nets.look(kind, form))  # this may take a while, so it stands outside of every transaction
    if any(p["paid"] for p in places):
        costs.may(core, ws, kind, costs.prices()["buffer_month"])
    new = [p for p in places if not _elsewhere(core, ws, p, kind)]
    if not new:
        raise Invalid(f"{places[0]['label']} is connected already, {_elsewhere(core, ws, places[0], kind)}. Disconnect it there first.", "connected")
    month = lambda p: costs.prices()["buffer_month"] if p["paid"] else a_month
    if any(too_often(kind, month(p), w) for p in new):
        w = "3h"
    out = [_open(core, token, phrase, ws, kind, p, w, langs, who, {"per_post": a_post, "per_month": month(p)}) for p in new]
    return {"id": out[0], "n": len(out), "when": w, "label": " and ".join(q for q in (", ".join(p["label"] for p in new[:-1]), new[-1]["label"]) if q), "first": [t for aid in out for t in tick(core, ws, aid)]}


def _open(core, token: str, phrase: str, ws: str, kind: str, place: dict, w: str, langs, who: str, price: dict) -> str:
    old = core.store.one("SELECT id FROM account WHERE workspace_id=? AND adapter=? AND external_id=?", ws, kind, place["external"])
    aid, now = old["id"] if old else new_id("ac"), core.clock.now()
    _sign(core, token, phrase, ws, aid)
    core.vault.put_secret(ws, f"line:{aid}", J(place["secret"]))
    f = {"label": place["label"], "status": "connected", "status_detail": "", "daily_cap": A_DAY, "visibility_max": "public", **price, **_chosen(w, langs)}
    with core.store.tx() as c:
        if old:
            bump(c, "account", ws, aid, None, **f)
        else:
            ins(c, "account", id=aid, workspace_id=ws, platform=place["platform"], environment="live", adapter=kind, external_id=place["external"], created_at=now, **f)
        audit.append(c, now, ws, who, "line.connected", aid, {"network": kind, "label": place["label"], "when": w, "langs": list(langs), **price})
        _fine(c, now, ws, aid, who)
        if aid not in share.on(core, ws):
            share.choose(core, c, ws, aid, True, who)
    return aid


def _chosen(w: str, langs) -> dict:
    return {"mode": "review" if w == "press" else "autopilot", "spacing_ms": WHEN[w][0], "langs": J(list(langs))}


def _fine(c, now: int, ws: str, aid: str, who: str) -> None:
    for k in ("", ":until", ":missed"):
        close_item(c, now, ws, f"line:{aid}{k}", "Done", who)
    events.emit(c, now, ws, "accounts", aid, {})


def allow(core, token: str, phrase: str, ws: str, aid: str, w: str, langs: list | tuple, a_month: int | None = None) -> dict:
    """How often, in which languages, what it costs a month if that is known better now, and the signature for the next ninety days."""
    _choice(w, langs)
    who = core.auth.require(token, ws, "account.write", step_up=False)["principal_id"]
    a = accounts.get(core.store.c, ws, aid, line=True)
    if a["status"] != "connected":
        raise Conflict("Connect it again first.", "not_connected")
    if too_often(a["adapter"], a["per_month"] if a_month is None else a_month, w):
        raise Invalid(f"Buffer’s free plan takes about {costs.takes(False)} posts a day for each channel, so every hour is too often. Choose every 3 hours. If you pay for a plan there, write below what it costs.", field="when")
    _sign(core, token, phrase, ws, aid)
    with core.store.tx() as c:
        now = core.clock.now()
        bump(c, "account", ws, aid, None, **_chosen(w, langs), **({} if a_month is None else {"per_month": a_month}))
        audit.append(c, now, ws, who, "line.changed", aid, {"when": w, "langs": list(langs), **({} if a_month is None else {"per_month": a_month})})
        _fine(c, now, ws, aid, who)
    return {"first": tick(core, ws, aid)}


def end(core, token: str, ws: str, aid: str) -> None:
    """The permission ends, the key is destroyed, and what waited does not go. What is there stays there."""
    who = core.auth.require(token, ws, "account.write", step_up=False)["principal_id"]
    a = accounts.get(core.store.c, ws, aid, line=True)
    _take_back(core, token, ws, aid, "The network was disconnected.")
    core.vault.delete_secret(ws, f"line:{aid}")
    with core.store.tx() as c:
        now = core.clock.now()
        if aid in share.on(core, ws):
            share.choose(core, c, ws, aid, False, who)
        for r in c.execute("SELECT id FROM share WHERE workspace_id=? AND place=? AND state='waiting'", (ws, aid)).fetchall():
            c.execute("UPDATE share SET state='refused',said='The network was disconnected before it went out.' WHERE id=?", (r["id"],))
            costs.release(core, c, r["id"], "The network was disconnected.")
        accounts.set_status(c, now, ws, a["id"], "revoked", "", who)
        _fine(c, now, ws, aid, who)


# one post -----------------------------------------------------------------------------------------------------------------------
def put(core, c, ws: str, hot, a: dict, actor: str, hook: str = "") -> bool:
    """A clip stands in line for a place, with the first line that a model wrote for it, if there is one. It says whether anything new is on its way."""
    now, r = core.clock.now(), c.execute("SELECT id,state FROM share WHERE workspace_id=? AND url=? AND place=?", (ws, hot["url"], a["id"])).fetchone()
    if r and r["state"] not in ("refused", "unclear"):
        return False
    if r:  # somebody has looked, and it is not there. The mark stays the same, so where the network knows it, even now nothing can stand there twice
        sid = r["id"]
        costs.release(core, c, sid, "It is not there.")
        c.execute("UPDATE share SET state='waiting',said='',by=? WHERE id=?", (actor, sid))
    else:
        sid = ins(c, "share", id=new_id("sh"), workspace_id=ws, hot_id=hot["id"], url=hot["url"], place=a["id"], at=now, by=actor, platform=hot["platform"], lang=hot["lang"], title=hot["title"], creator=hot["creator"], hook=hook, state="waiting")
    core.jobs.enqueue(c, ws, "share.send", f"share.send:{sid}:{new_id('t')}", {"share": sid}, priority=20, not_before=0 if actor == core.auth.service(ws) else now + HOLD)
    return True


def _bars(core, c, ws: str, a: dict, job: dict, sid: str) -> str:
    if core.clock.now() - job["created_at"] > OLD:
        return "It waited longer than 6 hours, so it was left out."
    if why := why_not(core, c, ws, a, sid):
        return why
    n = c.execute("SELECT count(*) FROM share WHERE workspace_id=? AND place=? AND sent_at>?", (ws, a["id"], core.clock.now() - DAY)).fetchone()[0]
    return f"The limit of {a['daily_cap']} a day is reached." if n >= a["daily_cap"] else ""


def send(core, job) -> dict:
    """One share goes to its place, with every rule looked at in the moment before it leaves."""
    s, ws, sid = core.store, job["workspace_id"], job["payload"]["share"]
    with s.tx() as c:
        r, now = c.execute("SELECT * FROM share WHERE id=? AND workspace_id=?", (sid, ws)).fetchone(), core.clock.now()
        if r is None or r["state"] not in ("waiting", "sending"):
            return {"state": r["state"] if r else "taken back"}
        a, again = accounts.get(c, ws, r["place"], line=True), r["state"] == "sending"  # an earlier try may have arrived
        why = _bars(core, c, ws, a, job, sid)
        if again and (why or now - r["sent_at"] > MARK.get(a["adapter"], -1)):
            return _end(core, c, r, a, "unclear", f"{a['label']} did not answer, so it may be there. Look before you send it again.")
        if why := why or ("" if again else costs.promise(core, c, ws, a, sid, job["id"])):
            return _end(core, c, r, a, "refused", why)
        key = json.loads(core.vault.get_secret(ws, f"line:{a['id']}"))
        if not again:
            c.execute("UPDATE share SET state='sending',sent_at=? WHERE id=?", (now, sid))
            audit.append(c, now, ws, r["by"], "share.send", sid, {"to": a["id"], "label": a["label"], "url": r["url"]})

    def back(cause: str, text: str, seconds: float, maybe: bool = False):
        if not (again or maybe):  # nothing has left
            with s.tx() as c:
                c.execute("UPDATE share SET state='waiting',sent_at=NULL WHERE id=?", (sid,))
        return Wait(text, cause, seconds=seconds)
    try:
        core.backup.flush()
    except OSError as e:
        raise back("line:backup", f"The backup folder did not take the record of this post ({type(e).__name__}), so nothing was sent.", 300) from None
    with s.tx() as c:
        if not again and (why := why_not(core, c, ws, a, sid)):  # a stop that came while the disk was writing
            c.execute("UPDATE share SET sent_at=NULL WHERE id=?", (sid,))
            return _end(core, c, r, a, "refused", why)
    x, me, broken = {**dict(r), "platform_name": board.NAME.get(r["platform"], r["platform"])}, share.channel(core, ws), False
    try:
        state, said = "sent", nets.post(a["adapter"], key, {**{k: x[k] for k in ("url", "title", "creator", "lang", "platform_name")}, "me": me, "born": r["at"], "key": sid, "again": again, "since": r["sent_at"] or now, "age": now - (r["sent_at"] or now), "words": lambda link, most, size=len: share.words(x, me, link, most, size), "short": share.words(x, me, True, 280, share.weigh)})
    except nets.Later as e:
        raise back(f"line:{a['id']}", str(e), e.seconds, e.maybe) from None
    except nets.Unclear as e:
        state, said = "unclear", f"{e} It may be there. Look before you send it again."
    except nets.Refused as e:
        state, said, broken = "refused", str(e), e.broken
    with s.tx() as c:
        if broken:
            accounts.set_status(c, core.clock.now(), ws, a["id"], "blocked", f"{said} Connect it again.")
            open_item(c, core.clock.now(), ws, f"line:{a['id']}", "line", "account", a["id"], f"{a['label']} takes no posts any more", said, "Nothing goes there until it is connected again. The other networks go on.", {"label": "Connect it again", "view": "post"}, "high")
        return _end(core, c, r, a, state, said)


def _end(core, c, r, a: dict, state: str, said: str) -> dict:
    now = core.clock.now()
    _tell(core, c, now, r, a, state, said)
    c.execute("UPDATE share SET state=?,said=? WHERE id=?", (state, said[:300], r["id"]))
    if state == "sent":
        costs.settle(core, c, r["id"])
    elif state == "refused":
        costs.release(core, c, r["id"], "Nothing was posted.")
    audit.append(c, now, r["workspace_id"], r["by"], f"share.{state}", r["id"], {"to": a["id"], "label": a["label"], "said": said[:300]})
    events.emit(c, now, r["workspace_id"], "viral", r["hot_id"], {"share": state})
    return {"state": state}


def _tell(core, c, now: int, r, a: dict, state: str, said: str) -> None:
    """Nothing fails in silence: one line in the inbox for each network that did not take a clip or did not answer, until the next one goes through or somebody has looked. What the person stopped is no news, and a network that needs a new key has a line of its own."""
    ws, key = r["workspace_id"], f"line:{a['id']}:missed"
    if state == "sent":
        if c.execute("SELECT 1 FROM share WHERE workspace_id=? AND place=? AND state='unclear' AND id<>?", (ws, a["id"], r["id"])).fetchone() is None:
            close_item(c, now, ws, key, "It is settled.", r["by"])
    elif not (core.stop.blocked(c, ws, a["id"])[0] or costs.asleep(a, costs.how(core, ws)) or accounts.get(c, ws, a["id"], line=True)["status"] != "connected"):
        title, impact = (f"Is the clip on {a['label']}?", "The app does not send it twice by itself.") if state == "unclear" else (f"{a['label']} did not take a clip", "It is not there. The other networks go on.")
        open_item(c, now, ws, key, "line", "account", a["id"], title, said, impact, {"label": "Look at it", "view": "post"})


def there(core, c, ws: str, hid: str, aid: str, actor: str) -> None:
    """Somebody has looked: the post whose answer was lost is there."""
    r, a = row(c, "hot", ws, hid), accounts.get(c, ws, aid, line=True)
    x = c.execute("SELECT * FROM share WHERE workspace_id=? AND url=? AND place=? AND state='unclear'", (ws, r["url"], aid)).fetchone()
    if x is None:
        raise Conflict("This is settled already.", "settled")
    _end(core, c, {**dict(x), "by": actor}, a, "sent", "")


# by itself ------------------------------------------------------------------------------------------------------------------------
def _due(core, ws: str, a: dict) -> int:
    """From when on the next clip may go there by itself."""
    at = core.store.val("SELECT max(at) FROM share WHERE workspace_id=? AND place=? AND by=?", ws, a["id"], core.auth.service(ws))
    return at + WHEN[when(a)][0] - SLACK if at else 0


def pick(core, ws: str, a: dict) -> dict | None:
    """The first clip of the list that is not there yet, in the order of Home. Not a link that somebody pasted, nothing about harm or politics, and nothing from a list that was not read lately."""
    now, s = core.clock.now(), core.store
    lists = [board.listing(core, ws, WHEN[when(a)][1], lang=la) for la in (a["langs"] or [""])]
    fresh = {p["platform"] for p in lists[0]["places"] if (p["at"] or 0) >= now - FRESH}
    there = {r[0] for r in s.all("SELECT url FROM share WHERE workspace_id=? AND place=?", ws, a["id"])}
    rows = {x["id"]: x for x in board.turns(*(b["viral"] for b in lists)) if x["state"] == "seen" and x["platform"] in fresh and x["url"] not in there}
    return next(iter(share.order(list(rows.values()), share.leaning(s.c, now, ws) if share.learned(core, ws)["on"] else {})), None)


def tick(core, ws: str, only: str = "", ask: bool = False) -> list[str]:
    """Called after every reading of the lists: every place that takes clips by itself, and whose time has come, gets the best one. `ask`: there is time to let a model write its first line."""
    out, s, me = [], core.store, core.auth.service(ws)
    for a in accounts.lines(s.c, ws):
        if only not in ("", a["id"]) or when(a) == "press" or _due(core, ws, a) > core.clock.now() or why_not(core, s.c, ws, a):
            continue
        if s.val("SELECT 1 FROM share WHERE workspace_id=? AND place=? AND by=? AND state IN('waiting','sending')", ws, a["id"], me):
            continue  # the one before has not arrived: after a long night without a line, one goes out and not ten
        if x := pick(core, ws, a):
            hook = pen.fresh(core, ws, x["id"]) if ask else pen.hook(row(s.c, "hot", ws, x["id"]), pen.now(core, ws)["id"])
            with s.tx() as c:
                if put(core, c, ws, row(c, "hot", ws, x["id"]), a, me, hook):
                    out.append(x["title"])
    return out


def tend(core) -> None:
    """A week before a permission ends, and after a recovery, somebody is told. Renewing takes one password."""
    now, s = core.clock.now(), core.store
    for w in s.all("SELECT id FROM workspace WHERE practice=0"):
        ws = w["id"]
        for a in accounts.lines(s.c, ws):
            g, key = _grant(core, s.c, ws, a["id"]), f"line:{a['id']}:until"
            with s.tx() as c:
                if a["status"] == "connected" and g and (g[1] or g[0] - now < SOON):
                    why = "After a recovery every permission waits for your password." if g[1] else "The permission that you signed has ended." if g[0] <= now else "The permission that you signed ends in a few days."
                    open_item(c, now, ws, key, "line", "account", a["id"], f"May the app go on posting to {a['label']}?", why, "Without it nothing goes there. The other networks go on.", {"label": "Renew it", "view": "post"}, deadline=None if g[1] else g[0])
                else:
                    close_item(c, now, ws, key, "Renewed", "system")


# what the page shows ----------------------------------------------------------------------------------------------------------------
def view(core, ws: str) -> list[dict]:
    s, now, out = core.store, core.clock.now(), []
    for a in accounts.lines(s.c, ws):
        why, w, g = why_not(core, s.c, ws, a), when(a), _grant(core, s.c, ws, a["id"])
        t = max(now, _due(core, ws, a)) if w != "press" and not why else None
        out.append({"id": a["id"], "kind": a["adapter"], "network": nets.KINDS[a["adapter"]].name, "label": a["label"], "status": a["status"], "when": w, "says": WHEN[w][2], "langs": a["langs"], "until": g[0] if g else None, "why": why,
                    "next": ((t - 5 * MINUTE) // HOUR + 1) * HOUR + 5 * MINUTE if t else None, "sent": s.val("SELECT count(*) FROM share WHERE workspace_id=? AND place=? AND state='sent'", ws, a["id"]), "per_post": a["per_post"], "per_month": a["per_month"], "asleep": costs.asleep(a, costs.how(core, ws))})
    return out


def in_flight(c, ws: str, aid: str | None = None) -> list[dict]:
    """Links on their way in this second. A stop cannot call them back."""
    q = "SELECT id,place,title FROM share WHERE workspace_id=? AND state='sending'" + (" AND place=?" if aid else "")
    return [{"id": r["id"], "state": "sending", "say": "On its way", "account": r["place"], "title": r["title"], "at": "post"} for r in c.execute(q, (ws, *([aid] if aid else [])))]
