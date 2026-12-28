"""The Change Center: from a sentence to a tested, signed, approved feature, and back again.

  planned -> building -> candidate -> trial -> limited -> full        every arrow is a person's decision or a passed check
                 failed ^      rejected ^                -> undone

A builder, human or machine, gets a folder with the request and sample data. It returns files. It never gets a key, a record, a
permission or a say: the checks run here, the installation signs what passed, and only the owner's passphrase lets it run."""
from __future__ import annotations

import difflib
import functools
import hashlib
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path

from ..kernel import audit, events, pack
from ..kernel.clock import DAY, HOUR, new_id
from ..kernel.db import J, bump, ins, row
from ..kernel.errors import Conflict, Invalid, NotFound
from ..kernel.files import digest, digest_of
from ..kernel.incidents import close_item, open_item
from . import box, bundle, plan as P, proving
from .features import BEFORE, GROUP, LOCAL, NEXT, TRIAL, UNDONE, Features
from .host import Sample

ROOT = Path(__file__).resolve().parents[2]
APPROVED_FOR, FRESH = 365 * DAY, 180 * DAY
STATES = {"planned": "Planned", "building": "Being built", "checking": "Being checked", "failed": "Did not pass its checks", "stopped": "Stopped after several tries", "candidate": "Ready to try", "trial": "You are trying it", "rejected": "Sent back", "limited": "Open to some people", "full": "Open to everyone",
          "undone": "Undone", "cancelled": "Cancelled", "checked": "Checked", "rehearsing": "Being rehearsed", "rehearsed": "Rehearsed", "scheduled": "Waiting for its time", "asked": "Being installed", "active": "In use", "returned": "Went back by itself", "refused": "Refused"}
OPEN = ("planned", "building", "failed", "candidate", "rejected")


@functools.lru_cache(maxsize=1)
def program() -> str:
    return program_now()


def program_now() -> str:
    """One digest for the program files this app runs from: the recorded revision a feature is built against."""
    h = hashlib.sha256()
    for part in ("attn", "web", "assets"):
        for n, (d, _) in sorted(pack.measure(ROOT / part).items()) if (ROOT / part).is_dir() else ():
            h.update(f"{part}/{n} {d}\n".encode())
    return h.hexdigest()


def version() -> str:
    return (ROOT / "VERSION").read_text().strip()


class Center:
    def __init__(self, core) -> None:
        self.core, self.features = core, Features(core)

    def key(self) -> dict:
        return {"id": LOCAL, "public": self.features.publishers()[LOCAL]["public"].hex()}

    # helpers ------------------------------------------------------------------------------------------------------------------
    def _row(self, ws: str, cid: str) -> dict:
        r = dict(row(self.core.store.c, "change_", ws, cid))
        return {**r, **{k: json.loads(r[k] or "null") for k in ("base", "plan", "evidence", "approval")}}

    def _log(self, c, ws: str, cid: str, by: str, kind: str, detail: dict) -> None:
        now = self.core.clock.now()
        n = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM change_event WHERE change_id=?", (cid,)).fetchone()[0]
        c.execute("INSERT INTO change_event VALUES(?,?,?,?,?,?)", (cid, n, now, by, kind, J(detail)))
        audit.append(c, now, ws, by, f"change.{kind}", cid, {k: v for k, v in detail.items() if k in ("package", "version", "people", "why", "result", "state")})
        events.emit(c, now, ws, "changes", cid, {"what": kind})

    def _set(self, c, ws: str, ch: dict, **f) -> int:
        return bump(c, "change_", ws, ch["id"], ch["version"], updated_at=self.core.clock.now(), **{k: J(v) if isinstance(v, (dict, list)) else v for k, v in f.items()})

    @staticmethod
    def _need(ch: dict, *states: str, say: str = "") -> None:
        if ch["state"] == "checking" and "checking" not in states:
            raise Conflict("A result is being checked right now. Wait for it, or cancel the change.", "checking")
        if ch["state"] not in states:
            raise Conflict(say or f"This change is in the state “{STATES.get(ch['state'], ch['state'])}”. That is not possible now.", "state")

    @staticmethod
    def _plan_id(plan: dict) -> str:
        return digest_of({**plan, "assignment": {**plan["assignment"], "until": None}})[:16]

    def task(self, ws: str, cid: str) -> str:
        """Names exactly what a builder works on: this request, this plan, the result it continues, this program."""
        ch = self._row(ws, cid)
        return f"{cid}.{self._plan_id(ch['plan'])}.{(ch['package_sha'] or 'new')[:16]}"

    def _live(self, ws: str, fid: str) -> dict | None:
        r = self.core.store.one("SELECT * FROM feature WHERE workspace_id=? AND id=? AND state IN('limited','enabled','disabled')", ws, fid)
        return {**dict(r), "scope": json.loads(r["scope"]), "grants": json.loads(r["grants"])} if r else None

    # asking and planning ----------------------------------------------------------------------------------------------------------
    def ask(self, ws: str, by: str, text: str, title: str = "", feature: str = "") -> str:
        """A request in plain words. `feature` names one in use that should change."""
        p, now, live = P.draft(text, title), self.core.clock.now(), self._live(ws, feature) if feature else None
        if feature and live is None:
            raise NotFound("There is no such feature in use.")
        if live:
            p["feature"], p["permissions"] = feature, [{"id": x, "why": P.PERMISSIONS[x]} for x in sorted({*live["grants"], *(x["id"] for x in p["permissions"])})]
        with self.core.store.tx() as c:
            cid = ins(c, "change_", id=new_id("ch"), workspace_id=ws, kind="feature", title=p["title"], request=text.strip(), state="planned", base={"version": version(), "program": program(), "from": live["package_sha"] if live else ""}, plan=p, evidence={"tests": [], "tries": []},
                      cost_cap_micro=p["cost_cap_micro"], created_by=by, created_at=now, updated_at=now)
            self._log(c, ws, cid, by, "asked", {"title": p["title"]})
        return cid

    def change_plan(self, ws: str, cid: str, by: str, expect: int, new: dict) -> dict:
        ch = self._row(ws, cid)
        self._need(ch, *OPEN, "stopped", say="The plan is fixed once people use the result. Ask for a new change instead.")
        p = P.change(ch["plan"], new)
        stale = self._plan_id(p) != self._plan_id(ch["plan"]) and ch["package_sha"]
        with self.core.store.tx() as c:
            v = self._set(c, ws, {**ch, "version": expect}, plan=p, title=p["title"], state="planned" if stale or ch["state"] == "building" else ch["state"])
            self._log(c, ws, cid, by, "plan", {"fields": sorted(new), "state": "Needs new checks" if stale else ""})
        return {"version": v}

    def hidden(self, ws: str, cid: str, actor: str, checks: list, by: str = "") -> None:
        """Checks the builder is never shown. Best written by somebody else than the builder: `by` says who wrote them."""
        bundle.about({"main.py": b"", "feature.json": json.dumps({"schema": "attn.feature.v1", "id": "xx", "title": "x", "version": "1.0.0", "help": "x", "changes": "x", "permissions": [], "checks": checks}).encode()})
        if not checks or not all(c.get("expect") for c in checks):
            raise Invalid("Each check needs something it expects.")
        ch = self._row(ws, cid)
        self._need(ch, *OPEN)
        with self.core.store.tx() as c:
            self._set(c, ws, ch, evidence={**ch["evidence"], "hidden": checks, "hidden_by": by[:120]}, state="planned" if ch["state"] == "candidate" else ch["state"])
            self._log(c, ws, cid, actor, "hidden_checks", {"count": len(checks), "written_by": by[:120], "sha256": digest_of(checks)})

    def cancel(self, ws: str, cid: str, by: str) -> None:
        ch = self._row(ws, cid)
        self._need(ch, *OPEN, "checking", "stopped", "trial", "checked", "rehearsed", "scheduled", say="People already use this. Undo it instead.")
        with self.core.store.tx() as c:
            self._drop(c, ws, ch, TRIAL)
            self._set(c, ws, ch, state="cancelled")
            close_item(c, self.core.clock.now(), ws, f"change:{cid}", "The change was cancelled.", by)
            self._log(c, ws, cid, by, "cancelled", {})

    def go_on(self, ws: str, cid: str, by: str) -> None:
        """After several failed tries a person says whether it is worth going on."""
        ch, now = self._row(ws, cid), self.core.clock.now()
        self._need(ch, *OPEN, "stopped")
        p = {**ch["plan"], "assignment": {**ch["plan"]["assignment"], "until": now + ch["plan"]["assignment"]["hours"] * HOUR}}
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state="building" if ch["state"] == "stopped" else ch["state"], plan=p, evidence={**ch["evidence"], "from_try": len(ch["evidence"]["tries"])})
            close_item(c, now, ws, f"change:{cid}", "Continued by a person.", by)
            self._log(c, ws, cid, by, "continued", {})

    # the builder's folder -----------------------------------------------------------------------------------------------------------------
    def for_builder(self, ws: str, cid: str) -> dict:
        """What a builder may know about earlier results. Of hidden checks only how many did not pass."""
        ch = self._row(ws, cid)
        t = ch["evidence"].get("tests", [])
        return {"state": ch["state"], "sent_back": [e for e in ch["evidence"].get("sent_back", [])], "failed": [{k: x[k] for k in ("title", "detail")} for x in t if x["result"] == "fail" and x["group"] != "hidden"], "notes": [{k: x[k] for k in ("title", "detail")} for x in t if x["result"] == "note"],
                "failed_unseen": sum(1 for x in t if x["result"] == "fail" and x["group"] == "hidden")}

    def workspace(self, ws: str, cid: str, by: str) -> Path:
        """A zip a builder can work in: the request, sample data, the rules, a way to try it, and the present version when there is one."""
        ch, now = self._row(ws, cid), self.core.clock.now()
        self._need(ch, *OPEN, say="Nothing can be built for this change now.")
        p, here, seen = ch["plan"], Path(__file__).parent, self.for_builder(ws, cid)
        until = now + p["assignment"]["hours"] * HOUR
        if not p["assignment"].get("until") or p["assignment"]["until"] < until:
            p = {**p, "assignment": {**p["assignment"], "until": until}}
        cur = ch["package_sha"] or ch["base"].get("from")
        lines = [f"# {p['title']}", "", p["request"], "", "## Done means", *[f"- [{c['id']}] {c['text']}" for c in p["criteria"]], "", "## Examples", *[f"- {x}" for x in p["examples"]], "", "## It may ask the app for", *[f"- `{x['id']}`: {x['why']}" for x in p["permissions"]], "",
                 "## Limits of this work", f"- You may change: {p['assignment']['may_change']}", f"- Tools: {p['assignment']['tools']}", f"- Return it within {p['assignment']['hours']} hours. After {p['assignment']['max_tries']} failed tries a person decides whether to go on.", "- Money: none. No account, no key and no real record is in this folder.", ""]
        if p.get("notes"):
            lines += ["## Notes", p["notes"], ""]
        if seen["sent_back"]:
            lines += ["## Sent back by the owner", *[f"- {x['why']}" for x in seen["sent_back"]], ""]
        if seen["failed"] or seen["failed_unseen"]:
            lines += ["## Did not pass last time", *[f"- {x['title']}: {x['detail']}" for x in seen["failed"]], *([f"- {seen['failed_unseen']} more, written by somebody else and not shown here. Read the request again."] if seen["failed_unseen"] else []), ""]
        lines += ["## Hand it in", "Zip feature.json, main.py and your panel files, and put the zip into the app: Changes, this change, “Return the result”. Copy “task” from task.json into feature.json.", "SDK.md explains the rest. `python try.py` runs your checks."]
        t = {"schema": "attn.task.v1", "task": self.task(ws, cid), "base": {"version": ch["base"]["version"], "program": ch["base"]["program"]}, "permissions": [x["id"] for x in p["permissions"]], "until": p["assignment"]["until"], "max_tries": p["assignment"]["max_tries"]}
        out = {"TASK.md": "\n".join(lines) + "\n", "task.json": json.dumps(t, ensure_ascii=False, indent=1), "SDK.md": (here / "SDK.md").read_text("utf-8"), "try.py": (here / "pretend.py").read_text("utf-8"), "sample.json": (here / "sample.json").read_text("utf-8")}
        if cur:
            f = self.features.folder(cur)
            out |= {f"now/{x.relative_to(f).as_posix()}": x.read_text("utf-8") for x in sorted(f.rglob("*")) if x.is_file()}
        to = self.core.home / "work" / f"builder-{cid}.zip"
        to.parent.mkdir(exist_ok=True)
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for n, x in out.items():
                z.writestr(zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)), x, zipfile.ZIP_DEFLATED)
        to.write_bytes(b.getvalue())
        with self.core.store.tx() as c:
            self._set(c, ws, ch, plan=p, state="building" if ch["state"] in ("planned", "failed", "rejected") else ch["state"])
            self._log(c, ws, cid, by, "handed_out", {"task": t["task"], "sha256": digest(b.getvalue())})
        return to

    # what comes back ----------------------------------------------------------------------------------------------------------------------------
    def _look(self, ws: str, ch: dict, path: Path) -> tuple:
        """What can be said about a result without running it: whose it is, which request it answers, and whether it is still wanted."""
        now = self.core.clock.now()
        if ch["state"] == "stopped":
            raise Conflict("This work was stopped after several failed tries. Decide whether to go on first.", "stopped")
        self._need(ch, *OPEN, "checking", say="This change does not take a result now.")
        if ch["plan"]["assignment"].get("until") and now > ch["plan"]["assignment"]["until"]:
            raise Conflict("The time given for this work has ended. Allow more time first.", "late")
        origin = self._signed_by(path, now)
        files = bundle.read(path) if origin is None else {n: origin.data(n) for n in origin.names()}
        d = bundle.about(files)
        self._fresh(ws, ch, d, origin)
        if ch["plan"].get("feature") and d["id"] != ch["plan"]["feature"]:
            raise Invalid(f"This should change “{ch['plan']['feature']}”, but the result is called “{d['id']}”.")
        own = digest_of({n: digest(b) for n, b in files.items() if n != "feature.json"} | {"feature.json": digest_of({k: v for k, v in d.items() if k != "task"})})
        if any(t["content"] == own and t["result"] == "failed" for t in ch["evidence"]["tries"]):
            raise Conflict("This is the same result that did not pass before.", "same")
        return origin, files, d, own

    def hand_in(self, ws: str, cid: str, by: str, path: Path) -> dict:
        """Take a result at once and let a worker check it, so that neither a page nor Stop ever waits for the checks."""
        ch, now = self._row(ws, cid), self.core.clock.now()
        self._look(ws, ch, path)
        b = Path(path).read_bytes()
        f = digest(b)
        to = self.core.home / "work" / f"returned-{f}.zip"
        to.parent.mkdir(exist_ok=True)
        to.write_bytes(b)
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state="checking", evidence={**ch["evidence"], "pending": {"file": f, "by": by, "at": now, "was": ch["evidence"].get("pending", {}).get("was") or ch["state"]}})
            self.core.jobs.enqueue(c, ws, "change.check", f"check:{cid}:{f}:{ch['version']}", {"change": cid, "file": f}, priority=10)
            self._log(c, ws, cid, by, "handed_in", {"sha256": f, "bytes": len(b)})
        return {"state": "checking"}

    def check(self, job: dict) -> dict:
        """The worker's part. After a break it starts again from the returned file; the outcome is written once."""
        ws, cid, f = job["workspace_id"], job["payload"]["change"], job["payload"]["file"]
        path = self.core.home / "work" / f"returned-{f}.zip"
        ch = self._row(ws, cid)
        p = ch["evidence"].get("pending") or {}
        if ch["state"] != "checking" or p.get("file") != f:
            path.unlink(missing_ok=True)
            return {"skipped": "Nobody waits for this result any more."}
        try:
            if not path.is_file():
                raise Conflict("The returned file is not here any more. Hand it in again.", "gone")
            r = self.receive(ws, cid, p["by"], path)
        except Conflict as e:
            now = self._row(ws, cid)
            if now["state"] == "checking" and now["evidence"].get("pending") == p:
                with self.core.store.tx() as c:
                    self._set(c, ws, now, state="building", evidence={k: v for k, v in now["evidence"].items() if k != "pending"})
                    self._log(c, ws, cid, "system", "not_checked", {"why": e.message})
            path.unlink(missing_ok=True)
            return {"skipped": e.message}
        path.unlink(missing_ok=True)
        return {"state": r["state"], "failed": sum(1 for t in r["tests"] if t["result"] == "fail")}

    def receive(self, ws: str, cid: str, by: str, path: Path) -> dict:
        """A result from a builder. Stale work, foreign signatures and endless repetition stop here; the rest is checked in the box."""
        ch, now = self._row(ws, cid), self.core.clock.now()
        origin, files, d, own = self._look(ws, ch, path)
        a, ev, live = ch["plan"]["assignment"], {k: v for k, v in ch["evidence"].items() if k != "pending"}, self._live(ws, d["id"])
        with tempfile.TemporaryDirectory(prefix="attn-prove-") as t:
            f = Path(t) / "feature"
            for n, b in files.items():
                (f / n).parent.mkdir(parents=True, exist_ok=True)
                (f / n).write_bytes(b)
            tests = proving.prove(f, ch["plan"], hidden=ev.get("hidden", []), before=self.features.folder(live["package_sha"]) if live else None, live_version=live["version"] if live else "", program=program_now)
        good = bool(tests) and not any(x["result"] == "fail" for x in tests)
        tries = [*ev["tries"], {"at": now, "content": own, "version": d["version"], "result": "passed" if good else "failed", "by": by}]
        bad = 0
        for x in reversed(tries[ev.get("from_try", 0):]):
            if x["result"] != "failed":
                break
            bad += 1
        state = "candidate" if good else "stopped" if bad >= a["max_tries"] else "failed"
        ev = {**ev, "tests": tests, "tries": tries, "plan": self._plan_id(ch["plan"]), "about": {k: d[k] for k in ("id", "title", "version", "help", "changes", "permissions")}, "replaces": live["version"] if live else ""}
        sha = ch["package_sha"]
        if good:
            sha = self._sign(ch, d, files, tests, live, origin)
        with self.core.store.tx() as c:
            self._set(c, ws, ch, state=state, evidence=ev, package_sha=sha, approval=None)
            if state == "stopped":
                open_item(c, now, ws, f"change:{cid}", "change", "change", cid, f"Stopped: {ch['title']}", f"{bad} results in a row did not pass the checks.", "Nothing was installed. Decide whether the work goes on, or change the request.", {"label": "Open the change", "view": "changes", "ref": cid})
            self._log(c, ws, cid, by, "returned", {"version": d["version"], "result": state, "failed": [x["title"] for x in tests if x["result"] == "fail"][:8], "package": sha if good else ""})
        return {"state": "failed" if state == "stopped" else state, "stopped": state == "stopped", "tests": tests, "package": sha if good else None}

    def _signed_by(self, path: Path, now: int) -> pack.Package | None:
        """None for a plain bundle. A package has to be signed by somebody the owner trusts for features."""
        try:
            with zipfile.ZipFile(path) as z:
                if "manifest.json" not in z.namelist():
                    return None
            p = pack.read(path)
            pack.check(p, trust=self.features.publishers(), now=now, active=version(), kind="feature")
        except pack.Refused as e:
            raise Invalid(e.text, e.code) from None
        except pack.BROKEN:
            raise Invalid("This file cannot be read as a zip.") from None
        return p

    def _fresh(self, ws: str, ch: dict, d: dict, origin) -> None:
        if origin is not None:
            return
        t = d.get("task")
        if not isinstance(t, str) or t.count(".") != 2:
            raise Conflict("The result does not say which request it answers. Copy “task” from task.json into feature.json.", "task")
        cid, plan, cur = t.split(".")
        now = self.task(ws, ch["id"]).split(".")
        if cid != ch["id"]:
            raise Conflict("This result answers another request.", "task")
        if plan != now[1]:
            raise Conflict("This was built for an earlier version of the request. Take a new work folder, so that nothing you changed is lost.", "stale")
        if cur != now[2]:
            raise Conflict("In the meantime someone else returned a result. Take a new work folder and continue from that one.", "stale")

    def _sign(self, ch: dict, d: dict, files: dict, tests: list, live: dict | None, origin) -> str:
        """The installation signs what passed, together with what was checked. A trusted publisher's package keeps its own signature."""
        core, now = self.core, self.core.clock.now()
        n = (core.store.val("SELECT MAX(number) FROM package WHERE id=?", d["id"]) or 0) + 1
        major = int(version().split(".")[0])
        with tempfile.TemporaryDirectory(prefix="attn-sign-") as t:
            out = Path(t) / "f.attnpkg"
            if origin is None:
                doc = {"kind": "feature", "id": d["id"], "title": d["title"], "version": d["version"], "number": n, "built_at": now, "expires_at": now + FRESH, "host": {"min": f"{major}.0.0", "below": f"{major + 1}.0.0"}, "risk": "normal", "downtime_s": 0, "permissions": d["permissions"], "notes": d["changes"],
                       "migrations": [], "publisher": LOCAL, "help": d["help"], "base": ch["base"], "request": digest_of(ch["plan"]), "change": ch["id"], "builder": ch["plan"]["assignment"]["builder"], "tests": [{k: x[k] for k in ("id", "result", "title")} for x in tests]}
                sha = pack.write(out, files, doc, self.features.key().sign)
                b = out.read_bytes()
                doc = pack.read(out).doc
            else:
                sha, b, doc = origin.digest, Path(origin.path).read_bytes(), origin.doc
        f = digest(b)
        to = core.blobs / f[:2] / f
        to.parent.mkdir(parents=True, exist_ok=True)
        if not to.exists():
            part = to.with_name(f".{f}.{os.getpid()}")
            part.write_bytes(b)
            os.replace(part, to)
        with core.store.tx() as c:
            c.execute("INSERT INTO package VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING", (sha, "feature", d["id"], d["version"], max(n, doc["number"]), f, J(doc), now))
        return sha

    # trying, sending back --------------------------------------------------------------------------------------------------------------------------
    def _drop(self, c, ws: str, ch: dict, suffix: str) -> None:
        fid = (ch["evidence"].get("about") or {}).get("id", "") + suffix
        self.features.gone(c, ws, fid, "The trial ended." if suffix == TRIAL else "The change was undone.", "system", True)
        c.execute("DELETE FROM feature WHERE workspace_id=? AND id=?", (ws, fid))

    def _carried(self, ws: str, fid: str, sha: str, new_version: str, old_version: str) -> dict:
        """The entries of the version in use, handed over by the new version's own code to a copy. Nothing is saved here."""
        have = self.features.entries(ws, fid)
        if not old_version or old_version == new_version:
            return have
        s = Sample({"now": self.core.clock.now()}, ["store"], have)
        r = box.call(self.features.folder(sha), "upgrade", {"old": old_version}, s, wall=30, now=self.core.clock.now())
        if not r.ok and not r.missing:
            raise Conflict(f"The new version could not take over the data ({r.why}). Version {old_version} stayed in use.", "upgrade")
        if r.ok:
            s.commit()
        return s.kept

    def trial(self, token: str, ws: str, cid: str) -> dict:
        """The owner's own look, before anybody else. It works on a copy of the data, and its suggestions go nowhere."""
        who, ch, now = self.core.auth.require(token, ws, "change.approve", step_up=False), self._row(ws, cid), self.core.clock.now()
        self._need(ch, "candidate", say="This change is not ready to be tried.")
        d, live = ch["evidence"]["about"], self._live(ws, ch["evidence"]["about"]["id"])
        key = d["id"] + TRIAL
        kv = self._carried(ws, d["id"], ch["package_sha"], d["version"], live["version"]) if live else {}
        self.features.folder(ch["package_sha"])
        with self.core.store.tx() as c:
            self._drop(c, ws, ch, TRIAL)
            ins(c, "feature", workspace_id=ws, id=key, version=d["version"], package_sha=ch["package_sha"], state="trial", grants=d["permissions"], scope={"people": [who["principal_id"]], "change": cid}, installed_at=now, updated_at=now)
            self.features.fill(c, ws, key, kv)
            self._set(c, ws, ch, state="trial")
            self._log(c, ws, cid, who["principal_id"], "trial", {"version": d["version"], "package": ch["package_sha"]})
        return {"key": key}

    def reject(self, ws: str, cid: str, by: str, why: str) -> None:
        """Back to the builder with a reason. The trial and its copy of the data end."""
        ch = self._row(ws, cid)
        self._need(ch, "candidate", "trial", say="There is nothing to send back.")
        if len(why.strip()) < 4:
            raise Invalid("Say what should be different, so that the builder can change it.")
        with self.core.store.tx() as c:
            self._drop(c, ws, ch, TRIAL)
            self._set(c, ws, ch, state="rejected", evidence={**ch["evidence"], "sent_back": [*ch["evidence"].get("sent_back", []), {"at": self.core.clock.now(), "why": why.strip()[:2000], "version": ch["evidence"]["about"]["version"]}]})
            self._log(c, ws, cid, by, "sent_back", {"why": why.strip()[:300]})

    # approving ----------------------------------------------------------------------------------------------------------------------------------------
    def approve(self, token: str, phrase: str, ws: str, cid: str, people) -> dict:
        """The owner's signature over exactly this package, these permissions and these people, and then it is opened to them."""
        by, ch, now = self.core.auth.require(token, ws, "change.approve", step_up=False)["principal_id"], self._row(ws, cid), self.core.clock.now()
        self._need(ch, "candidate", "trial", "limited", say="This change is not ready to be approved.")
        d, sha = ch["evidence"]["about"], ch["package_sha"]
        if ch["evidence"]["plan"] != self._plan_id(ch["plan"]) or not ch["evidence"]["tests"] or any(t["result"] == "fail" for t in ch["evidence"]["tests"]):
            raise Conflict("This change is not ready to be approved: its checks do not belong to the present request.", "stale")
        if people != "all":
            have = {r[0] for r in self.core.store.all("SELECT principal_id FROM membership WHERE workspace_id=?", ws)}
            if not isinstance(people, list) or not people or not set(people) <= have:
                raise Invalid("Choose people of this workspace, or everyone.")
            people = sorted(set(people))
        self.features.folder(sha)
        card = self.core.auth.release_key()
        doc = {"schema": pack.APPROVAL, "action": "feature", "install": card["install"], "workspace": ws, "environment": "practice" if self.core.store.val("SELECT practice FROM workspace WHERE id=?", ws) else "live", "change": cid, "package": sha, "permissions": sorted(d["permissions"]), "people": people, "tests": digest_of(ch["evidence"]["tests"]),
               "at": now, "until": now + APPROVED_FOR}
        yes = self.core.auth.sign_release(token, phrase, ws, doc)
        self._open_to(ws, ch, d, sha, people, yes, by)
        return {"state": "full" if people == "all" else "limited", "until": doc["until"]}

    def _open_to(self, ws: str, ch: dict, d: dict, sha: str, people, yes: dict, by: str) -> None:
        core, now, fid = self.core, self.core.clock.now(), d["id"]
        live = self._live(ws, fid)
        same, some = bool(live) and live["package_sha"] == sha, people != "all"
        old = self.core.store.one("SELECT version FROM feature WHERE workspace_id=? AND id=?", ws, fid)
        taken = {} if same else self._carried(ws, fid, sha, d["version"], live["version"] if live else old["version"] if old else "")
        was = self.features.entries(ws, fid)
        scope, state = {"people": people, "change": ch["id"]}, "limited" if some else "enabled"
        with core.store.tx() as c:
            if self.features.entries(ws, fid, c) != was:
                raise Conflict("Somebody used the feature at this moment. Approve it again.", "busy")
            self._drop(c, ws, ch, TRIAL)
            if live and not same and some:  # an older version stays for everybody else; the new one works on a copy
                key = fid + NEXT
                c.execute("DELETE FROM feature WHERE workspace_id=? AND id=?", (ws, key))
                ins(c, "feature", workspace_id=ws, id=key, version=d["version"], package_sha=sha, previous_sha=live["package_sha"], state=state, grants=d["permissions"], scope=scope, installed_at=now, updated_at=now)
                self.features.fill(c, ws, key, taken)
            else:
                apart = self.features.entries(ws, fid + NEXT, c) if live and not same else {}
                if apart and apart != taken:  # what the first group entered in its own copy: everyone continues with the data in use, theirs stays for an export
                    self.features.fill(c, ws, fid + GROUP, apart)
                self._drop(c, ws, ch, NEXT)
                keep = live["scope"].get("before") if same else {k: live[k] for k in ("version", "package_sha", "state", "grants")} | {"scope": {k: v for k, v in live["scope"].items() if k != "before"}} if live else None
                if live and not same:
                    self.features.fill(c, ws, fid + BEFORE, was)
                c.execute("INSERT INTO feature VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(workspace_id,id) DO UPDATE SET version=excluded.version,package_sha=excluded.package_sha,previous_sha=excluded.previous_sha,state=excluded.state,grants=excluded.grants,scope=excluded.scope,updated_at=excluded.updated_at",
                          (ws, fid, d["version"], sha, keep["package_sha"] if keep else None, state, J(d["permissions"]), J({**scope, **({"before": keep} if keep else {})}), now, now))
                if not same:
                    self.features.fill(c, ws, fid, taken)
            c.execute("UPDATE change_ SET approval=? WHERE id=?", (J(yes), ch["id"]))
            self._set(c, ws, ch, state="limited" if some else "full")
            core.incidents.resolve(c, ws, f"feature:{fid}", "A new approval was given.", by)
            close_item(c, now, ws, f"change:{ch['id']}", "Approved.", by)
            self._log(c, ws, ch["id"], by, "approved", {"version": d["version"], "package": sha, "people": people, "state": state})

    # undoing --------------------------------------------------------------------------------------------------------------------------------------------------
    def undo(self, token: str, ws: str, cid: str) -> dict:
        """Back to the version before, with its data as it was then. What was entered since is kept apart for an export."""
        by, ch = self.core.auth.require(token, ws, "change.approve")["principal_id"], self._row(ws, cid)
        self._need(ch, "limited", "full", say="There is nothing to undo.")
        fid, sha, now = ch["evidence"]["about"]["id"], ch["package_sha"], self.core.clock.now()
        nxt = self.core.store.one("SELECT 1 FROM feature WHERE workspace_id=? AND id=? AND package_sha=?", ws, fid + NEXT, sha)
        live = self._live(ws, fid)
        if not nxt and (live is None or live["package_sha"] != sha):
            raise Conflict("A later change builds on this one. Undo that one first.", "later")
        before = None if nxt else live["scope"].get("before")
        with self.core.store.tx() as c:
            if nxt:
                self._drop(c, ws, ch, NEXT)
                back = live["version"] if live else ""
            elif before:
                self.features.fill(c, ws, fid + UNDONE, self.features.entries(ws, fid, c))
                self.features.fill(c, ws, fid, self.features.entries(ws, fid + BEFORE, c))
                c.execute("DELETE FROM feature_kv WHERE workspace_id=? AND feature_id=?", (ws, fid + BEFORE))
                c.execute("UPDATE feature SET version=?,package_sha=?,previous_sha=NULL,state=?,grants=?,scope=?,updated_at=? WHERE workspace_id=? AND id=?", (before["version"], before["package_sha"], before["state"], J(before["grants"]), J(before["scope"]), now, ws, fid))
                back = before["version"]
            else:
                self.features.gone(c, ws, fid, "The change was undone.", by, False)
                c.execute("UPDATE feature SET state='removed',updated_at=? WHERE workspace_id=? AND id=?", (now, ws, fid))
                back = ""
            self._set(c, ws, ch, state="undone")
            self.core.incidents.resolve(c, ws, f"feature:{fid}", "The change was undone.", by)
            self._log(c, ws, cid, by, "undone", {"version": back or "none"})
        return {"version": back}

    # suggestions of features -------------------------------------------------------------------------------------------------------------------------------------
    def decide(self, c, ws: str, pid: str, by: str, yes: bool) -> dict:
        from ..produce import studio
        p, now = row(c, "proposal", ws, pid), self.core.clock.now()
        if p["state"] != "open":
            raise Conflict("This suggestion was already decided.")
        e = row(c, "edition", ws, p["edition_id"])
        state, eid = "declined", None
        if yes and e["version"] != p["edition_version"]:
            state = "stale"
        elif yes:
            ed, new = json.loads(json.loads(e["script"]).get("edits") and J(json.loads(e["script"])["edits"]) or "{}"), json.loads(p["edits"])
            merged = {**ed, **{k: v for k, v in new.items() if k != "beats"}, "beats": {**ed.get("beats", {}), **{b: {**ed.get("beats", {}).get(b, {}), **x} for b, x in new.get("beats", {}).items()}}}
            if not merged["beats"]:
                merged.pop("beats")
            eid, state = studio.create(self.core, c, ws, e["story_id"], e["lang"], by, edits=merged, reason="a suggestion was accepted", expect=e["version"]), "accepted"
        c.execute("UPDATE proposal SET state=?,decided_by=?,decided_at=? WHERE id=?", (state, by, now, pid))
        close_item(c, now, ws, f"proposal:{pid}", {"accepted": "Accepted.", "declined": "Declined.", "stale": "The edition was changed in the meantime."}[state], by)
        audit.append(c, now, ws, by, f"proposal.{state}", pid, {"edition": p["edition_id"], "feature": p["feature_id"]})
        return {"state": state, "edition": eid}

    # looking --------------------------------------------------------------------------------------------------------------------------------------------------------
    def listing(self, ws: str) -> list[dict]:
        return [{"id": r["id"], "kind": r["kind"], "title": r["title"], "state": r["state"], "label": STATES.get(r["state"], r["state"]), "version": r["version"], "created_at": r["created_at"], "updated_at": r["updated_at"], "feature": (json.loads(r["evidence"]).get("about") or {}).get("id", ""), "result": (json.loads(r["evidence"]).get("about") or {}).get("version", "")}
                for r in self.core.store.all("SELECT * FROM change_ WHERE workspace_id=? AND kind NOT IN('patch','upgrade') ORDER BY updated_at DESC LIMIT 200", ws)]

    def view(self, ws: str, cid: str) -> dict:
        ch = self._row(ws, cid)
        ev = {k: v for k, v in ch["evidence"].items() if k != "hidden"} | {"hidden_count": len(ch["evidence"].get("hidden", []))}
        log = [{**dict(r), "detail": json.loads(r["detail"])} for r in self.core.store.all("SELECT seq,at,actor,kind,detail FROM change_event WHERE change_id=? ORDER BY seq", cid)]
        out = {**{k: ch[k] for k in ("id", "kind", "title", "request", "state", "base", "plan", "created_by", "created_at", "updated_at", "version", "cost_cap_micro")}, "label": STATES.get(ch["state"], ch["state"]), "package": ch["package_sha"], "evidence": ev, "events": log, "approval": (ch["approval"] or {}).get("doc")}
        if ch["kind"] == "feature" and ch["package_sha"]:
            fid = ev["about"]["id"]
            live = self.core.store.one("SELECT package_sha,version,state FROM feature WHERE workspace_id=? AND id=? AND state<>'removed'", ws, fid)
            prev = live["package_sha"] if live and live["package_sha"] != ch["package_sha"] else ch["base"].get("from") or None
            out |= {"differences": self.differences(prev, ch["package_sha"]), "keys": {"before": fid if live and live["package_sha"] != ch["package_sha"] else None, "after": fid + TRIAL if ch["state"] == "trial" else fid + NEXT if ch["state"] == "limited" and live and live["package_sha"] != ch["package_sha"] else fid if ch["state"] in ("limited", "full") else None}}
        return out

    def differences(self, a: str | None, b: str) -> list[dict]:
        """What really changed, file by file, as lines."""
        def files(sha):
            if not sha:
                return {}
            try:
                p = self.features.package(sha)
                out = {n: p.data(n).decode("utf-8", "replace") for n in p.names()}
                if "feature.json" in out:  # one entry in each line, so that a difference can be read
                    out["feature.json"] = json.dumps(json.loads(out["feature.json"]), indent=1, ensure_ascii=False, sort_keys=True)
                return out
            except Conflict:
                return {}
        x, y, out = files(a), files(b), []
        for n in sorted(set(x) | set(y)):
            if x.get(n) == y.get(n):
                continue
            ls = list(difflib.unified_diff(x.get(n, "").splitlines(), y.get(n, "").splitlines(), "before", "after", lineterm="", n=2))[2:]
            out.append({"file": n, "what": "new" if n not in x else "gone" if n not in y else "changed", "added": sum(1 for q in ls if q.startswith("+")), "removed": sum(1 for q in ls if q.startswith("-")), "lines": ls[:400], "cut": len(ls) > 400})
        return out


__all__ = ["Center", "STATES", "program", "version"]
