"""The sources a workspace knows about, including the ones it is not allowed to read yet. A gap is shown, not hidden."""
from __future__ import annotations

import re

from ..kernel import audit, events
from ..kernel.clock import HOUR, MINUTE, new_id
from ..kernel.db import ins
from ..kernel.errors import Invalid
from . import rights

GCS, NOAA, GOES = "storage.googleapis.com", "noaa-swpc-pds.s3.amazonaws.com", "noaa-goes19.s3.amazonaws.com"
CATALOG = [  # key, name, platform, kind, adapter, url, hosts, fresh for
    ("gdelt", "World news monitor (GDELT)", "web_news", "topics", "gdelt", f"https://{GCS}/data.gdeltproject.org/gdeltv3/gal/", (GCS,), 2 * HOUR),
    ("noaa_swpc", "Space weather bulletins (NOAA)", "official", "primary", "noaa", f"https://{NOAA}/", (NOAA,), 90 * MINUTE),
    ("noaa_goes", "Sun images (NOAA GOES-19)", "official", "imagery", "goes", f"https://{GOES}/", (GOES,), 30 * HOUR),
    ("sky", "Sky calendar (computed here)", "sky", "primary", "sky", "local", (), 2 * HOUR),
    ("dailymotion", "Dailymotion (most watched new clips)", "dailymotion", "clips", "dailymotion", "https://www.dailymotion.com/", ("api.dailymotion.com", "s1.dmcdn.net", "s2.dmcdn.net"), 2 * HOUR),
    ("youtube_trends", "YouTube (most watched new clips)", "youtube", "clips", "youtube", "https://www.googleapis.com/youtube/v3/", ("www.googleapis.com", "i.ytimg.com"), 2 * HOUR),
    ("commons", "Wikimedia Commons (free films)", "commons", "clips", "commons", "https://commons.wikimedia.org/", ("wikimedia.org", "commons.wikimedia.org", "upload.wikimedia.org", "thumb.wikimedia.org"), 14 * HOUR),
    ("nasa", "NASA (free films)", "nasa", "clips", "nasa", "https://images.nasa.gov/", ("images-assets.nasa.gov", "images-api.nasa.gov"), 7 * HOUR),
    ("blender", "Blender (free films)", "blender", "clips", "blender", "https://video.blender.org/", ("video.blender.org",), 50 * HOUR),
    ("links", "Links you paste", "link", "clips", "links", "", ("www.youtube.com", "www.tiktok.com"), 2 * HOUR),
    ("tiktok_trends", "TikTok trends", "tiktok", "topics", "none", "https://open.tiktokapis.com/", (), 2 * HOUR),
    ("instagram_trends", "Instagram trends", "instagram", "topics", "none", "https://graph.facebook.com/", (), 2 * HOUR),
    ("facebook_trends", "Facebook trends", "facebook", "topics", "none", "https://graph.facebook.com/", (), 2 * HOUR),
    ("podcast_charts", "Apple Podcasts charts", "podcast", "topics", "none", "https://rss.applemarketingtools.com/", (), 26 * HOUR)]
HOSTS = {k[0]: k[6] for k in CATALOG}


def seed(core, c, ws: str, renew: bool = False) -> int:
    """The rows of a workspace. `renew` also brings what a newer version of the app knows better, and leaves alone what the owner decided."""
    now, n = core.clock.now(), 0
    rights.seed(c, now, ws, renew)
    if renew:
        for key, name, platform, kind, adapter, url, _, fresh in CATALOG:
            c.execute("UPDATE source SET name=?,platform=?,kind=?,adapter=?,url=?,fresh_ms=?,version=version+1 WHERE workspace_id=? AND key=? AND (name,platform,kind,adapter,url,fresh_ms)<>(?,?,?,?,?,?)",
                      (name, platform, kind, adapter, url, fresh, ws, key, name, platform, kind, adapter, url, fresh))
    for key, name, platform, kind, adapter, url, _, fresh in CATALOG:
        if c.execute("SELECT 1 FROM source WHERE workspace_id=? AND key=?", (ws, key)).fetchone():
            continue
        ins(c, "source", id=new_id("so"), workspace_id=ws, key=key, name=name, platform=platform, kind=kind, adapter=adapter, url=url,
            enabled=0, vault_key=core.vault.new_key(f"{ws}.{key}"), fresh_ms=fresh, status="blocked", status_detail="")
        ok, why = rights.check(c, now, ws, "source", key, "access")
        c.execute("UPDATE source SET enabled=?,status=?,status_detail=? WHERE workspace_id=? AND key=?", (int(ok), "new" if ok else "blocked", why, ws, key))
        n += 1
    return n


def get(c, ws: str, key: str):
    return c.execute("SELECT * FROM source WHERE workspace_id=? AND key=?", (ws, key)).fetchone()


def connect_key(core, c, ws: str, actor: str, key: str, value: str) -> None:
    """The owner's own free key for a list that needs one. It lies in the vault, and with it the owner accepts the terms of that place."""
    value, now = value.strip(), core.clock.now()
    if key != "youtube_trends":
        raise Invalid("This source needs no key.")
    if not re.fullmatch(r"[\w-]{20,80}", value):
        raise Invalid("This does not look like a key. A key is one long word of letters and digits.", field="key")
    core.vault.put_secret(ws, f"source/{key}", value)
    for r in c.execute("SELECT * FROM right_ WHERE workspace_id=? AND subject_kind='source' AND subject=? AND status='conditional' AND use<>'analytics'", (ws, key)).fetchall():
        rights.set_right(c, now, ws, actor, kind="source", subject=key, use=r["use"], status="conditional", conditions=r["conditions"], terms_url=r["terms_url"], recheck_days=30, confirmed=True)
    set_enabled(c, now, ws, key, True, actor)
    audit.append(c, now, ws, actor, "source.connected", key, {})


def forget_key(core, c, ws: str, actor: str, key: str) -> None:
    """Take the key away. What the list gave goes with it."""
    now = core.clock.now()
    core.vault.delete_secret(ws, f"source/{key}")
    c.execute("UPDATE right_ SET confirmed_by=NULL,version=version+1 WHERE workspace_id=? AND subject_kind='source' AND subject=? AND status='conditional'", (ws, key))
    c.execute("DELETE FROM hot WHERE source_id=(SELECT id FROM source WHERE workspace_id=? AND key=?)", (ws, key))
    c.execute("UPDATE source SET enabled=0,status='blocked',status_detail='The owner connects a key.',last_ok_at=NULL,version=version+1 WHERE workspace_id=? AND key=?", (ws, key))
    audit.append(c, now, ws, actor, "source.disconnected", key, {})
    events.emit(c, now, ws, "sources", key, {})


def mark(c, now: int, ws: str, key: str, ok: bool, detail: str = "") -> None:
    """Record a fetch result. The status shown to people is computed from this and the clock."""
    if ok:
        c.execute("UPDATE source SET last_ok_at=?,status='ok',status_detail=? WHERE workspace_id=? AND key=?", (now, detail[:300], ws, key))
    else:
        c.execute("UPDATE source SET status='failing',status_detail=? WHERE workspace_id=? AND key=? AND status<>'revoked'", (detail[:300], ws, key))
    events.emit(c, now, ws, "sources", key, {"ok": ok})


def health(s, now: int) -> tuple[str, str]:
    """live, stale, offline, blocked or revoked, with the reason in words."""
    if s["status"] in ("revoked", "blocked"):
        return s["status"], s["status_detail"]
    if not s["enabled"]:
        return "off", s["status_detail"] or "Turned off."
    if s["adapter"] == "links":
        return "live", "Used when you paste a link."
    if s["last_ok_at"] is None:
        return ("offline", s["status_detail"]) if s["status"] == "failing" else ("new", "Not read yet.")
    age = now - s["last_ok_at"]
    mins = age // MINUTE
    ago = f"{mins} min ago" if mins < 120 else f"{mins // 60} h ago"
    if age > 3 * s["fresh_ms"]:
        return "offline", f"Last answer {ago}. {s['status_detail']}".strip()
    if age > s["fresh_ms"]:
        return "stale", f"Last answer {ago}. {s['status_detail']}".strip()
    return "live", f"Last answer {ago}."


def cut_off(core, ws: str, now: int) -> bool:
    """Every place that was asked in the last hour failed. Then the fault is not theirs: this computer has no internet."""
    far = [k for k, hosts in HOSTS.items() if hosts]
    last = core.store.all(f"SELECT s.key,(SELECT f.state FROM fetch f WHERE f.source_id=s.id AND f.started_at>? AND f.state IN('ok','partial','failed') ORDER BY f.started_at DESC,f.rowid DESC LIMIT 1) state "
                          f"FROM source s WHERE s.workspace_id=? AND s.enabled=1 AND s.key IN({','.join('?' * len(far))})", now - 70 * MINUTE, ws, *far)
    tried = [r["state"] for r in last if r["state"]]
    return len(tried) > 1 and set(tried) == {"failed"}


def watch(core, tell: bool = True) -> int:
    """Open one incident for each source that went stale, close it when it answers again. A missing connection is one incident, whatever it hits.
    Where no films are made, only the places that list clips count. Without `tell` nobody hears yet that a source is silent."""
    from .. import flow
    now, n, off, films = core.clock.now(), 0, {}, {}
    is_open = lambda ws, key: core.store.one("SELECT 1 FROM incident WHERE workspace_id=? AND cause_key=? AND state<>'resolved'", ws, key) is not None
    for (ws,) in core.store.all("SELECT id FROM workspace"):
        off[ws], films[ws] = cut_off(core, ws, now), flow.makes(core.store.c, ws)
        if off[ws] and not is_open(ws, "internet"):
            with core.store.tx() as c:
                core.incidents.report(c, ws, "internet", "None of the places this app reads has answered in the last hour. Everything that needs the internet waits and goes on by itself. Check the network of this computer.")
            n += 1
        elif not off[ws] and is_open(ws, "internet") and core.store.val("SELECT max(last_ok_at) FROM source WHERE workspace_id=? AND url<>'local'", ws) > core.store.val("SELECT detected_at FROM incident WHERE workspace_id=? AND cause_key='internet' AND state<>'resolved'", ws):
            with core.store.tx() as c:
                core.incidents.resolve(c, ws, "internet", "The connection is back.")
    for s in core.store.all("SELECT * FROM source WHERE enabled=1 AND revoked_at IS NULL"):
        (state, why), needed = health(s, now), s["kind"] == "clips" or films[s["workspace_id"]]
        key = f"source:{s['key']}"
        if needed and state in ("stale", "offline"):
            if not tell or off[s["workspace_id"]] and s["url"] != "local":
                continue
            if core.store.one("SELECT 1 FROM incident WHERE workspace_id=? AND cause_key=? AND state<>'resolved'", s["workspace_id"], key) is None:
                with core.store.tx() as c:
                    core.incidents.report(c, s["workspace_id"], key, f"{s['name']} is {state}. {why}", detail={"source": s["key"]})
                n += 1
        elif (state == "live" or not needed) and core.store.one("SELECT 1 FROM incident WHERE workspace_id=? AND cause_key=? AND state<>'resolved'", s["workspace_id"], key):
            with core.store.tx() as c:
                core.incidents.resolve(c, s["workspace_id"], key, "The source is answering again." if needed else "Only films need it, and none are made here.")
    return n


def set_enabled(c, now: int, ws: str, key: str, on: bool, actor: str) -> None:
    if on:
        ok, why = rights.check(c, now, ws, "source", key, "access")
        if not ok:
            from ..kernel.errors import Denied
            raise Denied(why, "rights")
    c.execute("UPDATE source SET enabled=?,status=CASE WHEN status='revoked' THEN status ELSE ? END,version=version+1 WHERE workspace_id=? AND key=?", (int(on), "new" if on else "off", ws, key))
    audit.append(c, now, ws, actor, "source.enabled" if on else "source.disabled", key, {})
    events.emit(c, now, ws, "sources", key, {})
