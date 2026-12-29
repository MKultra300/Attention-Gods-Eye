"""Money is reserved before work starts. The sum of what is spent and what is promised never passes the limit, and where the owner set the app to Free, nothing is promised at all."""
from __future__ import annotations

import json

from . import audit, events
from .clock import new_id
from .errors import Conflict, Invalid, NotFound


class Budget:
    def __init__(self, store, clock) -> None:
        self.store, self.clock = store, clock

    def create(self, c, ws: str, name: str, currency: str, limit: int, starts: int, ends: int, actor: str = "system") -> str:
        if not isinstance(limit, int) or limit < 0 or ends <= starts:
            raise Invalid("A budget needs a limit of zero or more and an end after its start.")
        bid = new_id("bu")
        c.execute("INSERT INTO budget(id,workspace_id,name,currency,limit_micro,starts_at,ends_at) VALUES(?,?,?,?,?,?,?)",
                  (bid, ws, name, currency, limit, starts, ends))
        audit.append(c, self.clock.now(), ws, actor, "budget.created", bid, {"name": name, "limit_micro": limit, "ends_at": ends})
        return bid

    def set_limit(self, c, ws: str, bid: str, limit: int, expect: int, actor: str, unfreeze: bool = False) -> None:
        if not isinstance(limit, int) or limit < 0:
            raise Invalid("The limit must be zero or more.")
        n = c.execute("UPDATE budget SET limit_micro=?,frozen_reason=CASE WHEN ? THEN NULL ELSE frozen_reason END,version=version+1 "
                      "WHERE id=? AND workspace_id=? AND version=?", (limit, int(unfreeze), bid, ws, expect)).rowcount
        if n != 1:
            raise Conflict("The budget changed after you opened it.")
        if unfreeze:
            from .incidents import close_item
            for r in c.execute("SELECT dedupe FROM inbox WHERE workspace_id=? AND kind='budget_frozen' AND resolved_at IS NULL", (ws,)).fetchall():  # also one of an earlier month
                close_item(c, self.clock.now(), ws, r["dedupe"], "The owner has looked at the bill", actor)
        audit.append(c, self.clock.now(), ws, actor, "budget.limit", bid, {"limit_micro": limit, "unfrozen": unfreeze})
        events.emit(c, self.clock.now(), ws, "money", bid, {})

    def summary(self, c, bid: str) -> dict:
        b = c.execute("SELECT * FROM budget WHERE id=?", (bid,)).fetchone()
        if b is None:
            raise NotFound("No such budget.")
        r = c.execute("SELECT COALESCE(SUM(CASE state WHEN 'reserved' THEN max_micro END),0) reserved,"
                      "COALESCE(SUM(CASE state WHEN 'settled' THEN actual_micro END),0) spent,"
                      "COUNT(CASE state WHEN 'held' THEN 1 END) held FROM reservation WHERE budget_id=?", (bid,)).fetchone()
        return {"id": bid, "name": b["name"], "currency": b["currency"], "limit": b["limit_micro"], "reserved": r["reserved"], "spent": r["spent"],
                "available": b["limit_micro"] - r["reserved"] - r["spent"], "held_count": r["held"], "frozen_reason": b["frozen_reason"],
                "starts_at": b["starts_at"], "ends_at": b["ends_at"], "version": b["version"]}

    def free(self, c, ws: str) -> bool:
        """Whether the owner has set the app to Free. This is asked here, below everything that might ever want to spend."""
        r = c.execute("SELECT v FROM setting WHERE workspace_id=? AND k='costs'", (ws,)).fetchone()
        return r is not None and json.loads(r["v"]).get("mode") == "free"

    def reserve(self, c, bid: str, key: str, purpose: str, max_micro: int | None) -> dict:
        """Reserve the most this can cost, retries included. The same key never reserves twice."""
        now = self.clock.now()
        r = c.execute("SELECT * FROM reservation WHERE op_key=?", (key,)).fetchone()
        if r is not None:
            if r["max_micro"] != max_micro or r["budget_id"] != bid:
                raise Conflict("This work was already priced differently. Price it under a new operation.")
            if r["state"] != "held":
                return dict(r)
        s = self.summary(c, bid)
        why = None
        if max_micro is None:
            why = "No maximum cost is known."
        elif not isinstance(max_micro, int) or max_micro < 0:
            raise Invalid("A cost must be zero or more.")
        elif max_micro > 0 and self.free(c, c.execute("SELECT workspace_id FROM budget WHERE id=?", (bid,)).fetchone()[0]):
            why = "The app is set to Free, so nothing may cost money."
        elif s["frozen_reason"] and max_micro > 0:
            why = f"The budget is frozen: {s['frozen_reason']}"
        elif not s["starts_at"] <= now < s["ends_at"] and max_micro > 0:
            why = "The budget is outside its dates."
        elif max_micro > s["available"]:
            why = f"Needs {max_micro}, only {s['available']} is free."
        state = "held" if why else "reserved"
        if r is None:
            rid = new_id("rs")
            c.execute("INSERT INTO reservation VALUES(?,?,?,?,?,?,NULL,?,?,?)", (rid, bid, key, purpose, max_micro, state, why, now, now))
        else:
            rid = r["id"]
            c.execute("UPDATE reservation SET state=?,reason=?,updated_at=? WHERE id=?", (state, why, now, rid))
        return dict(c.execute("SELECT * FROM reservation WHERE id=?", (rid,)).fetchone())

    def _res(self, c, key: str):
        r = c.execute("SELECT r.*,b.workspace_id,b.currency FROM reservation r JOIN budget b ON b.id=r.budget_id WHERE op_key=?", (key,)).fetchone()
        if r is None:
            raise NotFound("Nothing was reserved for this work.")
        return r

    def settle(self, c, key: str, actual: int, event_at: int | None = None, note: str = "") -> None:
        """Record what it really cost. Replays change nothing. A bill above the reservation freezes the budget."""
        r, now = self._res(c, key), self.clock.now()
        if not isinstance(actual, int) or actual < 0:
            raise Invalid("An actual cost must be zero or more.")
        if r["state"] == "settled":
            if r["actual_micro"] == actual:
                return
            raise Conflict("This work was already settled at a different amount. Record the difference as a late bill or credit.")
        c.execute("UPDATE reservation SET state='settled',actual_micro=?,updated_at=? WHERE id=?", (actual, now, r["id"]))
        if actual:
            self.money(c, r["workspace_id"], f"actual:{key}", "actual", actual, r["currency"], "op", key, event_at or now, r["budget_id"], note)
        if r["max_micro"] is None or actual > r["max_micro"]:
            self._freeze(c, r["workspace_id"], r["budget_id"], f"{r['purpose']} was billed {actual}, above its reserved maximum {r['max_micro']}.")

    def adjust(self, c, key: str, dedupe: str, delta: int, event_at: int, note: str) -> None:
        """A late bill (positive) or credit (negative) against work that already settled."""
        r = self._res(c, key)
        if r["state"] != "settled":
            raise Conflict("This work has not settled yet.")
        if not self.money(c, r["workspace_id"], dedupe, "late_bill" if delta > 0 else "credit", delta, r["currency"], "op", key, event_at,
                          r["budget_id"], note):
            return
        c.execute("UPDATE reservation SET actual_micro=actual_micro+?,updated_at=? WHERE id=?", (delta, self.clock.now(), r["id"]))
        s = self.summary(c, r["budget_id"])
        if s["available"] < 0:
            self._freeze(c, r["workspace_id"], r["budget_id"], "A late bill took spending over the limit.")

    def release(self, c, key: str, why: str) -> None:
        r = self._res(c, key)
        if r["state"] in ("reserved", "held"):
            c.execute("UPDATE reservation SET state='released',reason=?,updated_at=? WHERE id=?", (why, self.clock.now(), r["id"]))

    def _freeze(self, c, ws: str, bid: str, why: str) -> None:
        c.execute("UPDATE budget SET frozen_reason=?,version=version+1 WHERE id=?", (why, bid))
        audit.append(c, self.clock.now(), ws, "system", "budget.frozen", bid, {"why": why})
        events.emit(c, self.clock.now(), ws, "money", bid, {"frozen": True})
        from .incidents import open_item
        open_item(c, self.clock.now(), ws, f"budget:{bid}", "budget_frozen", "budget", bid, "Spending is frozen", why,
                  "New paid work waits. Work already paid for continues.", {"label": "Review the bill", "view": "money"}, severity="high")

    def money(self, c, ws: str, dedupe: str, kind: str, micro: int, currency: str, ref_kind: str, ref: str, event_at: int,
              budget_id: str | None = None, note: str = "", mode: str = "live") -> bool:
        return c.execute("INSERT INTO money VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(workspace_id,dedupe) DO NOTHING",
                         (new_id("mo"), ws, dedupe, kind, micro, currency, ref_kind, ref, budget_id, event_at, self.clock.now(), mode, note)).rowcount == 1
