"""What is proven about this app, and what is not.

`checks/scope.json` is the frozen list: 27 checks, each split into parts, each part with the proof it needs. Proof is a fact with a name: a group of
tests that ran, something read from real work (`proof_live`), or a note about what people managed. A fact counts for exactly one app: it is bound to
the program, its parts, the speech models, the terms, the tests and the computer, it is sealed with a key of this installation, and it grows old.
Whatever is missing, changed, borrowed or old is no proof, and the question is open again. Nothing here gives a permission."""
from __future__ import annotations

import ast
import functools
import hashlib
import hmac
import html
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import parts
from .kernel import audit, events
from .kernel.clock import DAY, iso, new_id
from .kernel.db import J
from .kernel.errors import Invalid, Permanent, Wait
from .kernel.files import turn
from .kernel.jobs import OFF, stay
from .proof_live import READ

ROOT = Path(__file__).resolve().parents[1]
FILE, EVIDENCE = ROOT / "checks" / "scope.json", ROOT / "checks" / "evidence.json"
PARTS = ("attn", "web", "assets", "docs", "checks", "tests", "gateway", "packaging", "tools")  # what decides how the app behaves; its number alone does not
ABOUT = ("checks/evidence.json", "docs/PLAN.md")  # written after the proof is there, so they cannot be part of what it is about
AS = {"live": "Seen in real work", "controlled": "Tried in a closed room", "simulated": "Tried with a stand-in or a faster clock", "people": "Seen by people", "independent": "Checked by somebody else"}
WORST = ("fail", "blocked", "untested", "pass")
CHANGED = {"release": "The app has changed since.", "configuration": "The program parts have changed since.", "model": "The speech parts have changed since.", "policy": "The list of terms has changed since.",
           "inputs": "The tests have changed since.", "environment": "This is another computer or system than the one it was done on."}
LIMIT, KEEP, LAST = 900, 6, 95  # seconds for one group, how many results of one name are kept, and the last place in the queue: clips go first


# the list -------------------------------------------------------------------------------------------------------------------------
@functools.lru_cache(maxsize=4)
def _scope(f: Path) -> dict:
    b = f.read_bytes()
    return {**json.loads(b), "sha256": hashlib.sha256(b).hexdigest()}


def scope() -> dict:
    return _scope(FILE)


def measure(root: Path) -> str:
    """One fingerprint of a program folder. Its version number, the maker's proof and the plan with the checkpoint are left out: they say something about it and are not it."""
    h = hashlib.sha256()
    for part in PARTS:
        for f in sorted((root / part).rglob("*")):
            n = f.relative_to(root).as_posix()
            if f.is_file() and n not in ABOUT and not n.endswith((".pyc", ".times.json", ".DS_Store")) and "__pycache__" not in f.parts:
                h.update(n.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


@functools.lru_cache(maxsize=1)
def program() -> str:
    return measure(ROOT)


@functools.lru_cache(maxsize=1)
def tried() -> dict[str, list[str]]:
    """What each group of tests tries, in words. The names of the tests are whole sentences."""
    out = {}
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        for c in ast.parse(f.read_text("utf-8")).body:
            if isinstance(c, ast.ClassDef):
                m = [x.name[5:].replace("_", " ") for x in c.body if isinstance(x, ast.FunctionDef) and x.name.startswith("test_")]
                m = m or next((out[k] for b in c.bases if isinstance(b, ast.Name) and (k := f"{f.stem}.{b.id}") in out), [])  # the same tests once more, in the dark for example
                if m:
                    out[f"{f.stem}.{c.name}"] = m
    return out


@functools.lru_cache(maxsize=8)
def _tools(path: str, python: str) -> str:
    h = hashlib.sha256(python.encode())
    for f in sorted((ROOT / "packaging").glob("requirements-*.txt")):
        h.update(f.read_bytes())
    try:
        h.update(subprocess.run(["ffmpeg", "-hide_banner", "-version"], capture_output=True, timeout=20).stdout.split(b"\n")[0])
    except (OSError, subprocess.SubprocessError):
        h.update(b"no video tool")
    return h.hexdigest()


@functools.lru_cache(maxsize=1)
def _inputs() -> str:
    h = hashlib.sha256(FILE.read_bytes())
    for f in sorted((ROOT / "tests").rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and not f.name.startswith("."):
            h.update(f.name.encode() + b"\0" + f.read_bytes())
    return h.hexdigest()


def binding(core) -> dict[str, str]:
    """What a fact belongs to. If one of these is another one, the fact says nothing any more."""
    lst = parts._list()
    here = [n for n in parts.ORDER if n not in parts.lacks(*parts.ORDER, at=Path(os.environ.get("ATTN_MODELS") or ROOT / "models"))]
    return {"release": program(), "configuration": _tools(os.environ.get("PATH", ""), sys.version), "model": hashlib.sha256(J({n: lst[n]["sha256"] for n in here}).encode()).hexdigest(),
            "policy": hashlib.sha256((ROOT / "attn/data/policy.json").read_bytes()).hexdigest(), "inputs": _inputs(),
            "environment": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}, {os.cpu_count()} cores"}


def main_version() -> str:
    """What people tried belongs to one main version: small repairs do not make them come again."""
    return "app " + ".".join((ROOT / "VERSION").read_text().strip().split(".")[:2])


# facts ----------------------------------------------------------------------------------------------------------------------------
def _key(core) -> bytes:
    v = core.vault
    if not v.has_secret("install", "proof-key"):
        with turn(core.home / ".proof"):
            if not v.has_secret("install", "proof-key"):
                v.put_secret("install", "proof-key", os.urandom(32).hex())
    return bytes.fromhex(v.get_secret("install", "proof-key"))


def _seal(key: bytes, r) -> str:
    return hmac.new(key, J([r[k] for k in ("id", "check_id", "part", "mode", "result", "at", "expires_at", "binding", "detail")]).encode(), hashlib.sha256).hexdigest()


def put(core, c, name: str, result: str, detail: dict, mode: str = "controlled", bind: dict | None = None, days: int = 0) -> str:
    """Write one fact down, sealed. The table keeps the last ones, so that an earlier failure is not forgotten."""
    now = core.clock.now()
    kind, _, _ = name.partition(":") if ":" in name else ("test", "", "")
    r = {"id": new_id("pf"), "check_id": kind, "part": name, "mode": mode, "result": result, "at": now, "expires_at": now + (days or scope()["days"]["here"]) * DAY,
         "binding": J(bind or binding(core)), "detail": J(detail)}
    c.execute("INSERT INTO proof(id,check_id,part,mode,result,at,expires_at,binding,detail,sha256) VALUES(?,?,?,?,?,?,?,?,?,?)", (*r.values(), _seal(_key(core), r)))
    if kind == "test":
        c.execute("DELETE FROM proof WHERE part=? AND rowid NOT IN(SELECT rowid FROM proof WHERE part=? ORDER BY at DESC,rowid DESC LIMIT ?)", (name, name, KEEP))
    return r["id"]


def _maker() -> dict[str, list[dict]]:
    """What the maker found out about exactly this program, on which computers. For any other program it counts nothing."""
    try:
        e = json.loads(EVIDENCE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[dict]] = {}
    if e.get("program") == program():
        for f in e.get("facts", []):
            out.setdefault(f["name"], []).append(f)
    return out


class _Look:
    """Everything one answer needs, read once."""

    def __init__(self, core, ws: str) -> None:
        self.core, self.ws, self.now, self.s = core, ws, core.clock.now(), scope()
        self.bind, self.maker, self.rows, self.live = binding(core), _maker(), {}, {}
        rows = core.store.all("SELECT * FROM proof ORDER BY at DESC,rowid DESC")
        key = _key(core) if rows else b""
        for r in rows:
            r = dict(r)
            why = "Its seal does not fit: it was changed afterwards, or it comes from another installation." if not hmac.compare_digest(_seal(key, r), r["sha256"]) else ""
            self.rows.setdefault(r["part"], []).append({**r, "binding": json.loads(r["binding"]), "detail": json.loads(r["detail"]), "why": why})

    def maker_only(self, n: str) -> bool:
        return any(n.startswith(x) for x in self.s["maker"]["tests"])

    def stale(self, r: dict) -> str:
        if r["why"]:
            return r["why"]
        if r["expires_at"] <= self.now:
            return "It is too old."
        return next((CHANGED[k] for k in CHANGED if r["binding"].get(k) != self.bind[k]), "")

    def test(self, n: str) -> list[dict]:
        rows, w = self.rows.get(n, []), tried().get(n, [])
        about = {"name": n, "tried": w}
        fact = lambda r, by, **k: {**about, "result": r["result"], "at": r["at"], "by": by, **k}
        good = next((r for r in rows if not self.stale(r)), None)
        if good and good is rows[0]:
            d = good["detail"]
            return [fact(good, "here", until=good["expires_at"], s=d.get("s"), tests=d.get("tests"), tries=d.get("tries", 1), say=d.get("say", ""), where="This computer", log=bool(d.get("out")))]
        got = [f for f in self.maker.get(n, []) if f["at"] + self.s["days"]["maker"] * DAY > self.now]
        for result in ("fail", "pass", "untested"):  # one computer on which it fails is enough; one that lacks something says nothing
            if like := sorted((f for f in got if f["result"] == result), key=lambda f: f["where"]):
                f = like[0]
                return [fact({**f, "at": max(x["at"] for x in like)}, f.get("by", "maker"), until=min(x["at"] for x in like) + self.s["days"]["maker"] * DAY, s=max(x.get("s") or 0 for x in like), tests=f.get("tests"), tries=1,
                             say=f.get("say", ""), where="; ".join(x["where"] for x in like), log=False)]
        why = f"Passed before, but: {self.stale(rows[0])}" if rows and rows[0]["result"] == "pass" else self.stale(rows[0]) if rows else ""
        if n.startswith("run:"):
            return [{**about, "result": "untested", "at": None, "by": "", "say": why or "This longer run has not been done with this version.", "next": None}]
        if self.maker_only(n):
            return [{**about, "result": "untested", "at": None, "by": "", "say": why or f"Not checked by the maker for exactly this program. {self.s['maker']['why']}", "next": None}]
        return [{**about, "result": "untested", "at": rows[0]["at"] if rows else None, "by": "", "say": why or "It has not run yet.", "next": {"label": "Run checks", "do": "proof.run"}}]

    def read(self, n: str) -> list[dict]:
        if n not in self.live:
            self.live[n] = READ[n[5:]](self.core, self.ws, self.now)
        r = self.live[n]
        return [{"name": n, "result": r["result"], "at": r["at"], "by": "here", "where": "Your real work", "say": r["say"], "next": r["next"]}]

    def people(self, n: str, of: list[int], ref: str) -> list[dict]:
        """Add up what people managed in this main version. Fewer than asked for is no result yet."""
        rows = [r for r in self.rows.get(n, []) if not r["why"] and r["expires_at"] > self.now and r["binding"].get("release") == main_version()]
        t, m = sum(r["detail"]["tried"] for r in rows), sum(r["detail"]["managed"] for r in rows)
        result = "untested" if t < of[0] else "pass" if m * of[0] >= t * of[1] else "fail"
        say = f"{m} of {t} managed it; {of[1]} of {of[0]} are asked for." if t >= of[0] else f"{t} of {of[0]} {'person has' if of[0] == 1 else 'people have'} tried it so far."
        return [{"name": n, "result": result, "at": rows[0]["at"] if rows else None, "until": min((r["expires_at"] for r in rows), default=None), "by": "person", "where": "People", "say": say,
                 "notes": [{"at": r["at"], **{k: r["detail"][k] for k in ("tried", "managed", "who", "text")}} for r in rows], "next": {"label": "Write down a result", "do": "proof.note", "ref": ref}}]

    def part(self, cid: str, p: dict) -> dict:
        facts: list[dict] = []
        for n in p["need"]:
            facts += self.people(n, p["of"], f"{cid}.{p['id']}") if n.startswith("people:") else self.read(n) if n.startswith("read:") else self.test(n)
        if p["as"] == "independent":  # whoever builds does not judge
            facts = [f if f["by"] == "independent" or f["result"] == "untested" else {**f, "result": "untested", "say": "The maker did this. Only the work of somebody else counts here.", "next": None} for f in facts]
        if p.get("open"):
            result, first = "untested", {"say": p["open"], "next": None}
        else:
            result = min((f["result"] for f in facts), key=WORST.index)
            first = next(f for f in facts if f["result"] == result)
        bad = [f for f in facts if f["result"] == result and f.get("say")]
        n = sum(f["result"] != "pass" for f in facts)
        say = first["say"] if len(facts) < 2 or result == "pass" else f"{n} of {len(facts)} proofs are missing. {bad[0]['say']}" if result == "untested" and bad else bad[0]["say"] if bad else ""
        if result == "fail" and not say:
            say = "It failed on " + ("this computer." if first["by"] == "here" else f"{first['where']}.")
        ends = [f["until"] for f in facts if f.get("until")]
        return {"id": p["id"], "what": p["what"], "as": p["as"], "result": result, "built": not p.get("open"), "say": say, "at": max((f["at"] for f in facts if f["at"]), default=None),
                "until": min(ends) if ends and result == "pass" else None, "misses": sum(r["result"] == "fail" and not r["why"] for x in p["need"] for r in self.rows.get(x, [])[1:]),
                "next": None if result == "pass" else first.get("next"), "facts": facts}


def judge(core, ws: str) -> dict:
    """The whole answer for the page. It only reads."""
    k = _Look(core, ws)
    checks = []
    for x in k.s["checks"]:
        ps = [k.part(x["id"], p) for p in x["parts"]]
        built = sum(p["built"] for p in ps)
        checks.append({"id": x["id"], "group": x["group"], "title": x["title"], "ask": x["ask"], "result": min((p["result"] for p in ps), key=WORST.index), "built": "built" if built == len(ps) else "partly" if built else "not",
                       "done": sum(p["result"] == "pass" for p in ps), "of": len(ps), "parts": ps})
    state, gates = {x["id"]: x["result"] for x in checks}, []
    known = {g["key"]: g for g in k.s["gates"]}

    def needs(g: dict) -> list[str]:
        return [x for a in g.get("also", []) for x in needs(known[a])] + g["needs"]
    loud = core.store.val("SELECT count(*) FROM incident WHERE workspace_id=? AND state<>'resolved' AND severity='critical'", ws)
    for g in k.s["gates"]:
        need = list(dict.fromkeys(needs(g)))
        miss, why = [x for x in need if state[x] != "pass"], ""
        if g["key"] == "unattended" and loud:
            why = "A critical problem is open."
        gates.append({"key": g["key"], "title": g["title"], "say": g["say"], "go": not miss and not why, "missing": miss, "of": len(need), "why": why})
    left = core.store.all("SELECT payload,state FROM job WHERE kind='proof.run' AND state IN('queued','leased')")
    run = None
    if left:
        last = json.loads(left[0]["payload"])
        now = next((json.loads(r["payload"])["name"] for r in left if r["state"] == "leased"), "")
        run = {"left": len(left), "of": last.get("of", len(left)), "name": now, "tried": tried().get(now, [])}
    names, todo = _here(k.s), _open(k)
    return {"now": k.now, "version": (ROOT / "VERSION").read_text().strip(), "program": program()[:12], "frozen_at": k.s["frozen_at"], "revision": k.s["revision"], "sum": {w: sum(x["result"] == w for x in checks) for w in ("pass", "fail", "blocked", "untested")},
            "gates": gates, "checks": checks, "run": run, "can": {"all": len(names), "open": len(todo), "seconds": _seconds(k, names), "seconds_open": _seconds(k, todo)}, "as": AS, "changes": k.s["changes"]}


# running --------------------------------------------------------------------------------------------------------------------------
def _here(s: dict) -> list[str]:
    """The groups of tests that can run on this computer, in the order of the list."""
    return list(dict.fromkeys(n for x in s["checks"] for p in x["parts"] for n in p["need"] if n.startswith("test_") and not any(n.startswith(m) for m in s["maker"]["tests"])))


def _open(k: _Look) -> list[str]:
    return [n for n in _here(k.s) if not ((r := k.rows.get(n)) and r[0]["result"] == "pass" and not k.stale(r[0]))]


def _seconds(k: _Look, names: list[str]) -> int:
    """About how long they take, from the last time here or at the maker's."""
    t = 0.0
    for n in names:
        r, m = k.rows.get(n), k.maker.get(n)
        t += (r[0]["detail"].get("s") if r else None) or (m[0].get("s") if m else None) or 5
    return round(t)


def start(core, c, ws: str, actor: str, which: str = "open") -> dict:
    """Put them in line behind everything else. What waits already is not put there twice."""
    names = _open(_Look(core, ws)) if which == "open" else _here(scope())
    busy = {json.loads(r["payload"])["name"] for r in c.execute("SELECT payload FROM job WHERE kind='proof.run' AND state IN('queued','leased')")}
    names = [n for n in names if n not in busy]
    run = new_id("run")
    for n in names:
        core.jobs.enqueue(c, ws, "proof.run", f"proof:{n}:{run}", {"name": n, "of": len(names) + len(busy)}, priority=LAST, max_retries=1)
    if names:
        audit.append(c, core.clock.now(), ws, actor, "proof.run", run, {"groups": len(names)})
    return {"jobs": len(names), "run": run}


def stop(core, c, ws: str, actor: str) -> int:
    ids = [(r[0], r[1]) for r in c.execute("SELECT id,workspace_id FROM job WHERE kind='proof.run' AND state IN('queued','leased','held')")]
    n = sum(core.jobs.cancel(c, w, i, "Stopped by a person.") for i, w in ids)
    if n:
        audit.append(c, core.clock.now(), ws, actor, "proof.stop", "", {"groups": n})
    return n


def command(name: str) -> list[str]:
    return [sys.executable, "-m", "unittest", f"tests.{name}"]


def _env(work: Path) -> dict[str, str]:
    """Its own empty folder, no way to the outside, and nothing that this app knows."""
    dead = {k: "http://127.0.0.1:9" for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "ATTN_MODELS", "ATTN_MEDIA_PYTHON", "ATTN_RENDER_WORKERS", "LD_LIBRARY_PATH", "SSL_CERT_FILE")}
    return {**keep, **dead, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "HOME": str(work), "TMPDIR": str(work), "ATTN_HOME": str(work / "home"), "PYTHONPATH": str(ROOT),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "ATTN_MEDIA_CACHE": str(work / "cache")}


def _once(core, name: str, work: Path, alive) -> dict:
    """Run one group in a program of its own. It gives way at once when a clip waits or the app is switched off."""
    t = time.monotonic()
    p = subprocess.Popen(command(name), cwd=ROOT, env=_env(work), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    while True:
        try:
            out = p.communicate(timeout=0.5)[0].decode("utf-8", "replace")
            break
        except subprocess.TimeoutExpired:
            late = time.monotonic() - t > LIMIT
            if late or OFF.is_set() or not alive():
                os.killpg(p.pid, signal.SIGKILL)
                out = p.communicate()[0].decode("utf-8", "replace")
                stay()
                if late:
                    return {"result": "fail", "tests": 0, "skipped": 0, "s": round(time.monotonic() - t, 1), "out": out[-6000:], "say": f"It was not finished after {LIMIT // 60} minutes."}
                raise Wait("Something more urgent goes first.", "proof:later", seconds=1) from None
    n, k = re.search(r"Ran (\d+) tests?", out), re.search(r"skipped=(\d+)", out)
    tests, skipped = int(n[1]) if n else 0, int(k[1]) if k else 0
    ok = p.returncode == 0 and tests > 0
    say = "It tried nothing, and that is no proof." if not tests else "This computer lacks what these tests need." if skipped == tests else ""
    return {"result": "untested" if ok and skipped == tests else "pass" if ok else "fail", "tests": tests, "skipped": skipped, "s": round(time.monotonic() - t, 1), "out": out[-6000:], "say": say}


def run(core, job) -> dict:
    from .work import LANES
    name = job["payload"]["name"]
    if name not in _here(scope()):
        raise Permanent("This is not one of the checks that can run here.", "proof:unknown")
    mine = ",".join(f"'{k}'" for k in LANES["media"] if k != "proof.run")

    def alive() -> bool:
        r = core.store.one("SELECT state,fence FROM job WHERE id=?", job["id"])
        if r is None or r["state"] != "leased" or r["fence"] != job["fence"]:
            return False
        return not core.store.val(f"SELECT 1 FROM job WHERE state='queued' AND kind IN({mine}) AND priority<? AND not_before<=? LIMIT 1", job["priority"], core.clock.now())
    work = core.home / "work" / new_id("proof")
    work.mkdir(parents=True)  # housekeeping removes the folder around it when it is empty
    try:
        r, tries = _once(core, name, work, alive), 1
        if r["result"] == "fail":  # a busy moment of the computer is no fault of the app; both tries are written down
            again = _once(core, name, work, alive)
            tries = 2
            again["out"] = f"The first try:\n{r['out'][-2800:]}\n\nThe second try:\n{again['out'][-2800:]}"
            r = {**again, "say": again["say"] or ("The first try failed, the second one passed." if again["result"] == "pass" else "It failed twice.")}
    finally:
        for d, _, _ in os.walk(work):
            os.chmod(d, 0o700)
        shutil.rmtree(work, ignore_errors=True)
    with core.store.tx() as c:
        put(core, c, name, r.pop("result"), {**r, "tries": tries}, mode="controlled")
        events.emit(c, core.clock.now(), None, "proof", name, {})
    return {"tests": r["tests"]}


def log(core, name: str) -> str:
    r = core.store.one("SELECT detail FROM proof WHERE part=? ORDER BY at DESC,rowid DESC LIMIT 1", name)
    return _plain(core)(json.loads(r["detail"]).get("out") or "") if r else ""


# people ---------------------------------------------------------------------------------------------------------------------------
def _of(ref: str) -> tuple[str, dict]:
    a, _, b = ref.partition(".")
    for x in scope()["checks"]:
        for p in x["parts"]:
            if (x["id"], p["id"]) == (a, b) and p.get("of"):
                return next(n for n in p["need"] if n.startswith("people:")), p
    raise Invalid("This part is not decided by what people manage.", field="ref")


def note(core, actor: str, ref: str, tried_: int, managed: int, who: str, text: str) -> str:
    """What people managed, written down by somebody who was there."""
    name, p = _of(ref)
    if not 1 <= tried_ <= 100 or not 0 <= managed <= tried_:
        raise Invalid("Write how many people tried it, and how many of them managed it.", field="managed")
    if not who.strip():
        raise Invalid("Write who was there and saw it.", field="who")
    with core.store.tx() as c:
        i = put(core, c, name, "pass", {"tried": tried_, "managed": managed, "who": who.strip()[:80], "text": text.strip()[:600], "by": actor}, mode="people", bind={"release": main_version()}, days=scope()["days"]["people"])
        audit.append(c, core.clock.now(), None, actor, "proof.note", ref, {"tried": tried_, "managed": managed})
        events.emit(c, core.clock.now(), None, "proof", ref, {})
    return i


# giving it away -------------------------------------------------------------------------------------------------------------------
HIDE = {"title", "description", "text", "name", "label", "login", "who", "note", "creator", "credit", "url", "link", "address", "by", "actor", "resolved_by", "headline", "subject", "tags", "script", "handle"}


def _plain(core):
    """Takes out who and where: names, addresses, numbers of phones, folders and everything that looks like a key."""
    names = {n.strip() for r in core.store.all("SELECT name,login FROM principal") for n in (r["name"], r["login"]) if n and len(n.strip()) > 1}
    names |= {r["name"] for r in core.store.all("SELECT name FROM workspace") if len(r["name"]) > 1}
    for r in core.store.all("SELECT detail FROM proof WHERE check_id='people'"):
        names.add(json.loads(r["detail"]).get("who", ""))
    who = re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in sorted(names - {""}, key=len, reverse=True)) or r"(?!)")
    rules = ((re.compile(re.escape(str(core.home))), "<data>"), (re.compile(re.escape(str(Path.home()))), "<home>"), (re.compile(r"https?://[^\s\"'<>]+"), "<address>"), (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<e-mail>"),
             (re.compile(r"\+\d[\d ()-]{7,}\d"), "<phone>"), (re.compile(r"\b(?=[A-Za-z0-9_-]*[0-9])(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{40,}\b"), "<long value>"), (who, "<name>"))

    def text(s: str) -> str:
        for a, b in rules:
            s = a.sub(b, s)
        return s
    return text


def _clean(v, text, keep: tuple = ()):
    if isinstance(v, dict):
        return {k: _clean(x, text, keep) for k, x in v.items() if k not in HIDE or k in keep}
    if isinstance(v, (list, tuple)):
        return [_clean(x, text, keep) for x in v]
    return text(v) if isinstance(v, str) and not re.fullmatch(r"[0-9a-f]{64}", v) else v


def genuine(lst: dict) -> bool:
    """Whether the list of files was signed by the key that it names."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(lst["key"])).verify(bytes.fromhex(lst["signature"]), J({k: v for k, v in lst.items() if k != "signature"}).encode())
        return True
    except (InvalidSignature, KeyError, ValueError):
        return False


def _html(d: dict, about: dict) -> str:
    e, mark = html.escape, {"pass": "Passed", "fail": "Failed", "blocked": "Blocked", "untested": "Not tested"}
    day = lambda ms: iso(ms)[:16].replace("T", " ") + " UTC" if ms else ""
    out = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Checks</title><style>body{{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#12303a}}"
           "table{border-collapse:collapse;width:100%}td,th{border-top:1px solid #9db3b8;padding:.4rem .6rem .4rem 0;text-align:left;vertical-align:top}.pass{color:#1b6a3a}.fail{color:#a3202b}.blocked,.untested{color:#7a4b00}h2{margin-top:2.2rem}</style>",
           f"<h1>What is proven, and what is not</h1><p>Version {e(d['version'])}, program {e(d['program'])}, {e(about['environment'])}. Made {day(d['now'])}. The list was frozen on {e(d['frozen_at'])} (revision {d['revision']}).</p>"
           f"<p>{d['sum']['pass']} of {len(d['checks'])} checks passed, {d['sum']['fail']} failed, {d['sum']['blocked']} are blocked, {d['sum']['untested']} are not tested.</p><h2>What it may be used for</h2><table>"]
    out += [f"<tr><th>{e(g['title'])}<td class={'pass' if g['go'] else 'untested'}>{'Go' if g['go'] else 'Hold'}<td>{e(g['why'] or ('Missing: ' + ', '.join(g['missing']) if g['missing'] else 'Everything it needs is proven. This gives no permission.'))}" for g in d["gates"]]
    out.append("</table>")
    for c in d["checks"]:
        out.append(f"<h2>{c['id']} {e(c['title'])}: <span class={c['result']}>{mark[c['result']]}</span></h2><p>{e(c['ask'])}</p><table>")
        for p in c["parts"]:
            facts = "".join(f"<li>{e(f['name'])}: {mark[f['result']]}{', ' + str(f['tests']) + ' tests' if f.get('tests') else ''}{', ' + e(f.get('where', '')) if f.get('where') else ''}{', ' + day(f['at']) if f['at'] else ''}" for f in p["facts"])
            out.append(f"<tr><td>{e(p['what'])}<br><small>{e(AS[p['as']])}{'' if p['built'] else '. Not built yet'}</small><td class={p['result']}>{mark[p['result']]}<td>{e(p['say'])}<details><summary>Proof</summary><ul>{facts}</ul></details>")
        out.append("</table>")
    return "".join(out) + "</html>"


def export(core, ws: str, actor: str) -> Path:
    """Everything a stranger needs to judge for himself, without a name, an address or a key in it."""
    d, text, now, c = judge(core, ws), _plain(core), core.clock.now(), core.store
    bind = binding(core)
    keep = ("title", "name", "label", "by", "text")  # words of the list itself, not of people
    seen = _clean({**d, "binding": bind, "made_at": now}, text, keep)
    for x in seen["checks"]:
        for p in x["parts"]:
            for f in p["facts"]:
                f.pop("notes", None)
    since = now - 28 * DAY
    rows = lambda q, *a: _clean([{k: json.loads(v) if k in ("body", "detail", "next_action", "account") and isinstance(v, str) and v[:1] in "[{" else v for k, v in dict(r).items()} for r in c.all(q, *a)], text)
    ops = rows("SELECT o.id,o.kind,o.state,o.edition_id,o.digest,o.visibility,o.publish_at,o.provider_ref,o.dispatched_at,o.confirmed_at,a.platform,a.environment,a.adapter FROM op o JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND o.updated_at>? ORDER BY o.created_at DESC LIMIT 2000", ws, since)
    files = {
        "proof.json": seen, "scope.json": {k: v for k, v in scope().items() if k != "sha256"}, "receipts.json": {"deliveries": ops, "receipts": rows("SELECT id,op_id,at,kind,environment,body,sha256 FROM receipt WHERE workspace_id=? AND at>? ORDER BY at DESC LIMIT 2000", ws, since)},
        "costs.json": {"entries": rows("SELECT kind,micro,currency,ref_kind,event_at,arrived_at,mode FROM money WHERE workspace_id=? AND event_at>? ORDER BY event_at DESC LIMIT 5000", ws, since), "kept aside": rows("SELECT r.purpose,r.max_micro,r.actual_micro,r.state,r.updated_at FROM reservation r JOIN budget b ON b.id=r.budget_id WHERE b.workspace_id=? AND r.updated_at>? LIMIT 5000", ws, since)},
        "hours.json": rows("SELECT s.kind,t.slot_at,t.state,t.start_kind,t.started_at,t.finished_at,t.clock FROM slot t JOIN schedule s ON s.id=t.schedule_id WHERE s.workspace_id=? AND t.slot_at>? ORDER BY t.slot_at DESC LIMIT 3000", ws, since),
        "open risks.json": {"incidents": rows("SELECT cause_key,title,severity,state,owner,detected_at,updated_at,detail FROM incident WHERE workspace_id=? AND state<>'resolved'", ws), "not proven": [{"check": f"{x['id']}.{p['id']}", "what": p["what"], "result": p["result"], "why": text(p["say"])} for x in d["checks"] for p in x["parts"] if p["result"] != "pass"]},
        "traces.json": rows("SELECT e.id,e.story_id,e.trace_id,e.lang,e.revision,e.state,e.digest,e.duration_ms,e.render_ms,e.created_at,e.updated_at FROM edition e WHERE e.workspace_id=? AND e.created_at>? ORDER BY e.created_at DESC LIMIT 1000", ws, since),
        "recording.json": rows("SELECT seq,at,topic,ref FROM event WHERE (workspace_id=? OR workspace_id IS NULL) ORDER BY seq DESC LIMIT 5000", ws)}
    body = {n: json.dumps(v, ensure_ascii=False, indent=1).encode() for n, v in files.items()}
    body["checks.html"] = _html(seen | {"checks": seen["checks"]}, bind).encode()
    body["READ ME.txt"] = (f"What is proven about version {d['version']}, and what is not.\n\nOpen checks.html in a browser. The other files hold the same and more for a program:\n"
                           "proof.json: every check with what was expected, what was found, where, when and for how long it counts\nscope.json: the frozen list of checks\noutput/: what the tests wrote\n"
                           "receipts.json, costs.json, hours.json, traces.json: the last 28 days\nrecording.json: the last events, as every open page saw them\nopen risks.json: open problems and everything that is not proven\nlist.json: a fingerprint of every file, signed by this installation\n\n"
                           "Names of people, addresses, titles of films and texts were left out. A signature shows that nothing was changed since; it does not show that this installation is honest. To check for yourself, run “python -m checks” with the program itself.\n").encode()
    for n in sorted({f["name"] for x in d["checks"] for p in x["parts"] for f in p["facts"] if f.get("log")}):
        body[f"output/{n}.txt"] = text(log(core, n)).encode()
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from .change.features import Features
    key = Features(core).key()
    lst = {"schema": "attn.proof.v1", "made_at": now, "version": d["version"], "program": bind["release"], "files": {n: hashlib.sha256(b).hexdigest() for n, b in sorted(body.items())}, "key": key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()}
    body["list.json"] = json.dumps({**lst, "signature": key.sign(J(lst).encode()).hex()}, indent=1).encode()
    f = core.home / "work" / f"proof-{new_id('x')}.zip"
    f.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(f, "x", zipfile.ZIP_DEFLATED) as z:
        for n, b in sorted(body.items()):
            z.writestr(n, b)
    with core.store.tx() as t:
        audit.append(t, now, ws, actor, "proof.export", bind["release"][:12], {"files": len(body)})
    return f


