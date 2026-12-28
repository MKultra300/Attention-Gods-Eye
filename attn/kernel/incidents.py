"""One cause, one incident, one inbox line, however many jobs it hits."""
from __future__ import annotations

import json

from . import audit, events
from .clock import new_id
from .db import J
from .errors import NotFound

# cause prefix -> (title, severity, owner, next action)
PLAYBOOK = {
    "provider": ("An outside service is not answering", "high", "operator", {"label": "Retry the held work", "do": "incident.retry"}),
    "internet": ("This computer has no internet", "high", "owner", {"label": "See what waits", "view": "sources"}),
    "source": ("A source stopped updating", "normal", "operator", {"label": "Open the source", "view": "sources"}),
    "worker": ("A worker stopped", "high", "system", {"label": "See recovery status", "view": "health"}),
    "media": ("Video production is failing", "high", "operator", {"label": "Open the failed editions", "view": "board"}),
    "rights": ("A permission changed", "high", "owner", {"label": "Review the permission", "view": "rights"}),
    "feature": ("An added feature is failing", "normal", "owner", {"label": "Disable or roll back", "view": "changes"}),
    "update": ("An update of the app did not go in", "high", "owner", {"label": "Open the update", "view": "changes"}),
    "backup": ("Backups need attention", "high", "owner", {"label": "Open backups", "view": "recovery"}),
    "parts": ("The speech parts could not be fetched", "high", "owner", {"label": "See the reason", "view": "health"}),
    "disk": ("Storage is full or failing", "critical", "owner", {"label": "Free space", "view": "health"}),
}
DEFAULT = ("Something needs attention", "normal", "operator", {"label": "Open details", "view": "health"})


def open_item(c, now: int, ws: str, dedupe: str, kind: str, ref_kind: str, ref: str, title: str, cause: str, impact: str, next_action: dict,
              severity: str = "normal", deadline: int | None = None, cost: int | None = None) -> str:
    """Add or refresh one inbox line."""
    r = c.execute("SELECT id FROM inbox WHERE workspace_id=? AND dedupe=? AND resolved_at IS NULL", (ws, dedupe)).fetchone()
    if r:
        c.execute("UPDATE inbox SET title=?,cause=?,impact=?,next_action=?,severity=?,deadline=?,cost_micro=? WHERE id=?",
                  (title, cause, impact, J(next_action), severity, deadline, cost, r["id"]))
        iid = r["id"]
    else:
        iid = new_id("in")
        c.execute("INSERT INTO inbox VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)",
                  (iid, ws, dedupe, kind, ref_kind, ref, title, cause, impact, J(next_action), severity, deadline, cost, now))
    events.emit(c, now, ws, "inbox", iid, {})
    return iid


def close_item(c, now: int, ws: str, dedupe: str, resolution: str, by: str) -> bool:
    n = c.execute("UPDATE inbox SET resolved_at=?,resolution=?,resolved_by=? WHERE workspace_id=? AND dedupe=? AND resolved_at IS NULL",
                  (now, resolution, by, ws, dedupe)).rowcount
    if n:
        events.emit(c, now, ws, "inbox", dedupe, {})
    return n > 0


class Incidents:
    def __init__(self, store, clock) -> None:
        self.store, self.clock = store, clock

    def report(self, c, ws: str, cause_key: str, message: str, job_id: str | None = None, detail: dict | None = None) -> str:
        now = self.clock.now()
        title, sev, owner, nxt = PLAYBOOK.get(cause_key.split(":")[0], DEFAULT)
        r = c.execute("SELECT * FROM incident WHERE workspace_id=? AND cause_key=? AND state<>'resolved'", (ws, cause_key)).fetchone()
        if r is None:
            iid = new_id("ic")
            c.execute("INSERT INTO incident VALUES(?,?,?,?,?,'open',?,?,?,?,NULL,?)",
                      (iid, ws, cause_key, title, sev, owner, J(nxt), now, now, J({"message": message, **(detail or {})})))
            audit.append(c, now, ws, "system", "incident.opened", iid, {"cause": cause_key, "message": message})
        else:
            iid = r["id"]
            c.execute("UPDATE incident SET updated_at=?,state='open' WHERE id=?", (now, iid))
        if job_id:
            c.execute("INSERT OR IGNORE INTO incident_job VALUES(?,?)", (iid, job_id))
        n = c.execute("SELECT count(*) FROM incident_job WHERE incident_id=?", (iid,)).fetchone()[0]
        open_item(c, now, ws, f"incident:{iid}", "incident", "incident", iid, title, message,
                  f"{n} job{'s are' if n != 1 else ' is'} affected. Other work continues." if n else "No job waits for it. Other work continues.", nxt, sev)
        events.emit(c, now, ws, "incidents", iid, {"jobs": n})
        return iid

    def resolve(self, c, ws: str, cause_key: str, how: str, by: str = "system") -> int:
        now, n = self.clock.now(), 0
        for r in c.execute("SELECT id FROM incident WHERE workspace_id=? AND cause_key=? AND state<>'resolved'", (ws, cause_key)).fetchall():
            c.execute("UPDATE incident SET state='resolved',resolved_at=?,updated_at=? WHERE id=?", (now, now, r["id"]))
            close_item(c, now, ws, f"incident:{r['id']}", how, by)
            audit.append(c, now, ws, by, "incident.resolved", r["id"], {"how": how})
            events.emit(c, now, ws, "incidents", r["id"], {"resolved": True})
            n += 1
        return n

    def retry(self, c, ws: str, incident_id: str, by: str) -> int:
        """Put the failed jobs back in the queue. Jobs that already finished another way are left alone."""
        inc = c.execute("SELECT * FROM incident WHERE id=? AND workspace_id=?", (incident_id, ws)).fetchone()
        if inc is None:
            raise NotFound("No such incident.")
        now = self.clock.now()
        ids = [r["job_id"] for r in c.execute("SELECT job_id FROM incident_job i JOIN job j ON j.id=i.job_id WHERE incident_id=? AND j.state='failed'",
                                              (incident_id,))]
        from .jobs import log
        for j in ids:
            c.execute("UPDATE job SET state='queued',retries=0,not_before=?,updated_at=? WHERE id=?", (now, now, j))
            log(c, now, j, "requeued", {"by": by, "incident": incident_id})
        c.execute("UPDATE incident SET state='recovering',updated_at=? WHERE id=?", (now, incident_id))
        audit.append(c, now, ws, by, "incident.retry", incident_id, {"jobs": len(ids)})
        events.emit(c, now, ws, "incidents", incident_id, {"retry": len(ids)})
        return len(ids)
