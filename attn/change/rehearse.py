"""A new version works on a copy first: takes over the data, starts, answers, passes the tests of the installed version, does the
frozen cases, and gives the data back. The copy has another master key, nobody is signed in, and no permission in it is valid."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from contextlib import closing
from pathlib import Path

from ..kernel.jobs import OFF, stay
from ..kernel.vault import Vault

LIMIT = 900.0  # seconds for everything together
SLOWER, SLOWER_MS = 1.5, 150  # more than half as slow again, and noticeably so, stops an update
AGAIN = 2  # how often both versions are measured once more before one of them is called slower
LARGE = {"event", "topic_hour", "coverage_hour", "fetch", "heartbeat", "moment"}  # only counted: they grow every minute and can be made again
KEEP = "grant_ audit op op_event receipt share approval review money reservation budget consent right_ tombstone claim edition story account job proposal feature_kv".split()  # a lost row here is a loss for good
PROTECTED = ["test_kernel_core.AuthorityTests", "test_kernel_safety", "test_delivery.Working", "test_delivery.Faults", "test_delivery.StopNow", "test_delivery.Gate", "test_delivery.Recall", "test_server.Roles", "test_server.Attacks", "test_package", "test_releases"]


def copy(core, to: Path) -> dict:
    """The data as it is now, without what would let the copy act."""
    to = Path(to)
    to.mkdir(parents=True)
    os.chmod(to, 0o700)
    f, now = to / "attention.db", core.clock.now()
    with closing(sqlite3.connect(core.home / "attention.db", timeout=20)) as a, closing(sqlite3.connect(f)) as b:
        a.backup(b)
        b.execute("UPDATE session SET revoked_at=COALESCE(revoked_at,?)", (now,))
        b.execute("UPDATE grant_ SET revoked_at=COALESCE(revoked_at,?),revoke_reason=COALESCE(revoke_reason,'rehearsal')", (now,))
        b.execute("UPDATE principal SET pw_hash=NULL,pw_salt=NULL")
        b.commit()
        b.execute("VACUUM")  # nothing of the old values stays in free pages
    os.chmod(f, 0o600)
    Vault(to, core.clock)  # a new master key: sealed records and secrets of this computer cannot be opened with it
    return {"bytes": f.stat().st_size, "schema": _version(f)}


def _version(f: Path) -> int:
    with closing(sqlite3.connect(f)) as c:
        return c.execute("PRAGMA user_version").fetchone()[0]


def picture(f: Path, like: dict | None = None) -> dict[str, dict]:
    """For every table its rows and a digest over the columns it had before."""
    out = {}
    with closing(sqlite3.connect(f)) as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        for t in sorted(like or have):
            if t not in have:
                continue
            cols = like[t]["columns"] if like else [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')]
            now = {r[1] for r in c.execute(f'PRAGMA table_info("{t}")')}
            h, n = hashlib.sha256(), 0
            if t in LARGE or not set(cols) <= now:
                n = c.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
                out[t] = {"rows": n, "digest": "" if t in LARGE else "columns", "columns": cols}
                continue
            q = ",".join(f'"{x}"' for x in cols)
            for r in c.execute(f'SELECT {q} FROM "{t}" ORDER BY {q}'):
                h.update(repr(r).encode())
                n += 1
            out[t] = {"rows": n, "digest": h.hexdigest(), "columns": cols}
    return out


class Over(Exception):
    """The rehearsal is finished early: a step failed that all others need, or the time is up."""


class Rehearsal:
    def __init__(self, core, rel, digest: str, alive=lambda: True) -> None:
        self.core, self.rel, self.digest, self.alive = core, rel, digest, alive
        self.work = core.home / "work" / f"rehearsal-{digest[:12]}-{os.getpid()}"
        self.home, self.tests, self.t0 = self.work / "home", [], time.monotonic()
        self.new, self.old, self.info = rel.folder(digest), rel.folder(rel.state()["active"]), rel.info(digest)
        self.cases, self.back = {}, "code"

    # small steps --------------------------------------------------------------------------------------------------------------
    def say(self, k: str, title: str, good: bool | None, detail: str = "", ms: float | None = None, **more) -> bool:
        self.tests.append({"id": k, "title": title, "result": "note" if good is None else "pass" if good else "fail", "detail": detail[:900], **({"ms": round(ms)} if ms is not None else {}), **more})
        return good is not False

    def left(self, most: float) -> float:
        stay()
        s = LIMIT - (time.monotonic() - self.t0)
        if s < 1 or not self.alive():
            self.say("time", "It is finished in time", False, "The rehearsal took too long or was stopped.")
            raise Over
        return min(most, s)

    def env(self, program: Path, **more: str) -> dict[str, str]:
        """The version under test sees its own files and the copy, and no way to the outside."""
        dead = {k: "http://127.0.0.1:9" for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")}
        return {**keep, **dead, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PYTHONPATH": str(program), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "HOME": str(self.work), "ATTN_HOME": str(self.home), "ATTN_SAFE": "1", **more}

    def run(self, program: Path, *args: str, most: float = 120, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess:
        p = subprocess.Popen([sys.executable, *args], cwd=cwd or self.work, env=self.env(program, **env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        end = time.monotonic() + self.left(most)
        while True:
            try:
                out, err = p.communicate(timeout=1)
                return subprocess.CompletedProcess(args, p.returncode, out, err)
            except subprocess.TimeoutExpired:
                if OFF.is_set() or time.monotonic() > end or not self.alive():
                    os.killpg(p.pid, signal.SIGKILL)
                    out, err = p.communicate()
                    stay()
                    return subprocess.CompletedProcess(args, -9, out, (err or "") + "\nIt did not finish in time.")

    # the way ---------------------------------------------------------------------------------------------------------------------
    def go(self) -> dict:
        shutil.rmtree(self.work, ignore_errors=True)
        self.work.mkdir(parents=True)
        try:
            c = copy(self.core, self.home)
            self.say("copy.clean", "A copy of your data without keys, sign-ins or permissions", True, f"{c['bytes'] / 1e6:.1f} MB")
            shutil.copyfile(self.home / "attention.db", self.work / "before.db")
            before = picture(self.home / "attention.db")
            self.takes_over(before)
            self.starts()
            self.is_safe()
            self.same_work()
            self.gives_back(before)
        except Over:
            pass
        finally:
            for r, _, _ in os.walk(self.work):
                os.chmod(r, 0o700)
            shutil.rmtree(self.work, ignore_errors=True)
        ok = not any(t["result"] == "fail" for t in self.tests) and {"migrate", "records", "jobs", "starts", "pages", "protected", "cases.same", "cases.time", "way_back"} <= {t["id"] for t in self.tests}
        return {"ok": ok, "at": self.core.clock.now(), "seconds": round(time.monotonic() - self.t0, 1), "tests": self.tests, "cases": self.cases, "back": self.back, "from": self.rel.state()["active"], "package": self.digest}

    def takes_over(self, before: dict) -> None:
        db, t = self.home / "attention.db", time.monotonic()
        r = self.run(self.new, "-P", "-m", "attn", "--home", str(self.home), "status")
        ms, had, has = (time.monotonic() - t) * 1000, _version(self.work / "before.db"), _version(db)
        if not self.say("migrate", "It takes over your data", r.returncode == 0, _last(r.stderr) if r.returncode else f"The form of the data goes from {had} to {has}." if has != had else "The form of the data stays the same.", ms):
            raise Over
        after = picture(db, before)
        lost = [t for t in before if t not in after or after[t]["rows"] < before[t]["rows"] or (t in KEEP and after[t]["digest"] != before[t]["digest"])]
        other = [t for t in before if t in after and t not in lost and t not in LARGE and after[t]["digest"] != before[t]["digest"] and t not in ("meta", "job")]
        n = sum(x["rows"] for x in before.values())
        self.say("records", "Every record is still there", not lost, f"Missing or changed: {', '.join(t.rstrip('_') for t in lost)}." if lost else f"{n:,} entries in {len(before)} lists compared.")
        if other:
            self.say("records.changed", "Lists it writes differently", None, ", ".join(t.rstrip("_") for t in other))
        q = "SELECT kind,state,count(*) FROM job GROUP BY 1,2 ORDER BY 1,2"
        with closing(sqlite3.connect(self.work / "before.db")) as a, closing(sqlite3.connect(db)) as b:
            x, y = a.execute(q).fetchall(), b.execute(q).fetchall()
        self.say("jobs", "Waiting work still waits, and nothing was done twice", x == y, f"{sum(r[2] for r in x if r[1] in ('queued', 'leased', 'held'))} jobs waiting or held." if x == y else f"Before: {x}. After: {y}.")

    def starts(self) -> None:
        with closing(socket.socket()) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        log, t = open(self.work / "serve.log", "wb"), time.monotonic()
        p = subprocess.Popen([sys.executable, "-P", "-m", "attn", "--home", str(self.home), "serve", "--port", str(port), "--public", str(port)], cwd=self.work, env=self.env(self.new), stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        o = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            said, end = None, time.monotonic() + self.left(45)
            while said is None and time.monotonic() < end and p.poll() is None:
                try:
                    said = json.loads(o.open(f"http://127.0.0.1:{port}/api/session", timeout=3).read())
                except (OSError, ValueError):
                    time.sleep(0.1)
            good = bool(said) and said.get("version") == self.info["version"]
            why = f"It answers as version {said.get('version')}." if said else _last((self.work / "serve.log").read_text("utf-8", "replace")) or "It does not answer."
            if not self.say("starts", "It starts and answers", good, why, (time.monotonic() - t) * 1000):
                raise Over
            bad = []
            for n in ["", *(x.removeprefix("web/") for x in self.info["files"] if x.startswith("web/") and x.endswith((".js", ".css")))]:
                try:
                    if len(o.open(f"http://127.0.0.1:{port}/{n}", timeout=5).read()) < 20:
                        bad.append(n)
                except OSError:
                    bad.append(n or "the first page")
            self.say("pages", "Its pages are there", not bad, f"Missing: {', '.join(bad[:6])}." if bad else "Whether they look right shows only when you open them. If they do not, the page /recovery still works.")
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
            log.close()

    def is_safe(self) -> None:
        """The tests about permissions, money, Stop and posts, taken from the version in use. A new version cannot soften them."""
        o = self.work / "mixed"
        shutil.copytree(self.new, o)
        for r, _, _ in os.walk(o):
            os.chmod(r, 0o700)
        shutil.rmtree(o / "tests")
        shutil.copytree(self.old / "tests", o / "tests")
        os.chmod(o / "tests", 0o700)
        t = time.monotonic()
        r = self.run(o, "-m", "tests.run", "-j", "2", *PROTECTED, most=600, cwd=o, ATTN_HOME="")
        ms, said = (time.monotonic() - t) * 1000, _last(r.stdout) or _last(r.stderr)
        self.say("protected", "It passes the safety tests of the version you have", r.returncode == 0, said, ms)

    def same_work(self) -> None:
        """Both versions do the same frozen cases in turn. For the time the quickest try of each case counts, and what looks slower is measured again: a busy computer calms down, a slow version stays slow."""
        def cases(f: Path) -> dict:
            r = self.run(f, "-P", str(self.old / "attn/change/cases.py"), most=120, ATTN_HOME="")
            try:
                return json.loads(r.stdout)
            except ValueError:
                self.say("cases.same", "It does the same work the same way", False, _last(r.stderr) or "The cases could not be run.")
                raise Over from None
        a, b = cases(self.old), cases(self.new)
        times = lambda: {g: (sum(a[k]["ms"] for k in a if a[k]["group"] == g), sum(b[k]["ms"] for k in a if a[k]["group"] == g and k in b)) for g in {x["group"] for x in a.values()}}
        slower = lambda t: [g for g, (x, y) in t.items() if y > SLOWER * x and y - x > SLOWER_MS]
        for _ in range(AGAIN):
            if not slower(times()):
                break
            for best, f in ((a, self.old), (b, self.new)):
                for k, x in cases(f).items():
                    if k in best and not x.get("error"):
                        best[k]["ms"] = min(best[k]["ms"], x["ms"])
        changed = sorted(k for k in a if a[k]["core"] != b.get(k, {}).get("core") or not a[k]["core"])
        worded = sorted(k for k in a if k not in changed and a[k]["digest"] != b[k]["digest"])
        t = times()
        slow = slower(t)
        self.cases = {"n": len(a), "same": len(a) - len(changed) - len(worded), "changed": changed, "worded": worded, "ms": {g: [round(x, 1), round(y, 1)] for g, (x, y) in sorted(t.items())}, "limit": SLOWER}
        why = "; ".join(f"{k}: {b[k]['error']}" if b.get(k, {}).get("error") else k for k in changed[:6])
        self.say("cases.same", "It does the same work the same way", not changed, f"Other facts, numbers or decisions in {len(changed)} of {len(a)} cases: {why}." if changed else f"{len(a)} cases, no other number, fact or decision.")
        if worded:
            self.say("cases.worded", "It says some things differently", None, f"{len(worded)} of {len(a)} cases: {', '.join(worded[:8])}. Read them before you approve.")
        x, y = (sum(v[i] for v in t.values()) for i in (0, 1))
        self.say("cases.time", "It is not much slower", not slow, (f"Slower: {', '.join(slow)}. " if slow else "") + f"{x:.0f} ms before, {y:.0f} ms now for all cases. The limit is {SLOWER:g} times.", y)

    def gives_back(self, before: dict) -> None:
        """The way back is walked, not assumed: the version in use opens the data the new one leaves, or the copy from before."""
        db, had, has = self.home / "attention.db", _version(self.work / "before.db"), _version(self.home / "attention.db")
        undo = {m["n"]: m["undo"] for m in self.info["migrations"]}
        code = all(undo.get(n) == "code" for n in range(had + 1, has + 1))
        self.back = "code" if code else "backup"
        if not code:
            for x in ("-wal", "-shm"):
                Path(str(db) + x).unlink(missing_ok=True)
            shutil.copyfile(self.work / "before.db", db)
        r = self.run(self.old, "-P", "-m", "attn", "--home", str(self.home), "status", ATTN_SCHEMA_OK=str(has if code else had))
        after = picture(db, before) if r.returncode == 0 else {}
        lost = [t for t in before if t not in after or (t in KEEP and after[t]["digest"] != before[t]["digest"])]
        self.say("way_back", "The way back works", r.returncode == 0 and not lost, _last(r.stderr) if r.returncode else f"Changed on the way back: {', '.join(lost)}." if lost else
                 "The version you have opens the data as it is afterwards. Nothing done in between would be lost." if code else "The version you have opens only the copy from before. What is done after the update would be missing, so going back asks you first.", back=self.back)


def _last(s: str) -> str:
    x = [y.strip() for y in (s or "").strip().splitlines() if y.strip()]
    return x[-1][:400] if x else ""


def rehearse(core, rel, digest: str, alive=lambda: True) -> dict:
    return Rehearsal(core, rel, digest, alive).go()
