"""The last question before anything leaves: is this exact file, for this account, at this visibility, allowed right now?

Every check runs again at dispatch and again before a post becomes visible, inside the transaction that records the step.
The same function explains disabled controls in the app, so the screen and the server cannot disagree.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..data import assets, rights
from ..kernel.backup import mode
from ..kernel.clock import DAY, HOUR, MINUTE, iso
from ..story import claims as C
from .accounts import OWN

VERSION = "attn.gate.v1"
LEVEL = {"private": 0, "unlisted": 1, "public": 2}
SENT = "('dispatching','unknown','uploaded','processing','scheduled','told','private','unlisted','public')"
PROJECT_DAY = "America/Los_Angeles"  # YouTube resets its daily quotas at midnight Pacific time
PROJECT_CAP = 90                     # of the 100 uploads a day a project gets by default


def day_start(now: int, tz: str) -> int:
    d = datetime.fromtimestamp(now / 1000, ZoneInfo(tz)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(d.timestamp() * 1000)


def quiet_until(now: int, tz: str, quiet: list) -> int | None:
    """End of the quiet period we are in, in the account's own time zone. Handles periods that cross midnight and clock changes."""
    z = ZoneInfo(tz)
    d = datetime.fromtimestamp(now / 1000, z)
    for a, b in quiet:
        for shift in (-1, 0):
            day = d.date() + timedelta(days=shift)
            s = datetime(day.year, day.month, day.day, int(a[:2]), int(a[3:]), tzinfo=z)
            e = datetime(day.year, day.month, day.day, int(b[:2]), int(b[3:]), tzinfo=z)
            if b <= a:
                n = day + timedelta(days=1)
                e = datetime(n.year, n.month, n.day, int(b[:2]), int(b[3:]), tzinfo=z)
            if s.timestamp() * 1000 <= now < e.timestamp() * 1000:
                return int(e.timestamp() * 1000)
    return None


def wordless(e) -> bool:
    """A clip in which nobody says anything: there is no language to judge."""
    s = json.loads(e["script"])
    return s.get("kind") == "clip" and not s.get("said", "?").strip()


def language_reviewed(c, ws: str, e) -> dict | None:
    """A competent person passed this exact file. A review of an earlier version does not count."""
    for r in c.execute("SELECT r.*,m.langs,m.role FROM review r JOIN membership m ON m.principal_id=r.reviewer AND m.workspace_id=r.workspace_id WHERE r.workspace_id=? AND r.edition_id=? AND r.digest=? AND r.reviewer_kind='human' ORDER BY r.at DESC", (ws, e["id"], e["digest"])):
        if e["lang"] in json.loads(r["langs"]) or wordless(e):
            return dict(r) if r["verdict"] == "pass" else None
    return None


def check(core, c, *, ws: str, e, account: dict, visibility: str, publish_at: int | None = None, op: dict | None = None, phase: str = "dispatch", files: bool = True) -> dict:
    from .. import clips, flow
    from ..produce import studio
    now, hold, notes, wait = core.clock.now(), [], [], None

    def no(code, text, fix=None):
        if not any(h["code"] == code and h["text"] == text for h in hold):
            hold.append({"code": code, "text": text, "fix": fix or {}})

    aid = account["id"]
    test, export, own = account["environment"] == "test", account["adapter"] == "export", account["adapter"] in OWN
    out = {"version": VERSION, "at": now, "phase": phase, "principal": None, "grant_id": None}
    # 1. Stop, and whether we can trust our own memory
    blocked, why, epochs = core.stop.blocked(c, ws, aid)
    out["epochs"] = epochs
    if blocked:
        no("stopped", why, {"label": "Resume", "do": "resume", "needs": "owner"})
    p = core.anchor.problem(c)
    if p:
        no("history", f"{p} Publishing is held until the owner checks it.", {"label": "Open recovery", "view": "recovery"})
    if mode(c) != "normal":
        no("recovering", "This installation was brought back from a backup and is read-only until the owner finishes the recovery.", {"label": "Open recovery", "view": "recovery"})
    s = core.backup.standing()
    if s and not own:
        no(s["code"], s["text"], s["fix"])
    # 2. The destination
    if account["status"] != "connected":
        no("account.status", f"{account['label']} is {account['status'].replace('_', ' ')}. {account['status_detail']}".strip(), {"label": "Connect the account", "view": "destinations"})
    if LEVEL[visibility] > LEVEL[account["visibility_max"]]:
        no("account.visibility", f"{account['label']} may only receive {account['visibility_max']} posts.", {"label": "Change the limit", "view": "destinations"})
    if e["lang"] not in account["langs"] and not own:  # a person may take any language along
        no("account.language", f"{account['label']} does not take this language.", {"label": "Connect the language", "view": "workflows"})
    if account["mode"] == "observe":
        no("account.mode", f"{account['label']} is set to Observe, which never posts.", {"label": "Switch to Review", "view": "destinations"})
    if account["daily_cap"] <= 0 and not own:
        no("account.cap", f"{account['label']} is set to zero posts a day.", {"label": "Change the limit", "view": "destinations"})
    ok, why = rights.check(c, now, ws, "platform", f"{account['platform']}@{'hand' if account['adapter'] == 'hand' else account['environment']}", "publishing", aid, account["market"])
    if not ok:
        no("rights.platform", why, {"label": "Review the platform terms", "view": "rights"})
    # 3. The exact file
    if e["state"] != "approved" and phase != "preview":
        no("edition.state", f"This edition is {e['state']}, not approved. {e['hold_reason'] or ''}".strip(), {"label": "Open the edition", "view": "edition"})
    if e["state"] in ("held", "superseded", "withdrawn", "failed", "queued", "rendering", "draft") and phase == "preview":
        no("edition.state", {"held": f"On hold: {e['hold_reason']}", "superseded": "A newer version replaced this one.", "withdrawn": "This edition was withdrawn.", "failed": "Production failed."}.get(e["state"], "Still in production."), {"label": "Open the edition", "view": "edition"})
    if op and op["digest"] != e["digest"]:
        no("edition.changed", "The edition changed after this delivery was planned.", {"label": "Review it again", "view": "edition"})
    qc = json.loads(e["qc"])
    if qc.get("verdict") not in ("clean", "look"):
        no("quality", "The quality checks have not passed for this file.", {"label": "See the findings", "view": "edition"})
    if files and e["digest"]:
        try:
            bad = studio.verify(core, c, e)
        except Exception as x:
            bad = str(x)
        if bad:
            no("edition.tampered", bad, {"label": "Produce it again", "do": "edition.redo"})
    meta = json.loads(e["meta"])
    # 4. The story and every claim, asset and source this file was built from
    st = c.execute("SELECT * FROM story WHERE id=?", (e["story_id"],)).fetchone()
    if st["kind"] == "clip":  # people speak for themselves in it; what it owes is the name of its maker
        why = e["digest"] and clips.problem(meta, c.execute("SELECT a.* FROM edition_dep d JOIN asset a ON a.id=d.ref WHERE d.edition_id=? AND d.kind='asset'", (e["id"],)).fetchall())
        if why:
            no("credit", why, {"label": "Produce it again", "do": "edition.redo"})
    elif e["digest"] and not meta.get("disclosures", {}).get("ai_voice"):
        no("disclosure", "The AI-voice disclosure is missing.", {"label": "Produce it again", "do": "edition.redo"})
    if st["state"] != "verified":
        no("story.state", f"The story is {st['state']}. {st['hold_reason'] or ''}".strip(), {"label": "Open the story", "view": "story"})
    at = max(publish_at or now, now)
    if st["expires_at"] is not None and st["expires_at"] <= at:
        no("story.expired", f"The story ended {iso(st['expires_at'])[:16].replace('T', ' ')} UTC. Posting it now would mislead.")
    sources, forecast = set(), False
    for d in c.execute("SELECT * FROM edition_dep WHERE edition_id=?", (e["id"],)).fetchall():
        if d["kind"] == "claim":
            cl = c.execute("SELECT * FROM claim WHERE id=?", (d["ref"],)).fetchone()
            why = C.usable(dict(cl), at)
            forecast |= cl["kind"] == "prediction"
            if why:
                no("claim", why, {"label": "Open the claim", "view": "story"})
            elif cl["revision"] != d["ref_revision"]:
                no("claim.changed", f"“{cl['text']}” was corrected after this file was made.", {"label": "Produce the corrected edition", "do": "edition.redo"})
            methods = {r[0] for r in c.execute("SELECT method FROM evidence WHERE claim_id=? AND claim_revision=? AND stance='supports'", (cl["id"], cl["revision"]))}
            if methods == {"secondhand"}:
                t = f"“{cl['text']}” rests on a search summary. Open the page and confirm it says this."
                notes.append(t) if test or export or visibility != "public" else no("claim.secondhand", t, {"label": "Confirm the page", "view": "story"})
        elif d["kind"] == "source":
            sources.add(d["ref"])
        elif d["kind"] == "asset":
            a = c.execute("SELECT * FROM asset WHERE id=?", (d["ref"],)).fetchone()
            q = assets.problem(c, now, ws, a, account["market"])
            if q:
                no(q[0], q[1], {"label": "Replace it", "view": "assets"})
            elif a["status"] == "conditional" and not assets.confirmed(c, ws, a["key"]):
                t = f"{a['title']}: {a['conditions']}"
                notes.append(t) if test or export or visibility != "public" else no("asset.terms", t, {"label": "Confirm the terms", "view": "assets", "needs": "owner"})
    for sid in sorted(sources):
        s = c.execute("SELECT * FROM source WHERE id=?", (sid,)).fetchone()
        ok, why = rights.check(c, now, ws, "source", s["key"], "publishing", aid, account["market"])
        if not ok:
            no("rights.source", why, {"label": "Review the source terms", "view": "rights"})
        if forecast and s["fresh_ms"] <= 12 * HOUR and now - (s["last_ok_at"] or 0) > max(3 * HOUR, 2 * s["fresh_ms"]):
            no("source.stale", f"{s['name']} could not be read for {max(1, round((now - (s['last_ok_at'] or 0)) / HOUR)) if s['last_ok_at'] else 'some'} hours, so the forecast may have changed.", {"label": "Open the source", "view": "sources"})
    # 5. A person, or Autopilot within signed limits, approved this exact combination
    ap = c.execute("SELECT * FROM approval WHERE edition_id=? AND account_id=? AND visibility=? AND revoked_at IS NULL ORDER BY at DESC LIMIT 1", (e["id"], aid, visibility)).fetchone()
    principal = ap["by_principal"] if ap else None
    if phase != "preview":
        if ap is None:
            gone = c.execute("SELECT revoke_reason FROM approval WHERE edition_id=? AND account_id=? AND revoked_at IS NOT NULL ORDER BY at DESC LIMIT 1", (e["id"], aid)).fetchone()
            no("approval.missing", f"No approval for this edition, account and visibility.{' The last one was revoked: ' + gone[0] if gone else ''}", {"label": "Review and approve", "view": "edition"})
        else:
            if ap["digest"] != e["digest"]:
                no("approval.changed", "The file differs from the one that was approved.", {"label": "Review and approve", "view": "edition"})
            if ap["expires_at"] <= now:
                no("approval.expired", "The approval has expired.", {"label": "Approve again", "view": "edition"})
    service = core.auth.service(ws)
    human = language_reviewed(c, ws, e) if e["digest"] else None
    if human is None:
        if principal == service and flow.opened(c, ws, e["lang"]):
            notes.append("The owner decided that a reader need not watch every film in this language.")
        else:
            no("language.review", "No competent reader of this language has passed this exact version.", {"label": "Ask a reviewer", "view": "edition"})
    if principal or phase == "preview":
        who = principal or service
        d = core.auth.check(c, ws=ws, principal=who, action="publish", account=aid, environment=account["environment"], visibility=visibility, lang=e["lang"])
        if own and principal and not d.ok:
            pass  # the app itself does nothing outside this computer; a person's yes is enough
        elif phase == "preview":
            out["authority"] = d.reasons
        elif not d.ok:
            no("authority", d.reasons[0], {"label": "Ask the owner to authorize", "view": "destinations", "needs": "owner"})
        else:
            out["grant_id"] = d.grant_id
            used = lambda since: c.execute(f"SELECT count(*) FROM op WHERE workspace_id=? AND kind='publish' AND state IN {SENT} AND dispatched_at>=? AND json_extract(gate,'$.grant_id')=? AND id<>?", (ws, since, d.grant_id, op["id"] if op else "")).fetchone()[0]
            if used(0) >= d.limits["total"]:
                no("authority.total", f"The authorization allowed {d.limits['total']} posts and all are used.", {"label": "Ask the owner to authorize", "view": "destinations", "needs": "owner"})
            elif used(now - DAY) >= d.limits["per_day"]:
                wait = max(wait or 0, now + HOUR)
                notes.append(f"The authorization allows {d.limits['per_day']} posts a day.")
        out["principal"] = principal
    # 6. Timing. These wait; they do not hold.
    if phase in ("dispatch", "preview"):
        def later(t, text):
            nonlocal wait
            if t > now:
                wait = max(wait or 0, t)
                notes.append(text)
        if publish_at and publish_at > now:
            later(publish_at, f"Scheduled for {iso(publish_at)[:16].replace('T', ' ')} UTC.")
        for a in flow.waits_for(c, ws, e, aid):
            later(now + 10 * MINUTE, f"Waits until this film is out at “{a['label']}”.")
        t = wait or now
        if not own:
            q = quiet_until(t, account["tz"], account["quiet"])
            if q:
                later(q, "Quiet hours at this destination.")
            last = c.execute(f"SELECT MAX(dispatched_at) FROM op WHERE account_id=? AND kind='publish' AND state IN {SENT} AND id<>?", (aid, op["id"] if op else "")).fetchone()[0]
            if last and last + account["spacing_ms"] > (wait or now):
                later(last + account["spacing_ms"], "Keeping the gap between posts.")
            day = day_start(wait or now, account["tz"])
            if c.execute(f"SELECT count(*) FROM op WHERE account_id=? AND kind='publish' AND state IN {SENT} AND dispatched_at>=? AND id<>?", (aid, day, op["id"] if op else "")).fetchone()[0] >= account["daily_cap"]:
                later(day_start(day + 26 * HOUR, account["tz"]), f"The daily limit of {account['daily_cap']} is reached.")
            if account["adapter"] == "youtube":
                pd = day_start(now, PROJECT_DAY)
                if c.execute(f"SELECT count(*) FROM op o JOIN account a ON a.id=o.account_id WHERE a.adapter='youtube' AND a.environment=? AND o.kind='publish' AND o.state IN {SENT} AND o.dispatched_at>=?", (account["environment"], pd)).fetchone()[0] >= PROJECT_CAP:
                    later(day_start(pd + 26 * HOUR, PROJECT_DAY), "YouTube’s daily upload quota is nearly used up.")
        if wait and st["expires_at"] is not None and st["expires_at"] <= wait and not any(h["code"] == "story.expired" for h in hold):
            no("story.expired", "The next free time is after the story ends, so this will not be posted.")
    out.update(ok=not hold, hold=hold, wait=wait if not hold else None, notes=notes)
    return out
