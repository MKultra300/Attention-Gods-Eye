"""Every scheduled hour gets exactly one row: on time, late, caught up after a sleep, or missed. None disappears."""
from __future__ import annotations

import json

from . import events
from .clock import new_id
from .db import J
from .jobs import ON_TIME_MS


FIRST = {"viral.hour": 4}  # after a night many hours wait at once, and this is what somebody looks at first


class Slots:
    def __init__(self, store, clock, jobs) -> None:
        self.store, self.clock, self.jobs = store, clock, jobs

    def define(self, c, ws: str, kind: str, every_ms: int, starts_at: int, payload: dict | None = None, catchup_max: int = 24) -> str:
        sid = new_id("sc")
        c.execute("INSERT INTO schedule(id,workspace_id,kind,every_ms,starts_at,payload,catchup_max) VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                  (sid, ws, kind, every_ms, starts_at, J(payload or {}), catchup_max))
        return c.execute("SELECT id FROM schedule WHERE workspace_id=? AND kind=?", (ws, kind)).fetchone()[0]

    def tick(self) -> int:
        """Create every slot that is due. Safe to call from several processes; the primary key decides."""
        made = 0
        for s in self.store.all("SELECT * FROM schedule WHERE enabled=1"):
            now, ev = self.clock.now(), s["every_ms"]
            last = self.store.val("SELECT MAX(slot_at) FROM slot WHERE schedule_id=?", s["id"])
            first = (last + ev) if last is not None else -(-(s["starts_at"] - s["anchor_ms"]) // ev) * ev + s["anchor_ms"]
            if first > now:
                continue
            with self.store.tx() as c:
                last = c.execute("SELECT MAX(slot_at) FROM slot WHERE schedule_id=?", (s["id"],)).fetchone()[0]
                t = (last + ev) if last is not None else first
                due = list(range(t, now + 1, ev))
                for i, at in enumerate(due):
                    missed = len(due) - i > s["catchup_max"]
                    kind = "on_time" if now - at <= ON_TIME_MS else "late" if now - at < ev else "catch_up"
                    job = None
                    if not missed:
                        job, _ = self.jobs.enqueue(c, s["workspace_id"], s["kind"], f"slot:{s['id']}:{at}",
                                                   {**json.loads(s["payload"]), "slot_at": at, "schedule_id": s["id"], "start_kind": kind},
                                                   priority=FIRST.get(s["kind"], 20 if kind == "on_time" else 40))
                    c.execute("INSERT INTO slot VALUES(?,?,?,?,?,?,?,?,?)",
                              (s["id"], at, "missed" if missed else "due", None if missed else kind, None if missed else now, None,
                               self.clock.label, job, J({"why": f"More than {s['catchup_max']} hours behind."} if missed else {})))
                    made += 1
                if due:
                    events.emit(c, now, s["workspace_id"], "slots", s["id"], {"made": len(due)})
        return made

    def finish(self, c, schedule_id: str, slot_at: int, state: str, detail: dict) -> None:
        c.execute("UPDATE slot SET state=?,finished_at=?,detail=? WHERE schedule_id=? AND slot_at=?",
                  (state, self.clock.now(), J(detail), schedule_id, slot_at))
        ws = c.execute("SELECT workspace_id FROM schedule WHERE id=?", (schedule_id,)).fetchone()[0]
        events.emit(c, self.clock.now(), ws, "slots", schedule_id, {"slot_at": slot_at, "state": state})

    def account(self, schedule_id: str) -> dict:
        """What actually happened, hour by hour, with the clock it happened on."""
        rows = self.store.all("SELECT * FROM slot WHERE schedule_id=? ORDER BY slot_at", schedule_id)
        ev = self.store.val("SELECT every_ms FROM schedule WHERE id=?", schedule_id)
        gaps = sum(1 for a, b in zip(rows, rows[1:]) if b["slot_at"] - a["slot_at"] != ev)
        n = lambda f: sum(1 for r in rows if f(r))
        return {"slots": len(rows), "gaps": gaps, "real": n(lambda r: r["clock"] == "real"), "ok": n(lambda r: r["state"] == "ok"),
                "partial": n(lambda r: r["state"] == "partial"), "failed": n(lambda r: r["state"] == "failed"),
                "missed": n(lambda r: r["state"] == "missed"), "on_time": n(lambda r: r["start_kind"] == "on_time"),
                "late": n(lambda r: r["start_kind"] == "late"), "catch_up": n(lambda r: r["start_kind"] == "catch_up"),
                "started_within_5_min": n(lambda r: r["started_at"] is not None and r["started_at"] - r["slot_at"] <= ON_TIME_MS)}
