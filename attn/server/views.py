"""Everything a page can read. Reading never changes anything, and every address names the permission it needs."""
from __future__ import annotations

import json
from pathlib import Path

from .. import alerts, recover
from ..data import assets, rights, sources
from ..deliver import accounts, connect, gate, ops, recall
from ..discover import rank
from ..kernel import audit, backup
from ..kernel.authority import ROLES, STEP_UP
from ..kernel.clock import DAY, HOUR
from ..kernel.db import row
from ..kernel.errors import AttnError, Invalid, KeyDestroyed, NotFound
from ..produce import studio
from ..story import claims as C
from . import state
from .door import OPEN, SIGNED_IN, Ask, Door
from .http import File, Live, Page

VERSION = (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip() if (Path(__file__).resolve().parents[2] / "VERSION").exists() else "dev"
ROLE_NAMES = {"owner": "Owner", "operator": "Operator", "reviewer": "Reviewer", "readonly": "Read-only", "service": "Service"}


def _rows(q: Ask, sql: str, *a) -> list[dict]:
    return [dict(r) for r in q.core.store.all(sql, *a)]


def names(core, ws: str) -> dict[str, str]:
    return {r["id"]: r["name"] for r in core.store.all("SELECT p.id,p.name FROM principal p JOIN membership m ON m.principal_id=p.id WHERE m.workspace_id=?", ws)} | {"system": "The system", "worker": "A worker"}


# before signing in ---------------------------------------------------------------------------------
def session(q: Ask) -> dict:
    core, out = q.core, {"version": VERSION, "now": q.core.clock.now(), "setup": False, "signed_in": False, "mode": backup.mode(q.core.store.c)}
    out["setup"], out["one"] = core.store.val("SELECT 1 FROM workspace LIMIT 1") is None, core.auth.alone()
    s = core.auth.session(q.token)
    if s:
        ws = _rows(q, "SELECT w.id,w.name,w.tz,w.practice,m.role,m.langs FROM membership m JOIN workspace w ON w.id=m.workspace_id WHERE m.principal_id=? ORDER BY w.practice,w.created_at", s["principal_id"])
        out |= {"signed_in": True, "name": s["name"], "id": s["principal_id"], "csrf": s["csrf"], "stepup_until": s["stepup_until"], "session": s["id"][:12],
                "workspaces": [{**w, "practice": bool(w["practice"]), "langs": json.loads(w["langs"]), "can": sorted(ROLES[w["role"]])} for w in ws]}
    return out


def back_from_platform(q: Ask) -> Page:
    """The browser returns here from the platform's permission page. The answer counts only if it belongs to a request we made."""
    try:
        r = connect.finish(q.core, q.query.get("state", ""), q.query.get("code"), q.query.get("error"))
        t, m = ("Connected", f"{r.get('channel') or 'The channel'} is connected. Nothing will be posted until you authorize it.") if r.get("connected") else ("Not connected", r.get("why") or "The platform did not give its permission.")
    except AttnError as e:
        t, m = "Not connected", str(e)
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Page(f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{esc(t)}</title><link rel="stylesheet" href="/style.css"><main class="lone"><h1>{esc(t)}</h1><p>{esc(m)}</p><p><a class="btn primary" href="/#/destinations">Back to destinations</a></p></main></html>')


# the shared picture ----------------------------------------------------------------------------------
def whole(q: Ask) -> dict:
    at = q.query.get("at")
    if at:
        if not at.isdigit():
            raise Invalid("Not a time.")
        s = state.recall_moment(q.core, q.ws, int(at))
        s["cursor"] = None
        return s
    return state.build(q.core, q.ws, q.who)


def live(q: Ask) -> Live:
    after = q.query.get("after", "0")
    return Live(q.ws, q.token, q.actor, int(after) if after.isdigit() else 0)


def moments(q: Ask) -> dict:
    return {"at": state.moments(q.core, q.ws), "every_ms": state.EVERY, "kept_ms": state.KEEP}


# finding ------------------------------------------------------------------------------------------------
def rising(q: Ask) -> dict:
    g, c = q.query, q.core.store.c
    w = g.get("window", "day")
    if w not in rank.WINDOWS:
        raise Invalid("Choose hour, day, week, month or year.")
    f = {k: g.get(k) for k in ("platform", "category", "lang", "market")}
    slot = int(g["slot"]) if g.get("slot", "").isdigit() else None
    r = state.opportunities(c, q.ws, w, 10, slot=slot, **f)
    have = {k: sorted({x[0] for x in c.execute(f"SELECT DISTINCT {k} FROM opportunity WHERE workspace_id=?", (q.ws,))}) for k in ("platform", "category", "lang", "market")}
    slots = [x[0] for x in c.execute("SELECT DISTINCT slot_at FROM opportunity WHERE workspace_id=? ORDER BY slot_at DESC LIMIT 200", (q.ws,))]
    run = c.execute("SELECT x.detail FROM slot x JOIN schedule s ON s.id=x.schedule_id WHERE s.workspace_id=? AND s.kind='discover.hour' AND x.slot_at=?", (q.ws, r["slot"] or 0)).fetchone()
    now = q.core.clock.now()
    gaps = []
    for s in c.execute("SELECT * FROM source WHERE workspace_id=? ORDER BY name", (q.ws,)):
        h, why = sources.health(s, now)
        if h != "live":
            gaps.append({"source": s["name"], "platform": s["platform"], "health": h, "why": why})
    blocked = [dict(x) for x in c.execute("SELECT subject,use,status,conditions,terms_url FROM right_ WHERE workspace_id=? AND subject_kind='platform' AND use='access' AND status<>'allowed' ORDER BY subject", (q.ws,))]
    return {**r, "windows": list(rank.WINDOWS), "choices": have, "slots": slots, "gaps": gaps, "not_read": blocked, "method": rank.METHOD, "run": json.loads(run["detail"]) if run else None,
            "note": "A sample of the connected sources. It does not measure the whole world, and platforms we may not read are listed as gaps."}


def story(q: Ask) -> dict:
    c, s = q.core.store.c, row(q.core.store.c, "story", q.ws, q.args["id"])
    now, out = q.core.clock.now(), {**dict(s), "angle": json.loads(s["angle"]).get("text", "")}
    cl = []
    for k, v in sorted(C.of_story(c, s["id"]).items()):
        ev = [dict(r) for r in c.execute("SELECT origin,url,locator,stance,method,retrieved_at,event_at,value FROM evidence WHERE claim_id=? AND claim_revision=? ORDER BY stance,origin", (v["id"], v["revision"]))]
        hist = [dict(r) for r in c.execute("SELECT revision,at,value,status,resolution,actor FROM claim_history WHERE claim_id=? ORDER BY revision DESC LIMIT 6", (v["id"],))]
        cl.append({**{x: v[x] for x in ("id", "key", "text", "kind", "status", "resolution", "expires_at", "revision")}, "value": v["value"], "blocked": C.usable(v, now), "evidence": ev, "history": hist, "only_summary": bool(ev) and {e["method"] for e in ev if e["stance"] == "supports"} == {"secondhand"}})
    out["claims"] = cl
    out["editions"] = state.editions(c, q.ws, [s["id"]]).get(s["id"], {})
    out["recalls"] = [{**dict(r), "items": json.loads(r["items"])} for r in c.execute("SELECT * FROM recall WHERE workspace_id=? AND closed_at IS NULL", (q.ws,)) if any(i.get("story") == s["id"] or i.get("edition") in {e["id"] for e in out["editions"].values()} for i in json.loads(r["items"]))]
    return out


def edition(q: Ask) -> dict:
    core, c = q.core, q.core.store.c
    e = row(c, "edition", q.ws, q.args["id"])
    st, now, who = dict(c.execute("SELECT * FROM story WHERE id=?", (e["story_id"],)).fetchone()), core.clock.now(), names(core, q.ws)
    J = lambda k: json.loads(e[k] or "{}")
    script, meta, qc, files, voice = J("script"), J("meta"), J("qc"), J("files"), J("voice")
    acc = accounts.listing(c, q.ws)
    gates = []
    for a in acc:
        for v in accounts.ADAPTERS[a["adapter"]]["visibility"]:
            g = gate.check(core, c, ws=q.ws, e=e, account=a, visibility=v, phase="preview", files=False)
            gates.append({"account": a["id"], "label": a["label"], "environment": a["environment"], "adapter": a["adapter"], "visibility": v, "ok": g["ok"], "hold": g["hold"], "notes": g["notes"], "wait": g["wait"], "authority": g.get("authority", [])})
    vs = []
    for v in assets.voices(c, q.ws, e["lang"]):
        p = assets.problem(c, now, q.ws, v)
        vs.append({"key": v["key"], "title": v["title"], "problem": p[1] if p else None, "conditions": v["conditions"], "current": v["key"] == voice.get("asset")})
    dep = [dict(r) for r in c.execute("SELECT kind,ref,ref_revision FROM edition_dep WHERE edition_id=?", (e["id"],))]
    return {"id": e["id"], "lang": e["lang"], "wordless": gate.wordless(e), "revision": e["revision"], "version": e["version"], "state": e["state"], "why": e["hold_reason"] or "", "digest": e["digest"], "duration_ms": e["duration_ms"], "made_ms": e["render_ms"], "updated_at": e["updated_at"], "supersedes": e["supersedes"],
            "story": {k: st[k] for k in ("id", "title", "state", "hold_reason", "expires_at", "kind")}, "script": script, "meta": meta, "files": {k: v.get("bytes") for k, v in files.items()},
            "quality": {k: qc.get(k) for k in ("verdict", "findings", "sound", "container", "heard", "ear", "checks", "seconds", "cover")}, "voice": voice, "voices": vs, "gates": gates, "depends_on": dep,
            "reviews": [{**dict(r), "scores": json.loads(r["scores"]), "reviewer": who.get(r["reviewer"], r["reviewer"]), "current": r["digest"] == e["digest"]} for r in c.execute("SELECT * FROM review WHERE edition_id=? ORDER BY at DESC", (e["id"],))],
            "approvals": [{**dict(r), "by": who.get(r["by_principal"], r["by_principal"])} for r in c.execute("SELECT * FROM approval WHERE edition_id=? ORDER BY at DESC LIMIT 20", (e["id"],))],
            "revisions": [dict(r) for r in c.execute("SELECT id,revision,state,hold_reason,created_at FROM edition WHERE story_id=? AND lang=? ORDER BY revision DESC", (e["story_id"], e["lang"]))],
            "ops": [o for o in state.ops_of(c, q.ws, 0) if o["edition"] == e["id"]]}


def file(q: Ask) -> File:
    e, n = row(q.core.store.c, "edition", q.ws, q.args["id"]), q.args["name"]
    want = {"video.mp4": "video", "cover.jpg": "cover", "subtitles.srt": "subtitles", "quality.json": "qc"}.get(n)
    f = json.loads(e["files"] or "{}")
    if want is None or want not in f:
        raise NotFound("This edition has no such file yet.")
    down = "download" in q.query
    label = f"{'' if e['state'] == 'approved' else 'NOT APPROVED '}{e['lang']} r{e['revision']} {n}" if down else n
    return File(studio.blob(q.core, f[want]["sha256"]), label, download=down)


# delivering ---------------------------------------------------------------------------------------------
def deliveries(q: Ask) -> dict:
    return {"ops": state.ops_of(q.core.store.c, q.ws, q.core.clock.now() - 90 * DAY), "recalls": [{**dict(r), "items": json.loads(r["items"])} for r in q.core.store.all("SELECT * FROM recall WHERE workspace_id=? ORDER BY opened_at DESC LIMIT 50", q.ws)]}


def op(q: Ask) -> dict:
    c = q.core.store.c
    o = ops.get(c, q.args["id"], q.ws)
    a, e = accounts.get(c, q.ws, o["account_id"]), dict(row(c, "edition", q.ws, o["edition_id"]))
    who = names(q.core, q.ws)
    rec = [{**dict(r), "body": json.loads(r["body"])} for r in c.execute("SELECT id,at,kind,environment,body,sha256 FROM receipt WHERE op_id=? ORDER BY at", (o["id"],))]
    seen = {r["kind"] for r in rec}
    need = {**({"told": "Your word that it is up"} if a["adapter"] == "hand" else {"accepted": "The platform’s answer that it took the file"}), **({o["visibility"]: f"The platform’s own word that it is {o['visibility']}"} if a["adapter"] != "export" else {})}
    return {**{k: o[k] for k in ("id", "kind", "state", "visibility", "publish_at", "hold_reason", "attempts", "provider_ref", "created_at", "updated_at", "dispatched_at", "confirmed_at", "replaces", "digest")}, "gate": o["gate"], "observed": o["observed"],
            "account": {k: a[k] for k in ("id", "label", "environment", "platform", "adapter", "status", "external_id")}, "edition": {"id": e["id"], "lang": e["lang"], "story": e["story_id"], "title": json.loads(e["meta"]).get("title", "")},
            "now": _now(q, o, a), "history": ops.history(c, o["id"]), "receipts": rec, "missing": [v for k, v in need.items() if k not in seen], "actors": who,
            "proves": "A post that viewers can see." if o["state"] == "public" else "Only that a person said so." if o["state"] == "told" else "Only that the platform holds it privately." if o["state"] in ("private", "uploaded", "processing") else "Nothing about a post yet."}


def _now(q: Ask, o: dict, a: dict) -> dict | None:
    """What stands in the way of a held post at this moment. The reasons of the last try may be settled by now."""
    if o["state"] != "held" or o["kind"] != "publish":
        return None
    c = q.core.store.c
    g = gate.check(q.core, c, ws=q.ws, e=row(c, "edition", q.ws, o["edition_id"]), account=a, visibility=o["visibility"], publish_at=o["publish_at"], op=o, files=False)
    return {k: g[k] for k in ("ok", "hold", "wait", "notes")}


def recalled(q: Ask) -> dict:
    return recall.view(q.core.store.c, q.ws, q.args["id"])


def destinations(q: Ask) -> dict:
    c, now, out, who = q.core.store.c, q.core.clock.now(), [], names(q.core, q.ws)
    ep = q.core.auth.epoch(c)
    grants = [{**{k: g[k] for k in ("id", "principal_id", "action", "account_id", "starts_at", "expires_at", "issued_at", "revoked_at", "revoke_reason")}, "doc": json.loads(g["doc"]), "who": who.get(g["principal_id"], g["principal_id"]),
               "state": "revoked" if g["revoked_at"] else "expired" if g["expires_at"] <= now else "suspended" if g["epoch"] < ep else "future" if g["starts_at"] > now else "active" if q.core.auth.verify(c, q.ws, json.loads(g["doc"]), json.loads(g["signature"])) else "broken"} for g in c.execute("SELECT * FROM grant_ WHERE workspace_id=? ORDER BY issued_at DESC LIMIT 200", (q.ws,))]
    for a in accounts.listing(c, q.ws):
        r = [dict(x) for x in c.execute("SELECT use,status,conditions,terms_url,checked_at,recheck_at,expires_at,confirmed_by FROM right_ WHERE workspace_id=? AND subject_kind='platform' AND subject=? ORDER BY use", (q.ws, f"{a['platform']}@{'hand' if a['adapter'] == 'hand' else a['environment']}"))]
        a.pop("secret", None)
        out.append({**a, "rights": r, "grants": [g for g in grants if g["account_id"] == a["id"]], "sent_today": c.execute("SELECT count(*) FROM op WHERE account_id=? AND kind='publish' AND dispatched_at>=?", (a["id"], gate.day_start(now, a["tz"]))).fetchone()[0]})
    return {"accounts": out, "adapters": {k: {"name": v["name"], "visibility": v["visibility"]} for k, v in accounts.ADAPTERS.items()}, "not_built": accounts.NOT_BUILT, "service": q.core.auth.service(q.ws),
            "people": [{"id": k, "name": v} for k, v in who.items() if k not in ("system", "worker")]}


# sources, rights, assets ----------------------------------------------------------------------------------
def source_list(q: Ask) -> dict:
    c, now, out = q.core.store.c, q.core.clock.now(), []
    for s in c.execute("SELECT * FROM source WHERE workspace_id=? ORDER BY name", (q.ws,)):
        h, why = sources.health(s, now)
        cov = [dict(r) for r in c.execute("SELECT hour,state,expected,got,items,how FROM coverage_hour WHERE workspace_id=? AND source_id=? ORDER BY hour DESC LIMIT 48", (q.ws, s["id"]))]
        n = c.execute("SELECT count(*) n, sum(purged_at IS NOT NULL) gone, sum(late) late, sum(superseded_by IS NOT NULL) replaced, min(delete_by) next FROM record WHERE source_id=?", (s["id"],)).fetchone()
        out.append({**{k: s[k] for k in ("id", "key", "name", "platform", "kind", "url", "enabled", "fresh_ms", "last_ok_at", "last_event_at", "revoked_at", "version")}, "health": h, "why": why, "coverage": cov, "records": dict(n),
                    "rights": [dict(r) for r in c.execute("SELECT id,account_id,market,use,status,conditions,terms_url,basis,checked_at,recheck_at,expires_at,confirmed_by,version FROM right_ WHERE workspace_id=? AND subject_kind='source' AND subject=? ORDER BY use", (q.ws, s["key"]))]})
    return {"sources": out}


def right_list(q: Ask) -> dict:
    c = q.core.store.c
    return {"rights": [dict(r) for r in c.execute("SELECT * FROM right_ WHERE workspace_id=? ORDER BY subject_kind,subject,use", (q.ws,))], "due": [r["id"] for r in rights.due(c, q.core.clock.now(), q.ws)], "uses": list(rights.USES)}


def asset_list(q: Ask) -> dict:
    c, now, out = q.core.store.c, q.core.clock.now(), []
    for a in c.execute("SELECT * FROM asset WHERE workspace_id=? ORDER BY kind,title", (q.ws,)):
        p = assets.problem(c, now, q.ws, a)
        k = c.execute("SELECT id,scope,granted_at,expires_at,withdrawn_at,evidence FROM consent WHERE id=?", (a["consent_id"],)).fetchone() if a["consent_id"] else None
        out.append({**dict(a), "generation": json.loads(a["generation"]), "problem": p[1] if p else None, "consent": dict(k) if k else None, "confirmed": assets.confirmed(c, q.ws, a["key"]),
                    "used_in": c.execute("SELECT count(*) FROM edition_dep d JOIN edition e ON e.id=d.edition_id WHERE d.kind='asset' AND d.ref=? AND e.state NOT IN('superseded','withdrawn')", (a["id"],)).fetchone()[0]})
    return {"assets": out}


# money, health, people, history ------------------------------------------------------------------------------
def books(core, ws: str) -> dict:
    """The last 30 days in the currency of the budget. Other currencies stand beside it: adding them up would take a rate that nobody has written down."""
    c, now = core.store.c, core.clock.now()
    since = now - 30 * DAY
    got: dict[str, tuple[dict, dict]] = {}
    for r in c.execute("SELECT currency cur,kind,event_at>? here,SUM(CASE kind WHEN 'credit' THEN ABS(micro) ELSE micro END) s FROM money WHERE workspace_id=? AND mode='live' AND (event_at>? OR arrived_at>?) GROUP BY 1,2,3", (since, ws, since, since)):
        got.setdefault(r["cur"], ({}, {}))[0 if r["here"] else 1][r["kind"]] = r["s"]
    paid = {r[0] for r in c.execute("SELECT DISTINCT currency FROM money WHERE workspace_id=? AND kind='revenue' AND mode='live'", (ws,))}

    def one(cur: str) -> dict:
        k, old = got.get(cur, ({}, {}))
        n = lambda x, d=k: d.get(x, 0)
        direct, known = n("actual") + n("late_bill") - n("credit"), cur in paid
        left = n("revenue") - direct - n("shared")
        return {"currency": cur, "since": since, "bills": n("actual"), "late_bills": n("late_bill"), "money_back": n("credit"), "direct_cost": direct, "shared_cost": n("shared"), "overhead": n("overhead"), "estimated": n("estimate"),
                "revenue": n("revenue") if known else None, "contribution": left if known else None, "profit": left - n("overhead") if known else None,
                "arrived_late": n("actual", old) + n("late_bill", old) + n("shared", old) + n("overhead", old) - n("credit", old), "income_late": n("revenue", old),
                "note": "" if known else "No revenue has been reported yet, so contribution and profit are unknown, not zero."}
    main = core.store.val("SELECT currency FROM budget WHERE workspace_id=? ORDER BY starts_at DESC LIMIT 1", ws) or "USD"
    return {**one(main), "others": [one(x) for x in sorted(got) if x != main]}


def money(q: Ask) -> dict:
    m = state.money_now(q.core, q.core.store.c, q.ws)
    rows = _rows(q, "SELECT id,kind,micro,currency,ref_kind,ref,event_at,arrived_at,mode,note FROM money WHERE workspace_id=? ORDER BY event_at DESC LIMIT 200", q.ws)
    return {**m, "entries": rows, "reservations": _rows(q, "SELECT r.op_key,r.purpose,r.max_micro,r.actual_micro,r.state,r.reason,r.updated_at,b.name FROM reservation r JOIN budget b ON b.id=r.budget_id WHERE b.workspace_id=? ORDER BY r.updated_at DESC LIMIT 100", q.ws),
            "statement": books(q.core, q.ws)}


def health(q: Ask) -> dict:
    core, c, now = q.core, q.core.store.c, q.core.clock.now()
    sched = []
    for s in c.execute("SELECT * FROM schedule WHERE workspace_id=? ORDER BY kind", (q.ws,)):
        a = core.slots.account(s["id"])
        sched.append({"id": s["id"], "kind": s["kind"], "every_ms": s["every_ms"], "enabled": bool(s["enabled"]), "account": a, "last": [dict(r) for r in c.execute("SELECT slot_at,state,start_kind,started_at,finished_at,clock FROM slot WHERE schedule_id=? ORDER BY slot_at DESC LIMIT 48", (s["id"],))]})
    inc = []
    for r in c.execute("SELECT * FROM incident WHERE workspace_id=? ORDER BY state='resolved',detected_at DESC LIMIT 60", (q.ws,)):
        js = [dict(x) for x in c.execute("SELECT j.id,j.kind,j.state,j.retries,j.error FROM incident_job i JOIN job j ON j.id=i.job_id WHERE i.incident_id=? LIMIT 200", (r["id"],))]
        inc.append({**dict(r), "next_action": json.loads(r["next_action"]), "detail": json.loads(r["detail"]), "jobs": js, "alerts": [dict(x) for x in c.execute("SELECT a.route,a.state,a.told,a.attempts,a.at,a.sent_at,a.detail FROM alert a JOIN inbox i ON i.id=a.ref WHERE i.dedupe=? ORDER BY a.at", (f"incident:{r['id']}",))]})
    jobs = _rows(q, "SELECT id,kind,state,priority,retries,not_before,error,cause_key,created_at,updated_at FROM job WHERE workspace_id=? AND (state IN('queued','leased','failed','held') OR updated_at>?) ORDER BY CASE state WHEN 'leased' THEN 0 WHEN 'queued' THEN 1 WHEN 'failed' THEN 2 WHEN 'held' THEN 3 ELSE 4 END, updated_at DESC LIMIT 200", q.ws, now - 6 * HOUR)
    return {"workers": state.workers(core), "schedules": sched, "incidents": inc, "jobs": jobs, "backup": core.backup.status(), "history": core.anchor.problem(c), "alerts": [r if "settings.write" in ROLES[q.who["role"]] else {**r, "shown": "", "last": r["last"] and {**r["last"], "detail": ""}} for r in alerts.routes(core, q.ws)], "disk_free": _free(core.home)}


def _free(p: Path) -> int:
    import shutil
    return shutil.disk_usage(p).free


def job(q: Ask) -> dict:
    j = row(q.core.store.c, "job", q.ws, q.args["id"])
    return {**dict(j), "payload": json.loads(j["payload"]), "result": json.loads(j["result"]) if j["result"] else None, "events": [{**dict(r), "detail": json.loads(r["detail"])} for r in q.core.store.all("SELECT seq,at,kind,detail FROM job_event WHERE job_id=? ORDER BY seq", j["id"])]}


def people(q: Ask) -> dict:
    c = q.core.store.c
    ms = _rows(q, "SELECT p.id,p.name,p.login,p.kind,p.disabled_at,m.role,m.langs FROM membership m JOIN principal p ON p.id=m.principal_id WHERE m.workspace_id=? ORDER BY m.role,p.name", q.ws)
    own = "session.revoke_any" in ROLES[q.who["role"]]
    for m in ms:
        m["langs"] = json.loads(m["langs"])
        m["sessions"] = [dict(r) for r in c.execute("SELECT substr(id_hash,1,12) id,device,created_at,last_seen,expires_at FROM session WHERE principal_id=? AND revoked_at IS NULL AND expires_at>? ORDER BY last_seen DESC", (m["id"], q.core.clock.now()))] if own or m["id"] == q.actor else []
    return {"members": ms, "roles": [{"key": k, "name": ROLE_NAMES[k], "can": sorted(v)} for k, v in ROLES.items() if k != "service"], "passphrase_again": sorted(STEP_UP), "you": q.actor}


def history(q: Ask) -> dict:
    before = int(q.query["before"]) if q.query.get("before", "").isdigit() else 1 << 62
    find = q.query.get("find", "")
    rows = _rows(q, "SELECT seq,at,actor,action,ref,body FROM audit WHERE (workspace_id=? OR workspace_id IS NULL) AND seq<? AND (?='' OR action LIKE '%'||?||'%' OR ref LIKE '%'||?||'%') ORDER BY seq DESC LIMIT 100", q.ws, before, find, find, find)
    who = names(q.core, q.ws)
    return {"rows": [{**r, "body": json.loads(r["body"]), "actor": who.get(r["actor"], r["actor"])} for r in rows], "chain": audit.verify(q.core.store.c) if "verify" in q.query else None}


STAFFING = {"minutes_a_day": 60, "decision_age_hours": 12, "interventions_per_100": 150}


def settings(q: Ask) -> dict:
    """What can be changed on this page. Languages, stories, schedules and destinations are rules and have a page of their own."""
    r = q.core.store.one("SELECT v,version,updated_by,updated_at FROM setting WHERE workspace_id=? AND k='staffing'", q.ws)
    n, drawn = q.core.store.one("SELECT max(version), min(version) FROM workflow WHERE workspace_id=?", q.ws)
    return {"staffing": {"v": json.loads(r["v"]) if r else STAFFING, "version": r["version"] if r else 0, "by": names(q.core, q.ws).get(r["updated_by"], "Somebody who left") if r else None, "at": r["updated_at"] if r else None},
            "workflow": {"version": n or 1, "draft": drawn == 0}}


def recovery(q: Ask) -> dict:
    return {**recover.survey(q.core, q.ws), "backup": q.core.backup.status(), "copies": [{"at": x["at"], "bytes": x.get("bytes")} for x in q.core.backup.copies()][-60:]}


def workload(q: Ask) -> dict:
    return load(q.core, q.ws)


def load(core, ws: str) -> dict:
    """Interventions per 100 editions, daily time and the age of decisions, from what people really did here."""
    c, now = core.store.c, core.clock.now()
    since = now - 28 * DAY
    n = c.execute("SELECT count(*) FROM edition WHERE workspace_id=? AND digest IS NOT NULL AND created_at>?", (ws, since)).fetchone()[0]
    t = c.execute("SELECT count(*) n, COALESCE(SUM(spent_ms),0) ms, count(DISTINCT at/86400000) days FROM touch WHERE workspace_id=? AND at>? AND kind<>'frames'", (ws, since)).fetchone()
    hand = c.execute("SELECT count(*) FROM touch WHERE workspace_id=? AND at>? AND kind='act'", (ws, since)).fetchone()[0]
    ages = sorted(r[0] for r in c.execute("SELECT resolved_at-opened_at FROM inbox WHERE workspace_id=? AND resolved_at>? AND resolved_by NOT IN('system','worker')", (ws, since)))
    kinds = [dict(r) for r in core.store.all("SELECT kind,count(*) n,COALESCE(SUM(spent_ms),0) ms FROM touch WHERE workspace_id=? AND at>? GROUP BY kind ORDER BY n DESC", ws, since)]
    lim = core.store.setting(ws, "staffing", STAFFING)[0]
    return {"since": since, "editions": n, "interventions": hand, "per_100": round(100 * hand / n, 1) if n else None, "minutes_a_day": round(t["ms"] / 60000 / t["days"], 1) if t["days"] else None, "decision_age_ms": ages[len(ages) // 2] if ages else None, "kinds": kinds, "limits": lim,
            "practice": bool(c.execute("SELECT practice FROM workspace WHERE id=?", (ws,)).fetchone()[0])}


def trace(q: Ask) -> dict:
    """One line from the source to the audience and the cost."""
    c, t = q.core.store.c, q.args["id"]
    st = c.execute("SELECT id,title,kind,state,created_at FROM story WHERE workspace_id=? AND trace_id=?", (q.ws, t)).fetchone()
    if st is None:
        raise NotFound("No such trace.")
    src = [dict(r) for r in c.execute("SELECT DISTINCT s.key,s.name,MIN(e.event_at) event_at,MIN(e.retrieved_at) read_at FROM evidence e JOIN story_claim k ON k.claim_id=e.claim_id JOIN source s ON s.id=e.source_id WHERE k.story_id=? GROUP BY s.key", (st["id"],))]
    eds = [dict(r) for r in c.execute("SELECT id,lang,revision,state,created_at,updated_at,render_ms FROM edition WHERE story_id=? ORDER BY created_at", (st["id"],))]
    o = [dict(r) for r in c.execute("SELECT o.id,o.kind,o.state,o.provider_ref,o.dispatched_at,o.confirmed_at,o.edition_id,a.label,a.environment FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id IN(SELECT id FROM edition WHERE story_id=?)", (st["id"],))]
    m = [dict(r) for r in c.execute("SELECT name,SUM(value) value,mode FROM metric WHERE op_id IN(SELECT id FROM op WHERE edition_id IN(SELECT id FROM edition WHERE story_id=?)) GROUP BY name,mode", (st["id"],))]
    k = [dict(r) for r in c.execute("SELECT kind,SUM(micro) micro,currency FROM money WHERE workspace_id=? AND ref IN(SELECT id FROM edition WHERE story_id=?) GROUP BY kind,currency", (q.ws, st["id"]))]
    return {"story": dict(st), "sources": src, "editions": eds, "deliveries": o, "audience": m, "money": k, "missing": [x for x, y in (("audience numbers", m), ("cost entries", k)) if not y]}


def register(d: Door) -> None:
    d.add("GET", "/api/session", OPEN, session)
    d.add("GET", "/connect/youtube/callback", OPEN, back_from_platform)
    d.add("GET", "/api/door", SIGNED_IN, lambda q: {"rows": d.table()})
    W = "/api/w/{ws}"
    for path, perm, fn in ((f"{W}/state", "view", whole), (f"{W}/events", "view", live), (f"{W}/moments", "view", moments), (f"{W}/rising", "view", rising), (f"{W}/story/{{id}}", "view", story), (f"{W}/edition/{{id}}", "view", edition),
                           (f"{W}/file/{{id}}/{{name}}", "view", file), (f"{W}/deliveries", "view", deliveries), (f"{W}/op/{{id}}", "view", op), (f"{W}/recall/{{id}}", "view", recalled), (f"{W}/destinations", "view", destinations),
                           (f"{W}/sources", "view", source_list), (f"{W}/rights", "view", right_list), (f"{W}/assets", "view", asset_list), (f"{W}/money", "view", money), (f"{W}/health", "view", health), (f"{W}/job/{{id}}", "view", job),
                           (f"{W}/people", "view", people), (f"{W}/history", "audit.view", history), (f"{W}/settings", "view", settings), (f"{W}/recovery", "view", recovery), (f"{W}/workload", "view", workload), (f"{W}/trace/{{id}}", "view", trace)):
        d.add("GET", path, perm, fn)


__all__ = ["register", "KeyDestroyed"]
