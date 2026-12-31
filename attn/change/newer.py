"""A newer version of the app from the place it came from: noticed within the hour, brought in by one yes of the owner.

The other way, for a package that a publisher has signed, is `updates.py`. Here the trust is the one of the installation line: the app
believes the address it was installed from, and nothing else. It cannot replace itself, so it signs a request, and the supervisor does it."""
from __future__ import annotations

import json
from pathlib import Path

from gateway import pack, renew
from gateway.parts import Bad
from gateway.releases import load, save

from ..data import quarantine
from ..kernel import audit, events
from ..kernel.backup import set_meta
from ..kernel.clock import HOUR, MINUTE, new_id
from ..kernel.db import J
from ..kernel.errors import Conflict
from ..kernel.incidents import close_item, open_item

ROOT = Path(__file__).resolve().parents[2]
SILENT, YES = 30 * MINUTE, 10 * MINUTE  # an update that says nothing for so long was interrupted; so long the owner's yes lasts


class Newer:
    def __init__(self, core) -> None:
        self.core = core

    def running(self) -> str:
        return (ROOT / "VERSION").read_text().strip()

    def _gate(self) -> dict:
        return load(self.core.home / "gateway/state.json") or {}

    def can(self) -> bool:
        """The installer put the app here, and the supervisor that would do it is awake."""
        g = self._gate()
        return g.get("renews") is True and self.core.clock.now() - g.get("at", 0) < 2 * MINUTE

    def _known(self) -> dict:
        return json.loads(self.core.store.val("SELECT v FROM meta WHERE k='newer'") or "{}")

    def _newer(self, k: dict) -> str:
        v = k.get("version", "")
        return v if v and pack.version(v) > pack.version(self.running()) else ""

    def _put(self, c, k: dict) -> None:
        """Keep it, and let the inbox say the same."""
        set_meta(c, "newer", J(k))
        r, now, v = c.execute("SELECT id FROM workspace ORDER BY practice,created_at LIMIT 1").fetchone(), self.core.clock.now(), self._newer(k)
        if not r:
            return
        if not v:
            close_item(c, now, r["id"], "newer", "This is the newest version.", "system")
        else:
            open_item(c, now, r["id"], "newer", "change", "app", v, f"Version {v} {'did not go in' if k.get('failed') else 'is ready'}", k.get("failed") or " ".join(k.get("news", [])) or "It repairs and improves the app.",
                      f"The app is away for some seconds and comes back by itself. If version {v} does not work, {self.running()} comes back.", {"label": "Update now", "do": "update.renew", "needs": "owner"})
        events.emit(c, now, r["id"], "changes", "app", {"what": "newer"})

    def look(self) -> dict:
        """Ask the address. No answer is no trouble: the app works, and in an hour it asks again."""
        k, now = self._known(), self.core.clock.now()
        if not self.can():
            return self.view()
        try:
            d = renew.look(renew.source(ROOT / "packaging/parts.json"), self.running())
            k = {**k, "at": now, "why": "", "version": d["version"], "news": [quarantine.clean(x, 300)[0] for x in d["news"]], "failed": k.get("failed", "") if d["version"] == k.get("version") else ""}
        except Bad as e:
            k = {**k, "at": now, "why": e.text}
        with self.core.store.tx() as c:
            self._put(c, k)
        return self.view()

    def tend(self) -> str:
        """By itself every hour, however often it is called."""
        if self.core.clock.now() - (self._known().get("at") or 0) >= HOUR - 5 * MINUTE:
            self.look()
        return self._newer(self._known())

    def ask(self, token: str, phrase: str, ws: str) -> dict:
        """The owner says yes to this version, for the next minutes and on this computer."""
        by, now, f = self.core.auth.require(token, ws, "change.approve", step_up=False)["principal_id"], self.core.clock.now(), self.core.home / "gateway/ask.json"
        k = self._known()
        v = self._newer(k)
        if not self.can():
            raise Conflict(f"This copy of the app cannot renew itself. {renew.LINE}", "no_supervisor")
        if not v:
            raise Conflict("You have the newest version.", "state")
        if k.get("ask") or f.exists():
            raise Conflict("A change of the app is on its way already. Try again in a minute.", "busy")
        doc = {"schema": pack.APPROVAL, "action": "renew", "version": v, "install": self.core.auth.release_key()["install"], "at": now, "until": now + YES}
        signed, aid = self.core.auth.sign_release(token, phrase, ws, doc), new_id("ask")
        with self.core.store.tx() as c:
            audit.append(c, now, ws, by, "app.renew", v, {"from": self.running()})
            self._put(c, {**k, "ask": aid, "asked": now, "phase": "asked", "failed": ""})
        save(f, {"id": aid, "do": "renew", "version": v, "approval": signed})
        return {"version": v}

    def _way(self, k: dict) -> dict:
        w = load(self.core.home / "gateway/renew.json") or {}
        return w if k.get("ask") and w.get("id") == k["ask"] else {}

    def watch(self) -> None:
        """Every few seconds while one is on its way: has it arrived, and if not, why?"""
        k = self._known()
        if not k.get("ask"):
            return
        w, last, now = self._way(k), self._gate().get("last") or {}, self.core.clock.now()
        phase, why = w.get("phase", "asked"), ""
        if phase == "failed":
            why = w.get("text") or "It did not work."
        elif last.get("id") == k["ask"] and last.get("ok") is False:
            why = last.get("text") or "It was refused."
        elif phase != "done" and now - max(w.get("at", 0), k["asked"]) > SILENT:
            why = "The update was interrupted. Your version runs. Try it again."
        elif phase != "done":
            if phase != k.get("phase"):
                with self.core.store.tx() as c:
                    self._put(c, {**k, "phase": phase})
            return
        with self.core.store.tx() as c:
            ws = c.execute("SELECT id FROM workspace ORDER BY practice,created_at LIMIT 1").fetchone()["id"]
            audit.append(c, now, ws, "system", "app.not_renewed" if why else "app.renewed", w.get("version") or k["version"], {"why": why} if why else {})
            self._put(c, {**{x: y for x, y in k.items() if x not in ("ask", "asked", "phase")}, "failed": why})

    def view(self) -> dict:
        k = self._known()
        v = self._newer(k)
        return {"can": self.can(), "at": k.get("at"), "why": k.get("why", ""), "newer": v, "news": k.get("news", []) if v else [], "failed": k.get("failed", "") if v else "",
                "way": {"phase": self._way(k).get("phase", "asked"), "version": k.get("version")} if k.get("ask") else None}
