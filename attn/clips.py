"""Clips: the best moments of a recording, finished for the phone.

A recording gets in only when a person says that it is theirs or that its maker agreed, or when its licence allows everybody to use it. The recording lies in `home/footage`,
outside the backup and for thirty days; what was heard in it and the finished clips are kept like every other film. A clip is a story of its own kind with one edition,
so review, approval, Stop, receipts, recall and undo are the same as everywhere."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
from pathlib import Path

from .data import assets, quarantine
from .data.records import purge_films
from .kernel import audit, events
from .kernel.clock import DAY, iso, new_id
from .kernel.db import J, ins, row
from .kernel.errors import AttnError, Conflict, Invalid, NotFound, Permanent, StaleLease, Transient, Wait
from .kernel.words import cut
from .produce import spoken as S
from .story.numbers import NAMES

SOUND = (".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".opus")
PICTURE = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".ogv", ".avi", ".mpg", ".mpeg", ".mts", ".m2ts", ".3gp")
KEEP, LONGEST, SHORTEST = 30 * DAY, 180.0, 3.0  # three minutes is what YouTube Shorts and Instagram Reels take
MINE = "This is my own recording, or its maker gave me permission. Everyone who can be recognised in it agreed."
FRAMES = {"fill": "Fill the screen", "square": "Square, with a soft background", "whole": "The whole picture, with a soft background"}
FIRST = "en"  # the language of titles when nobody speaks, until the workspace has a reader of another one
GONE = "The recording is not on this computer any more. Drop it in again to cut this clip anew."
AWAY = "The film is not on this computer any more. Fetch it again to cut this clip anew."
MOST, SPARE = 2 << 30, 512 << 20  # the largest film that is fetched, and the space that always stays free


class Unreadable(AttnError):
    pass


def far(f) -> dict | None:
    """Where a free film can be fetched, when it came from a library."""
    return json.loads(f["want"]).get("from")


def folder(core) -> Path:
    d = core.home / "footage"
    d.mkdir(exist_ok=True)
    return d


def path(core, f) -> Path:
    return folder(core) / f"{f['sha256']}{Path(f['name']).suffix.lower()}"


def heard(core, f) -> dict:
    from .produce import studio
    return json.loads(studio.blob(core, f["heard"]).read_text("utf-8"))


# a recording comes in --------------------------------------------------------------------------------------------------------
def title_of(name: str) -> str:
    return cut(re.sub(r"[\s_]+", " ", Path(name).stem).strip() or "Recording", 90)


CAMERA = set("img vid dsc dscn dscf mov mvi gopr gx gh p pxl dji whatsapp telegram video image screen recording record capture screenrecording movie clip untitled export final copy at".split())
SMALL_PRINT = re.compile(r"(?i)\b(?:[48]k|uhd|(?:full ?)?hd|(?:720|1080|1440|2160)p\d*|\d{2,3} ?fps)\b")
SCENE = {"en": "{} (scene {})", "ko": "{} (장면 {})", "vi": "{} (cảnh {})", "ja": "{}（シーン{}）", "hi": "{} (दृश्य {})"}


def name_of(title: str, maker: str = "") -> str:
    """What people call a film: without its maker, who is credited anyway, and without technical words. A name that a camera gave says nothing, so it is none."""
    own, part = set(re.findall(r"\w{3,}", maker.lower())) - {"the", "and", "film", "films", "studio", "video"}, re.split(r"\s+[-–—|]+(?:\s+|$)", title.strip())
    keep = [p for p in part if p.strip() and not own & set(re.findall(r"\w{3,}", p.lower()))] or [part[0]]
    name = re.sub(r"\s{2,}", " ", SMALL_PRINT.sub("", " - ".join(keep))).strip(" -–—|.,")
    words = re.findall(r"[^\W\d_]+|\d+", name.lower())
    return "" if all(w.isdigit() or w in CAMERA for w in words) and (CAMERA & set(words) or sum(map(len, words)) >= 5) else name


def allowed(name: str) -> str:
    """The ending of a file this app can cut. What is really inside is looked at by the media engine."""
    ext = Path(name).suffix.lower()
    if ext not in PICTURE + SOUND:
        raise Invalid("Use a video or a sound file, for example .mp4, .mov, .webm or .mp3.", "kind")
    return ext


def _asset(core, c, ws: str, fid: str, actor: str, title: str, mine: bool, credit: str, terms: dict | None) -> str:
    """The right to use it, registered like that of every voice, map and font."""
    key, who = f"film.{fid}", c.execute("SELECT name FROM principal WHERE id=?", (actor,)).fetchone()
    who = who[0] if who else actor
    if terms:
        return assets.add(core, c, ws, actor, key=key, kind="video", title=title, status="cleared", **{k: terms.get(k, "") for k in ("origin", "creator", "licence", "licence_url", "attribution")})
    aid = assets.add(core, c, ws, actor, key=key, kind="video", title=title, origin="original", creator=credit or who, licence="Own recording, or used with permission", attribution=credit, status="cleared", needs_consent=1)
    assets.grant_consent(core, c, ws, actor, key, "publish clips of this recording", f"{who} confirmed on {iso(core.clock.now())[:10]}: {MINE}", None)
    return aid


def take(core, ws: str, actor: str, src: Path, name: str, *, title: str = "", mine: bool = False, credit: str = "", terms: dict | None = None, url: str = "", want: dict | None = None, sha: str = "") -> dict:
    """Register a file that has arrived and start listening to it. The same file is taken once."""
    from .produce.studio import sha_file
    allowed(name)
    if not mine and not terms:
        raise Invalid("Only your own recording can be used, or one whose maker agreed. Confirm this first.", "rights", field="mine")
    if terms and not all(terms.get(k) for k in ("creator", "licence", "licence_url", "attribution")):
        raise Invalid("The maker, the licence and its address have to be known.", "rights")
    sha, now, s = sha or sha_file(src), core.clock.now(), core.store
    old = s.one("SELECT f.*,a.key akey FROM film f JOIN asset a ON a.id=f.asset_id WHERE f.workspace_id=? AND f.sha256=? ORDER BY f.created_at DESC LIMIT 1", ws, sha)
    if old and (p := assets.problem(s.c, now, ws, assets.get(s.c, ws, old["akey"]))):
        raise Conflict(p[1] + " Clips of this recording cannot be made.", p[0], film=old["id"])
    here = old and path(core, old).is_file()
    size = src.stat().st_size
    if here:
        src.unlink()
        if old["state"] in ("ready", "listening"):
            return {"film": old["id"], "known": True}
    else:
        dst = folder(core) / f"{sha}{Path(old['name'] if old else name).suffix.lower()}"
        try:
            os.replace(src, dst)
        except OSError:  # another disk
            shutil.move(src, dst)
        os.utime(dst)
    with s.tx() as c:
        if old:
            fid, state = old["id"], "ready" if old["heard"] else "listening"
            c.execute("UPDATE film SET state=?,why='',done=?,step='',keep_until=?,version=version+1,updated_at=? WHERE id=?", (state, float(state == "ready"), now + KEEP, now, fid))
        else:
            fid, state = new_id("fm"), "listening"
            t = quarantine.clean(title or title_of(name), 200)[0].strip()[:120] or "Recording"
            ins(c, "film", id=fid, workspace_id=ws, asset_id=_asset(core, c, ws, fid, actor, t, mine and not terms, quarantine.clean(credit, 200)[0].strip()[:120], terms), title=t, name=Path(name).name[-200:], url=url[:600], sha256=sha,
                bytes=size, state=state, want=want or {}, keep_until=now + KEEP, created_by=actor, created_at=now, updated_at=now)
        audit.append(c, now, ws, actor, "film.taken", fid, {"sha256": sha, "bytes": size, "again": bool(old)})
        events.emit(c, now, ws, "films", fid, {"state": state})
        if state == "listening":
            _listen(core, c, ws, fid)
    return {"film": fid, "known": bool(old)}


def order(core, c, ws: str, actor: str, *, title: str, url: str, where: dict, terms: dict, by: str = "") -> str:
    """A free film that still lies at its library. The job that listens to it fetches it first."""
    fid, now, t = new_id("fm"), core.clock.now(), quarantine.clean(title, 200)[0].strip()[:120] or "Film"
    ins(c, "film", id=fid, workspace_id=ws, asset_id=_asset(core, c, ws, fid, actor, t, False, "", terms), title=t, name="film", url=url[:600], state="fetching", want={"from": where, **({"by": by} if by else {})},
        keep_until=now + KEEP, created_by=actor, created_at=now, updated_at=now)
    audit.append(c, now, ws, actor, "film.ordered", fid, {"url": url[:600], "licence": terms["licence"]})
    events.emit(c, now, ws, "films", fid, {"state": "fetching"})
    _listen(core, c, ws, fid)
    return fid


def _fetch(core, job, f, net):
    """Bring the film home. What an earlier try left is used; what is damaged, too large or not offered any more is not. Returns the row to go on with, or None when the job is over."""
    from .data import sources
    from .produce.studio import sha_file
    from .viral import lists
    s, at, ws, told = core.store, far(f), job["workspace_id"], [0.0]
    hosts, key = sources.HOSTS[at["source"]], at["source"]
    (core.home / "work").mkdir(exist_ok=True)
    part = lambda k: core.home / "work" / f"fetch-{f['id']}-{k}"

    def on(got: int, of: int | None) -> bool:
        if of and got / of - told[0] >= 0.04 and got < of:
            told[0] = got / of
            with s.tx() as c:
                if c.execute("SELECT 1 FROM film WHERE id=? AND state='fetching'", (f["id"],)).fetchone():
                    _set(core, c, f, done=round(told[0], 2), step="Fetching the film")
        return wanted()
    wanted = lambda: s.val("SELECT 1 FROM job j JOIN film f ON f.id=? WHERE j.id=? AND j.state='leased' AND j.fence=? AND f.state='fetching'", f["id"], job["id"], job["fence"]) is not None

    def tidy() -> None:
        for p in (core.home / "work").glob(f"fetch-{f['id']}-*"):
            p.unlink(missing_ok=True)
    try:
        try:
            files = lists.files(lambda u, h=None, cap=8 << 20: net.get(u, hosts, key, cap=cap, headers=h, patience=30), at)
        except (NotFound, AttnError) as e:
            if isinstance(e, (Transient, Permanent)):
                raise
            raise Unreadable("This film is not offered any more. Choose another one.") from None
        why, here = "This film is not offered any more. Choose another one.", None
        for k, x in enumerate(files):
            if shutil.disk_usage(core.home).free < SPARE + (x["bytes"] or 0):
                raise Unreadable("There is not enough free space on this computer for this film. Make some space, then try again.")
            try:
                net.save(x["at"], hosts, key, part(k), MOST, on)
            except NotFound:
                continue
            except Permanent as e:
                why = e.message
                continue
            here = (part(k), x)
            break
        if here is None:
            raise Unreadable(why)
        p, x = here
        if x.get("sha1") and _sha1(p) != x["sha1"]:
            p.unlink()
            raise Transient("The film arrived damaged. It is fetched again.", f"source:{key}")
    except StaleLease:
        if s.val("SELECT state FROM film WHERE id=?", f["id"]) == "fetching":
            raise
        tidy()
        with s.tx() as c:
            core.jobs.complete(job["id"], job["fence"], {"skipped": "nobody wants it any more"}, c)
        return None
    except Unreadable as e:
        tidy()
        with s.tx() as c:
            _set(core, c, f, state="failed", done=0.0, step="", why=e.message[:300])
            core.jobs.complete(job["id"], job["fence"], {"unreadable": e.message[:300]}, c)
        return None
    sha, size, now = sha_file(p), p.stat().st_size, core.clock.now()
    twin = s.one("SELECT f.*,a.key akey FROM film f JOIN asset a ON a.id=f.asset_id WHERE f.workspace_id=? AND f.sha256=? AND f.id<>? ORDER BY f.created_at DESC LIMIT 1", ws, sha, f["id"])
    bar = twin and assets.problem(s.c, now, ws, assets.get(s.c, ws, twin["akey"]))
    used = s.val("SELECT 1 FROM story WHERE workspace_id=? AND kind='clip' AND json_extract(angle,'$.film')=?", ws, f["id"])
    if twin and (bar or twin["state"] in ("ready", "listening") and not used):
        tidy()
        with s.tx() as c:
            if bar:
                _set(core, c, f, state="failed", why=f"{bar[1]} Clips of this recording cannot be made."[:300])
            else:  # the same film is here already, from somewhere else
                c.execute("UPDATE hot SET film_id=? WHERE film_id=?", (twin["id"], f["id"]))
                c.execute("DELETE FROM film WHERE id=?", (f["id"],))
                c.execute("DELETE FROM asset WHERE id=?", (f["asset_id"],))
                events.emit(c, now, ws, "films", twin["id"], {"state": twin["state"]})
            core.jobs.complete(job["id"], job["fence"], {"known": twin["id"]}, c)
        return None
    os.replace(p, folder(core) / f"{sha}{x['ext']}")
    os.utime(folder(core) / f"{sha}{x['ext']}")
    tidy()
    with s.tx() as c:
        if c.execute("SELECT state FROM film WHERE id=?", (f["id"],)).fetchone()[0] != "fetching":  # taken away in the last moment
            core.jobs.complete(job["id"], job["fence"], {"skipped": "gone"}, c)
            return None
        _set(core, c, f, state="ready" if f["heard"] else "listening", done=float(bool(f["heard"])), step="", why="", sha256=sha, bytes=size, name=f"{cut(re.sub(r'[/\\\x00-\x1f]', ' ', f['title']), 90)}{x['ext']}", keep_until=now + KEEP)
        audit.append(c, now, ws, "worker", "film.fetched", f["id"], {"sha256": sha, "bytes": size, "from": x["at"][:600]})
        if f["heard"]:
            core.jobs.complete(job["id"], job["fence"], {"again": True}, c)
    return None if f["heard"] else s.one("SELECT * FROM film WHERE id=?", f["id"])


def _sha1(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha1").hexdigest()


def _listen(core, c, ws: str, fid: str) -> None:
    n = c.execute("SELECT version FROM film WHERE id=?", (fid,)).fetchone()[0]
    core.jobs.enqueue(c, ws, "clip.find", f"clip.find:{fid}:{n}", {"film": fid}, priority=15)


# listening ---------------------------------------------------------------------------------------------------------------------
def _set(core, c, f, **k) -> None:
    now = core.clock.now()
    c.execute(f"UPDATE film SET {','.join(f'{x}=?' for x in k)},version=version+1,updated_at=? WHERE id=?", (*k.values(), now, f["id"]))
    events.emit(c, now, f["workspace_id"], "films", f["id"], {x: v for x, v in k.items() if x in ("state", "done", "step", "why")})


def find(core, job, net=None) -> dict:
    """The `clip.find` job: listen to the recording, name its best moments, and start one clip for each, the best first."""
    s, ws = core.store, job["workspace_id"]
    f = s.one("SELECT * FROM film WHERE id=? AND workspace_id=?", job["payload"]["film"], ws)
    if f is None or f["state"] in ("ready", "gone"):
        return {"skipped": f["state"] if f else "gone"}
    from .produce import studio
    try:
        if f["state"] == "fetching" and (f := _fetch(core, job, f, net)) is None:
            return studio.DONE
        if not path(core, f).is_file():
            with s.tx() as c:
                _set(core, c, f, state="gone", why=AWAY if far(f) else GONE)
            return {"skipped": "gone"}
        return _find(core, job, f)
    except StaleLease:
        raise
    except Wait as e:
        step = e.message.rstrip(".")
        if s.val("SELECT step FROM film WHERE id=?", f["id"]) != step:
            with s.tx() as c:
                _set(core, c, f, state="listening", done=0.0, step=step)
        raise
    except Exception as e:  # the page must not wait for ever; the cause stands under Health
        if isinstance(e, (Transient, OSError, sqlite3.OperationalError)) and job["retries"] < job["max_retries"]:  # these are tried again, see work.one
            raise
        with s.tx() as c:
            _set(core, c, f, state="failed", why=getattr(e, "message", "") or "Something went wrong inside the app. The cause is written down under Health.")
        raise


def _find(core, job, f) -> dict:
    from . import parts
    from .produce import studio
    if job["error_kind"] == "wait":  # it is known what is missing, so the recording is not opened for nothing
        parts.need(job["cause_key"].removeprefix("parts:"))
    s, ws, p, want = core.store, job["workspace_id"], path(core, f), json.loads(f["want"])
    work, told = core.home / "work" / f"{f['id']}-{job['fence']}", [0.0]
    shutil.rmtree(work, ignore_errors=True)
    (work / "out").mkdir(parents=True)

    def alive() -> bool:
        try:
            r = json.loads((work / "out" / "progress.json").read_text())
            if r["done"] - told[0] >= 0.02 and r["done"] < 1:
                told[0] = r["done"]
                with s.tx() as c:
                    _set(core, c, f, state="listening", done=r["done"], step=str(r["step"])[:60])
        except (OSError, ValueError, KeyError):
            pass
        return s.val("SELECT fence FROM job WHERE id=? AND state='leased'", job["id"]) == job["fence"]
    try:
        (work / "plan.json").write_text(json.dumps({"file": str(p), **{k: want[k] for k in ("lang", "n") if want.get(k)}}))
        r = studio.worker(["find", str(work / "plan.json"), str(work / "out")], studio.ROOT, 5400, alive)
        if not r.get("ok"):
            with s.tx() as c:
                _set(core, c, f, state="failed", why=str(r.get("unreadable"))[:300])
                audit.append(c, core.clock.now(), ws, "worker", "film.unreadable", f["id"], {"why": str(r.get("unreadable"))[:300]})
                core.jobs.complete(job["id"], job["fence"], {"unreadable": True}, c)
            _unlink(core, f)
            return studio.DONE
        if r.get("needs"):
            parts.need(r["needs"])
            raise Wait("The part has just arrived.", f"parts:{r['needs']}", seconds=1)
        h = json.loads((work / "out" / "heard.json").read_text("utf-8"))
        kept = studio.put_blob(core, work / "out" / "heard.json")["sha256"]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    mute = "" if h["lang"] in S.LANGS or not h["spoken_s"] else "This app cannot write captions in the language of this recording yet, so its clips carry no words."
    with s.tx() as c:
        if c.execute("SELECT state FROM film WHERE id=?", (f["id"],)).fetchone()[0] == "gone":  # taken away meanwhile
            core.jobs.complete(job["id"], job["fence"], {"skipped": "gone"}, c)
            return studio.DONE
        _set(core, c, f, state="ready", done=1.0, step="", why=mute if any(SHORTEST <= m["t1"] - m["t0"] <= LONGEST for m in h["moments"]) else mute or "No part of this recording stands well on its own. Choose the beginning and the end yourself.", heard=kept, lang=h["lang"], seconds=h["source"]["duration"])
        good = [m for m in sorted(h["moments"], key=lambda m: -m["score"]) if SHORTEST <= m["t1"] - m["t0"] <= LONGEST]
        scenes = sorted(m["t0"] for m in good if not m.get("hook"))
        good = [m if m.get("hook") else {**m, "scene": scenes.index(m["t0"]) + 1 if len(scenes) > 1 else 0} for m in good]
        made = [add(core, c, ws, f["id"], m, f["created_by"], 25 + i) for i, m in enumerate(good)]
        audit.append(c, core.clock.now(), ws, "worker", "film.heard", f["id"], {"lang": h["lang"], "seconds": h["source"]["duration"], "moments": len(made)})
        core.jobs.complete(job["id"], job["fence"], {"moments": len(made)}, c)
    return studio.DONE


def add(core, c, ws: str, fid: str, m: dict, actor: str, priority: int = 25) -> str:
    """One moment becomes a story of its own with one edition."""
    from .produce import studio
    f, now = row(c, "film", ws, fid), core.clock.now()
    slug = f"clip.{fid}.{round(m['t0'] * 10)}-{round(m['t1'] * 10)}"
    old = c.execute("SELECT id FROM story WHERE workspace_id=? AND slug=?", (ws, slug)).fetchone()
    if old:
        return old["id"]
    la = f["lang"] if f["lang"] in S.LANGS else FIRST
    sid = ins(c, "story", id=new_id("st"), workspace_id=ws, slug=slug, kind="clip", title=S.clean(m.get("hook") or f["title"], la)[:120], category="clip", state="verified", event_at=now, expires_at=None, trace_id=new_id("tr"), created_at=now, updated_at=now,
              angle={"text": f"A moment from “{f['title']}”: {', '.join(m.get('why') or ['chosen by a person'])}.", "film": fid, "t0": m["t0"], "t1": m["t1"], "score": m.get("score", 0), "why": m.get("why", []), **({"scene": m["scene"]} if "scene" in m else {})})
    studio.create(core, c, ws, sid, la, actor, reason="found in the recording", priority=priority)
    events.emit(c, now, ws, "stories", sid, {"state": "verified"})
    return sid


# one clip --------------------------------------------------------------------------------------------------------------------------
def voice(c, ws: str, st, wanted: str | None = None) -> dict:
    """People speak for themselves in a clip."""
    f = row(c, "film", ws, json.loads(st["angle"])["film"])
    key = c.execute("SELECT key FROM asset WHERE id=?", (f["asset_id"],)).fetchone()[0]
    if wanted and wanted != key:
        raise Invalid("A clip keeps its own voice.")
    return {"asset": key}


def _within(lines: list[list[dict]], t0: float, t1: float) -> list[list[dict]]:
    out = [[w for w in q if t0 <= (w["t0"] + w["t1"]) / 2 <= t1] for q in lines]
    return [q for q in out if q]


def region(h: dict, t0: float, t1: float, said: str | None, at: list | None, la: str) -> tuple[list[dict], list[list[int]]]:
    """The words between two moments, and which of them belong together. `said` is how a person corrected the words between the two moments `at`;
    it stays true when the clip later begins or ends somewhere else."""
    lines = [q["words"] for q in h["sentences"]]
    if said is not None:
        a, b = at or (t0, t1)
        part = [w for q in _within(lines, a, b) for w in q]
        words, sent = S.retext(part, said, la) if part and said.strip() else ([], [])
        before = _within(lines, -1, part[0]["t0"] - 1e-6) if part else []
        after = _within(lines, part[-1]["t1"] + 1e-6, 1e9) if part else lines
        lines = [[w for w in q if w["t0"] < part[0]["t0"]] for q in before] + [words[x:y] for x, y in sent] + [[w for w in q if w["t1"] > part[-1]["t1"]] for q in after] if part else lines
    words, sent = [], []
    for q in _within([q for q in lines if q], t0, t1):
        sent.append([len(words), len(words) + len(q)])
        words += q
    return words, sent


def build(core, c, e, st) -> tuple[dict, list[dict]]:
    """Everything the media engine and the platforms need, from what was heard and what a person changed."""
    a, ed, la = json.loads(st["angle"]), json.loads(e["script"]).get("edits", {}), e["lang"]
    f = row(c, "film", e["workspace_id"], a["film"])
    h, credit = heard(core, f), c.execute("SELECT attribution,creator,licence,licence_url,origin FROM asset WHERE id=?", (f["asset_id"],)).fetchone()
    t0, t1 = ed.get("t0", a["t0"]), ed.get("t1", a["t1"])
    words, sent = region(h, t0, t1, ed.get("said"), ed.get("at"), la)
    glue = "" if la == "ja" else " "
    lines = [{"text": glue.join(w["text"] for w in words[x:y]), "t0": words[x]["t0"]} for x, y in sent]
    safe = lambda t: re.sub(r"[<>]", "", S.clean(t, la)).strip()
    if spoken := bool(lines) and "scene" not in a:
        hook, title = S.headline(lines, la), ed.get("title") or cut(safe(S.headline(lines, la, 90)), 95)
    else:  # chosen for its picture and sound: it is called what the film is called, and the picture may fill the phone
        name = name_of(f["title"], credit["creator"])
        said = ed.get("title") or name
        hook = S.short(safe(said), la, 26 if la in ("ja", "ko") else 64) if S.writes(said) else ""
        title = ed.get("title") or cut(safe(SCENE[la].format(name or f["title"], a["scene"]) if a.get("scene") else name or f["title"]), 95)
    hook = ed.get("hook", hook)
    shape = ed.get("frame", "square" if spoken or h["source"].get("h", 0) < 600 else "fill")
    tags, about = ed.get("tags", json.loads(f["want"]).get("tags", [])), ed.get("about", "")
    by = credit["attribution"] if credit["origin"] == "original" else (f"Cut from “{f['title']}” by {credit['attribution']} ({credit['licence_url']}). {'Shortened, framed and captioned.' if words else 'Shortened and framed.'}" + (" This clip carries the same licence." if "BY-SA" in credit["licence"] else "")
                                                                      + (" NASA does not endorse this channel." if credit["creator"].startswith("NASA") else "") + (f"\nOriginal: {f['url']}" if f["url"] else ""))
    plan = {"schema": "attn.clip.v1", "lang": la, "file": path(core, f).name, "fps": h["source"]["fps"] or 30, "t0": t0, "t1": t1, "tight": ed.get("tight", spoken), "speech": [q for q in h["speech"] if q[1] > t0 and q[0] < t1],
            "loud": h.get("loud", [])[int(t0 * 10):int(t1 * 10) + 2], "words": words, "sentences": sent, "hook": hook, "cover": ed.get("cover") or hook or (title if spoken or "title" in ed and S.writes(title) else ""), "credit": credit["attribution"], "frame": shape,
            **({"x": ed["x"]} if "x" in ed else {})}
    meta = {"title": title, "description": "\n\n".join(x for x in (about, by, " ".join(f"#{t}" for t in tags)) if x), "tags": tags, "language": h["lang"] or la, "cover": plan["cover"], "category": "clip", "made_for_kids": False,
            "disclosures": {"ai_voice": False, "synthetic": False, "illustrated": False, "real_images": True, "text": credit["attribution"]},
            "sources": [{"title": f["title"], "origin": credit["creator"], "url": f["url"], "licence": credit["licence"], "licence_url": credit["licence_url"]}]}
    script = {"kind": "clip", "lang": la, "film": f["id"], "title": title, "cover": plan["cover"], "about": about, "tags": tags, "hook": hook, "said": "\n".join(q["text"] for q in lines), "t0": t0, "t1": t1, "frame": plan["frame"], "tight": plan["tight"],
              "seconds": h["source"]["duration"], "edits": ed, "beats": [{"id": "clip", "headline": hook, "say": " ".join(q["text"] for q in lines), "claims": []}], "read": [" ".join(q["text"] for q in lines)]}
    found = []
    if len(meta["description"].encode()) > 4900:
        found.append({"code": "meta.description", "level": "critical", "detail": "The description is longer than YouTube allows.", "at": None})
    return {"plan": plan, "script": script, "meta": meta, "claims": [], "numbers": []}, found


def make(core, c, b: dict, work: Path, alive) -> None:
    """Cut, frame and caption. The recording is used longer when somebody still works with it."""
    from .produce import studio
    f = row(c, "film", c.execute("SELECT workspace_id FROM film WHERE id=?", (b["script"]["film"],)).fetchone()[0], b["script"]["film"])
    p = path(core, f)
    if not p.is_file():
        raise Unreadable(AWAY if far(f) else GONE)
    (work / "plan.json").write_text(json.dumps({**b["plan"], "file": str(p)}, ensure_ascii=False), "utf-8")
    r = studio.worker(["clip", str(work / "plan.json"), str(work / "out")], studio.ROOT, 1500, alive)
    if not r.get("ok"):
        raise Unreadable(str(r.get("unreadable") or "This part of the recording cannot be read.")[:300])
    with core.store.tx() as w:
        w.execute("UPDATE film SET keep_until=? WHERE id=?", (core.clock.now() + KEEP, f["id"]))


def deps(c, b: dict) -> list[list]:
    return [["asset", c.execute("SELECT asset_id FROM film WHERE id=?", (b["script"]["film"],)).fetchone()[0], 1]]


def problem(meta: dict, assets_: list) -> str:
    """The maker of a recording is named in the text, or it does not go out."""
    return next((f"{a['title']}: the text does not name its maker: “{a['attribution']}”." for a in assets_ if a["attribution"] and a["attribution"] not in meta.get("description", "")), "")


CAN = ("title", "cover", "about", "hook", "said", "at", "tags", "t0", "t1", "tight", "frame", "x")


def valid(c, st, lang: str, ed: dict) -> None:
    a = json.loads(st["angle"])
    f = c.execute("SELECT seconds,lang FROM film WHERE id=?", (a["film"],)).fetchone()
    if lang != (f["lang"] if f["lang"] in S.LANGS else FIRST):
        raise Invalid("A clip stays in the language of its recording.", "language")
    if no := set(ed) - set(CAN):
        raise Invalid(f"“{sorted(no)[0]}” cannot be changed in a clip.")
    for k, most in (("title", 100), ("cover", 60), ("hook", 80), ("about", 2000), ("said", 6000)):
        if k in ed and (not isinstance(ed[k], str) or len(ed[k]) > most):
            raise Invalid(f"This text may have {most} characters at most.", field=k)
    if "title" in ed and not ed["title"].strip():
        raise Invalid("A clip needs a title.", field="title")
    if any(re.search(r"[<>]", ed.get(k, "")) for k in ("title", "about")):
        raise Invalid("Platforms do not accept < and > in a title or a description.", field="title")
    if any(quarantine.clean(ed[k], 7000)[1] for k in ("title", "cover", "hook", "about", "said") if k in ed):
        raise Invalid("This text holds characters nobody can see. Type it again.")
    if ed.get("frame", "fill") not in FRAMES or not isinstance(ed.get("tight", True), bool):
        raise Invalid("Choose how the picture is shown.", field="frame")
    if "tags" in ed and (not isinstance(ed["tags"], list) or len(ed["tags"]) > 12 or not all(isinstance(x, str) and re.fullmatch(r"\w{1,40}", x) for x in ed["tags"])):
        raise Invalid("Write each hashtag as one word, twelve at most.", field="tags")
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if "at" in ed and not (isinstance(ed["at"], list) and len(ed["at"]) == 2 and all(num(v) for v in ed["at"])):
        raise Invalid("The corrected words do not say where they belong.")
    if "x" in ed and not (num(ed["x"]) and 0 <= ed["x"] <= 1):
        raise Invalid("Choose a place inside the picture.", field="x")
    t0, t1 = ed.get("t0", a["t0"]), ed.get("t1", a["t1"])
    if not num(t0) or not num(t1) or t0 < 0 or t1 > f["seconds"] + 0.05 or t1 - t0 < SHORTEST:
        raise Invalid(f"The end has to come after the beginning, at least {SHORTEST:.0f} seconds later, and inside the recording.", field="t1")
    if t1 - t0 > LONGEST:
        raise Invalid("A clip may be three minutes long at most.", field="t1")


def change(core, c, ws: str, eid: str, actor: str, edits: dict, expect: int | None = None) -> str:
    """A new version of a clip with what a person changed. None takes a change back."""
    from .produce import studio
    e = row(c, "edition", ws, eid)
    s = json.loads(e["script"])
    if "said" in edits:  # these are the words of the clip as it was on the screen
        edits = {**edits, "at": [s["t0"], s["t1"]] if "t0" in s else None}
    ed = {k: v for k, v in {**s.get("edits", {}), **edits}.items() if v is not None}
    return studio.create(core, c, ws, e["story_id"], e["lang"], actor, edits=ed, reason="changed by a person", expect=expect, of=eid, priority=10)


def _grams(t: str) -> set[str]:
    t = re.sub(r"[\W_]+", "", t.lower())
    n = 3 if t.isascii() else 2
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def another(core, c, ws: str, fid: str, actor: str, words: str = "", seconds: float = 30.0, start: float | None = None) -> str:
    """One more clip, from words somebody remembers or from a place on the clock."""
    f = row(c, "film", ws, fid)
    if f["state"] != "ready":
        raise Conflict(f["why"] or "The app has to listen to this recording first.")
    h, la = heard(core, f), f["lang"]
    if start is not None:
        t0, t1, hook = start, min(start + seconds, h["source"]["duration"]), ""
        if t1 - t0 < SHORTEST:
            raise Invalid("Choose a place inside the recording.", field="start")
    else:
        want, ss = _grams(words), h["sentences"]
        if not want or not ss:
            raise Invalid("Type a few words that are said in the recording.", field="words")
        own = [_grams(q["text"]) for q in ss]
        fit = [max(len(want & g) / len(want), 0.9 * len(want & (g | own[i + 1])) / len(want) if i + 1 < len(ss) and want & g else 0) for i, g in enumerate(own)]
        i = max(range(len(ss)), key=lambda k: (fit[k], -k))
        if fit[i] < 0.55:
            raise Invalid("Nobody says this in the recording. Try other words that are said in it.", field="words")
        j = i
        while j + 1 < len(ss) and ss[j + 1]["t1"] - ss[i]["t0"] <= seconds:
            j += 1
        t0, t1 = max(0.0, ss[i]["t0"] - 0.15, ss[i - 1]["t1"] if i else 0.0), min(ss[j]["t1"] + 0.3, ss[j + 1]["t0"] if j + 1 < len(ss) else h["source"]["duration"], ss[i]["t0"] + LONGEST)
        hook = S.headline(ss[i:j + 1], la) if la in S.LANGS else ""
    return add(core, c, ws, fid, {"t0": round(t0, 3), "t1": round(t1, 3), "hook": hook, "why": ["chosen by a person"]}, actor, 10)


def away(core, c, ws: str, eid: str, actor: str) -> dict:
    """A clip nobody wants. It can be brought back."""
    from .story import stories
    return stories.withdraw(core, c, ws, row(c, "edition", ws, eid)["story_id"], actor, "Thrown away")


def back(core, c, ws: str, eid: str, actor: str) -> str:
    from .produce import studio
    e, now = row(c, "edition", ws, eid), core.clock.now()
    st = row(c, "story", ws, e["story_id"])
    if st["kind"] != "clip" or st["state"] != "withdrawn":
        raise Conflict("This clip was not thrown away.")
    a = c.execute("SELECT a.* FROM asset a JOIN film f ON f.asset_id=a.id WHERE f.id=?", (json.loads(st["angle"])["film"],)).fetchone()
    if p := assets.problem(c, now, ws, a):
        raise Conflict(p[1], p[0])
    c.execute("UPDATE story SET state='verified',hold_reason=NULL,version=version+1,updated_at=? WHERE id=?", (now, st["id"]))
    events.emit(c, now, ws, "stories", st["id"], {"state": "verified"})
    return studio.create(core, c, ws, st["id"], e["lang"], actor, reason="brought back by a person", priority=10)


def again(core, c, ws: str, fid: str, actor: str) -> None:
    """Listen once more after a fault, or fetch a free film again after its thirty days."""
    f = row(c, "film", ws, fid)
    if f["state"] not in (("failed", "gone") if far(f) else ("failed",)):
        raise Conflict("This recording has nothing to try again.")
    here = path(core, f).is_file()
    if not here and not far(f):
        raise Conflict(GONE)
    if p := assets.problem(c, core.clock.now(), ws, c.execute("SELECT * FROM asset WHERE id=?", (f["asset_id"],)).fetchone()):
        raise Conflict(p[1], p[0])
    _set(core, c, f, state="listening" if here else "fetching", done=0.0, step="", why="")
    audit.append(c, core.clock.now(), ws, actor, "film.again", fid, {})
    _listen(core, c, ws, fid)


# the end of a recording ----------------------------------------------------------------------------------------------------------------
def _unlink(core, f) -> None:
    """The file goes when no other workspace works with it."""
    if not core.store.val("SELECT 1 FROM film WHERE sha256=? AND id<>? AND state IN('listening','ready')", f["sha256"], f["id"]):
        path(core, f).unlink(missing_ok=True)


def drop(core, c, ws: str, fid: str, actor: str, why: str = "") -> None:
    """Remove the recording from this computer. Finished clips stay."""
    f = row(c, "film", ws, fid)
    if f["state"] == "gone":
        raise Conflict("This recording is already gone.")
    _set(core, c, f, state="gone", why=why or "You removed it.")
    audit.append(c, core.clock.now(), ws, actor, "film.removed", fid, {"why": why})


def forbidden(core, c, ws: str, a, reason: str, editions: list[str]) -> None:
    """The yes was taken back: the recording, what was heard in it and every clip that is not out are deleted, in every copy."""
    f, now = c.execute("SELECT * FROM film WHERE workspace_id=? AND asset_id=?", (ws, a["id"])).fetchone(), core.clock.now()
    if f is None:
        return
    if f["heard"]:
        ins(c, "tombstone", id=new_id("tb"), workspace_id=ws, kind="file", ref=f["heard"], vault_key=None, reason=reason, at=now)
    _set(core, c, f, state="gone", why=reason[:300], heard="")
    purge_films(core, c, ws, editions, reason)


def tend(core) -> dict:
    """A chore of every hour: recordings past their date leave this computer, and so does what nobody knows."""
    now, s, n = core.clock.now(), core.store, 0
    for f in s.all("SELECT * FROM film WHERE state IN('listening','ready')"):
        here = path(core, f).is_file()
        if here and f["keep_until"] > now or f["state"] == "listening" and here:
            continue
        with s.tx() as c:
            _set(core, c, f, state="gone", why="Its thirty days are over. The finished clips stay." if here else AWAY if far(f) else GONE)
        n += 1
    known = {path(core, f).name for f in s.all("SELECT * FROM film WHERE state IN('listening','ready')")}
    for p in folder(core).iterdir():
        if p.name not in known and (s.val("SELECT 1 FROM film WHERE sha256=?", p.name[:64]) or time.time() - p.stat().st_mtime > 86_400):
            p.unlink(missing_ok=True)
    return {"gone": n}


def in_short(c, ws: str) -> tuple[list[dict], list[dict]]:
    """For every page: the newest recordings with how far they are, and the newest clips in the shape of every other edition."""
    from .server.state import editions
    rows = c.execute("SELECT id,angle FROM story WHERE workspace_id=? AND kind='clip' AND state<>'withdrawn' ORDER BY created_at DESC,id LIMIT 60", (ws,)).fetchall()
    eds, clips = editions(c, ws, [r["id"] for r in rows]), []
    for r in rows:
        a = json.loads(r["angle"])
        clips += [{**e, "film": a["film"], "score": a.get("score", 0), "why_good": a.get("why", [])} for e in eds.get(r["id"], {}).values()]
    films = []
    for f in c.execute("SELECT id,title,state,done,step,why,lang,seconds,created_at FROM film WHERE workspace_id=? ORDER BY created_at DESC LIMIT 12", (ws,)):
        mine = [e["state"] for e in clips if e["film"] == f["id"]]
        pic = c.execute("SELECT id FROM hot WHERE film_id=? AND json_extract(picture,'$.sha') IS NOT NULL", (f["id"],)).fetchone()
        films.append({**dict(f), "hot": pic["id"] if pic else "", "ready": mine.count("review"), "making": sum(s in ("draft", "queued", "rendering") for s in mine), "clips": len(mine)})
    return films, clips


# looking ----------------------------------------------------------------------------------------------------------------------------------
def listing(core, c, ws: str, fid: str | None = None) -> dict:
    films, now = [dict(r) for r in c.execute("SELECT f.*,a.attribution,a.origin,a.licence FROM film f JOIN asset a ON a.id=f.asset_id WHERE f.workspace_id=? AND (?2 IS NULL OR f.id=?2) ORDER BY f.created_at DESC LIMIT 60", (ws, fid))], core.clock.now()
    barred = lambda f: (assets.problem(c, now, ws, c.execute("SELECT * FROM asset WHERE id=?", (f["asset_id"],)).fetchone()) or ("", ""))[1]
    clips: dict[str, list] = {}
    for e in c.execute("SELECT e.*,s.angle,s.state sstate,s.title stitle FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=? AND s.kind='clip' AND e.revision=(SELECT max(revision) FROM edition WHERE story_id=s.id) ORDER BY s.created_at DESC LIMIT 600", (ws,)):
        a, m, q = json.loads(e["angle"]), json.loads(e["meta"]), json.loads(e["qc"])
        clips.setdefault(a["film"], []).append({"edition": e["id"], "story": e["story_id"], "state": "withdrawn" if e["sstate"] == "withdrawn" else e["state"], "why_held": e["hold_reason"] or "", "title": m.get("title") or e["stitle"], "lang": e["lang"], "revision": e["revision"],
                                                "version": e["version"], "digest": e["digest"], "duration_ms": e["duration_ms"], "score": a.get("score", 0), "why": a.get("why", []), "t0": a["t0"], "t1": a["t1"], "verdict": q.get("verdict"), "film": bool(json.loads(e["files"]).get("video")),
                                                "ops": [dict(r) for r in c.execute("SELECT o.id,o.state,o.account_id,a.label,a.platform FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id=? AND o.kind='publish' ORDER BY o.created_at", (e["id"],))]})
    out = [{**{k: f[k] for k in ("id", "title", "url", "bytes", "seconds", "lang", "state", "done", "step", "why", "keep_until", "created_at", "version", "attribution", "origin", "licence")}, "barred": barred(f), "language": NAMES.get(f["lang"], f["lang"]),
            "clips": sorted(clips.get(f["id"], []), key=lambda q: (-q["score"], q["t0"]))} for f in films]
    old = {f["id"] for f in films if f["state"] == "gone" and now - f["updated_at"] > DAY}
    out = [f for f in out if f["state"] != "gone" or any(q["ops"] for q in f["clips"]) or (f["id"] not in old if f["barred"] else f["clips"])]  # what left nothing behind leaves the page
    return {"films": out, "bytes": sum(p.stat().st_size for p in folder(core).iterdir()), "free": shutil.disk_usage(folder(core)).free}


__all__ = ["take", "find", "add", "build", "make", "change", "drop", "forbidden", "tend", "listing", "J"]
