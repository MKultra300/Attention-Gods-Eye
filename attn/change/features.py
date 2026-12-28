"""Added features at work: who sees them, one call or one step of work at a time in the box, off, on and gone.

A feature runs only while three things hold, checked on every use: the owner signed exactly this package, these permissions and
these people for this workspace; the files on disk are the signed ones; and the box closes on this computer."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from ..kernel import audit, events, pack
from ..kernel.db import J, ins
from ..kernel.errors import AttnError, Conflict, NeedsDecision, NotFound, Permanent
from ..kernel.files import turn
from ..kernel.jobs import log
from . import box, bundle
from .host import Live

LOCAL = "local"  # the publisher name of this installation's own packing key
TRIAL, NEXT, BEFORE, UNDONE, GROUP = "~trial", "~next", "~before", "~undone", "~group"
RUNS = ("trial", "limited", "enabled")
TURN = 15.0  # seconds of one turn of the worker; then other work goes first and this continues after it
BASE_CSS = """:root{color-scheme:light dark;--paper:#fff;--ink:#16202b;--soft:#4c5a68;--line:#c9d2da;--act:#0a5f8a;--good:#1b6b3a;--warn:#8a5200;--bad:#a4262c}
@media(prefers-color-scheme:dark){:root{--paper:#101820;--ink:#e8edf2;--soft:#a9b6c2;--line:#33424f;--act:#7cc4ec;--good:#7fd19b;--warn:#f0b860;--bad:#ff9b94}}
*{box-sizing:border-box}body{margin:0;padding:16px;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,sans-serif}h1{font-size:20px;margin:0 0 8px}h2{font-size:16px;margin:16px 0 6px}
button,input,select,textarea{font:inherit;color:inherit;background:var(--paper);border:1px solid var(--soft);border-radius:4px;padding:6px 10px;min-height:32px}button{cursor:pointer}:focus-visible{outline:3px solid var(--act);outline-offset:2px}
table{border-collapse:collapse;width:100%}th,td{text-align:start;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}"""
GUARD = "for(const k of ['RTCPeerConnection','webkitRTCPeerConnection','mozRTCPeerConnection','RTCDataChannel','WebTransport'])Object.defineProperty(self,k,{value:undefined,writable:false,configurable:false});"  # browsers let a frame without network still send packets this way
BRIDGE = """const app=(()=>{const wait=new Map();let n=0;addEventListener('message',e=>{if(e.source!==parent||!e.data||e.data.attn!==1)return;const w=wait.get(e.data.id);if(!w)return;wait.delete(e.data.id);
'error' in e.data?w[1](new Error(e.data.error)):w[0](e.data.value)});const say=m=>parent.postMessage({attn:1,...m},'*');const size=()=>say({size:Math.ceil(document.documentElement.getBoundingClientRect().height)});
addEventListener('load',()=>{new ResizeObserver(size).observe(document.body);size()});return{call:(name,data={})=>new Promise((ok,no)=>{const id=++n;wait.set(id,[ok,no]);say({id,call:name,data})}),play:(edition,seconds=0)=>say({play:edition,at:seconds}),say:text=>say({say:String(text).slice(0,300)})}})();"""


@dataclass
class Opened:
    row: dict
    allowed: list[str]
    folder: Path
    about: dict

    @property
    def key(self) -> str:
        return self.row["id"]

    @property
    def trial(self) -> bool:
        return self.row["state"] == "trial"


class Features:
    def __init__(self, core) -> None:
        self.core = core

    # keys -----------------------------------------------------------------------------------------------------------------
    def key(self) -> Ed25519PrivateKey:
        """The installation's own packing key. It signs what passed the checks here, nothing else, and never leaves the vault."""
        v = self.core.vault
        if not v.has_secret("install", "packing-key"):
            with turn(self.core.home / ".packing"):
                if not v.has_secret("install", "packing-key"):
                    v.put_secret("install", "packing-key", os.urandom(32).hex())
        return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(v.get_secret("install", "packing-key")))

    def publishers(self) -> dict[str, dict]:
        """Whose signature counts on a feature: this installation's own, and publishers the owner signed for."""
        out, t = {}, self.core.store.val("SELECT v FROM meta WHERE k='release_trust'")
        if t:
            try:
                out = pack.trusted(json.loads(t), self.core.auth.release_key()["public"])
            except (ValueError, pack.Refused):
                pass
        return {**out, LOCAL: {"name": "This installation", "public": self.key().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw), "kinds": ["feature"], "until": 1 << 60}}

    # packages -----------------------------------------------------------------------------------------------------------
    def package(self, digest: str) -> pack.Package:
        """The signed package from the store of files, with every part checked against its list."""
        r = self.core.store.one("SELECT file FROM package WHERE digest=?", digest)
        f = self.core.blobs / r["file"][:2] / r["file"] if r else None
        if f is None or not f.is_file():
            raise Conflict("The package of this feature is missing. Undo the change or bring it back from a backup.", "missing")
        try:
            p = pack.read(f)
        except pack.Refused as e:
            raise Conflict(f"The package of this feature was changed on this computer. {e.text}", "tampered") from None
        if p.digest != digest:
            raise Conflict("The package of this feature was changed on this computer.", "tampered")
        return p

    def folder(self, digest: str) -> Path:
        """Its files, unpacked once, compared with the signed list every time."""
        p, to = self.package(digest), self.core.home / "features" / digest
        try:
            if not to.exists():
                to.parent.mkdir(exist_ok=True)
                with turn(self.core.home / "features" / ".lock"):
                    if not to.exists():
                        part = to.with_name(f".{digest[:16]}-{os.getpid()}")
                        shutil.rmtree(part, ignore_errors=True)
                        p.unpack(part)
                        os.replace(part, to)
            same = pack.measure(to) == p.doc["files"]
        except pack.Refused:
            same = False
        if not same:
            raise Conflict("The files of this feature were changed on this computer. It does not run any more. Undo the change, or approve it again from its package.", "tampered")
        return to

    # may it run --------------------------------------------------------------------------------------------------------------
    def row(self, ws: str, key: str) -> dict:
        r = self.core.store.one("SELECT * FROM feature WHERE workspace_id=? AND id=?", ws, key)
        if r is None:
            raise NotFound("There is no such feature here.")
        return {**dict(r), "scope": json.loads(r["scope"]), "grants": json.loads(r["grants"])}

    def signed(self, r: dict) -> None:
        """The owner's signature over this package, these permissions, these people, here. A trial needs none: it is the owner's own look at a tested package."""
        ch = self.core.store.one("SELECT state,approval,package_sha FROM change_ WHERE id=? AND workspace_id=?", r["scope"].get("change", ""), r["workspace_id"])
        if r["state"] == "trial":
            p = self.package(r["package_sha"])
            b = self.publishers().get(p.doc["publisher"])
            if ch is None or ch["state"] != "trial" or ch["package_sha"] != r["package_sha"] or b is None or not pack.verify(b["public"], pack.MARK + p.raw, p.sig):
                raise Conflict("This trial has ended, or its package was not signed after the checks.", "not_signed")
            return
        card = self.core.auth.release_key()
        try:
            pack.approved(json.loads(ch["approval"] or "null") if ch else None, card["public"], self.core.clock.now(), action="feature", install=card["install"], workspace=r["workspace_id"], change=r["scope"].get("change"), package=r["package_sha"],
                          permissions=sorted(r["grants"]), people=r["scope"]["people"] if r["scope"]["people"] == "all" else sorted(r["scope"]["people"]))
        except pack.Refused as e:
            raise Conflict(f"{e.text} This feature does not run until the owner has signed it again.", "not_signed") from None

    def open(self, ws: str, pid: str | None, key: str) -> Opened:
        r = self.row(ws, key)
        if r["state"] == "removed" or (pid is not None and r["scope"]["people"] != "all" and pid not in r["scope"]["people"]):
            raise NotFound("There is no such feature here.")
        if r["state"] == "disabled":
            raise Conflict("This feature is switched off." + (f" {r['scope']['why']}" if r["scope"].get("why") else ""), "feature_off")
        if os.environ.get("ATTN_SAFE") == "1":
            raise Conflict("Added features are off, because the app was started without them.", "safe_mode")
        t = box.tight()
        if not t["ok"]:
            raise Conflict(f"Added features do not run on this computer: the box around them does not close. {t['why']}", "no_box")
        try:
            self.signed(r)
            to = self.folder(r["package_sha"])
        except Conflict as e:
            if r["state"] != "trial":
                with self.core.store.tx() as c:
                    self.core.incidents.report(c, ws, f"feature:{key}", str(e), detail={"feature": key})
            raise
        return Opened(r, r["grants"], to, bundle.about({"main.py": b"", "feature.json": (to / "feature.json").read_bytes()}))

    def visible(self, ws: str, pid: str) -> list[dict]:
        """What this person can use now. Someone who already has the next version does not see the old one beside it."""
        out = {}
        for r in self.core.store.all("SELECT * FROM feature WHERE workspace_id=? ORDER BY id", ws):
            who = json.loads(r["scope"])["people"]
            if r["state"] in RUNS and (who == "all" or pid in who):
                d = json.loads(self.core.store.val("SELECT doc FROM package WHERE digest=?", r["package_sha"]) or "{}")
                out[r["id"]] = {"key": r["id"], "id": r["id"].split("~")[0], "title": d.get("title", r["id"]), "version": r["version"], "state": r["state"], "help": d.get("help", ""), "page": "panel.html" in d.get("files", {}), "change": json.loads(r["scope"]).get("change"), "trial": r["state"] == "trial", "permissions": json.loads(r["grants"]), "updated_at": r["updated_at"]}
        for k in [k for k in out if k.endswith(NEXT)]:
            out.pop(k.removesuffix(NEXT), None)
        return list(out.values())

    # at work -----------------------------------------------------------------------------------------------------------------
    def _once(self, f: Opened, fn: str, args: dict, wall: float, also=None):
        """One run in the box, and everything it changed in one transaction. When an entry it read was changed meanwhile, it runs again."""
        for _ in range(6):
            h = Live(self.core, f.row["workspace_id"], f.key, f.allowed, f.trial)
            r = box.call(f.folder, fn, args, h, wall=wall, now=self.core.clock.now())
            if not r.ok or (also is None and not h.changed):
                return r
            with self.core.store.tx() as c:
                if h.commit(c, f.about["title"]):
                    if also:
                        also(c, r.value)
                    return r
        return box.Result(False, why="Other work was changing the same entries again and again. Try once more.")

    def call(self, ws: str, pid: str, key: str, name: str, data: dict) -> object:
        f = self.open(ws, pid, key)
        r = self._once(f, "call", {"name": name, "data": data}, 10)
        if not r.ok:
            raise Conflict(f"“{f.about['title']}” could not do this: {r.why.removeprefix('Refused: ')}", "feature_failed", why=r.why)
        return r.value

    def page(self, ws: str, pid: str, key: str) -> tuple[str, str]:
        """Its page as one document, and the hash of the only code that may run in it. The frame has no network, no cookies and no way into
        the app except these questions. The guard, the bridge and the feature's code are one piece: a frame inside the frame gets all or nothing."""
        f = self.open(ws, pid, key)
        text = lambda n: (f.folder / n).read_text("utf-8") if (f.folder / n).exists() else ""
        if not (f.folder / "panel.html").exists():
            raise NotFound("This feature has no page.")
        code = f"{GUARD}\n{BRIDGE}\n{text('panel.js')}".replace("\r\n", "\n").replace("\r", "\n")  # the browser hashes it with plain line ends
        return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(f.about["title"])}</title><style>{BASE_CSS}\n{text("panel.css")}</style></head><body>{text("panel.html")}<script>{code}</script></body></html>',
                base64.b64encode(hashlib.sha256(code.encode()).digest()).decode())

    def step(self, f: Opened, job: dict, data) -> tuple[bool, object, int]:
        """One step of background work: what it changed and where it got to are saved together. Returns (more, next data, wait in ms)."""
        got = {}

        def keep(c, v) -> None:
            nxt = v.get("next") if isinstance(v, dict) else None
            got.update(more=nxt is not None, data=nxt, wait=round(max(0, min(float(v.get("seconds") or 0), 31 * 86400)) * 1000) if isinstance(v, dict) else 0)
            j = self.core.jobs._held(c, job["id"], job["fence"])  # a worker that lost this job saves nothing
            p = json.loads(j["payload"])
            c.execute("UPDATE job SET payload=?,updated_at=? WHERE id=?", (J({**p, "data": nxt, "steps": p.get("steps", 0) + 1, "over": nxt is None}), self.core.clock.now(), job["id"]))
        r = self._once(f, "job", {"data": data}, 30, keep)
        if not r.ok:
            raise Permanent(f"“{f.about['title']}” failed in the background: {r.why}", f"feature:{f.key.split('~')[0]}")
        return got["more"], got["data"], got["wait"]

    def work(self, job: dict) -> dict:
        ws, key, p, t0 = job["workspace_id"], job["payload"]["feature"], job["payload"], time.monotonic()
        data, over, n, wait = p.get("data"), p.get("over", False), p.get("steps", 0), 0
        while not over and not wait and time.monotonic() - t0 < TURN:
            try:
                f = self.open(ws, None, key)
            except NotFound:
                raise Permanent("The feature is not here any more.", f"feature:{key}") from None
            except Conflict as e:
                if e.code != "feature_off":
                    raise NeedsDecision(e.message, f"feature:{key.split('~')[0]}") from None
                self._park(job, "held", self.core.clock.now(), e.message)  # switched off on purpose: the work waits, nobody needs an alarm
                return {"finished": True}
            more, data, wait = self.step(f, job, data)
            over, n = not more, n + 1
        if over:
            return {"steps": n}
        self._park(job, "queued", self.core.clock.now() + wait, "")
        return {"finished": True}

    def _park(self, job: dict, state: str, until: int, why: str) -> None:
        """Give the turn back. The place it got to is already saved."""
        with self.core.store.tx() as c:
            self.core.jobs._held(c, job["id"], job["fence"])
            now = self.core.clock.now()
            c.execute("UPDATE job SET state=?,not_before=?,error_kind=?,error=?,lease_owner=NULL,lease_until=NULL,updated_at=? WHERE id=?", (state, until, "hold" if why else None, why or None, now, job["id"]))
            log(c, now, job["id"], "held" if why else "resting", {"error": why} if why else {"until": until})

    # off, on, gone ---------------------------------------------------------------------------------------------------------------
    def _note(self, c, ws: str, by: str, what: str, key: str, body: dict) -> None:
        now = self.core.clock.now()
        audit.append(c, now, ws, by, what, key, body)
        events.emit(c, now, ws, "features", key, {"what": what})

    def off(self, ws: str, key: str, by: str, why: str = "") -> dict:
        """Nobody can use it, its work waits, its data stays."""
        r, now = self.row(ws, key), self.core.clock.now()
        if r["state"] not in ("limited", "enabled"):
            raise Conflict("This feature is not in use.")
        with self.core.store.tx() as c:
            c.execute("UPDATE feature SET state='disabled',scope=?,updated_at=? WHERE workspace_id=? AND id=?", (J({**r["scope"], "was": r["state"], "why": why[:300]}), now, ws, key))
            held = self._hold(c, ws, key, f"The feature is switched off. {why}".strip())
            self._note(c, ws, by, "feature.off", key, {"why": why[:300], "work_held": held})
        return {"held": held}

    def _hold(self, c, ws: str, key: str, why: str) -> int:
        now, n = self.core.clock.now(), 0
        for j in c.execute("SELECT id FROM job WHERE workspace_id=? AND feature_id=? AND state='queued'", (ws, key)).fetchall():
            c.execute("UPDATE job SET state='held',error_kind='hold',error=?,updated_at=? WHERE id=?", (why[:500], now, j["id"]))
            log(c, now, j["id"], "held", {"error": why[:300]})
            n += 1
        return n

    def on(self, ws: str, key: str, by: str) -> dict:
        r, now = self.row(ws, key), self.core.clock.now()
        if r["state"] != "disabled":
            raise Conflict("This feature is not switched off.")
        self.signed(r)
        self.folder(r["package_sha"])
        with self.core.store.tx() as c:
            scope = {k: v for k, v in r["scope"].items() if k not in ("was", "why")}
            c.execute("UPDATE feature SET state=?,scope=?,updated_at=? WHERE workspace_id=? AND id=?", (r["scope"].get("was", "enabled"), J(scope), now, ws, key))
            n = 0
            for j in c.execute("SELECT id FROM job WHERE workspace_id=? AND feature_id=? AND state='held'", (ws, key)).fetchall():
                c.execute("UPDATE job SET state='queued',not_before=?,updated_at=? WHERE id=?", (now, now, j["id"]))
                log(c, now, j["id"], "requeued", {"by": by})
                n += 1
            self.core.incidents.resolve(c, ws, f"feature:{key.split('~')[0]}", "The feature was switched on again.", by)
            self._note(c, ws, by, "feature.on", key, {"work_continued": n})
        return {"continued": n}

    def gone(self, c, ws: str, key: str, why: str, by: str, data: bool) -> None:
        for j in c.execute("SELECT id FROM job WHERE workspace_id=? AND feature_id=? AND state IN('queued','held','leased')", (ws, key)).fetchall():
            self.core.jobs.cancel(c, ws, j["id"], why)
        if data:
            c.execute("DELETE FROM feature_kv WHERE workspace_id=? AND feature_id=?", (ws, key))

    def remove(self, ws: str, key: str, by: str, data: bool = False) -> dict:
        """Take it out of use. Its entries stay for an export until the owner deletes them too."""
        r = self.row(ws, key)
        with self.core.store.tx() as c:
            self.gone(c, ws, key, "The feature was removed.", by, data)
            if data:
                c.execute("DELETE FROM feature_kv WHERE workspace_id=? AND feature_id IN(?,?,?)", (ws, key + BEFORE, key + UNDONE, key + GROUP))
            c.execute("UPDATE feature SET state='removed',updated_at=? WHERE workspace_id=? AND id=?", (self.core.clock.now(), ws, key))
            self.core.incidents.resolve(c, ws, f"feature:{key.split('~')[0]}", "The feature was removed.", by)
            self._note(c, ws, by, "feature.removed", key, {"version": r["version"], "data_deleted": data})
        return {"entries": self.core.store.val("SELECT count(*) FROM feature_kv WHERE workspace_id=? AND feature_id=?", ws, key)}

    # its data ------------------------------------------------------------------------------------------------------------------------
    def entries(self, ws: str, key: str, c=None) -> dict:
        return {r["k"]: json.loads(r["v"]) for r in (c or self.core.store.c).execute("SELECT k,v FROM feature_kv WHERE workspace_id=? AND feature_id=? ORDER BY k", (ws, key))}

    def fill(self, c, ws: str, key: str, entries: dict) -> None:
        now = self.core.clock.now()
        c.execute("DELETE FROM feature_kv WHERE workspace_id=? AND feature_id=?", (ws, key))
        for k, v in entries.items():
            ins(c, "feature_kv", workspace_id=ws, feature_id=key, k=k, v=J(v), updated_at=now)

    def export(self, ws: str, key: str) -> dict:
        r = self.core.store.one("SELECT version,state FROM feature WHERE workspace_id=? AND id=?", ws, key.split("~")[0])
        return {"schema": "attn.feature-data.v1", "feature": key, "version": r["version"] if r else "", "at": self.core.clock.now(), "entries": self.entries(ws, key)}

    def about(self, ws: str, key: str) -> dict:
        """Everything about one feature for the person who looks after it."""
        r = self.row(ws, key)
        jobs = [{**dict(j), "payload": None, "steps": json.loads(j["payload"]).get("steps", 0), "name": json.loads(j["payload"]).get("name", "")} for j in self.core.store.all("SELECT id,state,error,payload,created_at,updated_at,not_before FROM job WHERE workspace_id=? AND feature_id=? ORDER BY created_at DESC LIMIT 30", ws, key)]
        n = self.core.store.one("SELECT count(*) n,COALESCE(sum(length(v)),0) b FROM feature_kv WHERE workspace_id=? AND feature_id=?", ws, key)
        try:
            self.signed(r)
            ok = ""
        except AttnError as e:
            ok = str(e)
        d = json.loads(self.core.store.val("SELECT doc FROM package WHERE digest=?", r["package_sha"]) or "{}")
        return {"key": key, "title": d.get("title", r["id"]), "help": d.get("help", ""), "version": r["version"], "state": r["state"], "permissions": r["grants"], "people": r["scope"]["people"], "change": r["scope"].get("change"), "why": r["scope"].get("why", ""), "blocked": ok, "installed_at": r["installed_at"], "updated_at": r["updated_at"], "jobs": jobs, "entries": n["n"], "bytes": n["b"]}
