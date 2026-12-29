"""Destinations. A test destination lives on this computer; a live one always talks to the platform's own address."""
from __future__ import annotations

import json
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..kernel import audit, events
from ..kernel.clock import new_id
from ..kernel.db import J, bump, ins
from ..kernel.errors import Conflict, Invalid, NotFound

ADAPTERS = {"youtube": {"name": "YouTube Shorts", "live": "https://www.googleapis.com", "visibility": ["private", "unlisted", "public"]},
            "export": {"name": "Download package", "live": "", "visibility": ["private"]},
            "hand": {"name": "Posted by you", "live": "", "visibility": ["public"]}}
OWN = ("export", "hand")  # nothing leaves by itself: a person carries it out
LINES = ("telegram", "discord", "bluesky", "mastodon", "x", "buffer", "service")  # the doors through which the app itself hands over the link of a clip. Films never go there
NOT_BUILT = {"tiktok": "TikTok allows only private posts from apps it has not audited. Post there yourself, from the page Post.", "instagram": "Needs a Meta app review and a professional account. Post there yourself, from the page Post.",
             "facebook": "Needs a Meta app review and a Page. Post there yourself, from the page Post."}
MODES = {"observe": "Find and rank stories. Make nothing.", "review": "Prepare previews and wait for a person.", "autopilot": "Verify, produce, schedule and post within a signed limit."}
EDITABLE = {"label", "mode", "langs", "market", "tz", "quiet", "spacing_ms", "daily_cap", "visibility_max"}


def clean(f: dict) -> dict:
    if "tz" in f:
        try:
            ZoneInfo(f["tz"])
        except (ZoneInfoNotFoundError, ValueError):
            raise Invalid("Unknown time zone.") from None
    if "mode" in f and f["mode"] not in MODES:
        raise Invalid("Choose Observe, Review or Autopilot.")
    if "visibility_max" in f and f["visibility_max"] not in ("private", "unlisted", "public"):
        raise Invalid("Unknown visibility.")
    if "daily_cap" in f and not (isinstance(f["daily_cap"], int) and 0 <= f["daily_cap"] <= 50):
        raise Invalid("The daily limit is a number from 0 to 50.")
    if "spacing_ms" in f and not (isinstance(f["spacing_ms"], int) and 0 <= f["spacing_ms"] <= 7 * 86_400_000):
        raise Invalid("The gap between posts is between 0 and 7 days.")
    if "langs" in f and (not isinstance(f["langs"], list) or not all(isinstance(x, str) and 2 <= len(x) <= 5 for x in f["langs"])):
        raise Invalid("Choose languages from the list.")
    if "quiet" in f:
        for q in f["quiet"]:
            if len(q) != 2 or not all(isinstance(x, str) and len(x) == 5 and x[2] == ":" and x[:2].isdigit() and x[3:].isdigit() and int(x[:2]) < 24 and int(x[3:]) < 60 for x in q):
                raise Invalid("Write quiet hours like 22:00 to 07:00.")
    return f


def create(c, now: int, ws: str, actor: str, *, platform: str, label: str, environment: str, adapter: str | None = None, endpoint: str = "", **f) -> str:
    adapter = adapter or platform
    if platform in NOT_BUILT:
        raise Invalid(NOT_BUILT[platform], "not_available")
    if adapter not in ADAPTERS:
        raise Invalid("Unknown destination.")
    if environment == "test":
        if endpoint and urlsplit(endpoint).hostname not in ("127.0.0.1", "localhost"):
            raise Invalid("A test destination must be on this computer.")
    elif environment == "live":
        endpoint = ADAPTERS[adapter]["live"]  # never taken from a form: a wrong address would receive the account's keys
    else:
        raise Invalid("Choose live or test.")
    if environment == "live" and adapter != "export" and c.execute("SELECT practice FROM workspace WHERE id=?", (ws,)).fetchone()[0]:
        raise Invalid("A practice workspace never connects a live channel. Use your own workspace for that.", "practice")
    f = clean({k: v for k, v in f.items() if k in EDITABLE and k != "label"})
    aid = ins(c, "account", id=new_id("ac"), workspace_id=ws, platform=platform, label=label.strip()[:80] or ADAPTERS[adapter]["name"], environment=environment, adapter=adapter, endpoint=endpoint,
              status="not_connected", created_at=now, **f)
    audit.append(c, now, ws, actor, "account.created", aid, {"platform": platform, "environment": environment})
    _ruled(c, now, ws, actor, "A destination was added")
    events.emit(c, now, ws, "accounts", aid, {})
    return aid


def _ruled(c, now: int, ws: str, actor: str, note: str) -> None:
    """The rules of a destination are part of the workflow, so the history of its versions notes this change too."""
    from .. import flow
    flow.record(c, now, ws, actor, note)


def set_status(c, now: int, ws: str, aid: str, status: str, detail: str = "", actor: str = "system", external_id: str | None = None) -> None:
    f = dict(status=status, status_detail=detail[:300])
    if external_id is not None:
        f["external_id"] = external_id
    bump(c, "account", ws, aid, None, **f)
    audit.append(c, now, ws, actor, f"account.{status}", aid, {"detail": detail[:300]})
    events.emit(c, now, ws, "accounts", aid, {"status": status})


def update(c, now: int, ws: str, actor: str, aid: str, expect: int, **f) -> int:
    bad = set(f) - EDITABLE
    if bad:
        raise Invalid(f"{sorted(bad)[0]} cannot be changed here.")
    clean(f)
    if f.get("mode") == "autopilot" and get(c, ws, aid)["adapter"] in OWN:
        raise Invalid("Nothing goes out by itself here: you post it yourself.")
    v = bump(c, "account", ws, aid, expect, **{k: J(x) if isinstance(x, list) else x for k, x in f.items()})
    audit.append(c, now, ws, actor, "account.changed", aid, f)
    _ruled(c, now, ws, actor, "Changed on the Destinations page")
    events.emit(c, now, ws, "accounts", aid, {})
    return v


_full = lambda r: {**dict(r), "langs": json.loads(r["langs"]), "quiet": json.loads(r["quiet"])}


def get(c, ws: str, aid: str, line: bool = False) -> dict:
    """One destination. With `line` also a network that takes only links; everything that moves films does not know those."""
    r = c.execute("SELECT * FROM account WHERE id=? AND workspace_id=?", (aid, ws)).fetchone()
    if r is None or r["adapter"] in LINES and not line:
        raise NotFound("No such destination in this workspace.")
    return _full(r)


def listing(c, ws: str) -> list[dict]:
    """The destinations for films."""
    return [_full(r) for r in c.execute(f"SELECT * FROM account WHERE workspace_id=? AND adapter NOT IN{LINES} ORDER BY created_at", (ws,))]


def lines(c, ws: str) -> list[dict]:
    """The networks that the app serves with links, as long as they are not given up."""
    return [_full(r) for r in c.execute(f"SELECT * FROM account WHERE workspace_id=? AND adapter IN{LINES} AND status<>'revoked' ORDER BY created_at,rowid", (ws,))]


def seed_export(c, now: int, ws: str, langs: list[str]) -> str:
    """Every workspace starts with one destination that needs nobody's permission."""
    r = c.execute("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", (ws,)).fetchone()
    if r:
        return r[0]
    aid = create(c, now, ws, "system", platform="export", label="Download package", environment="live", langs=langs, visibility_max="private", spacing_ms=0, daily_cap=50)
    set_status(c, now, ws, aid, "connected", "Saves a ready-to-post folder on this computer. Nothing is posted.", external_id="this computer")
    return aid


def one_connected(c, ws: str, platform: str) -> None:
    if c.execute("SELECT 1 FROM account WHERE workspace_id=? AND platform=? AND status='connected'", (ws, platform)).fetchone() is None:
        raise Conflict("Connect the account first.")
