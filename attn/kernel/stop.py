"""Stop. A committed epoch that every dispatch must see inside its own transaction.

SQLite allows one writer at a time. A dispatch that committed first is in flight and is reported as such; a dispatch
that comes after the stop finds it and does not start. There is no window in between.
"""
from __future__ import annotations

from pathlib import Path

from . import audit, events, stopfile
from .errors import Conflict, Invalid


class Stop:
    def __init__(self, store, auth, clock, home: Path) -> None:
        self.store, self.auth, self.clock, self.home = store, auth, clock, Path(home)
        self.file = stopfile.path(home)

    @staticmethod
    def scopes(ws: str, account: str | None = None) -> list[str]:
        return ["install", f"ws:{ws}"] + ([f"ch:{account}"] if account else [])

    def _merged(self, c, scope: str, f: dict) -> dict | None:
        """Newest of the database row and the file entry."""
        r = c.execute("SELECT * FROM stop_state WHERE scope=?", (scope,)).fetchone()
        d = {"epoch": r["epoch"], "stopped": bool(r["stopped"]), "at": r["committed_at"], "by": r["actor"], "reason": r["reason"]} if r else None
        e = f.get(scope)
        if d is None or (e and e["epoch"] > d["epoch"]):
            return e
        if e and e["epoch"] == d["epoch"] and e["stopped"] and not d["stopped"]:
            return e
        return d

    def _file(self) -> tuple[dict, str | None]:
        try:
            return stopfile.read(self.home), None
        except stopfile.Unreadable as e:
            return {}, str(e)

    def blocked(self, c, ws: str, account: str | None) -> tuple[bool, str, dict]:
        """Must be called on the dispatching transaction's own connection."""
        f, bad = self._file()
        if bad:
            return True, f"{bad} Publishing is held until it can.", {}
        epochs = {}
        for s in self.scopes(ws, account):
            m = self._merged(c, s, f)
            epochs[s] = m["epoch"] if m else 0
            if m and m["stopped"]:
                what = "This channel is paused" if s.startswith("ch:") else "All publishing is stopped"
                return True, f"{what}: {m['reason'] or 'no reason given'}.", epochs
        return False, "", epochs

    def state(self, ws: str, accounts: list[str]) -> dict:
        f, bad = self._file()
        c, out = self.store.c, {}
        for s in self.scopes(ws) + [f"ch:{a}" for a in accounts]:
            m = self._merged(c, s, f)
            out[s] = {"epoch": m["epoch"], "stopped": m["stopped"], "at": m["at"], "by": m["by"], "reason": m["reason"]} if m else \
                {"epoch": 0, "stopped": False, "at": None, "by": None, "reason": ""}
        return {"verified": bad is None, "problem": bad, "scopes": out,
                "stopped": bad is not None or out["install"]["stopped"] or out[f"ws:{ws}"]["stopped"]}

    def _set(self, scope: str, stopped: bool, actor: str, device: str, reason: str, received: int, expect: int | None = None) -> dict:
        if not (scope == "install" or scope[:3] in ("ws:", "ch:")):
            raise Invalid("Unknown stop scope.")
        f, _ = self._file()
        with self.store.tx() as c:
            m = self._merged(c, scope, f)
            cur = m["epoch"] if m else 0
            if expect is not None and expect != cur:
                raise Conflict("The stop changed after this screen last updated. Look again before resuming.", "stale_stop", epoch=cur)
            epoch, now = cur + 1, self.clock.now()
            c.execute("INSERT INTO stop_state VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET epoch=excluded.epoch,"
                      "stopped=excluded.stopped,received_at=excluded.received_at,committed_at=excluded.committed_at,actor=excluded.actor,"
                      "device=excluded.device,reason=excluded.reason", (scope, epoch, int(stopped), received, now, actor, device[:80], reason[:200]))
            c.execute("INSERT INTO stop_event(scope,epoch,stopped,received_at,committed_at,actor,device,reason) VALUES(?,?,?,?,?,?,?,?)",
                      (scope, epoch, int(stopped), received, now, actor, device[:80], reason[:200]))
            ws = scope[3:] if scope.startswith("ws:") else None
            if scope.startswith("ch:"):
                r = c.execute("SELECT workspace_id FROM account WHERE id=?", (scope[3:],)).fetchone()
                ws = r[0] if r else None
            audit.append(c, now, ws, actor, "stop.set" if stopped else "stop.cleared", scope,
                         {"epoch": epoch, "received_at": received, "device": device[:80], "reason": reason[:200]})
            events.emit(c, now, ws, "stop", scope, {"epoch": epoch, "stopped": stopped})
        stopfile.put(self.home, scope, epoch, stopped, actor, reason, now)
        return {"scope": scope, "epoch": epoch, "stopped": stopped, "received_at": received, "committed_at": now}

    def stop(self, scope: str, actor: str, device: str, reason: str, received_at: int | None = None) -> dict:
        return self._set(scope, True, actor, device, reason, received_at if received_at is not None else self.clock.now())

    def resume(self, token: str, ws: str, scope: str, expected_epoch: int, reason: str = "resumed by the owner") -> dict:
        s = self.auth.require(token, ws, "resume")
        if scope != "install" and scope != f"ws:{ws}":
            r = self.store.one("SELECT 1 FROM account WHERE id=? AND workspace_id=?", scope[3:], ws)
            if not (scope.startswith("ch:") and r):
                raise Invalid("That stop belongs to another workspace.")
        return self._set(scope, False, s["principal_id"], s["device"], reason, self.clock.now(), expected_epoch)

    def sync(self) -> int:
        """Bring a stop made by the recovery service into the database, and repair a file that fell behind."""
        f, bad = self._file()
        n = 0
        if bad:
            return 0
        for scope, e in f.items():
            r = self.store.one("SELECT epoch FROM stop_state WHERE scope=?", scope)
            if r is None or e["epoch"] > r["epoch"]:
                with self.store.tx() as c:
                    now = self.clock.now()
                    c.execute("INSERT INTO stop_state VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET epoch=excluded.epoch,"
                              "stopped=excluded.stopped,received_at=excluded.received_at,committed_at=excluded.committed_at,actor=excluded.actor,"
                              "device=excluded.device,reason=excluded.reason WHERE excluded.epoch>stop_state.epoch",
                              (scope, e["epoch"], int(e["stopped"]), e["at"], now, e["by"], "stop file", e["reason"]))
                    c.execute("INSERT INTO stop_event(scope,epoch,stopped,received_at,committed_at,actor,device,reason) VALUES(?,?,?,?,?,?,?,?)",
                              (scope, e["epoch"], int(e["stopped"]), e["at"], now, e["by"], "stop file", e["reason"]))
                    audit.append(c, now, None, e["by"], "stop.imported", scope, {"epoch": e["epoch"], "stopped": e["stopped"]})
                    events.emit(c, now, None, "stop", scope, {"epoch": e["epoch"], "stopped": e["stopped"]})
                n += 1
        for r in self.store.all("SELECT * FROM stop_state"):
            if r["epoch"] > f.get(r["scope"], {"epoch": 0})["epoch"]:
                stopfile.put(self.home, r["scope"], r["epoch"], bool(r["stopped"]), r["actor"], r["reason"], r["committed_at"])
        return n
