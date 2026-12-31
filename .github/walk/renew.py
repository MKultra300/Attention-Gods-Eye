"""renew.py <app> <version>: somebody has used the version before this one, and now presses Update now. It fails when the new version is not offered, does not go in, or when anything they entered is gone."""
from __future__ import annotations

import http.client
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP, WANT, T0 = sys.argv[1].rstrip("/"), sys.argv[2], time.monotonic()
DATA, PHRASE, KEY = Path.home() / ".attention/attention.db", "practice only: four random words", {"cookie": "", "csrf": "", "ws": ""}
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
MINE = ("SELECT url, place, state FROM share ORDER BY url, place", "SELECT k, yes, no FROM taste ORDER BY k", "SELECT id, name, limit_micro FROM budget ORDER BY id")


def say(*a) -> None:
    print(f"{time.monotonic() - T0:6.1f} s", *a, flush=True)


def ask(method: str, path: str, body: dict | None = None):
    head = {"Origin": APP, "Content-Type": "application/json", "X-Attn-Token": KEY["csrf"], "X-Device": "walk", "Cookie": KEY["cookie"]}
    try:
        with OPEN.open(urllib.request.Request(APP + path, None if body is None else json.dumps(body).encode(), head, method=method), timeout=60) as r:
            if c := re.search(r"attn=[^;]+", r.headers.get("Set-Cookie") or ""):
                KEY["cookie"] = c[0]
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ValueError(f"{method} {path}: {e.code} {e.read()[:300]!r}") from None


def at(path: str):
    return ask("GET", f"/api/w/{KEY['ws']}/{path}")


def do(name: str, **a):
    return ask("POST", f"/api/w/{KEY['ws']}/do/{name}", {"request_id": f"r{time.time_ns()}", **a})


def until(what: str, s: float, look, every: float = 0.3):
    end, last = time.monotonic() + s, ""
    while time.monotonic() < end:
        try:
            if x := look():
                return x
        except (OSError, ValueError, LookupError, http.client.HTTPException) as e:  # the app is away for a moment while the new version goes in
            last = str(e)
        time.sleep(every)
    raise SystemExit(f"Not within {s:.0f} s: {what}. {last}")


def newer() -> dict:
    return at("changes")["updates"]["app"]["newer"]


def offered() -> dict | None:
    do("update.look")
    n = newer()
    return n if n["newer"] == WANT else None


def mine() -> dict:
    """What this person has entered and done, as it lies in the app."""
    with sqlite3.connect(f"file:{DATA}?mode=ro", uri=True) as c:
        return {k: at("share?window=day")[k] for k in ("channel", "costs", "on")} | {"rows": [[list(r) for r in c.execute(q)] for q in MINE]}


have = until("the app answers", 60, lambda: ask("GET", "/api/session")["version"])
b = ask("POST", "/api/setup", {"name": "Mai", "phrase": PHRASE})
KEY.update(csrf=b["csrf"], ws=b["workspace"])
clip = until("a real clip of today", 120, lambda: at("share?window=day")["clips"][0])
do("share.channel", url="youtube.com/@yourname")
do("share.out", id=clip["id"], to=["x", "facebook"])
before = mine()
say(f"In version {have}: a name, a password, a channel and {len(before['rows'][0])} shares.")
n = until(f"version {WANT} is offered", 420, offered, 15)  # GitHub gives a new file to everybody within five minutes
say(f"“Version {WANT} is ready” with {len(n['news'])} points of news.")
do("update.renew", phrase=PHRASE)
t = time.monotonic()
n = until("the new version is in", 300, lambda: None if newer()["way"] else newer() | {"over": True})
if n["failed"]:
    raise SystemExit(f"The new version did not go in: {n['failed']}")
is_, now = ask("GET", "/api/session")["version"], mine()
say(f"{have} became {is_} {time.monotonic() - t:.1f} s after the press, still signed in.")
if is_ != WANT or now != before:
    raise SystemExit(f"This is not as it should be: {before} {now}")
say("Everything entered is still there.")
until("every part shows a sign of life", 60, lambda: all(x["ok"] for x in at("state")["workers"]))
say("Every part shows a sign of life.")
