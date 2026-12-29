"""Keeps the app running and changes its version. Standard library only, and nothing of the app is imported.

It starts the app's server and its workers from the active version, restarts what dies or hangs, and publishes what it sees in
home/gateway/state.json. A new version starts in a fixed order: app, reading worker, media worker, delivery last. Until everything
has answered, changes from the browser wait and nothing is posted, so a version that fails can be taken back without losing a post.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

from .pack import Refused, version
from .releases import Releases, load, owner_card, save

PASS = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR", "USER", "LOGNAME", "SSL_CERT_FILE", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy", "LD_LIBRARY_PATH", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR",
        "ATTN_MODELS", "ATTN_MEDIA_PYTHON", "ATTN_MEDIA_CACHE", "ATTN_RENDER_WORKERS")
PROC = Path("/proc")
LANES = ("data", "media", "delivery")  # delivery is always last to start and first to stop


class Busy(Exception):
    pass


def alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:  # an ended child that nobody collected yet still has a number
        if PROC.is_dir():
            return (PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()[:1] not in ("Z", "")
    except (OSError, IndexError, subprocess.SubprocessError):
        return True


def command(pid: int) -> str:
    try:
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class Kid:
    """One program under supervision."""

    def __init__(self, name: str) -> None:
        self.name, self.proc, self.since, self.since_ms = name, None, 0.0, 0
        self.starts: list[float] = []
        self.restarts, self.next, self.ok, self.bad, self.why = 0, 0.0, False, None, "not started yet"

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc and self.proc.poll() is None else None


class Keeper:
    def __init__(self, home: Path, base: Path, *, app_port: int = 8729, public: int = 8728, python: str | None = None, lanes: tuple[str, ...] = LANES, now: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
                 probe: float = 1.0, patience: float = 15.0, up: float = 45.0, beat_late: int = 75_000, grace: float = 15.0, tell: Callable[..., None] | None = None) -> None:
        self.home, self.base, self.app_port, self.public = Path(home).resolve(), Path(base).resolve(), app_port, public
        own = self.base / ".venv/bin/python"
        self.python, self.lanes, self.clock = python or (str(own) if own.exists() else sys.executable), lanes, now
        self.probe, self.patience, self.up, self.beat_late, self.grace, self.tell = probe, patience, up, beat_late, grace, tell or (lambda title, text, urgency=4: None)
        self.rel, self.dir = Releases(self.home, self.base, now=lambda: self.now()), self.home / "gateway"
        self.kids = {n: Kid(n) for n in ("app", *lanes)}
        self.guard, self.done, self.thread, self.lock = threading.RLock(), threading.Event(), None, -1
        self.phase, self.text, self.last, self.skew, self._seen, self._written, self._told = "starting", "", None, 0, None, 0.0, set()
        self.off: Callable[[], object] | None = None  # how a person's wish to switch everything off reaches the program around this one
        self.renew: Callable[[str, str], str] | None = None  # how the newest version is brought from where the app came from; says what is in the way

    def now(self) -> int:
        return self.clock() + self.skew

    # start and end ---------------------------------------------------------------------------------------------------
    def take(self) -> None:
        """One supervisor per data folder."""
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.home, 0o700)
        self.lock = os.open(self.dir / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.lock)
            self.lock = -1
            raise Busy("The app already runs with this data folder.") from None

    def open(self) -> None:
        if self.lock < 0:
            self.take()
        self._sweep()
        s = self.rel.start()
        self.last = (load(self.dir / "state.json") or {}).get("last")
        if s.get("trial"):  # a newer version was installed over this one, or the computer went down in the middle of an update
            with self.guard:
                if not (self.rel.dir / "before" / f"{s['active'][:16]}.json").exists():
                    self._keep(s["active"], s["previous"])
                self._finish(s["active"], s["previous"], "restart during the update", time.monotonic())
        else:
            for n in self.kids:
                self._spawn(n)
        self.thread = threading.Thread(target=self._watch, daemon=True, name="keeper")
        self.thread.start()

    def close(self) -> None:
        self.done.set()
        if self.thread:
            self.thread.join(self.up + 30)
        with self.guard:
            self.phase = "stopping"
            self._halt()
            if self.lock >= 0:
                self._publish()
                (self.dir / "parts.json").unlink(missing_ok=True)
                os.close(self.lock)
                self.lock = -1

    def abandon(self) -> None:
        """For tests: end like a killed supervisor, leaving its programs behind."""
        self.done.set()
        self.thread.join(10)
        os.close(self.lock)
        self.lock = -1

    def _sweep(self) -> None:
        """Programs of an earlier supervisor that was killed would hold the port and the queue."""
        for pid in (load(self.dir / "parts.json") or {}).values():
            if alive(pid) and str(self.home) in command(pid):
                self._end(pid)

    def _end(self, pid: int, wait: float | None = None) -> None:
        for sig, s in ((signal.SIGTERM, self.grace if wait is None else wait), (signal.SIGKILL, 5.0)):
            try:
                os.killpg(pid, sig)
            except (ProcessLookupError, PermissionError):
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    return
            end = time.monotonic() + s
            while alive(pid) and time.monotonic() < end:
                time.sleep(0.03)
            if not alive(pid):
                return

    # programs ---------------------------------------------------------------------------------------------------------------
    def _argv(self, name: str) -> list[str]:
        tail = ["serve", "--port", str(self.app_port), "--public", str(self.public)] if name == "app" else ["work", "--lane", name]
        return [self.python, "-P", "-m", "attn", "--home", str(self.home), *tail]

    def env(self) -> dict[str, str]:
        """What a program may see: the search path and our own settings. No tokens or keys of the shell that started us."""
        d = self.rel.state()["active"]
        e = {k: v for k, v in os.environ.items() if k in PASS}
        for k, p in (("ATTN_MEDIA_PYTHON", self.base / ".venv-media/bin/python"), ("ATTN_MODELS", self.base / "models")):
            if k not in e and p.exists():
                e[k] = str(p)
        if (self.base / "bin").is_dir():  # the video tool this version was tested with, before any other
            e["PATH"] = f"{self.base / 'bin'}{os.pathsep}{e.get('PATH') or os.defpath}"
        return {**e, "PYTHONPATH": str(self.rel.folder(d)), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "ATTN_HOME": str(self.home), "ATTN_GATEWAY": "1", "ATTN_SCHEMA_OK": str(self._schema_ok(d)), **({"ATTN_SAFE": "1"} if self._safe() else {})}

    def _safe(self) -> bool:
        return bool((load(self.dir / "safe.json") or {}).get("on"))

    def _spawn(self, name: str) -> None:
        k, log = self.kids[name], self.dir / "log" / f"{name}.log"
        log.parent.mkdir(exist_ok=True)
        if log.exists() and log.stat().st_size > 2 << 20:
            log.replace(log.with_suffix(".old.log"))
        with open(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} start\n".encode())
            f.flush()
            try:
                k.proc = subprocess.Popen(self._argv(name), cwd=self.home, env=self.env(), stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True)
            except OSError as e:
                k.proc, k.why = None, f"cannot start: {e.strerror}"
        k.since, k.since_ms, k.ok, k.bad = time.monotonic(), self.now(), False, None
        k.starts = [t for t in k.starts if k.since - t < 120] + [k.since]
        if k.proc:
            k.why = "starting"
        save(self.dir / "parts.json", {n: x.pid for n, x in self.kids.items() if x.pid})

    def _halt(self, names: list[str] | None = None) -> None:
        names = names or list(self.kids)
        ts = []
        for n in reversed(names):
            k = self.kids[n]
            k.ok, k.why = False, "stopped"
            if k.pid:
                ts.append(threading.Thread(target=self._end, args=(k.pid,)))
                ts[-1].start()
        for t in ts:
            t.join()
        for n in names:
            if self.kids[n].proc:
                self.kids[n].proc.poll()

    # health ---------------------------------------------------------------------------------------------------------------------
    def _get(self, path: str, wait: float = 3.0) -> bytes | None:
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{self.app_port}{path}", timeout=wait) as r:
                return r.read(8 << 20)
        except (OSError, urllib.error.URLError, ValueError):
            return None

    def _version(self) -> str | None:
        try:
            return json.loads(self._get("/api/session", max(1.0, min(5.0, self.patience))) or b"{}").get("version")
        except (ValueError, AttributeError):
            return None

    def _page(self) -> str:
        """The start page and everything it names must be there. Whether it also looks right, only a person can say."""
        page = self._get("/")
        if not page or b"<script" not in page:
            return "The start page is missing."
        for u in re.findall(rb"(?:src|href)=[\"']?(/[^\"'>\s#?]+)", page):
            if u != b"/recovery" and not self._get(u.decode()):
                return f"The interface is missing {u.decode()}."
        return ""

    def _db(self, sql: str) -> list | None:
        try:
            with closing(sqlite3.connect(f"file:{self.home / 'attention.db'}?mode=ro", uri=True, timeout=3)) as c:
                return c.execute(sql).fetchall()
        except sqlite3.Error:
            return None

    def _beat(self, name: str) -> int | None:
        """The last sign of life of exactly this process. One from its predecessor does not count."""
        r = self._db(f"SELECT at,pid FROM heartbeat WHERE name='worker-{name}'")
        return r[0][0] if r and r[0][1] == self.kids[name].pid else None

    def _look(self, name: str) -> str:
        """Empty when this part works, otherwise what is wrong."""
        k = self.kids[name]
        if not k.pid:
            return f"ended with code {k.proc.returncode}" if k.proc and k.proc.returncode is not None else "not running"
        if name == "app":
            return "" if self._version() else "does not answer"
        at = self._beat(name)
        if at is not None and self.now() - at <= self.beat_late:
            return ""
        return "shows no sign of work"

    def _watch(self) -> None:
        mono, wall = time.monotonic(), self.now()
        while not self.done.wait(self.probe):
            m, w = time.monotonic(), self.now()
            jump = (w - wall) - (m - mono) * 1000
            mono, wall = m, w
            if self.guard.acquire(blocking=False):
                try:
                    if abs(jump) > max(1500, self.beat_late / 3):  # the computer slept, or its clock was set: everybody gets a fresh start
                        for k in self.kids.values():
                            k.since, k.since_ms, k.bad = m, w, None
                    if self.phase != "isolated":
                        self._round(m)
                    self._asked()
                    if m - self._written > 5:
                        self._publish()
                except Exception as e:  # the supervisor outlives every surprise
                    print(f"keeper: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                finally:
                    self.guard.release()

    def _round(self, m: float) -> None:
        for n, k in self.kids.items():
            why = self._look(n)
            limit = self.patience if n == "app" else self.beat_late / 1000
            if not why:
                if not k.ok:
                    k.ok, k.why, k.bad = True, "", None
                    if n in self._told:
                        self._told.discard(n)
                        self.tell("Running again", f"The part “{n}” of the app works again.", 2)
                    self._publish()
                k.bad = None
                continue
            k.ok, k.why = False, why
            k.bad = k.bad or m
            if k.pid and (m - k.since < limit or m - k.bad < min(limit, self.patience)):
                continue  # it has just started, or may only be busy
            if m - k.bad > 90 and n not in self._told:
                self._told.add(n)
                self.tell("A part of the app does not start", f"“{n}”: {why}. Open the recovery page.")
            if m < k.next:
                continue
            if k.pid:
                self._end(k.pid, 3.0)
            k.restarts += 1
            tries = len([t for t in k.starts if m - t < 120])
            k.next = time.monotonic() + (0 if tries < 2 else min(30.0, 0.5 * 2 ** (tries - 1)))
            self._spawn(n)
            self._publish()
        if self.phase in ("starting", "running", "trouble"):
            good = self.kids["app"].ok
            to = "running" if good else "starting" if self.phase == "starting" and m - self.kids["app"].since < self.up else "trouble"
            if to != self.phase:
                self.phase, self.text = to, "" if good else "The app does not start."
                self._publish()

    # what others see ----------------------------------------------------------------------------------------------------------------
    def view(self) -> dict:
        s = self.rel.state()
        info = self.rel.info(s["active"]) if s else {}
        prev = self.rel.info(s["previous"]) if s.get("previous") and (self.rel.dir / s["previous"]).exists() else {}
        return {"schema": "attn.gateway.v1", "at": self.now(), "pid": os.getpid(), "phase": self.phase, "text": self.text, "last": self.last, "safe": self._safe(), "renews": self.renew is not None,
                "release": {"version": info.get("version"), "digest": s.get("active"), "previous": prev.get("version"), "previous_digest": s.get("previous")},
                "parts": {n: {"pid": k.pid, "ok": k.ok, "restarts": k.restarts, "since": k.since_ms, "why": k.why} for n, k in self.kids.items()}}

    def _publish(self) -> None:
        self._written = time.monotonic()
        save(self.dir / "state.json", self.view())

    def closed_for_writes(self) -> str:
        """While a new version is tried, a change from the browser could be lost if it is taken back."""
        return {"updating": "The app is being updated. Try again in a minute.", "returning": "The app is going back to the version before. Try again in a minute.", "restoring": "A copy is being brought back. Try again in a minute."}.get(self.phase, "")

    # changing the version --------------------------------------------------------------------------------------------------------------
    def schema(self) -> int:
        r = self._db("PRAGMA user_version")
        return r[0][0] if r else 0

    def _reads(self, digest: str) -> int:
        """The newest form of the data this version knows."""
        return max([int(p.name[:4]) for p in (self.rel.folder(digest) / "attn/migrations").glob("[0-9][0-9][0-9][0-9]_*.sql")], default=0)

    def _schema_ok(self, digest: str) -> int:
        """The form of the data this older version may open because every later change was made so that older code still works."""
        have, knows = self.schema(), self._reads(digest)
        if have <= knows:
            return knows
        undo = {m["n"]: m["undo"] for x in self.rel.all() for m in x["migrations"] or []}
        return have if all(undo.get(n) == "code" for n in range(knows + 1, have + 1)) else knows

    def _keep(self, digest: str, was: str = "") -> dict:
        """A copy of the data as it is before the switch, taken while nothing writes."""
        d = self.rel.dir / "before"
        d.mkdir(exist_ok=True)
        os.chmod(d, 0o700)
        for old in sorted(d.glob("*.db"), key=lambda p: p.stat().st_mtime)[:-1]:
            old.unlink()
            old.with_suffix(".json").unlink(missing_ok=True)
        f, src = d / f"{digest[:16]}.db", self.home / "attention.db"
        f.unlink(missing_ok=True)
        about = {"at": self.now(), "file": str(f), "from": was or self.rel.state()["active"], "to": digest, "schema": self.schema()}
        if src.exists():
            with closing(sqlite3.connect(src, timeout=20)) as a, closing(sqlite3.connect(f)) as b:
                a.backup(b)
            os.chmod(f, 0o600)
        save(f.with_suffix(".json"), about)
        return about

    def _put_back(self, about: dict) -> None:
        for x in ("-wal", "-shm"):
            Path(str(self.home / "attention.db") + x).unlink(missing_ok=True)
        tmp = self.home / ".attention.db.back"
        shutil.copyfile(about["file"], tmp)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.home / "attention.db")

    def _bring_up(self, digest: str) -> str:
        """Start everything in order and wait for each. Empty when all of it answers."""
        want = self.rel.info(digest)["version"]
        for n in self.kids:
            self._spawn(n)
            end = time.monotonic() + self.up
            why = "did not start in time"
            while time.monotonic() < end:
                k = self.kids[n]
                if k.proc is None or k.proc.poll() is not None:
                    why = f"stopped at once (code {k.proc.returncode if k.proc else '?'})"
                    break
                if n == "app":
                    v = self._version()
                    if v == want:
                        why = self._page()
                        break
                    if v:
                        why = f"answers as version {v}"
                elif not self._look(n):
                    why = ""
                    break
                time.sleep(0.05)
            if why:
                return f"The part “{n}” {why}" if n != "app" or not why[0].isupper() else why
            self.kids[n].ok, self.kids[n].why = True, ""
        return ""

    def switch(self, digest: str, approval: Any, by: str, unattended: bool = False, ask: str = "") -> dict:
        """Start another version that both the publisher and the owner signed. A refusal changes nothing and interrupts nothing."""
        with self.guard:
            if unattended:
                why = self.rel.unattended(digest)
                if why:
                    raise Refused("approval", why)
            else:
                self.rel.allow(digest, approval)
            old, t0 = self.rel.state()["active"], time.monotonic()
            v = self.rel.info(digest)["version"]
            self.phase, self.text = "updating", f"Version {v} is being started."
            self._publish()
            self._halt()
            self._keep(digest)
            self.rel.point(digest, "update", by=by, trial=True)
            return self._finish(digest, old, "", t0, ask)

    def _finish(self, digest: str, old: str, why: str, t0: float, ask: str = "") -> dict:
        """The second half of a switch: wait for the new version, keep it or go back."""
        new_v, old_v = self.rel.info(digest)["version"], self.rel.info(old)["version"]
        self.phase = "updating"
        bad = self._bring_up(digest)
        if not bad:
            self.rel.settle()
            self.rel.tidy()
            self.phase, self.text = "running", ""
            out = {"ok": True, "returned": False, "version": new_v, "text": f"Version {new_v} runs."}
        else:
            self.phase, self.text = "returning", f"Version {new_v} did not work. Going back to {old_v}."
            self._publish()
            self._halt()
            about = load(self.rel.dir / "before" / f"{digest[:16]}.json")
            if self.schema() > self._reads(old) and about:
                self._put_back(about)  # delivery starts last, so nothing was posted since the copy
            self.rel.point(old, "returned", why=bad)
            again = self._bring_up(old)
            self.phase, self.text = ("running", "") if not again else ("trouble", again)
            out = {"ok": False, "returned": not again, "version": old_v, "code": "failed", "why": bad, "text": f"Version {new_v} did not work: {bad.rstrip('.')}. Version {old_v} runs again and nothing was lost." if not again else f"{bad} The version before does not start either: {again}"}
            self.tell("An update was taken back", out["text"])
        out |= {"id": ask, "do": "activate", "package": digest, "at": self.now(), "down_ms": round((time.monotonic() - t0) * 1000)}
        self.last = out
        self._publish()
        return out

    def way_back(self) -> dict:
        """What going back would mean, before anybody presses anything."""
        s = self.rel.state()
        p = s.get("previous")
        if not p or not (self.rel.dir / p / "about.json").exists():
            return {"ok": False, "code": "none", "text": "There is no earlier version on this computer."}
        v, have = self.rel.info(p)["version"], self.schema()
        if have > self._schema_ok(p):
            f = next((load(x) for x in sorted((self.rel.dir / "before").glob("*.json"), reverse=True) if (load(x) or {}).get("from") == p), None)
            return {"ok": False, "code": "data", "version": v, "digest": p, "copy": f, "text": f"Version {v} cannot read the data as it is now." + (" The copy from before the update can be brought back. What was done since then is then missing, and the app asks the platforms before it posts anything." if f else "")}
        return {"ok": True, "version": v, "digest": p, "text": f"Version {v} starts again. Stories, posts and waiting work stay."}

    def back(self, by: str, ask: str = "") -> dict:
        """Return to the version before. The caller has made sure that it is the owner who asks."""
        with self.guard:
            w, t0 = self.way_back(), time.monotonic()
            if not w["ok"]:
                self.last = {**w, "id": ask, "do": "back", "at": self.now()}
                return w
            self.rel.whole(w["digest"])
            cur = self.rel.state()["active"]
            self.phase, self.text = "returning", f"Going back to version {w['version']}."
            self._publish()
            self._halt()
            self._keep(w["digest"])
            self.rel.point(w["digest"], "back", by=by)
            bad = self._bring_up(w["digest"])
            if bad:
                self._halt()
                self.rel.point(cur, "returned", why=bad)
                again = self._bring_up(cur)
                self.phase, self.text = ("running", "") if not again else ("trouble", again)
                out = {"ok": False, "code": "failed", "text": f"Version {w['version']} does not start: {bad}"}
            else:
                self.phase, self.text = "running", ""
                out = {"ok": True, "version": w["version"], "text": f"Version {w['version']} runs again."}
            self.last = {**out, "id": ask, "do": "back", "at": self.now(), "down_ms": round((time.monotonic() - t0) * 1000)}
            self._publish()
            return self.last

    def back_with_copy(self, by: str) -> dict:
        """The version before together with the data from before the update. It starts read-only: the app asks the platforms first."""
        with self.guard:
            w = self.way_back()
            if w.get("code") != "data" or not w.get("copy"):
                raise Refused("format", "There is no copy to bring back.")
            self.rel.whole(w["digest"])
            self.phase, self.text = "restoring", "The copy from before the update is being brought back."
            self._publish()
            self._halt()
            self.rel.point(w["digest"], "back", by=by, copy=w["copy"]["at"])
            r = self.run("adopt", "--file", w["copy"]["file"], "--at", str(w["copy"]["at"]))
            if r.returncode:  # the data is as it was, so the version that was running can go on with it
                why = (r.stderr.strip().splitlines() or ["The copy could not be opened."])[-1]
                self.rel.point(self.rel.state()["previous"], "returned", why=why)
                bad = self._bring_up(self.rel.state()["active"])
                out = {"ok": False, "text": why}
            else:
                bad = self._bring_up(w["digest"])
                out = {"ok": not bad, "version": w["version"], "text": bad or f"Version {w['version']} runs with the data from before the update. It is read-only until the owner finishes the recovery in the app."}
            self.phase, self.text = ("running", "") if not bad else ("trouble", bad)
            self.last = {**out, "do": "back", "id": "", "at": self.now()}
            self._publish()
            return self.last

    def restore(self, folder: str, phrase: str) -> dict:
        """Bring a backup back over whatever is here now. The present data is set aside, not deleted."""
        with self.guard:
            f, card = Path(folder).expanduser(), owner_card(self.home)
            seen = load(f / "attention-backup.json")
            if not isinstance(seen, dict):
                raise Refused("format", "There is no backup in this folder.")
            if card and seen.get("install") != card["install"]:
                raise Refused("approval", "This is the backup of another installation.")
            self.phase, self.text = "restoring", "The backup is being brought back."
            self._publish()
            self._halt()
            aside, moved = self.home / "aside" / str(self.now()), []
            aside.mkdir(parents=True)
            os.chmod(self.home / "aside", 0o700)
            for p in list(self.home.iterdir()):
                if p.name not in ("gateway", "releases", "aside"):
                    os.replace(p, aside / p.name)
                    moved.append(p.name)
            r = self.run("restore", "--from", str(f), "--stdin", stdin=phrase + "\n")
            if r.returncode:
                for p in list(self.home.iterdir()):
                    if p.name not in ("gateway", "releases", "aside"):
                        shutil.rmtree(p) if p.is_dir() else p.unlink()
                for n in moved:
                    os.replace(aside / n, self.home / n)
                aside.rmdir()
            bad = self._bring_up(self.rel.state()["active"])
            why = (r.stderr.strip().splitlines() or ["The backup could not be opened."])[-1] if r.returncode else bad
            self.phase, self.text = ("running", "") if not bad else ("trouble", bad)
            self.last = {"ok": not why, "do": "restore", "id": "", "at": self.now(), "text": why or "The backup is back. Everything is read-only and publishing is stopped until the owner finishes the recovery in the app."}
            self._publish()
            return self.last

    def restart(self) -> dict:
        with self.guard:
            self.phase, self.text = "starting", ""
            self._halt()
            bad = self._bring_up(self.rel.state()["active"])
            self.phase, self.text = ("running", "") if not bad else ("trouble", bad)
            self.last = {"ok": not bad, "do": "restart", "id": "", "at": self.now(), "text": bad or "Everything was started again."}
            self._publish()
            return self.last

    def safe(self, on: bool) -> dict:
        """Start without added features, or with them again."""
        save(self.dir / "safe.json", {"on": on, "at": self.now()})
        out = self.restart()
        return {**out, "text": ("Added features are off." if on else "Added features are on again.") if out["ok"] else out["text"]}

    def run(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        """A command of the active version, with nothing running beside it."""
        return subprocess.run([self.python, "-P", "-m", "attn", "--home", str(self.home), *args], cwd=self.dir, env=self.env(), input=stdin, capture_output=True, text=True, timeout=3600)

    def _asked(self) -> None:
        """The app cannot switch anything. It leaves a request here, and the signature inside decides."""
        f = self.dir / "ask.json"
        a = load(f)
        if a is None:
            return
        f.unlink(missing_ok=True)
        aid, do = str(a.get("id", ""))[:80], a.get("do")
        try:
            if do == "activate":
                self.switch(str(a.get("package")), a.get("approval"), "the app", unattended=a.get("unattended") is True, ask=aid)
            elif do == "back":
                w = self.way_back()
                self.rel.allow(str(w.get("digest")), a.get("approval"), action="back")
                self.back("the app", ask=aid)
            elif do == "restart":
                self.restart()
                self.last["id"] = aid
            elif do == "renew" and self.renew:
                self.rel.signed(a.get("approval"), "renew", version=str(a.get("version")))
                why = self.renew(aid, str(a.get("version")))
                self.last = {"id": aid, "do": do, "ok": not why, "code": "failed" if why else "", "text": why or "The new version is being fetched.", "at": self.now()}
            elif do == "quit" and self.off:
                self.last = {"id": aid, "do": do, "ok": True, "text": "Switched off by a person.", "at": self.now()}
                self.off()
            else:
                raise Refused("format", "Unknown request.")
        except Refused as e:
            self.last = {"id": aid, "do": do, "ok": False, "code": e.code, "text": e.text, "at": self.now()}
        self._publish()


__all__ = ["Busy", "Keeper", "alive", "version"]
