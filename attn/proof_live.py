"""Proof that only real work can give: real hours, real posts, real people, this computer. Each reader looks at the records of one workspace and
says pass, fail, blocked (somebody outside or the owner has to act first) or untested (it has not happened yet), always with the reason."""
from __future__ import annotations

import json

from . import alerts, flow
from .data import rights, sources
from .deliver import ops
from .kernel.clock import DAY, HOUR, MINUTE

PUBLIC = ("public", "unlisted")


def _r(result: str, say: str, at: int | None = None, do: str = "", view: str = "", label: str = "") -> dict:
    return {"result": result, "say": say, "at": at, "next": {"label": label, **({"do": do} if do else {"view": view})} if label else None}


def _practice(core, ws: str) -> bool:
    return bool(core.store.val("SELECT practice FROM workspace WHERE id=?", ws))


def lists(core, ws: str, now: int) -> dict:
    s = [(r, *sources.health(r, now)) for r in core.store.all("SELECT * FROM source WHERE workspace_id=? AND adapter NOT IN('none','links')", ws)]
    s = [x for x in s if x[1] not in ("off", "blocked", "revoked")]
    live, bad = [x for x in s if x[1] == "live"], [x for x in s if x[1] in ("stale", "offline")]
    if not any(r["last_ok_at"] for r, _, _ in s):
        return _r("untested", "Nothing has been read yet.", view="sources", label="Look at the sources")
    at = max(r["last_ok_at"] or 0 for r, _, _ in s)
    if bad:
        return _r("fail", f"{len(live)} of {len(s)} sources are fresh. Too old: {', '.join(r['name'] for r, _, _ in bad)}.", at, view="sources", label="Look at the sources")
    return _r("pass", f"All {len(live)} sources in use answered in time.", at)


def networks(core, ws: str, now: int) -> dict:
    r = core.store.one("SELECT * FROM source WHERE workspace_id=? AND key='youtube_trends'", ws)
    rest = "TikTok, Instagram, Facebook and podcasts give no outside app such a list; they are named as gaps."
    if r is None or r["last_ok_at"] is None or sources.health(r, now)[0] != "live":
        return _r("blocked", f"YouTube gives its list only with a key of your own. {rest}", view="sources", label="Add your YouTube key")
    return _r("pass", f"YouTube is read with your key. {rest}", r["last_ok_at"])


def terms(core, ws: str, now: int) -> dict:
    rows = core.store.all("SELECT subject,basis,MAX(confirmed_by) who,MIN(checked_at) at FROM right_ WHERE workspace_id=? AND status<>'denied' GROUP BY subject_kind,subject,basis", ws)
    if not rows:
        return _r("untested", "No terms are recorded yet.", view="rights", label="Look at the rights")
    late = {d["subject"] for d in rights.due(core.store.c, now, ws, 0)}
    todo = {r["subject"] for r in rows if not r["who"] and r["basis"] not in ("read", "owner", "file")} | late
    n = len({r["subject"] for r in rows})
    if todo:
        return _r("blocked", f"{n - len(todo)} of {n} are read. {len(todo)} rest on a summary or are due for another look.", max(r["at"] for r in rows), view="rights", label="Open the pages and confirm")
    return _r("pass", f"All {n} were read on the official pages.", max(r["at"] for r in rows))


def advantage(core, ws: str, now: int) -> dict:
    n = core.store.val("SELECT count(DISTINCT op_id) FROM metric WHERE workspace_id=? AND mode='live'", ws)
    return _r("untested", (f"Numbers for {n} posts are here. " if n else "There are no audience numbers yet. ") + "The comparison needs posts of the same age made by people, after 7 and 28 days.", view="post", label="Post something")


def readers(core, ws: str, now: int) -> dict:
    """Only whole scores of people who said that they know the language count, and only outside of practice."""
    langs = sorted(flow.read(core.store.c, ws)["langs"])
    if _practice(core, ws):
        return _r("untested", "This is a practice workspace. Scores given here prove nothing about real films.")
    got: dict[str, int] = {}
    for r in core.store.all("SELECT r.lang,r.scores,r.at,m.langs FROM review r JOIN membership m ON m.principal_id=r.reviewer AND m.workspace_id=r.workspace_id "
                            "JOIN principal p ON p.id=r.reviewer WHERE r.workspace_id=? AND r.reviewer_kind='human' AND r.verdict='pass' AND p.kind='human'", ws):
        if len(json.loads(r["scores"])) >= 8 and r["lang"] in json.loads(r["langs"]):
            got[r["lang"]] = max(got.get(r["lang"], 0), r["at"])
    from .story.numbers import NAMES
    say = lambda ls: ", ".join(NAMES.get(x, x) for x in ls)
    miss = [x for x in langs if x not in got]
    if miss:
        return _r("untested", f"Nobody has scored a film yet in: {say(miss)}." + (f" Done: {say(got)}." if got else ""), max(got.values(), default=None), view="people", label="Add somebody who speaks it")
    return _r("pass", f"Scored by people: {say(langs)}.", min(got.values()))


def posted(core, ws: str, now: int) -> dict:
    rows = core.store.all("SELECT o.state,o.confirmed_at FROM op o JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND a.environment='live' AND o.kind='publish'", ws)
    seen = [r for r in rows if r["confirmed_at"] is not None and r["state"] in ops.SEEN]
    if any(r["state"] in PUBLIC for r in seen):
        return _r("pass", f"{sum(r['state'] in PUBLIC for r in seen)} posts are confirmed by the platform.", max(r["confirmed_at"] for r in seen))
    if seen:
        return _r("untested", "The platform has confirmed a private post. Private proves private only.", max(r["confirmed_at"] for r in seen), view="destinations", label="Look at the channels")
    told = sum(r["state"] == "told" for r in rows)
    return _r("blocked", (f"You posted {told} films yourself. That is your word, not the platform's. " if told else "") + "No channel is connected with your permission to post.", view="destinations", label="Connect a channel")


def books(core, ws: str, now: int) -> dict:
    k = {r["kind"]: r["at"] for r in core.store.all("SELECT kind,MAX(event_at) at FROM money WHERE workspace_id=? AND mode='live' AND event_at>? AND kind<>'estimate' GROUP BY kind", ws, now - 30 * DAY)}
    miss = [w for x, w in (("actual", "costs"), ("overhead", "overhead"), ("revenue", "income")) if x not in k]
    return _r("untested", f"Not written down for the last 30 days: {', '.join(miss)}.", max(k.values(), default=None), view="money", label="Write it down") if miss else _r("pass", "Costs, overhead and income are written down.", min(k.values()))


def pictures(core, ws: str, now: int) -> dict:
    r = core.store.one("SELECT * FROM touch WHERE workspace_id=? AND kind='frames' ORDER BY at DESC LIMIT 1", ws)
    if r is None:
        return _r("untested", "It was not measured yet. It takes one minute.", view="globe", label="Measure on the globe")
    good = r["spent_ms"] >= 950
    return _r("pass" if good else "fail", f"{r['spent_ms'] / 10:.0f} % of the seconds had 30 pictures or more; 95 % are asked for." + ("" if good else " The pages without the globe are quicker on this computer."), r["at"],
              view="globe", label="" if good else "Measure again")


def rehearsed(core, ws: str, now: int) -> dict:
    t = json.loads(core.store.val("SELECT v FROM meta WHERE k='backup_tested'") or "null")
    if not t:
        ready = core.store.val("SELECT 1 FROM meta WHERE k='backup_folder'")
        return _r("untested", "The app tries a copy once a day by itself. The first try has not happened yet." if ready else "No backup is set up yet.", view="recovery", label="Look at the backup" if ready else "Set up the backup")
    return _r("pass" if t.get("ok", True) else "fail", "A copy was opened and compared, without touching your work." if t.get("ok", True) else "The last copy could not be brought back.", t["at"], view="recovery", label="" if t.get("ok", True) else "Look at the backup")


def copies(core, ws: str, now: int) -> dict:
    m = {r["k"]: r["v"] for r in core.store.all("SELECT k,v FROM meta WHERE k IN('backup_folder','backup_apart')")}
    if "backup_folder" not in m:
        return _r("blocked", "No backup is set up yet.", view="recovery", label="Set up the backup")
    if m.get("backup_apart") != "1":
        return _r("blocked", "The copies lie on the same disk as the app. If the disk breaks, both are gone.", view="recovery", label="Choose another disk")
    return _r("pass", "The copies lie on another disk.", now)


def _hours(core, ws: str, now: int, n: int, early: int) -> dict:
    """The newest unbroken row of real hours. A faster clock proves nothing, and a missed hour ends the row."""
    rows = core.store.all("SELECT t.slot_at,t.state,t.started_at,t.start_kind,t.clock FROM slot t JOIN schedule s ON s.id=t.schedule_id WHERE s.workspace_id=? AND s.kind='discover.hour' "
                          "AND t.state NOT IN('due','running') ORDER BY t.slot_at DESC LIMIT ?", ws, n)
    row: list = []
    for r in rows:
        if r["clock"] != "real" or r["started_at"] is None or r["state"] == "missed" or (row and row[-1]["slot_at"] - r["slot_at"] != HOUR):
            break
        row.append(r)
    good = sum(r["started_at"] - r["slot_at"] <= 5 * MINUTE for r in row)
    asleep = sum(r["start_kind"] == "catch_up" for r in row)
    failed = sum(r["state"] == "failed" for r in row)
    more = (f" {asleep} were caught up after a pause." if asleep else "") + (f" {failed} found no source that answered." if failed else "")
    if len(row) < n:
        return _r("untested", f"{len(row)} of {n} hours in a row so far.{more} The computer has to stay switched on.", row[0]["slot_at"] if row else None, view="health", label="Look at the hours")
    if good < early:
        return _r("fail", f"{good} of {n} started within five minutes; {early} are asked for.{more}", row[0]["slot_at"], view="health", label="Look at the hours")
    return _r("pass", f"{n} hours in a row, {good} of them started within five minutes.{more}", row[0]["slot_at"])


def hours24(core, ws: str, now: int) -> dict:
    return _hours(core, ws, now, 24, 0)


def hours168(core, ws: str, now: int) -> dict:
    return _hours(core, ws, now, 168, 167)


def previews(core, ws: str, now: int) -> dict:
    """From the moment a film is ordered until it can be watched, counted for finished work of the last seven days."""
    t = sorted(r["ms"] for r in core.store.all("SELECT updated_at-created_at ms FROM job WHERE workspace_id=? AND kind='edition.render' AND state='done' AND updated_at>?", ws, now - 7 * DAY))
    if len(t) < 20:
        return _r("untested", f"{len(t)} films were made in the last seven days; twenty are needed for a fair number.", view="clips", label="Make clips")
    p = t[max(0, -(-len(t) * 95 // 100) - 1)]
    return _r("pass" if p <= 10 * MINUTE else "fail", f"95 of 100 were ready within {p / MINUTE:.1f} minutes, half of them within {t[len(t) // 2] / MINUTE:.1f}. Counted: {len(t)}.", now, view="health", label="" if p <= 10 * MINUTE else "Look at the work")


def arrived(core, ws: str, now: int) -> dict:
    r = [x for x in alerts.routes(core, ws) if x.get("confirmed_at")]
    if not r:
        return _r("untested", "Nobody has pressed “It arrived” yet.", view="health", label="Add your phone")
    return _r("pass", "A message arrived, and a person said so.", max(x["confirmed_at"] for x in r))


def workload(core, ws: str, now: int) -> dict:
    from .server.views import load
    w = load(core, ws)
    if w["practice"]:
        return _r("untested", "This is a practice workspace. It says nothing about your real work.")
    if w["editions"] < 20 or w["minutes_a_day"] is None or w["decision_age_ms"] is None:
        return _r("untested", f"{w['editions']} films in 28 days; twenty and some decisions are needed for a fair number.", view="money", label="Look at the numbers")
    n, lim = {"interventions_per_100": w["per_100"], "minutes_a_day": w["minutes_a_day"], "decision_age_hours": w["decision_age_ms"] / HOUR}, w["limits"]
    say = {"interventions_per_100": "{:.0f} steps for a hundred films", "minutes_a_day": "{:.0f} minutes a day", "decision_age_hours": "decisions after {:.0f} hours"}
    over = [say[k].format(v) for k, v in n.items() if v > lim[k]]
    return _r("fail", f"Above your limits: {'; '.join(over)}.", now, view="settings", label="Look at the limits") if over else _r("pass", "Steps, minutes and the age of decisions are inside your limits.", now)


READ = {f.__name__: f for f in (lists, networks, terms, advantage, readers, posted, books, pictures, rehearsed, copies, hours24, hours168, previews, arrived, workload)}
