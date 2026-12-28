"""May we use this, for this purpose, in this account and market, today? Unknown means no. A denial beats every permission."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..kernel import audit, events
from ..kernel.clock import DAY, iso, new_id
from ..kernel.db import bump, ins
from ..kernel.errors import Invalid

POLICY = Path(__file__).with_name("policy.json")
USES = ("access", "storage", "analysis", "rendering", "scheduling", "publishing", "analytics")


def policy() -> dict:
    return json.loads(POLICY.read_text("utf-8"))


def seed(c, now: int, ws: str, renew: bool = False) -> int:
    """Install the recorded policy into a workspace. Existing rows, including the owner's confirmations, are kept. `renew` brings a newer reading of the terms, but never over a decision of the owner."""
    p, n = policy(), 0
    for subject, s in p["subjects"].items():
        kind, name = subject.split(":", 1)
        checked = int(datetime.fromisoformat(s.get("checked", p["checked"])).replace(tzinfo=timezone.utc).timestamp() * 1000)
        for use in USES:
            st, why = ("allowed", "") if use in s["allowed"] else next(((k, s[k][use]) for k in ("denied", "conditional", "unknown") if use in s.get(k, {})), ("unknown", "Not reviewed."))
            n += c.execute("INSERT INTO right_(id,workspace_id,subject_kind,subject,use,status,conditions,terms_url,basis,checked_at,recheck_at) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                           (new_id("rt"), ws, kind, name, use, st, why or s["note"], s["terms"], s["basis"], checked, checked + s["recheck_days"] * DAY)).rowcount
            if renew:
                n += c.execute("UPDATE right_ SET status=?,conditions=?,terms_url=?,basis=?,checked_at=?,recheck_at=?,version=version+1 WHERE workspace_id=? AND subject_kind=? AND subject=? AND use=? AND account_id='*' AND market='*' "
                               "AND basis<>'owner' AND confirmed_by IS NULL AND checked_at<? AND NOT EXISTS(SELECT 1 FROM source s WHERE s.workspace_id=right_.workspace_id AND s.key=right_.subject AND s.revoked_at IS NOT NULL)",
                               (st, why or s["note"], s["terms"], s["basis"], checked, checked + s["recheck_days"] * DAY, ws, kind, name, use, checked)).rowcount
    if n:
        audit.append(c, now, ws, "system", "rights.seeded", "policy", {"rows": n, "checked": p["checked"]})
    return n


FOR = {"access": "reading", "storage": "keeping its data", "analysis": "analysis", "rendering": "use inside a video", "scheduling": "planned posts", "publishing": "publishing", "analytics": "measuring results"}


def named(c, ws: str, kind: str, subject: str) -> str:
    """The name a person knows. Keys stay inside."""
    if kind == "source" or kind == "asset":
        r = c.execute("SELECT name FROM source WHERE workspace_id=? AND key=?" if kind == "source" else "SELECT title FROM asset WHERE workspace_id=? AND key=?", (ws, subject)).fetchone()
        return r[0] if r else subject
    name, _, env = subject.partition("@")
    return {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "facebook": "Facebook", "export": "The download package"}.get(name, name) + {"test": " (practice)", "hand": " (posted by you)"}.get(env, "")


def check(c, now: int, ws: str, kind: str, subject: str, use: str, account: str = "*", market: str = "*") -> tuple[bool, str]:
    rows = c.execute("SELECT * FROM right_ WHERE workspace_id=? AND subject_kind=? AND subject=? AND use=? AND account_id IN(?,'*') AND market IN(?,'*')",
                     (ws, kind, subject, use, account, market)).fetchall()
    who, what = named(c, ws, kind, subject), FOR[use]
    if not rows:
        return False, f"{who}: nobody has checked yet whether {what} is allowed."
    for r in rows:
        if r["status"] == "denied":
            return False, f"{who}: {what} is not allowed. {r['conditions']}"
    why = ""
    for r in rows:
        if r["expires_at"] is not None and r["expires_at"] <= now:
            why = f"{who}: the permission for {what} ended on {iso(r['expires_at'])[:10]}."
        elif r["recheck_at"] is not None and r["recheck_at"] <= now:
            why = f"{who}: the terms were last checked on {iso(r['checked_at'])[:10]} and are due for a new check."
        elif r["status"] == "allowed" or (r["status"] == "conditional" and r["confirmed_by"]):
            return True, ""
        elif r["status"] == "conditional":
            why = f"{who}: {what} needs the owner’s confirmation. {r['conditions']}"
        else:
            why = f"{who}: it is not known whether {what} is allowed. {r['conditions']}"
    return False, why


def set_right(c, now: int, ws: str, actor: str, *, kind: str, subject: str, use: str, status: str, conditions: str, terms_url: str = "",
              account: str = "*", market: str = "*", expires_at: int | None = None, recheck_days: int = 90, expect: int | None = None,
              confirmed: bool = False) -> str:
    """The owner records or changes a permission. The caller has checked the role and passphrase."""
    if use not in USES or status not in ("allowed", "conditional", "denied", "unknown"):
        raise Invalid("Unknown use or status.")
    r = c.execute("SELECT * FROM right_ WHERE workspace_id=? AND subject_kind=? AND subject=? AND use=? AND account_id=? AND market=?",
                  (ws, kind, subject, use, account, market)).fetchone()
    f = dict(status=status, conditions=conditions[:400], terms_url=terms_url or (r["terms_url"] if r else ""), checked_at=now,
             recheck_at=now + recheck_days * DAY, expires_at=expires_at, confirmed_by=actor if confirmed else None)
    if r:
        bump(c, "right_", ws, r["id"], r["version"] if expect is None else expect, **f)
        rid = r["id"]
    else:
        rid = ins(c, "right_", id=new_id("rt"), workspace_id=ws, subject_kind=kind, subject=subject, account_id=account, market=market, use=use, basis="owner", **f)
    audit.append(c, now, ws, actor, "rights.changed", rid, {"subject": f"{kind}:{subject}", "use": use, "status": status, "account": account, "market": market})
    events.emit(c, now, ws, "rights", rid, {})
    return rid


def due(c, now: int, ws: str, within: int = 7 * DAY) -> list[dict]:
    return [dict(r) for r in c.execute("SELECT subject_kind,subject,MIN(recheck_at) recheck_at,MIN(expires_at) expires_at,MAX(terms_url) terms_url FROM right_ "
                                       "WHERE workspace_id=? AND status<>'denied' AND (recheck_at<=? OR expires_at<=?) GROUP BY subject_kind,subject",
                                       (ws, now + within, now + within))]
