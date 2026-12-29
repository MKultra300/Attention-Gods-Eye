"""The board: what every place says people watch, in one shape, and one press that turns a free film into finished clips.

Clips of strangers are leads. They are shown with their own numbers and opened at their own place; nothing of them is downloaded but a small picture.
Free films (NASA, Wikimedia Commons, Blender) are fetched by the clip maker when somebody presses the button, or once a day by the app itself, and always end in Review."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

from ..data import assets, quarantine, rights, sources
from ..discover import topics
from ..kernel import audit, events
from ..kernel.backup import set_meta
from ..kernel.clock import DAY, HOUR, MINUTE, new_id
from ..kernel.db import J, ins, row
from ..kernel.errors import AttnError, Denied, Invalid, NotFound, Permanent, Transient, Wait
from . import licence, lists

LANGS = ("en", "ko", "vi", "ja", "hi")
EVERY = {"dailymotion": HOUR, "youtube_trends": HOUR, "nasa": 3 * HOUR, "commons": 6 * HOUR, "blender": DAY}
STAY = {"dailymotion": 2 * DAY, "youtube_trends": 3 * DAY}  # a lead is old after two or three days; free films stay for eight
SLACK, PASTED, ENOUGH = 10 * MINUTE, 21 * DAY, 12
FREE = ("commons", "nasa", "blender")
SMALL = 400 << 10  # bytes of a small picture
GRAVE = ("harm", "politics")  # nothing to make a hook of
KNOWN = ("space", "science", "weather", "technology")  # what the app may take from a library of everybody without asking
OPEN = {"youtube": "https://www.youtube.com/shorts", "tiktok": "https://www.tiktok.com/explore", "instagram": "https://www.instagram.com/explore/", "facebook": "https://www.facebook.com/reel/"}
NAME = {"dailymotion": "Dailymotion", "youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "facebook": "Facebook", "commons": "Wikimedia Commons", "nasa": "NASA", "blender": "Blender", "web": "Web"}
MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"RIFF", "image/webp"))


# what the board remembers between two hours ------------------------------------------------------------------------------------------
def _memory(core, ws: str) -> dict:
    return json.loads(core.store.val("SELECT v FROM meta WHERE k=?", f"viral:{ws}") or "{}")


def _ask(net, key: str, patience: float = 30, headers: dict | None = None):
    return lambda u, h=None, cap=8 << 20: net.get(u, sources.HOSTS[key], key, cap=cap, headers={**(headers or {}), **(h or {})} or None, patience=patience)


# reading ---------------------------------------------------------------------------------------------------------------------------------
def _dailymotion(core, net, ws, now, mem):
    full, src = now - mem.get("month", 0) >= 6 * HOUR - SLACK, core.store.one("SELECT * FROM source WHERE workspace_id=? AND key='dailymotion'", ws)

    def early(clips: list) -> None:
        """A new app has nothing to show yet, so its first answer stands on the page at once. A dozen seconds later the whole list is there."""
        with core.store.tx() as c:
            _keep(core, c, ws, src, {"clips": [x for x in clips if x["lang"] in ("", *LANGS)]}, now)
            events.emit(c, core.clock.now(), ws, "viral", "dailymotion", {"state": "first"})
    out = lists.dailymotion(_ask(net, "dailymotion"), now, list(LANGS), full, early if src["last_ok_at"] is None else None)
    out["clips"] = [x for x in out["clips"] if x["lang"] in ("", *LANGS)]
    keep = {x["id"] for w in lists.WINDOWS for la in ("", *LANGS) for x in sorted((x for x in out["clips"] if la in ("", x["lang"])), key=lambda x: -x["numbers"][w])[:40]}
    return {**out, "clips": [x for x in out["clips"] if x["id"] in keep], "mem": {"month": now} if full else {}}


def _youtube(core, net, ws, now, mem):
    read = mem.get("youtube", {})
    mine = [la for r in core.store.all("SELECT langs FROM membership WHERE workspace_id=? AND role='owner'", ws) for la in json.loads(r["langs"]) if la in LANGS]
    want = lists.turn(read, now, list(dict.fromkeys([*mine, *LANGS])))
    try:
        out = lists.youtube(_ask(net, "youtube_trends", headers={"X-goog-api-key": core.vault.get_secret(ws, "source/youtube_trends")}), now, want)
    except Permanent as e:
        if e.detail.get("status") in (400, 401, 403):
            raise Permanent("YouTube refused the request. Either the key is wrong, or today’s hundred searches are used up. They come back at midnight Pacific time.", e.cause) from None
        raise
    return {**out, "mem": {"youtube": {**read, **{w: now for w in out["lists"]}}}}


def _commons(core, net, ws, now, mem):
    have = {r["day"]: json.loads(r["views"]) for r in core.store.all("SELECT day,views FROM hot_day WHERE workspace_id=? AND source='commons'", ws)}
    return lists.commons(_ask(net, "commons", 90), now, have)  # it often says: come back in half a minute


READ = {"dailymotion": _dailymotion, "youtube_trends": _youtube, "commons": _commons, "nasa": lambda core, net, ws, now, mem: lists.nasa(_ask(net, "nasa"), now),
        "blender": lambda core, net, ws, now, mem: lists.tube(_ask(net, "blender"), now, "video.blender.org", "blender")}


def collect(core, net, ws: str, slot: int, schedule_id: str | None = None, force: bool = False) -> dict:
    """Everything for one hour. A place that fails is named and never stops the others; what is known stays, with its age."""
    from ..discover.hourly import _log
    now, s, report, todo = core.clock.now(), core.store, {}, {}
    for r in s.all("SELECT * FROM source WHERE workspace_id=? AND kind='clips'", ws):
        k = r["key"]
        if r["adapter"] == "links":
            continue
        ok, why = rights.check(s.c, now, ws, "source", k, "access")
        if r["status"] == "revoked" or not ok or r["adapter"] == "none":
            report[k] = {"state": "blocked", "why": why or r["status_detail"]}
        elif not r["enabled"]:
            report[k] = {"state": "off"}
        elif not force and r["last_ok_at"] is not None and r["status"] == "ok" and now - r["last_ok_at"] < EVERY[k] - SLACK:
            report[k] = {"state": "fresh"}
        else:
            todo[k] = r
    mem = _memory(core, ws)
    before = dict(mem)  # what every reader starts from, whoever is done first

    def read(k: str):
        try:
            return READ[k](core, net, ws, now, before)
        except AttnError as e:
            return e
        except Exception as e:  # an answer in a new shape is a fault of one place, not of the hour
            return Permanent(f"{todo[k]['name']} answered in a way this app does not understand ({type(e).__name__}).", f"source:{k}")

    def keep(k: str, out) -> None:
        if isinstance(out, Wait):  # the app is being switched off: this place has not failed, it was not heard to the end
            raise out
        src = todo[k]
        with s.tx() as c:
            if isinstance(out, AttnError):
                report[k] = {"state": "failed", "error": out.message}
                _log(core, c, ws, src, slot, now, "failed", detail=out.message)
                sources.mark(c, core.clock.now(), ws, k, False, out.message)
            else:
                _keep(core, c, ws, src, out, now)
                state = "ok" if out["got"] == out["expected"] else "partial"
                report[k] = {"state": state, "clips": len(out["clips"])}
                _log(core, c, ws, src, slot, now, state, out["expected"], out["got"], len(out["clips"]), out["note"])
                sources.mark(c, core.clock.now(), ws, k, True, out["note"] or f"{len(out['clips'])} clips.")
                mem.update(out.get("mem", {}))
                set_meta(c, f"viral:{ws}", json.dumps(mem))
            events.emit(c, core.clock.now(), ws, "viral", k, {"state": report[k]["state"]})
    with ThreadPoolExecutor(5, thread_name_prefix="viral") as ex:
        for f in as_completed(asked := {ex.submit(read, k): k for k in todo}):  # each place is on the page the moment it has answered; a slow one keeps nobody waiting
            keep(asked[f], f.result())
            pictures(core, net, ws)
    if now - mem.get("licences", 0) >= DAY - SLACK:
        recheck(core, net, ws)
        with s.tx() as c:
            set_meta(c, f"viral:{ws}", json.dumps(mem | {"licences": now}))
    tend(core)
    pictures(core, net, ws)
    chosen = auto(core, ws)
    states = [r["state"] for r in report.values() if r["state"] in ("ok", "partial", "failed")]
    state = "failed" if states and all(x == "failed" for x in states) else "ok" if all(x == "ok" for x in states) else "partial"
    with s.tx() as c:
        if schedule_id:
            core.slots.finish(c, schedule_id, slot, state, report)
        events.emit(c, core.clock.now(), ws, "viral", str(slot), {"state": state})
    return {"state": state, "sources": report, "chosen": chosen}


def _keep(core, c, ws: str, src, out: dict, now: int) -> list[str]:
    """Write what one place said. A list that was read anew replaces the old one; a person's choices stay."""
    for w in out.get("lists", {k for x in out["clips"] for k in x["place"]}):
        for r in c.execute("SELECT id,place FROM hot WHERE source_id=? AND place LIKE ?", (src["id"], f'%"{w}"%')).fetchall():
            p = json.loads(r["place"])
            p.pop(w, None)
            c.execute("UPDATE hot SET place=? WHERE id=?", (J(p), r["id"]))
    for day, views in out.get("days", {}).items():
        c.execute("INSERT OR REPLACE INTO hot_day VALUES(?,?,?,?)", (ws, src["key"], day, J(views)))
    if out.get("days"):
        c.execute("DELETE FROM hot_day WHERE workspace_id=? AND source=? AND day<?", (ws, src["key"], now - 12 * DAY))
    return [put(core, c, ws, src, x, now) for x in out["clips"]]


def put(core, c, ws: str, src, x: dict, now: int, by: str = "", about: str = "") -> str:
    """One clip becomes one line, however often it is named."""
    old = c.execute("SELECT * FROM hot WHERE workspace_id=? AND platform=? AND external_id=?", (ws, x["platform"], x["id"])).fetchone()
    pic = json.loads(old["picture"]) if old else {}
    f = {"source_id": src["id"], "url": x["url"], "title": x["title"], "creator": x["creator"], "creator_url": x["creator_url"], "lang": x["lang"], "category": x["category"] or topics.category(x["title"], x["lang"] or "en"), "seconds": float(x["seconds"]),
         "published_at": x["published_at"], "reuse": x["reuse"], "note": x["note"], "licence": J(x["licence"] or {}), "file": J(x["file"]), "numbers": J({**x["numbers"], **({"of": x["of"]} if "of" in x else {})}),
         "place": J({**(json.loads(old["place"]) if old else {}), **x["place"]}), "picture": J(pic if pic.get("sha") or pic.get("at") == x["thumb"] else {"at": x["thumb"]} if x["thumb"] else {}), "last_seen": now,
         "delete_by": max(min(x.get("delete_by", now + PASTED), now + (PASTED if by else STAY.get(src["key"], 8 * DAY))), old["delete_by"] if old and old["state"] == "added" else 0)}
    if about:
        f["about"] = about
    if by:
        f |= {"state": "added", "added_by": by}
    if old is None:
        return ins(c, "hot", id=new_id("ht"), workspace_id=ws, platform=x["platform"], external_id=x["id"], first_seen=now, **f)
    if old["reuse"] == "yours":  # a person said so, and brought the file
        f.pop("reuse")
    if by and old["source_id"] != src["id"]:  # a pasted link that a list knows better already
        f = {k: f[k] for k in ("state", "added_by", "delete_by")}
    c.execute(f"UPDATE hot SET {','.join(f'{k}=?' for k in f)},version=version+1 WHERE id=?", (*f.values(), old["id"]))
    return old["id"]


# small pictures ------------------------------------------------------------------------------------------------------------------------------
def folder(core) -> Path:
    d = core.home / "viral"
    d.mkdir(exist_ok=True)
    return d


def kind(p: Path) -> str:
    with p.open("rb") as f:
        head = f.read(12)
    return next((t for m, t in MAGIC if head.startswith(m) and (t != "image/webp" or head[8:12] == b"WEBP")), "")


def picture(core, ws: str, hid: str) -> Path:
    sha = json.loads(row(core.store.c, "hot", ws, hid)["picture"]).get("sha")
    p = folder(core) / (sha or "-")
    if not sha or not p.is_file():
        raise NotFound("There is no picture of this clip.")
    return p


def pictures(core, net, ws: str, ids: list[str] | None = None, limit_s: float = 40.0) -> int:
    """Pictures of what the board shows. They are fetched once and served from this computer, so no page of ours ever calls a stranger."""
    if ids is None:
        ids = [x["id"] for w in lists.WINDOWS for la in ("", *LANGS) for x in listing(core, ws, w, lang=la)["viral"][:40 if not la else 12]] + [x["id"] for x in listing(core, ws)["free"]]
    want, end = [], time.monotonic() + limit_s
    for i in dict.fromkeys(ids):
        r = core.store.one("SELECT h.id,h.picture,s.key FROM hot h JOIN source s ON s.id=h.source_id WHERE h.id=?", i)
        p = json.loads(r["picture"])
        if p.get("at") and not p.get("no") and not (p.get("sha") and (folder(core) / p["sha"]).is_file()):
            want.append((r["id"], r["key"], p["at"]))

    def get(q):
        if time.monotonic() > end:
            return None
        try:
            b = net.get(q[2], sources.HOSTS[q[1]], q[1], cap=SMALL, patience=3)
        except Transient:
            return None  # next hour
        except (Permanent, ValueError):
            b = b""
        if not b or not any(b.startswith(m) for m, _ in MAGIC):
            return q[0], None
        sha = hashlib.sha256(b).hexdigest()
        t = folder(core) / f".{sha}-{q[0]}"
        t.write_bytes(b)
        t.replace(folder(core) / sha)
        return q[0], sha
    with ThreadPoolExecutor(6, thread_name_prefix="picture") as ex:
        done = [x for x in ex.map(get, want) if x]
    if done:
        with core.store.tx() as c:
            for i, sha in done:
                c.execute("UPDATE hot SET picture=json_set(picture,?,?) WHERE id=?", ("$.sha" if sha else "$.no", sha or 1, i))
    return sum(bool(sha) for _, sha in done)


def tend(core) -> int:
    """Leads past their date leave, and so do pictures that no line names."""
    now = core.clock.now()
    with core.store.tx() as c:
        n = c.execute("DELETE FROM hot WHERE delete_by<=?", (now,)).rowcount
    known = {r[0] for r in core.store.all("SELECT DISTINCT json_extract(picture,'$.sha') FROM hot WHERE json_extract(picture,'$.sha') IS NOT NULL")}
    for p in folder(core).iterdir():
        if p.name not in known and (not p.name.startswith(".") or time.time() - p.stat().st_mtime > 3600):
            p.unlink(missing_ok=True)
    return n


# showing --------------------------------------------------------------------------------------------------------------------------------------
turns = lambda *q: [x for line in zip_longest(*q) for x in line if x is not None]
day_name = lambda ms: f"{(d := datetime.fromtimestamp(ms / 1000, timezone.utc)).day} {d:%b}"


def _why(r, n: dict, place: dict) -> str:
    if r["platform"] == "commons" and "day" in n and "of" in n:
        times = n["day"] / max(n["usual"], 1) if n.get("usual") is not None else 0
        much = f"{times:.1f}".removesuffix(".0") if times < 9.95 else f"{int(times):,}"
        return f"Opened {'at least ' if n.get('least') else ''}{much} times as often as usual on Wikimedia Commons on {day_name(n['of'])}" if times >= 1.5 else f"Opened {n['day']:,} times on Wikimedia Commons on {day_name(n['of'])}"
    if "new" in place and r["published_at"]:
        return f"New from {NAME[r['platform']]}, {day_name(r['published_at'])}"
    return f"Among the films most watched at {NAME[r['platform']]}" if "top" in place else ""


def show(core, r, place: int | None = None, window: str = "") -> dict:
    n, p, lic, pic = (json.loads(r[k]) for k in ("numbers", "place", "licence", "picture"))
    f = core.store.one("SELECT id,state,done,step,why FROM film WHERE id=?", r["film_id"]) if r["film_id"] else None
    made = [x[0] for x in core.store.all("SELECT e.state FROM edition e JOIN story s ON s.id=e.story_id WHERE s.kind='clip' AND s.state<>'withdrawn' AND json_extract(s.angle,'$.film')=? AND e.revision=(SELECT max(revision) FROM edition WHERE story_id=s.id)", f["id"])] if f else []
    own = min(({"n": v, "lang": k.split(":")[1]} for k, v in p.items() if window and k.startswith(f"{window}:")), key=lambda x: x["n"], default=None) if r["platform"] == "youtube" else None  # YouTube's own order, as it gave it
    same = "Your clip gets the same licence: others may use it, with your name." if lic.get("same") else ""
    return {**{k: r[k] for k in ("id", "platform", "url", "title", "creator", "creator_url", "lang", "category", "seconds", "published_at", "reuse", "state", "about", "first_seen", "last_seen")}, "platform_name": NAME.get(r["platform"], r["platform"]), "note": r["note"] or same, "place": place, "own": own,
            "count": {k: v for k, v in n.items() if k in (*lists.WINDOWS, "total") and v is not None}, "why": _why(r, n, p) if r["platform"] in FREE else "", "licence": lic.get("name", ""), "licence_url": lic.get("url", ""), "credit": licence.credit(r["creator"], lic) if lic else "",
            "picture": bool(pic.get("sha")), "film": f["id"] if f else None, "film_state": f["state"] if f else "", "film_done": f["done"] if f else 0, "film_step": f["step"] if f else "", "film_why": f["why"] if f else "", "clips": len(made), "ready": made.count("review")}


def _free(rows: list, last: dict, fresh: set = frozenset()) -> list:
    """Free films: what is wanted more than usual, what is new, what is watched most. The places take turns. What was used already comes last, except what is being made right now: that stays where it was pressed."""
    live = [r for r in rows if r["platform"] in FREE and r["reuse"] in ("free", "check") and r["last_seen"] >= last.get(r["platform"], 0) - SLACK]

    def wanted(r) -> float:
        n = json.loads(r["numbers"])
        return -math.log10(max(n.get("day", 0), 10)) * max(1.0, min(20.0, n["day"] / max(n["usual"], 1)) if n.get("usual") is not None and "day" in n else 1.0)
    at = lambda r, k: json.loads(r["place"]).get(k)
    own = lambda p, k: sorted((r for r in live if r["platform"] == p and at(r, k)), key=lambda r: at(r, k))
    new = [r for r in own("nasa", "new")]
    q = turns(sorted((r for r in live if r["platform"] == "commons" and "of" in json.loads(r["numbers"])), key=wanted), turns(new, [r for r in own("nasa", "top") if r not in new]), own("blender", "top"))
    return sorted(q, key=lambda r: (r["film_id"] is not None and r["film_id"] not in fresh, r["reuse"] == "check"))


def _leads(rows: list, window: str, platform: str, lang: str, last: dict) -> tuple[list, list, list]:
    """What goes viral in one window: the links somebody added, newest first, then YouTube and Dailymotion, each in its own order."""
    added = sorted((r for r in rows if r["state"] == "added" and platform in ("", r["platform"])), key=lambda r: -r["last_seen"])
    seen, num, reach = [r for r in rows if r["state"] == "seen" and platform in ("", r["platform"])], lambda r: json.loads(r["numbers"]).get(window) or 0, SLACK if window in ("hour", "day") else 7 * HOUR
    dm = sorted((r for r in seen if r["platform"] == "dailymotion" and r["reuse"] in ("theirs", "yours") and lang in ("", r["lang"]) and num(r) and r["last_seen"] >= last["dailymotion"] - reach), key=lambda r: (-num(r), r["external_id"]))
    at = lambda r, la: json.loads(r["place"]).get(f"{window}:{la}")
    yt = turns(*(sorted((r for r in seen if r["platform"] == "youtube" and at(r, la)), key=lambda r: at(r, la)) for la in ((lang,) if lang else LANGS)))
    return added, list({r["id"]: r for r in yt}.values()), dm


def _first(yt: list, dm: list, window: str, la: str) -> tuple | None:
    """Who leads in one language: the first of YouTube's own list for it that is shown here, with its place there; otherwise the most watched one of Dailymotion."""
    q = sorted((json.loads(r["place"]).get(f"{window}:{la}", 0), r["id"], r) for r in yt)
    n, _, r = next((x for x in q if x[0]), (1, "", next((r for r in dm if r["lang"] == la), None)))
    return (n, r) if r else None


def listing(core, ws: str, window: str = "day", platform: str = "", lang: str = "", find: str = "", calm: bool = True) -> dict:
    """The page. Every place keeps its own order and its own numbers; between places they take turns. Tragedies and politics are left out, and counted, unless somebody wants them."""
    if window not in lists.WINDOWS:
        raise Invalid("Choose the hour, the day, the week or the month.", field="window")
    now, s = core.clock.now(), core.store
    src = s.all("SELECT * FROM source WHERE workspace_id=? AND (kind='clips' OR platform IN('tiktok','instagram','facebook')) ORDER BY name", ws)
    last = {r["platform"]: r["last_ok_at"] or 0 for r in src if r["kind"] == "clips"}
    every = s.all("SELECT * FROM hot WHERE workspace_id=? AND state<>'hidden' AND delete_by>? ORDER BY rowid DESC", ws, now)
    rows = [r for r in every if not calm or r["category"] not in GRAVE or r["state"] == "added"]
    added, yt, dm = _leads(rows, window, platform, lang, last)
    rank = {r["id"]: i + 1 for q in (yt, dm) for i, r in enumerate(q)}
    first = [(la, *w) for la in LANGS if (w := _first(yt, dm, window, la))]
    fresh = {r["id"] for r in s.all("SELECT id FROM film WHERE workspace_id=? AND created_at>?", ws, now - DAY)}
    out = {"window": window, "viral": [show(core, r, rank.get(r["id"]), window) for r in (added + turns(yt, dm))[:60]], "free": [show(core, r) for r in _free([r for r in rows if platform in ("", r["platform"])], last, fresh)[:36]], "places": [], "find": find, "left_out": len(turns(*_leads(every, window, platform, lang, last)[1:])[:60]) - len(turns(yt, dm)[:60]),
           "auto": s.setting(ws, "viral", {})[0].get("per_day", 0), "now": now, "world": [{**show(core, r, n, window), "for": la, "n": n} for la, n, r in first]}
    for r in src:
        h, why = sources.health(r, now)
        if r["adapter"] != "links":
            out["places"].append({"key": r["key"], "name": r["name"], "platform": r["platform"], "platform_name": NAME.get(r["platform"], r["platform"]), "health": h, "why": why, "at": r["last_ok_at"], "needs": "key" if r["key"] == "youtube_trends" and not core.vault.has_secret(ws, "source/youtube_trends") else "", "open": OPEN.get(r["platform"], r["url"])})
    if find:
        w = _words(find).lower()
        hit = sorted((r for r in every if r["about"] == w and json.loads(r["place"]).get("find")), key=lambda r: json.loads(r["place"])["find"])
        out["found"] = [show(core, r) for r in turns(*([r for r in hit if r["platform"] == p] for p in FREE))]
    return out


def in_short(core, ws: str) -> dict:
    """For Home: the first three clips, the first three free films that nobody used yet, who leads in every language, and when the lists were read."""
    r = listing(core, ws, "day")
    return {"viral": r["viral"][:3], "free": [x for x in r["free"] if not x["film"]][:3], "world": r["world"], "at": max((p["at"] or 0 for p in r["places"]), default=0) or None}


# from a line to clips --------------------------------------------------------------------------------------------------------------------------
def reclip(core, ws: str, actor: str, hid: str, sure: bool = False, by: str = "") -> dict:
    """Fetch a free film and cut it. A clip that belongs to somebody else is refused here, whatever the page says."""
    from .. import clips
    s, now = core.store, core.clock.now()
    r = row(s.c, "hot", ws, hid)
    lic = json.loads(r["licence"])
    if r["film_id"] and (f := s.one("SELECT f.*,a.key akey FROM film f JOIN asset a ON a.id=f.asset_id WHERE f.id=?", r["film_id"])):
        if p := assets.problem(s.c, now, ws, assets.get(s.c, ws, f["akey"])):
            raise Denied(p[1], p[0])
        if f["state"] in ("failed", "gone"):
            with s.tx() as c:
                clips.again(core, c, ws, f["id"], actor)
        return {"film": f["id"], "known": True}
    if r["reuse"] not in ("free", "check") or not lic:
        raise Denied("This clip belongs to its maker. Ask for the file, remix it in its own app, or make your own version.", "theirs")
    if r["reuse"] == "check" and not sure:
        raise Invalid(f"{r['note']} Open its page, watch it, and confirm.", "look", field="sure")
    key = s.val("SELECT key FROM source WHERE id=?", r["source_id"])
    ok, why = rights.check(s.c, now, ws, "source", key, "rendering")
    if not ok:
        raise Denied(why, "rights")
    who = r["creator"] or "Unknown maker"
    with s.tx() as c:
        fid = clips.order(core, c, ws, actor, title=r["title"], url=r["url"], where={"platform": r["platform"], "source": key, "id": r["external_id"], "file": json.loads(r["file"])}, by=by,
                          terms={"origin": "licensed" if lic["must"] else "public_domain", "creator": who, "licence": lic["name"], "licence_url": lic["url"], "attribution": licence.credit(who, lic)})
        c.execute("UPDATE hot SET film_id=?,version=version+1 WHERE id=?", (fid, hid))
        audit.append(c, now, ws, actor, "viral.clip", hid, {"film": fid, "url": r["url"], "licence": lic["name"], **({"looked": r["note"]} if r["reuse"] == "check" else {}), **({"by": by} if by else {})})
        events.emit(c, now, ws, "viral", hid, {"film": fid})
    return {"film": fid, "known": False}


def auto(core, ws: str) -> str | None:
    """Once a day the app takes the best free film by itself. The clips wait in Review, like all others."""
    s, now = core.store, core.clock.now()
    n = s.setting(ws, "viral", {})[0].get("per_day", 0)
    if s.val("SELECT count(*) FROM film WHERE workspace_id=? AND json_extract(want,'$.by')='auto' AND created_at>?", ws, now - DAY + HOUR) >= n:
        return None
    if s.val("SELECT count(*) FROM edition e JOIN story t ON t.id=e.story_id WHERE e.workspace_id=? AND t.kind='clip' AND e.state='review'", ws) >= ENOUGH:
        return None
    last = {r["platform"]: r["last_ok_at"] or 0 for r in s.all("SELECT platform,last_ok_at FROM source WHERE workspace_id=? AND kind='clips'", ws)}
    for r in _free(s.all("SELECT * FROM hot WHERE workspace_id=? AND state='seen' AND delete_by>?", ws, now), last):
        if r["film_id"] or r["reuse"] != "free" or json.loads(r["licence"]).get("same") or r["category"] in GRAVE or r["platform"] == "commons" and r["category"] not in KNOWN or r["seconds"] and not 20 <= r["seconds"] <= 1800 or json.loads(r["file"]).get("bytes", 0) > 600 << 20:
            continue
        try:
            return reclip(core, ws, core.auth.service(ws), r["id"], by="auto")["film"]
        except AttnError:
            continue
    return None


# what a person looks for, and what a person brings ---------------------------------------------------------------------------------------------
def _words(t: str) -> str:
    return " ".join(re.sub(r"[^\w'’-]+", " ", quarantine.clean(t, 200)[0]).split())[:80].strip(" -'’")


def find(core, net, ws: str, words: str, actor: str) -> dict:
    """Free films about a subject, from NASA and Wikimedia Commons at once."""
    w, s, now, note = _words(words), core.store, core.clock.now(), []
    if len(w) < 2:
        raise Invalid("Type what the film should show, for example: volcano.", field="words")

    def go(k: str):
        try:
            if not rights.check(s.c, now, ws, "source", k, "access")[0] or not sources.get(s.c, ws, k)["enabled"]:
                return []
            return {"nasa": lists.find_nasa, "commons": lists.find_commons}[k](_ask(net, k, 12), w)
        except AttnError as e:
            return e
        finally:
            s.release_thread()
    with ThreadPoolExecutor(2, thread_name_prefix="find") as ex:
        got = dict(zip(("nasa", "commons"), ex.map(go, ("nasa", "commons"))))
    ids = []
    with s.tx() as c:
        for r in c.execute("SELECT id FROM hot WHERE workspace_id=? AND about=?", (ws, w.lower())).fetchall():
            c.execute("UPDATE hot SET place=json_remove(place,'$.find') WHERE id=?", (r["id"],))
        for k, q in got.items():
            if isinstance(q, AttnError):
                note.append(q.message)
                continue
            src = sources.get(c, ws, k)
            for i, x in enumerate(q):
                old = c.execute("SELECT numbers FROM hot WHERE workspace_id=? AND platform=? AND external_id=?", (ws, x["platform"], x["id"])).fetchone()
                had = json.loads(old["numbers"]) if old else {}
                ids.append(put(core, c, ws, src, {**x, "numbers": {k: v for k, v in had.items() if k != "of"} | x["numbers"], "place": {"find": i + 1}, **({"of": had["of"]} if "of" in had else {})}, now, about=w.lower()))
        events.emit(c, now, ws, "viral", "find", {"found": len(ids)})
    pictures(core, net, ws, ids[:40], 8.0)
    return {"found": len(ids), "words": w, "note": " ".join(note)}


def add(core, net, ws: str, text: str, actor: str) -> dict:
    """A link somebody pasted. Known places are asked for the public name; no other page is opened."""
    a, now, s = lists.address(text), core.clock.now(), core.store
    if a is None:
        raise Invalid("Paste the address of a clip. In its app: Share, then Copy link.", field="url")
    key, x = "links", None
    try:
        key, x = _library(net, a) or ("links", None)
        if x is None and a["platform"] in ("youtube", "tiktok"):
            at = {"youtube": "https://www.youtube.com/oembed?", "tiktok": "https://www.tiktok.com/oembed?"}[a["platform"]]
            d = json.loads(_ask(net, "links", 5)(at + urlencode({"url": a["url"], "format": "json"})) or b"{}")
            x = lists.clip(a["platform"], a["id"], a["url"], d.get("title") or "", creator=lists.text(d.get("author_name"), 80) or a["creator"], creator_url=lists.text(d.get("author_url"), 200)) if d.get("title") else None
    except (Transient, Permanent, ValueError, KeyError, TypeError):  # the link alone is enough
        key, x = "links", None
    name = NAME.get(a["platform"], "Web")
    x = x or lists.clip(a["platform"], a["id"], a["url"], f"Clip by {a['creator']}" if a["creator"] else unquote(a["url"].removeprefix("https://"))[:120] if a["platform"] == "web" else f"{name} clip {a['id']}", creator=a["creator"])
    with s.tx() as c:
        i = put(core, c, ws, sources.get(c, ws, key), x, now, by=actor)
        audit.append(c, now, ws, actor, "viral.added", i, {"url": x["url"]})
        events.emit(c, now, ws, "viral", i, {"added": True})
    if x["thumb"]:
        pictures(core, net, ws, [i], 5.0)
    return {"id": i, "reuse": x["reuse"], "platform": x["platform"]}


def _library(net, a: dict) -> tuple[str, dict] | None:
    """A pasted page of a free library is a film that can be cut at once."""
    u = urlsplit(a["url"])
    if u.hostname == "commons.wikimedia.org" and (m := re.match(r"/wiki/File:(.+)", unquote(u.path))):
        q = [x for x in lists.about(_ask(net, "commons", 12), [m[1].replace("_", " ")]) if x["id"] == m[1].replace(" ", "_")]
        return ("commons", q[0]) if q else None
    if u.hostname == "images.nasa.gov" and (m := re.match(r"/details/([^/]+)", unquote(u.path))):
        q = [x for x in lists.find_nasa(_ask(net, "nasa", 5), "", m[1]) if x["id"] == m[1]]
        return ("nasa", q[0]) if q else None
    return None


def hide(core, c, ws: str, hid: str, actor: str, hidden: bool = True) -> None:
    r = row(c, "hot", ws, hid)
    c.execute("UPDATE hot SET state=?,version=version+1 WHERE id=?", ("hidden" if hidden else "added" if r["added_by"] else "seen", hid))
    events.emit(c, core.clock.now(), ws, "viral", hid, {"hidden": hidden})


def belongs(core, c, ws: str, hid: str, fid: str, actor: str) -> None:
    """The person brought the recording of this line: it is theirs, or its maker said yes."""
    row(c, "hot", ws, hid)
    row(c, "film", ws, fid)
    c.execute("UPDATE hot SET reuse='yours',film_id=?,version=version+1 WHERE id=?", (fid, hid))
    events.emit(c, core.clock.now(), ws, "viral", hid, {"film": fid})


ASK = {"en": "Hello {who}, I really like your clip “{title}”: {url}\n\nMay I post a short version of it on my channels, with your name and a link to you? If that is fine, please answer “yes” and send me the original file.\n\nThank you!",
       "ko": "안녕하세요, {who}님. 올리신 영상 “{title}” 정말 잘 봤습니다: {url}\n\n이 영상을 짧게 편집해서 제 채널에 올려도 될까요? 이름과 링크를 꼭 함께 적겠습니다. 괜찮으시면 “네”라고 답해 주시고 원본 파일을 보내 주세요.\n\n감사합니다!",
       "vi": "Chào {who}, mình rất thích clip “{title}” của bạn: {url}\n\nMình có thể đăng một bản ngắn của clip này lên kênh của mình, có ghi tên bạn và đường dẫn tới bạn không? Nếu được, bạn trả lời “đồng ý” và gửi giúp mình tệp gốc nhé.\n\nCảm ơn bạn!",
       "ja": "{who} 様\n\n投稿された動画「{title}」を拝見し、とても気に入りました：{url}\n\nこの動画を短く編集して、私のチャンネルに載せてもよろしいでしょうか。お名前とリンクを必ず記載します。よろしければ「はい」とご返信のうえ、元のファイルをお送りください。\n\nどうぞよろしくお願いいたします。",
       "hi": "नमस्ते {who}, मुझे आपका वीडियो “{title}” बहुत पसंद आया: {url}\n\nक्या मैं इसका एक छोटा रूप आपके नाम और लिंक के साथ अपने चैनलों पर डाल सकता/सकती हूँ? अगर ठीक है, तो कृपया “हाँ” लिखकर जवाब दें और मूल फ़ाइल भेज दें।\n\nधन्यवाद!"}


def request(core, ws: str, hid: str) -> dict:
    """The question to the maker, ready to send, in the language of the clip."""
    r = row(core.store.c, "hot", ws, hid)
    la = r["lang"] if r["lang"] in ASK else "en"
    return {"lang": la, "text": ASK[la].format(who=r["creator"] or {"ko": "제작자", "ja": "投稿者"}.get(la, ""), title=r["title"], url=r["url"]).replace(" ,", ","), "url": r["url"], "creator_url": r["creator_url"]}


# when a yes ends ----------------------------------------------------------------------------------------------------------------------------------
def recheck(core, net, ws: str) -> list[str]:
    """Once a day the pages of films from Wikimedia Commons are read again. A film that was deleted there, or is not free any more, was never free: its clips are recalled."""
    s, now, out = core.store, core.clock.now(), []
    films = {json.loads(f["want"])["from"]["id"]: f for f in s.all("SELECT f.*,a.key akey FROM film f JOIN asset a ON a.id=f.asset_id WHERE f.workspace_id=? AND a.status<>'blocked' AND json_extract(f.want,'$.from.platform')='commons'", ws)}
    if not films or not rights.check(s.c, now, ws, "source", "commons", "access")[0]:
        return out
    try:
        gone = lists.gone(_ask(net, "commons", 90), list(films))
    except (Transient, Permanent):
        return out  # no answer is no news
    for name, why in gone.items():
        with s.tx() as c:
            assets.block(core, c, ws, "system", films[name]["akey"], f"Wikimedia Commons {why}")
        out.append(films[name]["id"])
    if out:
        from .. import clips
        clips.tend(core)
    return out
