"""Telling the owner what needs them while the app is closed: the inbox, sent to addresses they chose.

A line is told at once, again when nobody acts, once more before it is too late: three times at most. What is not urgent comes together once a day, at nine. A message
says what kind of thing it is and what to do next; names, titles and addresses stay on this computer. The address itself is a secret."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import brand
from .deliver import desk
from .kernel import audit, events, tell
from .kernel.backup import mode
from .kernel.clock import DAY, HOUR, MINUTE, new_id
from .kernel.db import ins
from .kernel.errors import Invalid, NotFound
from .kernel.incidents import close_item, open_item

KINDS = {"desktop": "This computer", "phone": "Phone", "web": "Web address"}
STEPS = {"critical": (0, 30 * MINUTE, 2 * HOUR), "high": (0, 2 * HOUR, 12 * HOUR), "normal": (0, DAY), "low": (0,), "review": (0,)}
LOUD = {"critical": 5, "high": 4, "normal": 3, "low": 2}
GAP = 10 * MINUTE  # news of ten minutes travel together, so that a bad day is not a hundred messages
WAIT = (MINUTE, 5 * MINUTE)  # before the second and the third try
MAKING = 20 * MINUTE  # so long the first finished video of a story waits for the others
LAST_CALL = 2 * HOUR
NINE, NIGHT = 9, (22, 7)
SAY = {"delivery": "A post did not go out", "budget_frozen": "Spending is frozen", "recall": "Posts that are already out need a decision", "change": "A change of the app needs you",
       "story": "A story is on hold", "edition": "A video is blocked by its checks"}


# ---- addresses ----------------------------------------------------------------------------------------------------------------------------

def topic() -> str:
    """A name for the phone that nobody guesses and everybody can type: 98 bits without 0, 1, i, l and o."""
    return "-".join("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(4)) for _ in range(5))


def _split(kind: str, address: str) -> tuple[str, str]:
    """What is sent to, and what may be shown of it."""
    if kind == "desktop":
        return "", KINDS["desktop"]
    try:
        u = urlsplit(address)
        ok = u.scheme == "https" and u.hostname and u.username is None and u.password is None and (u.port or 443) > 0 and re.fullmatch(r"[\x21-\x7e]{9,400}", address)
    except ValueError:
        ok = False
    if not ok:
        raise Invalid("The address has to start with https:// and may hold no spaces, name or password.", "address")
    if kind == "web":
        return address, u.hostname
    if not re.fullmatch(r"/[-_A-Za-z0-9]{16,64}", u.path) or u.query or u.fragment:
        raise Invalid("Choose a name that nobody can guess: 16 to 64 letters, digits or dashes. Whoever knows it can read the messages.", "topic")
    return address, f"{u.hostname}, name ending in {u.path[-4:]}"


def _rows(core, ws: str) -> tuple[list[dict], int]:
    return core.store.setting(ws, "alert_routes", [])


def _one(core, ws: str, rid: str) -> dict:
    r = next((r for r in _rows(core, ws)[0] if r["id"] == rid), None)
    if r is None:
        raise NotFound("This address is not set up here.")
    return r


def _keep(core, c, ws: str, rows: list[dict], n: int, by: str, what: str, r: dict) -> None:
    core.store.put_setting(c, ws, "alert_routes", rows, n, by)
    audit.append(c, core.clock.now(), ws, by, what, r["id"], {"kind": r["kind"], "to": r["shown"]})
    events.emit(c, core.clock.now(), ws, "alerts", r["id"], {})


def add(core, ws: str, kind: str, address: str, by: str) -> str:
    """The owner allows messages to this address from now on. A first one goes out at once, so that they can see it arrive."""
    if kind not in KINDS:
        raise Invalid("Choose how you want to be told.", "kind")
    address, shown = _split(kind, address)
    rows, n = _rows(core, ws)
    for r in rows:
        if r["kind"] == kind and (kind == "desktop" or core.vault.has_secret(ws, f"alert/{r['id']}") and core.vault.get_secret(ws, f"alert/{r['id']}") == address):
            return r["id"]
    r = {"id": new_id("rt"), "kind": kind, "shown": shown, "authorized": True, "by": by, "at": core.clock.now(), "confirmed_at": None}
    if address:
        core.vault.put_secret(ws, f"alert/{r['id']}", address)
    with core.store.tx() as c:
        _keep(core, c, ws, rows + [r], n, by, "alert.address_added", r)
        _ask(core, c, ws, r["id"])
    return r["id"]


def remove(core, ws: str, rid: str, by: str) -> None:
    r, (rows, n) = _one(core, ws, rid), _rows(core, ws)
    with core.store.tx() as c:
        _keep(core, c, ws, [x for x in rows if x["id"] != rid], n, by, "alert.address_removed", r)
        c.execute("UPDATE alert SET state='closed' WHERE route=?", (rid,))
        close_item(c, core.clock.now(), ws, f"alerts:{rid}", "The address was removed.", by)
    core.vault.delete_secret(ws, f"alert/{rid}")


def arrived(core, ws: str, rid: str, by: str) -> None:
    """Only a person can say that a message really arrived."""
    r, (rows, n) = _one(core, ws, rid), _rows(core, ws)
    with core.store.tx() as c:
        _keep(core, c, ws, [{**x, "confirmed_at": core.clock.now()} if x["id"] == rid else x for x in rows], n, by, "alert.arrived", r)


def _ask(core, c, ws: str, rid: str) -> None:
    ins(c, "alert", id=new_id("al"), workspace_id=ws, route=rid, kind="test", ref=new_id("test"), state="pending", at=core.clock.now())


def test(core, ws: str, rid: str) -> None:
    _one(core, ws, rid)
    with core.store.tx() as c:
        _ask(core, c, ws, rid)


def routes(core, ws: str) -> list[dict]:
    """Every address with what became of the last message, without the secret."""
    out = []
    for r in _rows(core, ws)[0]:
        x = core.store.one("SELECT state,at,sent_at,detail FROM alert WHERE route=? AND state<>'closed' ORDER BY COALESCE(sent_at,at) DESC LIMIT 1", r["id"])
        out.append({**r, "ready": r["kind"] == "desktop" or core.vault.has_secret(ws, f"alert/{r['id']}"), "last": dict(x) if x else None})
    return out


def _full(core, ws: str, r: dict) -> dict:
    return {"kind": r["kind"], "url": core.vault.get_secret(ws, f"alert/{r['id']}") if r["kind"] != "desktop" else "", "authorized": r["authorized"]}


def hand(core) -> list[dict]:
    """For the supervisor, which has to reach the owner when the app itself cannot: every address once."""
    out = {}
    for w in core.store.all("SELECT id FROM workspace"):
        for r in routes(core, w["id"]):
            if r["ready"]:
                f = _full(core, w["id"], r)
                out[(f["kind"], f["url"])] = f
    return list(out.values())


# ---- when -----------------------------------------------------------------------------------------------------------------------------------

def _loud(x: dict, now: int) -> bool:
    """What is told at once. That an address does not work is no news for that address, and what is too late is no longer urgent."""
    return x["kind"] != "alerts" and (x["kind"] in ("incident", "review") or x["severity"] in ("critical", "high")) and (x["deadline"] or now + 1) > now


def _times(x: dict, first: int) -> list[int]:
    t = [first + s for s in STEPS["review" if x["kind"] == "review" else x["severity"]]]
    if x["deadline"]:
        call = x["deadline"] - LAST_CALL
        t = [y for y in t if y < x["deadline"]]
        if call > first + HOUR:
            t = sorted({*t[:2], call})  # three at most, and the last call is the one that counts
    return t


def _nine(tz: str, now: int) -> int:
    """The last time it was nine in the morning here."""
    d = datetime.fromtimestamp(now / 1000, ZoneInfo(tz))
    n = d.replace(hour=NINE, minute=0, second=0, microsecond=0)
    return int((n if n <= d else n - timedelta(days=1)).timestamp() * 1000)


def _due(core, w, rid: str, now: int) -> tuple[list[dict], list[dict], bool]:
    """What this address has to hear now: lines, things that solved themselves, and whether the line of the day is due. Closes what needs no word any more."""
    c, ws = core.store.c, w["id"]
    lines = {x["id"]: x for x in desk.inbox(c, ws, now)}
    rows = {r["ref"]: dict(r) for r in c.execute("SELECT * FROM alert WHERE route=? AND kind='line'", (rid,))}
    due, over, quiet = [], [], []
    for ref, r in rows.items():
        if ref in lines or r["state"] == "closed":
            continue
        i = c.execute("SELECT kind,title,opened_at,resolved_at,resolved_by FROM inbox WHERE id=?", (ref,)).fetchone()
        if i and r["told"] and i["kind"] == "incident" and i["resolved_by"] == "system" and (r["attempts"] if r["state"] == "pending" else 0) < 3:
            if r["next_at"] <= now:
                over.append({**dict(i), "id": ref})
        else:
            quiet.append(r["id"])
    for x in lines.values():
        r = rows.get(x["id"])
        if not _loud(x, now) or x["kind"] == "incident" and c.execute("SELECT state FROM incident WHERE id=?", (x["ref"],)).fetchone()["state"] == "recovering":
            continue
        if r is None or r["state"] == "closed":
            if x["kind"] != "review" or not x["making"] or now - x["opened_at"] >= MAKING:
                due.append({**x, "first": now, "step": 0, "told": 0})
            continue
        t = _times(x, r["at"])
        if r["step"] < len(t) and now >= max(t[r["step"]], r["next_at"]):
            due.append({**x, "first": r["at"], "step": r["step"], "told": r["told"], "call": bool(x["deadline"]) and t[r["step"]] == x["deadline"] - LAST_CALL})
    nine = _nine(w["tz"], now)
    day = c.execute("SELECT * FROM alert WHERE route=? AND kind='day' ORDER BY at DESC LIMIT 1", (rid,)).fetchone()
    waiting = [x for x in lines.values() if x["opened_at"] < nine and ((rows.get(x["id"]) or {}).get("sent_at") or 0) < now - 12 * HOUR]
    if quiet:
        with core.store.tx() as c:
            c.execute(f"UPDATE alert SET state='closed' WHERE id IN({','.join('?' * len(quiet))})", quiet)
    late = day is None or (day["next_at"] <= now if day["state"] == "pending" else (day["sent_at"] or day["at"]) < nine)
    return due, over, bool(waiting) and not due and late


def tend(core) -> int:
    """Part of the chores: decide who has to hear what, and hand one message per address to a worker."""
    if mode(core.store.c) != "normal":
        return 0
    now, n = core.clock.now(), 0
    for w in core.store.all("SELECT id,tz FROM workspace"):
        for r in routes(core, w["id"]):
            rid = r["id"]
            if not r["ready"] or core.store.val("SELECT 1 FROM job WHERE kind='alert.send' AND state IN('queued','leased') AND json_extract(payload,'$.route')=?", rid):
                continue
            due, over, day = _due(core, w, rid, now)
            probe = core.store.val("SELECT id FROM alert WHERE route=? AND kind='test' AND state='pending' AND next_at<=? ORDER BY at LIMIT 1", rid, now)
            told = core.store.val("SELECT max(sent_at) FROM alert WHERE route=? AND kind<>'test'", rid) or 0
            if now - told < GAP and not any(x["severity"] == "critical" for x in due):
                due, over, day = [], [], False
            if not (due or over or day or probe):
                continue
            with core.store.tx() as c:
                for x in due:
                    if not x["step"] and not x["told"]:
                        c.execute("INSERT INTO alert(id,workspace_id,route,kind,ref,state,at) VALUES(?,?,?,'line',?,'pending',?) ON CONFLICT(route,ref) DO UPDATE SET state='pending',step=0,told=0,at=CASE WHEN alert.state='closed' THEN excluded.at ELSE alert.at END,attempts=CASE WHEN alert.state='pending' THEN alert.attempts ELSE 0 END",
                                  (new_id("al"), w["id"], rid, x["id"], now))
                    else:
                        c.execute("UPDATE alert SET attempts=CASE WHEN state='pending' THEN attempts ELSE 0 END,state='pending' WHERE route=? AND ref=?", (rid, x["id"]))
                if day and not core.store.val("SELECT 1 FROM alert WHERE route=? AND kind='day' AND state='pending'", rid):
                    ins(c, "alert", id=new_id("al"), workspace_id=w["id"], route=rid, kind="day", ref=new_id("day"), state="pending", at=now)
                core.jobs.enqueue(c, w["id"], "alert.send", f"alert:{new_id('m')}", {"route": rid, "lines": [x["id"] for x in due], "calls": [x["id"] for x in due if x.get("call")], "over": [x["id"] for x in over], "day": day, "test": probe}, priority=5, max_retries=0)
            n += 1
    return n


# ---- what -----------------------------------------------------------------------------------------------------------------------------------

def _many(n: int, one: str, more: str) -> str:
    return f"{n} {one if n == 1 else more}"


def _title(x: dict) -> str:
    """Only words of our own, never a title, a name or a cause."""
    if x["kind"] == "review":
        return _many(len(x["editions"]), "video is ready for your yes", "videos are ready for your yes")
    return x["title"] if x["kind"] == "incident" else SAY.get(x["kind"], "Something needs a decision")


def _clock(at: int, tz: str, now: int) -> str:
    d, n = (datetime.fromtimestamp(t / 1000, ZoneInfo(tz)) for t in (at, now))
    return f"{d:%H:%M}" if d.date() == n.date() else f"{d:%H:%M} on {d:%A}"


def words(p: dict, lines: list[dict], over: list[dict], n: int, tz: str, now: int) -> tuple[str, str, int]:
    """Title, text and how loud."""
    d = datetime.fromtimestamp(now / 1000, ZoneInfo(tz))
    level = max([LOUD[x["severity"]] for x in lines], default=2)
    if level <= 3 and (d.hour >= NIGHT[0] or d.hour < NIGHT[1]):
        level = 2
    open_, home = f"Open {brand.NAME} on your computer.", []
    if len(lines) == 1 and not over:
        x = lines[0]
        pre = "Last call: " if x["id"] in p["calls"] else "Still open: " if x["told"] else ""
        if x["kind"] == "incident":  # both come from our own list of causes
            home += [x["impact"], f"Next step: {x['next_action']['label']}."]
        if x["deadline"]:
            home.append(f"Decide before {_clock(x['deadline'], tz, now)}.")
        return pre + _title(x), " ".join([*home, open_]), level
    if lines:
        t = [_title(x) for x in lines] + [f"Solved: {x['title']}" for x in over]
        return f"{len(lines)} things need you" if len(lines) > 1 else _title(lines[0]), "\n".join([*t[:8], *([f"and {len(t) - 8} more"] if len(t) > 8 else []), open_]), level
    if over:
        t = [x["title"] for x in over]
        return f"Solved: {t[0]}" if len(t) == 1 else f"Solved: {len(t)} things", "\n".join([*(t if len(t) > 1 else []), "It was put right by itself. You need to do nothing."]), 2
    if p["day"]:
        return _many(n, "decision is waiting", "decisions are waiting"), f"Nothing that needs your yes happens without it. {open_}", 2
    return f"This is how {brand.NAME} reaches you", "If you can read this, press “It arrived” in the app, on the page Health.", 3


def send(core, job) -> dict:
    """One message to one address. It looks once more at what is still true, because minutes may have passed."""
    p, ws, now = job["payload"], job["workspace_id"], core.clock.now()
    r = next((r for r in routes(core, ws) if r["id"] == p["route"]), None)
    if r is None or not r["ready"]:
        return {"sent": False, "why": "The address was removed."}
    c = core.store.c
    box = {x["id"]: x for x in desk.inbox(c, ws, now)}
    told = {x["ref"]: x["told"] for x in c.execute("SELECT ref,told FROM alert WHERE route=?", (r["id"],))}
    lines = [{**box[i], "told": told.get(i, 0)} for i in p["lines"] if i in box]
    over = [dict(x) for x in (c.execute("SELECT id,title FROM inbox WHERE id=?", (i,)).fetchone() for i in p["over"]) if x]
    if not (lines or over or p["day"] and box or p["test"]):
        return {"sent": False, "why": "Nothing of it is open any more."}
    title, text, level = words(p, lines, over, len(box), core.store.val("SELECT tz FROM workspace WHERE id=?", ws), now)
    why = tell.send(_full(core, ws, r), brand.NAME, title, text, level)
    with core.store.tx() as c:
        at = core.clock.now()
        marks = [("ref", x["id"]) for x in lines] + [("id", p["test"])] * bool(p["test"] and not (lines or over or p["day"])) + [("kind", "day")] * bool(p["day"])
        for k, v in marks:
            if why:
                c.execute(f"UPDATE alert SET attempts=attempts+1,detail=?,next_at=?+CASE attempts WHEN 0 THEN {WAIT[0]} ELSE {WAIT[1]} END,state=iif(attempts>=2,'failed',state),step=step+(attempts>=2) WHERE route=? AND {k}=? AND state='pending'", (why, at, r["id"], v))
            else:
                c.execute(f"UPDATE alert SET attempts=attempts+1,state='sent',sent_at=?,told=told+1,step=step+1,next_at=0,detail='' WHERE route=? AND {k}=? AND state='pending'", (at, r["id"], v))
        for i in (x["id"] for x in over):
            if why:
                c.execute(f"UPDATE alert SET attempts=iif(state='pending',attempts,0)+1,state='pending',detail=?,next_at=?+{WAIT[1]} WHERE route=? AND ref=?", (why, at, r["id"], i))
            else:
                c.execute("UPDATE alert SET state='closed',sent_at=? WHERE route=? AND ref=?", (at, r["id"], i))
        if not why:
            close_item(c, at, ws, f"alerts:{r['id']}", "A message arrived again.", "system")
        elif c.execute("SELECT 1 FROM alert WHERE route=? AND state='failed' AND attempts>=3", (r["id"],)).fetchone():
            open_item(c, at, ws, f"alerts:{r['id']}", "alerts", "route", r["id"], "Messages do not reach you", f"{KINDS[r['kind']]} ({r['shown']}): {why}", "Whatever needs you waits in the inbox until you open the app. Everything else goes on.",
                      {"label": "Check the address", "view": "health", "needs": "owner"}, "high")
        events.emit(c, at, ws, "alerts", r["id"], {"sent": not why})
    return {"sent": not why, "why": why}
