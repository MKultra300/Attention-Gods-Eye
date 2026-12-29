"""New versions of the app itself: taken in, rehearsed on a copy, signed by the owner, handed to the supervisor, taken back.

The app cannot replace itself. It prepares everything, keeps the record and leaves a signed request; the supervisor outside checks both
signatures and every file again before it switches, and returns to the version before when the new one does not answer."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from gateway import pack  # the rules of the supervisor, which decides in the end
from gateway.releases import Releases, load, save

from ..data import copies
from ..kernel import audit
from ..kernel.clock import DAY, HOUR, MINUTE, new_id
from ..kernel.db import J, ins
from ..kernel.errors import Conflict, Invalid, NotFound
from ..kernel.incidents import close_item, open_item
from ..kernel.words import cut
from .center import Center
from .features import LOCAL
from .newer import Newer

ROOT = Path(__file__).resolve().parents[2]
KINDS = ("patch", "upgrade")
STATES = {"stranger": "Publisher not known yet", "checked": "Checked", "rehearsing": "Being rehearsed", "failed": "Did not pass its rehearsal", "rehearsed": "Ready to install", "scheduled": "Waiting for its time", "asked": "Being installed",
          "active": "In use", "returned": "Taken back", "refused": "Refused", "leaving": "Going back", "undone": "Undone", "cancelled": "Cancelled"}
WINDOW, NO_ANSWER = HOUR, 10 * MINUTE  # a chosen time that was missed by more than an hour asks again; no answer for ten minutes is an incident
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


class Updates(Center):
    """Shares the record keeping with the changes of features; every state and every step is its own."""

    def __init__(self, core, base: Path | None = None) -> None:
        super().__init__(core)
        self.rel = Releases(core.home, base or ROOT, core.clock.now, sole=False)

    def _active(self) -> dict:
        s = self.rel.state()
        if not s:
            raise Conflict("The app was started without its supervisor, so it cannot be updated from here. Start it the usual way.", "no_supervisor")
        return s

    @staticmethod
    def _must(ch: dict, *states: str) -> None:
        if ch["kind"] not in KINDS or ch["state"] not in states:
            raise Conflict(f"This update is in the state “{STATES.get(ch['state'], ch['state'])}”. That is not possible now.", "state")

    # taking a package in ------------------------------------------------------------------------------------------------------
    def take(self, ws: str, by: str, path: Path) -> dict:
        """Look at a package and store it beside the running version. Nothing changes for anyone yet."""
        s, now = self._active(), self.core.clock.now()
        try:
            p = pack.read(path)
            if p.doc["kind"] != "app":
                raise pack.Refused("kind", "This is an added feature. Hand it in where its change is described.")
            known = p.doc["publisher"] in {x["id"] for x in self.publishers()}
            if known:
                self.rel.add(path)
        except pack.Refused as e:
            with self.core.store.tx() as c:
                audit.append(c, now, ws, by, "update.refused", Path(path).name[:80], {"code": e.code, "why": e.text})
            raise Invalid(e.text, e.code) from None
        have = self.core.store.one("SELECT id,state FROM change_ WHERE workspace_id=? AND package_sha=? AND kind IN('patch','upgrade') AND state NOT IN('cancelled','undone','returned','refused') ORDER BY created_at DESC LIMIT 1", ws, p.digest)
        if have:
            return {"change": have["id"], "state": have["state"]}
        if not known:
            d = self.core.home / "work/strangers"
            d.mkdir(parents=True, exist_ok=True)
            for old in sorted(d.glob("*.attnpkg"), key=lambda x: x.stat().st_mtime)[:-4]:
                old.unlink()
            shutil.copyfile(path, d / f"{p.digest}.attnpkg")
        d, cur = p.doc, self.rel.info(s["active"])["version"]
        plan = {"schema": "attn.update.v1", "from": cur, "to": d["version"], "title": d["title"], "notes": d["notes"], "risk": d["risk"], "downtime_s": d["downtime_s"], "migrations": d["migrations"], "permissions": d["permissions"], "built_at": d["built_at"],
                "expires_at": d["expires_at"], "publisher": {"id": d["publisher"], "name": self._name(d["publisher"])}, "commit": _commit(d), "bytes": Path(path).stat().st_size, "files": len(d["files"])}
        cid = new_id("ch")
        with self.core.store.tx() as c:
            ins(c, "change_", id=cid, workspace_id=ws, kind="patch" if pack.version(d["version"])[:2] == pack.version(cur)[:2] else "upgrade", title=f"Version {d['version']}: {cut(d['title'], 100)}", request=d["notes"], state="checked" if known else "stranger",
                base={"digest": s["active"], "version": cur}, package_sha=p.digest, plan=plan, evidence={"checks": self._checks() if known else []}, cost_cap_micro=0, created_by=by, created_at=now, updated_at=now)
            self._log(c, ws, cid, by, "taken", {"version": d["version"], "package": p.digest, "state": "checked" if known else "stranger"})
        return {"change": cid, "state": "checked" if known else "stranger"}

    @staticmethod
    def _checks() -> list[dict]:
        """What `Releases.add` has just proven; it refuses with a reason at the first point that does not hold."""
        return [{"id": i, "title": t, "result": "pass"} for i, t in (("signature", "It is signed by a publisher you trust"), ("files", "Every file is exactly the signed one"), ("order", "It is newer than everything that ran here"), ("fresh", "It is not out of date"),
                                                                      ("fits", "It fits this version and the program parts installed here"))]

    def _name(self, who: str) -> str:
        return next((p["name"] for p in self.publishers() if p["id"] == who), "")

    def again(self, ws: str, cid: str, by: str) -> dict:
        """The publisher is on the list now, so the package can be checked."""
        ch = self._row(ws, cid)
        self._must(ch, "stranger")
        f = self.core.home / "work/strangers" / f"{ch['package_sha']}.attnpkg"
        if not f.exists():
            raise Conflict("The package is no longer here. Hand it in again.", "gone")
        try:
            self.rel.add(f)
        except pack.Refused as e:
            raise Invalid(e.text, e.code) from None
        f.unlink()
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state="checked", plan={**ch["plan"], "publisher": {**ch["plan"]["publisher"], "name": self._name(ch["plan"]["publisher"]["id"])}}, evidence={**ch["evidence"], "checks": self._checks()})
            self._log(c, ws, cid, by, "recognised", {})
        return {"state": "checked"}

    # whom the owner trusts -----------------------------------------------------------------------------------------------------
    def _signed(self, k: str) -> dict | None:
        v = json.loads(self.core.store.val("SELECT v FROM meta WHERE k=?", k) or "null")
        return v["doc"] if v else None

    def publishers(self) -> list[dict]:
        return (self._signed("release_trust") or {}).get("publishers", [])

    def allowed(self) -> dict | None:
        """The permission given in advance for small patches, as long as it lasts."""
        d = self._signed("release_standing")
        return d if d and d["until"] > self.core.clock.now() else None

    def _keep(self, token: str, ws: str, k: str, signed: dict | None, what: str, detail: dict) -> None:
        by, now = self.core.auth.session(token)["principal_id"], self.core.clock.now()
        with self.core.store.tx() as c:
            c.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, J(signed) if signed else "null"))
            audit.append(c, now, ws, by, what, k, detail)
        self.core.hand_over()

    def trust(self, token: str, phrase: str, ws: str, who: str, name: str, key: str, days: int, kinds: tuple[str, ...] = ("app",)) -> dict:
        """The owner puts a publisher on the list. The key has to come from the publisher directly, not with the package."""
        who, key = who.strip().lower(), "".join(key.split()).lower()
        if not NAME.fullmatch(who) or who == LOCAL:
            raise Invalid("The short name of a publisher has small letters, digits and hyphens. “local” is taken by this computer.", field="publisher")
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise Invalid("The key is a line of 64 letters and digits from 0 to 9 and a to f.", field="key")
        if not 1 <= days <= 730 or not set(kinds) <= {"app", "feature"} or not kinds:
            raise Invalid("Trust lasts between one day and two years.", field="days")
        now, old = self.core.clock.now(), self._signed("release_trust") or {}
        doc = {"schema": pack.TRUST, "version": old.get("version", 0) + 1, "at": now, "publishers": [*(p for p in old.get("publishers", []) if p["id"] != who), {"id": who, "name": cut(name.strip() or who, 60), "public": key, "kinds": sorted(kinds), "until": now + days * DAY}]}
        self._keep(token, ws, "release_trust", self.core.auth.sign_release(token, phrase, ws, doc), "publisher.trusted", {"publisher": who, "key": key[:16], "days": days})
        return {"publisher": who}

    def distrust(self, token: str, phrase: str, ws: str, who: str) -> dict:
        old, now = self._signed("release_trust") or {"publishers": [], "version": 0}, self.core.clock.now()
        if who not in {p["id"] for p in old["publishers"]}:
            raise NotFound("This publisher is not on your list.")
        doc = {**old, "version": old["version"] + 1, "at": now, "publishers": [p for p in old["publishers"] if p["id"] != who]}
        self._keep(token, ws, "release_trust", self.core.auth.sign_release(token, phrase, ws, doc), "publisher.removed", {"publisher": who})
        st = self.allowed()
        if st and who in st["publishers"]:
            self.standing(token, phrase, ws, [p for p in st["publishers"] if p != who], tuple(st["hours"]), max(1, (st["until"] - now) // DAY))
        return {"publisher": who}

    def standing(self, token: str, phrase: str, ws: str, publishers: list[str], hours: tuple[int, int], days: int) -> dict:
        """Allow small, low-risk patches in advance, in certain hours. The computer's own key is never part of it, so the app cannot renew itself."""
        now, known = self.core.clock.now(), {p["id"] for p in self.publishers()}
        if not publishers:
            self.core.auth.sign_release(token, phrase, ws, {"schema": pack.APPROVAL, "action": "none", "at": now, "until": now})  # the same person, the same passphrase
            self._keep(token, ws, "release_standing", None, "patches.withdrawn", {})
            return {"allowed": False}
        if LOCAL in publishers or not set(publishers) <= known:
            raise Invalid("Choose publishers from your list. What this computer builds itself always waits for you.", field="publishers")
        h0, h1 = hours
        if not (0 <= h0 < h1 <= 24) or not 1 <= days <= 365:
            raise Invalid("Choose hours of one day and an end within a year.", field="hours")
        tz = self.core.store.val("SELECT tz FROM workspace WHERE id=?", ws) or "UTC"
        off = datetime.fromtimestamp(now / 1000, ZoneInfo(tz)).utcoffset()
        doc = {"schema": pack.APPROVAL, "action": "patches", "install": self.core.auth.release_key()["install"], "publishers": sorted(publishers), "hours": [h0, h1], "tz_offset_min": int(off.total_seconds() // 60), "at": now, "until": now + days * DAY}
        self._keep(token, ws, "release_standing", self.core.auth.sign_release(token, phrase, ws, doc), "patches.allowed", {"publishers": sorted(publishers), "hours": [h0, h1], "days": days})
        return {"allowed": True}

    # the rehearsal ----------------------------------------------------------------------------------------------------------------
    def start(self, ws: str, cid: str, by: str) -> dict:
        ch = self._row(ws, cid)
        self._must(ch, "checked", "failed", "rehearsed")
        s = self._active()
        with self.core.store.tx() as c:
            v = self._set(c, ws, ch, state="rehearsing", approval=None, base={"digest": s["active"], "version": self.rel.info(s["active"])["version"]})
            self.core.jobs.enqueue(c, ws, "update.rehearse", f"rehearse:{cid}:{v}", {"change": cid, "by": by}, priority=10, max_retries=1)
            self._log(c, ws, cid, by, "rehearsing", {})
        return {"state": "rehearsing"}

    def rehearsal(self, job) -> dict:
        """The worker's part. Takes a minute or two, and ends early when the update is called off or the worker loses the job."""
        from .rehearse import rehearse
        ws, cid, by = job["workspace_id"], job["payload"]["change"], job["payload"]["by"]
        ch = self._row(ws, cid)
        alive = lambda: self.core.store.val("SELECT state FROM change_ WHERE id=?", cid) == "rehearsing" and self.core.store.val("SELECT fence FROM job WHERE id=?", job["id"]) == job["fence"]
        if ch["state"] != "rehearsing":
            return {"state": ch["state"]}
        try:
            r = rehearse(self.core, self.rel, ch["package_sha"], alive)
        except pack.Refused as e:
            r = {"ok": False, "at": self.core.clock.now(), "seconds": 0, "tests": [{"id": "files", "title": "The stored files are the signed ones", "result": "fail", "detail": e.text}], "cases": {}, "back": "code"}
        ch, state = self._row(ws, cid), "rehearsed" if r["ok"] else "failed"
        if ch["state"] != "rehearsing":  # called off meanwhile
            return {"state": ch["state"]}
        bad = [t["title"] for t in r["tests"] if t["result"] == "fail"]
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state=state, evidence={**ch["evidence"], "rehearsal": r})
            self._log(c, ws, cid, by, "rehearsed", {"result": state, "failed": bad[:8], "seconds": r["seconds"]})
            if bad:
                self._line(c, ws, ch, "did not pass its rehearsal", "; ".join(bad[:3]) + ".", "Your version stays. Nothing was installed.", "Open the update")
        return {"state": state, "failed": bad}

    def _line(self, c, ws: str, ch: dict, what: str, cause: str, impact: str, label: str) -> None:
        open_item(c, self.core.clock.now(), ws, f"change:{ch['id']}", "change", "change", ch["id"], f"Version {ch['plan']['to']} {what}", cause, impact, {"label": label, "view": "changes", "ref": ch["id"], "needs": "owner"})

    # signing and asking -----------------------------------------------------------------------------------------------------------
    def _sign(self, token: str, phrase: str, ws: str, action: str, package: str, start: int, end: int, **more: bool) -> dict:
        return self.core.auth.sign_release(token, phrase, ws, {"schema": pack.APPROVAL, "action": action, "package": package, "install": self.core.auth.release_key()["install"], "scope": "installation", "from": self._active()["active"], "at": start, "until": end, **more})

    @staticmethod
    def one_way(ch: dict) -> bool:
        """The version before cannot read the data afterwards. The owner says yes to that separately."""
        return any(m["undo"] != "code" for m in ch["plan"]["migrations"])

    def approve(self, token: str, phrase: str, ws: str, cid: str, at: int, one_way: bool = False) -> dict:
        """The owner signs this version for this computer, now or for a chosen time."""
        by, now = self.core.auth.require(token, ws, "change.approve", step_up=False)["principal_id"], self.core.clock.now()
        ch = self._row(ws, cid)
        self._must(ch, "rehearsed")
        if ch["base"]["digest"] != self._active()["active"]:
            raise Conflict("Another version runs now than the one this was rehearsed on. Rehearse it again.", "stale")
        if self.one_way(ch) and not one_way:
            raise Invalid("Afterwards the version you have cannot read your data any more. Say yes to that separately.", field="one_way")
        at = at or now
        if not now - MINUTE <= at <= now + 30 * DAY:
            raise Invalid("Choose a time within the next 30 days.", field="at")
        signed = self._sign(token, phrase, ws, "activate", ch["package_sha"], now, max(at, now) + WINDOW, **({"one_way": True} if self.one_way(ch) else {}))
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state="scheduled", approval=signed, plan={**ch["plan"], "run_at": at})
            close_item(c, now, ws, f"change:{cid}", "Signed.", by)
            self._log(c, ws, cid, by, "signed", {"package": ch["package_sha"], "at": at})
        if at <= now:
            self._ask(ws, cid, by, {"do": "activate", "package": ch["package_sha"], "approval": signed}, "asked")
        return {"state": "asked" if at <= now else "scheduled", "at": at}

    def _ask(self, ws: str, cid: str, by: str, what: dict, state: str) -> None:
        """Leave the request where the supervisor looks. One at a time."""
        f = self.core.home / "gateway/ask.json"
        if f.exists():
            raise Conflict("Another change is being carried out right now. Try again in a minute.", "busy")
        ch, aid = self._row(ws, cid), new_id("ask")
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state=state, evidence={**ch["evidence"], "ask": {"id": aid, "at": self.core.clock.now(), "do": what["do"], "unattended": bool(what.get("unattended"))}})
            self._log(c, ws, cid, by, "asked_for", {"do": what["do"], "unattended": bool(what.get("unattended"))})
        save(f, {"id": aid, **what})

    def cancel(self, ws: str, cid: str, by: str) -> dict:
        ch = self._row(ws, cid)
        self._must(ch, "stranger", "checked", "rehearsing", "rehearsed", "failed", "scheduled")
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state="cancelled", approval=None)
            close_item(c, self.core.clock.now(), ws, f"change:{cid}", "Cancelled.", by)
            self._log(c, ws, cid, by, "cancelled", {})
        return {"state": "cancelled"}

    def back(self, token: str, phrase: str, ws: str, cid: str) -> dict:
        """Return to the version before this one. Signed as well, because it changes what runs."""
        by, now = self.core.auth.require(token, ws, "change.approve", step_up=False)["principal_id"], self.core.clock.now()
        ch, s = self._row(ws, cid), self._active()
        self._must(ch, "active")
        if ch["package_sha"] != s["active"] or not s.get("previous"):
            raise Conflict("Only the version that runs now can be undone.", "state")
        self._ask(ws, cid, by, {"do": "back", "approval": self._sign(token, phrase, ws, "back", s["previous"], now, now + WINDOW)}, "leaving")
        return {"state": "leaving"}

    def please(self, ws: str, by: str, do: str) -> None:
        """`restart` or `quit`. Needs no signature: the same version runs again, or nothing does."""
        if self.core.clock.now() - (load(self.core.home / "gateway/state.json") or {}).get("at", 0) > 2 * MINUTE:
            raise Conflict("The program that starts and watches the app is not running, so nobody can do that from here.", "no_supervisor")
        f, now = self.core.home / "gateway/ask.json", self.core.clock.now()
        if f.exists():
            raise Conflict("Another change is being carried out right now. Try again in a minute.", "busy")
        with self.core.store.tx() as c:
            audit.append(c, now, ws, by, f"app.{do}", "", {})
        save(f, {"id": new_id("ask"), "do": do})

    # looking after it -------------------------------------------------------------------------------------------------------------
    def watch(self) -> None:
        """Every few seconds: send off what is due, and write down what the supervisor did."""
        rows = self.core.store.all("SELECT id,workspace_id,state,kind FROM change_ WHERE kind IN('patch','upgrade') AND state IN('scheduled','asked','leaving','rehearsed') ORDER BY created_at")
        for r in self.core.store.all("SELECT * FROM change_ WHERE state='stranger' AND created_at<?", self.core.clock.now() - copies.KEEP):
            (self.core.home / "work/strangers" / f"{r['package_sha']}.attnpkg").unlink(missing_ok=True)
            with self.core.store.tx() as c:
                self._set(c, r["workspace_id"], r, state="cancelled")
                self._log(c, r["workspace_id"], r["id"], "system", "cancelled", {"why": "Nobody put its publisher on the list within a week. The package is deleted."})
        for r in rows:
            ws, cid = r["workspace_id"], r["id"]
            if r["state"] == "scheduled":
                self._due(ws, cid)
            elif r["state"] in ("asked", "leaving"):
                self._answer(ws, cid)
            elif r["kind"] == "patch":
                self._alone(ws, cid)

    def _due(self, ws: str, cid: str) -> None:
        ch, now, s = self._row(ws, cid), self.core.clock.now(), self.rel.state()
        doc = (ch["approval"] or {}).get("doc", {})
        if now < ch["plan"]["run_at"]:
            return
        if not s or doc.get("from") != s["active"]:
            return self._again(ws, ch, "checked", "has to be rehearsed again", "Another version runs now than the one it was rehearsed on.")
        if now >= doc["until"]:
            return self._again(ws, ch, "rehearsed", "missed its time", "The app was not running at the chosen time.")
        try:
            self._ask(ws, cid, "system", {"do": "activate", "package": ch["package_sha"], "approval": ch["approval"]}, "asked")
        except Conflict:
            pass  # another request is under way; the next round tries again

    def _again(self, ws: str, ch: dict, state: str, what: str, why: str) -> None:
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state=state, approval=None)
            self._line(c, ws, ch, what, why, "Nothing was installed. Your approval has ended.", "Open the update")
            self._log(c, ws, ch["id"], "system", "not_installed", {"why": why})

    def _answer(self, ws: str, cid: str) -> None:
        ch, now = self._row(ws, cid), self.core.clock.now()
        ask, last = ch["evidence"]["ask"], (load(self.core.home / "gateway/state.json") or {}).get("last") or {}
        if last.get("id") != ask["id"]:
            if now - ask["at"] > NO_ANSWER:
                with self.core.store.tx() as c:
                    self.core.incidents.report(c, ws, f"update:{cid}", f"The supervisor has not answered the request for version {ch['plan']['to']}.", None, {"view": "changes", "ref": cid})
            return
        out = {k: last.get(k) for k in ("ok", "returned", "version", "code", "why", "text", "down_ms", "at")}
        going = ask["do"] == "back"
        state = ("undone" if last.get("ok") else "active") if going else "active" if last.get("ok") else "returned" if last.get("returned") else "refused" if last.get("code") != "failed" else "returned"
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state=state, evidence={**ch["evidence"], "outcome": out})
            self._log(c, ws, cid, "system", "installed" if state == "active" and not going else "went_back" if state == "undone" else "came_back" if state == "returned" else "refused", {"version": str(out["version"] or ch["plan"]["to"]), "why": str(out["text"] or "")[:400]})
            if last.get("ok"):
                self.core.incidents.resolve(c, ws, f"update:{cid}", out["text"] or "Done.", "system")
            else:
                self.core.incidents.report(c, ws, f"update:{cid}", out["text"] or "The update did not go in.", None, {"view": "changes", "ref": cid})
            if state == "active" and not going:  # what was in use before is no longer the version in use
                c.execute("UPDATE change_ SET state='undone',version=version+1,updated_at=? WHERE kind IN('patch','upgrade') AND state='active' AND id<>? AND package_sha NOT IN(SELECT value FROM json_each(?))", (now, cid, J([self.rel.state().get("previous")])))

    def _alone(self, ws: str, cid: str) -> None:
        """A small patch that the owner allowed in advance. The supervisor decides again, from its own files."""
        st = self.allowed()
        if not st or (self.core.home / "gateway/ask.json").exists():
            return
        ch, now = self._row(ws, cid), self.core.clock.now()
        if ch["base"]["digest"] != self.rel.state().get("active"):
            return
        why = self.rel.unattended(ch["package_sha"])
        if not why:
            return self._ask(ws, cid, "system", {"do": "activate", "package": ch["package_sha"], "unattended": True}, "asked")
        if why != (ch["evidence"].get("alone") or {}).get("why"):
            with self.core.store.tx() as c:
                self._set(c, ws, ch, evidence={**ch["evidence"], "alone": {"at": now, "why": why}})

    # looking ------------------------------------------------------------------------------------------------------------------------
    def listing(self, ws: str) -> dict:
        s, g, now = self.rel.state(), load(self.core.home / "gateway/state.json") or {}, self.core.clock.now()
        rows = self.core.store.all("SELECT * FROM change_ WHERE workspace_id=? AND kind IN('patch','upgrade') ORDER BY created_at DESC LIMIT 50", ws)
        return {"changes": [{"id": r["id"], "kind": r["kind"], "title": r["title"], "state": r["state"], "label": STATES[r["state"]], "version": r["version"], "created_at": r["created_at"], "updated_at": r["updated_at"], "run_at": json.loads(r["plan"]).get("run_at") if r["state"] == "scheduled" else None} for r in rows],
                "app": {"supervised": bool(s) and now - g.get("at", 0) < 2 * MINUTE, "version": self.rel.info(s["active"])["version"] if s else "", "previous": self.rel.info(s["previous"])["version"] if s and s.get("previous") and (self.rel.dir / s["previous"] / "about.json").exists() else "",
                        "newer": Newer(self.core).view(), "publishers": self.publishers(), "standing": self.allowed(), "log": [{k: x.get(k) for k in ("at", "what", "version", "why")} for x in (s.get("log") or [])[-12:]]}}

    def view(self, ws: str, cid: str) -> dict:
        ch = self._row(ws, cid)
        a = ch["approval"]
        return {**{k: ch[k] for k in ("id", "kind", "title", "request", "state", "base", "plan", "evidence", "created_by", "created_at", "updated_at", "version", "cost_cap_micro")}, "label": STATES[ch["state"]], "package": ch["package_sha"],
                "approval": {k: a["doc"][k] for k in ("at", "until", "package", "scope")} if a else None, "running": self.rel.state().get("active") == ch["package_sha"],
                "events": [{**dict(e), "detail": json.loads(e["detail"])} for e in self.core.store.all("SELECT seq,at,actor,kind,detail FROM change_event WHERE change_id=? ORDER BY seq", cid)]}


def _commit(d: dict) -> str:
    """Where it was built from, as the publisher signed it."""
    try:
        return d["provenance"]["predicate"]["buildDefinition"]["resolvedDependencies"][0]["digest"]["gitCommit"]
    except (KeyError, IndexError, TypeError):
        return ""

