"""Durable queue. A job has one key, one holder at a time, and a fence number that makes a late answer from a lost
worker harmless. Outside writes never rely on this alone: they go through ops, which reconciles before repeating."""
from __future__ import annotations

import hashlib
import json
import threading

from . import events
from .backup import mode
from .clock import MINUTE, SECOND, new_id
from .db import J
from .errors import NotFound, StaleLease, Wait

OFF = threading.Event()  # this program was asked to end


def stay() -> None:
    """Long work asks this between two steps. When the app is switched off, started anew or updated, the work goes back in line: that uses up no try,
    is no fault, and it is taken up again as soon as the app is back."""
    if OFF.is_set():
        raise Wait("The app was switched off in the middle of this.", "app:off", seconds=0)


def log(c, now: int, job_id: str, kind: str, detail: dict) -> None:
    n = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM job_event WHERE job_id=?", (job_id,)).fetchone()[0]
    c.execute("INSERT INTO job_event VALUES(?,?,?,?,?)", (job_id, n, now, kind, J(detail)))


def backoff_ms(key: str, retry: int) -> int:
    """5 s, 20 s, 80 s, with up to 25% spread that depends only on the job, so replays are repeatable."""
    base = 5 * SECOND * 4 ** (retry - 1)
    return base + int.from_bytes(hashlib.sha256(f"{key}:{retry}".encode()).digest()[:4], "big") % (base // 4 + 1)


class Jobs:
    def __init__(self, store, clock, incidents) -> None:
        self.store, self.clock, self.incidents = store, clock, incidents

    def enqueue(self, c, ws: str, kind: str, key: str, payload: dict, priority: int = 50, not_before: int = 0, trace_id: str | None = None,
                max_retries: int = 3, feature_id: str | None = None) -> tuple[str, bool]:
        now, jid = self.clock.now(), new_id("jb")
        n = c.execute("INSERT INTO job(id,workspace_id,kind,key,payload,state,priority,not_before,max_retries,trace_id,feature_id,created_at,updated_at) "
                      "VALUES(?,?,?,?,?,'queued',?,?,?,?,?,?,?) ON CONFLICT(key) DO NOTHING",
                      (jid, ws, kind, key, J(payload), priority, not_before, min(max_retries, 3), trace_id, feature_id, now, now)).rowcount
        if n:
            log(c, now, jid, "queued", {})
            events.emit(c, now, ws, "jobs", jid, {"kind": kind, "state": "queued"})
            return jid, True
        return c.execute("SELECT id FROM job WHERE key=?", (key,)).fetchone()[0], False

    def lease(self, worker: str, kinds: list[str], lease_ms: int, ws: str | None = None) -> dict | None:
        now = self.clock.now()
        marks = ",".join("?" * len(kinds))
        q = (f"SELECT * FROM job WHERE state='queued' AND not_before<=? AND kind IN({marks})" + (" AND workspace_id=?" if ws else "") +
             " ORDER BY priority,not_before,created_at LIMIT 1")
        args = [now, *kinds] + ([ws] if ws else [])
        if self.store.c.execute(q, args).fetchone() is None or mode(self.store.c) != "normal":  # cheap look before taking the write lock
            return None  # brought back from a backup, or replaced by another computer: nothing runs
        with self.store.tx() as c:
            j = c.execute(q, args).fetchone()
            if j is None:
                return None
            c.execute("UPDATE job SET state='leased',lease_owner=?,lease_until=?,fence=fence+1,updated_at=? WHERE id=?",
                      (worker, now + lease_ms, now, j["id"]))
            log(c, now, j["id"], "started", {"worker": worker, "try": j["retries"] + 1})
            events.emit(c, now, j["workspace_id"], "jobs", j["id"], {"kind": j["kind"], "state": "leased"})
            j = c.execute("SELECT * FROM job WHERE id=?", (j["id"],)).fetchone()
        return {**dict(j), "payload": json.loads(j["payload"])}

    def beat(self, job_id: str, fence: int, lease_ms: int) -> bool:
        with self.store.tx() as c:
            return c.execute("UPDATE job SET lease_until=? WHERE id=? AND fence=? AND state='leased'",
                             (self.clock.now() + lease_ms, job_id, fence)).rowcount == 1

    def _held(self, c, job_id: str, fence: int):
        j = c.execute("SELECT * FROM job WHERE id=?", (job_id,)).fetchone()
        if j is None:
            raise NotFound("No such job.")
        if j["state"] != "leased" or j["fence"] != fence:
            raise StaleLease("Another worker has taken over this job. This result was not saved.")
        return j

    def complete(self, job_id: str, fence: int, result: dict, c=None) -> None:
        """Pass c to finish the job in the same transaction as the result it produced."""
        if c is None:
            with self.store.tx() as c2:
                return self.complete(job_id, fence, result, c2)
        now, j = self.clock.now(), self._held(c, job_id, fence)
        c.execute("UPDATE job SET state='done',result=?,lease_owner=NULL,lease_until=NULL,error=NULL,updated_at=? WHERE id=?", (J(result), now, job_id))
        log(c, now, job_id, "done", {})
        events.emit(c, now, j["workspace_id"], "jobs", job_id, {"kind": j["kind"], "state": "done"})
        self._maybe_clear(c, j)

    def _maybe_clear(self, c, j) -> None:
        """When the last affected job recovers, close the incident by itself."""
        for i in c.execute("SELECT i.* FROM incident i JOIN incident_job x ON x.incident_id=i.id WHERE x.job_id=? AND i.state<>'resolved'", (j["id"],)).fetchall():
            left = c.execute("SELECT count(*) FROM incident_job x JOIN job j ON j.id=x.job_id WHERE x.incident_id=? AND j.state NOT IN('done','cancelled')",
                             (i["id"],)).fetchone()[0]
            if left == 0:
                self.incidents.resolve(c, i["workspace_id"], i["cause_key"], "Every affected job finished.")

    def fail(self, job_id: str, fence: int, kind: str, message: str, cause: str = "") -> str:
        with self.store.tx() as c:
            j = self._held(c, job_id, fence)
            return self._fail(c, j, kind, message, cause)

    def wait(self, job_id: str, fence: int, seconds: float, message: str, cause: str) -> str:
        """Back in line without using up a try. Its history says it once, however long it lasts."""
        with self.store.tx() as c:
            now, j = self.clock.now(), self._held(c, job_id, fence)
            c.execute("DELETE FROM job_event WHERE job_id=? AND kind='started' AND seq=(SELECT max(seq) FROM job_event WHERE job_id=?)", (job_id, job_id))
            if (j["error_kind"], j["cause_key"]) != ("wait", cause):
                log(c, now, job_id, "waits", {"for": cause, "why": message[:500]})
                events.emit(c, now, j["workspace_id"], "jobs", job_id, {"kind": j["kind"], "state": "queued"})
            c.execute("UPDATE job SET state='queued',not_before=?,lease_owner=NULL,lease_until=NULL,error_kind='wait',error=?,cause_key=?,updated_at=? WHERE id=?",
                      (now + round(seconds * SECOND), message[:500], cause, now, job_id))
        return "waits"

    def wake(self, c, cause: str) -> int:
        now = self.clock.now()
        return c.execute("UPDATE job SET not_before=?,updated_at=? WHERE state='queued' AND error_kind='wait' AND cause_key=?", (now, now, cause)).rowcount

    def _fail(self, c, j, kind: str, message: str, cause: str) -> str:
        now, cause = self.clock.now(), cause or f"job:{j['kind']}"
        log(c, now, j["id"], "failed_try", {"kind": kind, "error": message[:500], "try": j["retries"] + 1})
        if kind == "transient" and j["retries"] < j["max_retries"]:
            n = j["retries"] + 1
            c.execute("UPDATE job SET state='queued',retries=?,not_before=?,lease_owner=NULL,lease_until=NULL,error_kind=?,error=?,cause_key=?,updated_at=? WHERE id=?",
                      (n, now + backoff_ms(j["key"], n), kind, message[:500], cause, now, j["id"]))
            state = "queued"
        else:
            state = "held" if kind == "hold" else "failed"
            c.execute("UPDATE job SET state=?,lease_owner=NULL,lease_until=NULL,error_kind=?,error=?,cause_key=?,updated_at=? WHERE id=?",
                      (state, kind, message[:500], cause, now, j["id"]))
            log(c, now, j["id"], state, {"error": message[:500]})
            self.incidents.report(c, j["workspace_id"], cause, message, j["id"])  # a held job waits for a person, so a person must hear of it
        events.emit(c, now, j["workspace_id"], "jobs", j["id"], {"kind": j["kind"], "state": state})
        return state

    def reap(self) -> int:
        """Take back work from workers that stopped renewing. Counts as one of the three retries."""
        now, n = self.clock.now(), 0
        if self.store.val("SELECT 1 FROM job WHERE state='leased' AND lease_until<? LIMIT 1", now) is None:
            return 0
        with self.store.tx() as c:
            for j in c.execute("SELECT * FROM job WHERE state='leased' AND lease_until<?", (now,)).fetchall():
                self._fail(c, j, "transient", f"The worker {j['lease_owner']} stopped responding.", "worker:lost")
                n += 1
        return n

    def cancel(self, c, ws: str, job_id: str, why: str) -> bool:
        now = self.clock.now()
        n = c.execute("UPDATE job SET state='cancelled',fence=fence+1,updated_at=? WHERE id=? AND workspace_id=? AND state IN('queued','held','leased')",
                      (now, job_id, ws)).rowcount
        if n:
            log(c, now, job_id, "cancelled", {"why": why})
            events.emit(c, now, ws, "jobs", job_id, {"state": "cancelled"})
        return n > 0

    def depth(self) -> dict:
        return {r["state"]: r["n"] for r in self.store.all("SELECT state,count(*) n FROM job GROUP BY state")}


ON_TIME_MS = 5 * MINUTE
