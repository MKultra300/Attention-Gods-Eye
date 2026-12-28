"""The protected checks. They run here, not at the builder, on exactly the files that would be signed, and the builder cannot change them.

Every check says what it looked at. A group that had nothing to look at fails: silence is not a pass."""
from __future__ import annotations

import ast
import copy
import re
import time
from html.parser import HTMLParser
from pathlib import Path

from . import box, bundle, sample
from .host import Sample
from .pretend import NEEDS, follow, work

LIBRARY = {"__future__", "abc", "base64", "bisect", "calendar", "collections", "copy", "csv", "dataclasses", "datetime", "decimal", "difflib", "enum", "fractions", "functools", "hashlib", "heapq", "html", "io", "itertools", "json", "math", "operator", "random", "re", "statistics",
           "string", "struct", "textwrap", "time", "typing", "unicodedata", "zlib", "zoneinfo", "sys", "os", "pathlib"}
TWICE = 40  # so many steps are broken off and repeated; more of them would prove the same again
LIMIT = 240.0  # seconds for all checks of one result together, so that other work of the same worker still starts in time
AHEAD = re.compile(r"preconnect|dns-prefetch|RTCPeerConnection|WebTransport", re.I)  # ways a page can reach out that a frame's rules do not cover in every browser
OUTSIDE = re.compile(r"""(?:https?:|wss?:|ftp:)?//(?!www\.w3\.org/)[A-Za-z0-9.-]+\.[A-Za-z]{2,}""")


def result(id: str, ok: bool | None, title: str, detail: str = "") -> dict:
    return {"id": id, "group": id.split(".")[0], "result": "pass" if ok else "note" if ok is None else "fail", "title": title, "detail": detail[:600]}


class _Panel(HTMLParser):
    """What a keyboard or a screen reader would miss, as far as reading the page can tell."""
    ACTIVE = {"button", "a", "input", "select", "textarea", "summary", "label", "option"}

    def __init__(self, text: str) -> None:
        super().__init__()
        self.bad, self.labels, self.fields, self.open, self.heads, self.n, self.code = [], set(), [], [], 0, 0, []
        self.feed(text)
        self.close()
        for i, a in self.fields:
            if not (a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or a.get("id") in self.labels or i):
                self.bad.append(f"The field “{a.get('id') or a.get('name') or '?'}” has no label.")

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        self.n += 1
        self.heads += tag in ("h1", "h2")
        self.code += [f"{k} on a {tag}" for k, v in a.items() if k.startswith("on") or v.strip().lower().startswith("javascript:")]
        if tag == "label":
            self.labels.add(a.get("for", ""))
        if tag in ("input", "select", "textarea") and a.get("type") not in ("hidden", "submit", "button"):
            self.fields.append((any(t == "label" for t, *_ in self.open), a))
        if tag == "img" and "alt" not in a:
            self.bad.append("A picture has no description.")
        if a.get("tabindex", "0").lstrip("-").isdigit() and int(a.get("tabindex", "0")) > 0:
            self.bad.append("A positive tabindex changes the order of the keyboard.")
        if any(k.startswith("on") for k in a) and tag not in self.ACTIVE and a.get("role") not in ("button", "link", "tab", "option", "checkbox"):
            self.bad.append(f"A {tag} reacts to clicks but cannot be used with the keyboard. Use a button.")
        if tag not in ("input", "img", "br", "hr", "meta", "link"):
            self.open.append([tag, a, ""])

    def handle_data(self, data):
        for o in self.open:
            o[2] += data

    def handle_endtag(self, tag):
        while self.open:
            t, a, text = self.open.pop()
            if t == "button" and not (text.strip() or a.get("aria-label") or a.get("title") or a.get("aria-labelledby")):
                self.bad.append(f"The button “{a.get('id', '?')}” has no name.")
            if t == tag:
                break


def imports(files: dict[str, bytes]) -> list[str]:
    own, bad = {Path(n).stem for n in files if n.endswith(".py")} | {n.split("/")[0] for n in files if "/" in n and n.endswith(".py")}, []
    for n, b in files.items():
        if not n.endswith(".py"):
            continue
        for x in ast.walk(ast.parse(b, n)):
            for m in [a.name for a in x.names] if isinstance(x, ast.Import) else [x.module or ""] if isinstance(x, ast.ImportFrom) and not x.level else []:
                if m.split(".")[0] not in LIBRARY | own:
                    bad.append(f"{n} line {x.lineno}: {m}")
    return bad


class TooLong(Exception):
    pass


class _Box:
    """The box, with one time limit over everything that runs in it here."""

    def __init__(self) -> None:
        self.end = time.monotonic() + LIMIT

    def __call__(self, *a, **k) -> box.Result:
        if time.monotonic() >= self.end:
            raise TooLong
        return box.call(*a, **k)


def prove(folder: Path, plan: dict, *, hidden: list[dict] = (), before: Path | None = None, live_version: str = "", program=lambda: "") -> list[dict]:
    """Every protected check on one candidate. `before` is the folder of the version in use."""
    out: list[dict] = []
    try:
        _prove(out, folder, plan, hidden, before, live_version, program)
    except TooLong:
        out.append(result("time.limit", False, "The checks end in time", f"They were ended after {LIMIT / 60:.0f} minutes. Use smaller examples or shorter steps."))
    return out


def _prove(out: list, folder: Path, plan: dict, hidden: list[dict], before: Path | None, live_version: str, program) -> None:
    files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
    d, base, call = bundle.about(files), program(), _Box()
    add = lambda *a: out.append(result(*a))
    text = lambda n: files[n].decode("utf-8", "replace")

    # form and dependencies
    odd = [n for n in files if not n.endswith(bundle.TYPES)]
    add("form.files", not odd, "Only code and text", f"Not allowed: {', '.join(odd[:5])}" if odd else f"{len(files)} files")
    try:
        far = imports(files)
        add("dependency.imports", not far, "Needs nothing that is not here", f"It uses {'; '.join(far[:4])}. Features have only the standard tools for computing." if far else "Only standard tools and its own files")
        ok = True
    except (SyntaxError, ValueError) as e:
        ok = False
        add("form.code", False, "The code can be read", f"{type(e).__name__}: {e}")
    ver = tuple(int(x) for x in d["version"].split("."))
    if live_version:
        add("form.version", ver > tuple(int(x) for x in live_version.split(".")), "A newer version than the one in use", f"{d['version']} after {live_version}")
    if ok:
        add("form.code", True, "The code can be read", "")

    # security
    t = box.tight()
    add("security.box", t["ok"], "The box around it is closed on this computer", f"Tried from inside: {', '.join(t['checks'])}" if t["ok"] else t["why"])
    web = [n for n in files if n.endswith((".html", ".js", ".css", ".svg"))]
    far = [f"{n}: {m[0]}" for n in web for m in OUTSIDE.finditer(text(n))]
    add("security.outside", not far, "Points to nothing outside the app", f"It points outside: {'; '.join(far[:4])}" if far else f"{len(web)} page files read")
    cut = [n for n in web if n != "panel.html" and re.search(r"</\s*(script|style)", text(n), re.I)] + (["panel.html"] if re.search(r"<\s*(script|iframe|object|embed|base|meta|link)\b", text("panel.html") if "panel.html" in files else "", re.I) else [])
    add("security.page", not cut, "The page cannot break out of its frame", f"{', '.join(cut)} contains a script or frame tag. Put code into panel.js." if cut else "")
    ahead = [f"{n}: {m[0]}" for n in web for m in AHEAD.finditer(text(n))]
    add("security.ahead", not ahead, "Opens no connection ahead", f"It names {'; '.join(ahead[:4])}. A feature has no network." if ahead else "")
    lost = _Panel(text("panel.html")).code if "panel.html" in files else []
    add("security.attributes", not lost, "Its code stands where it can run", f"panel.html has code in {', '.join(lost[:4])}. It never runs in the frame. Put it into panel.js with addEventListener." if lost else "")
    if not ok or not t["ok"] or cut:
        add("examples.none", False, "Examples", "Not run, because an earlier check failed.")
        return

    # examples, in the box, on the sample
    data, asked, seen, started, breaks, uneven = sample.load(), set(), set(), 0, 0, []
    has_job = any(isinstance(x, ast.FunctionDef) and x.name == "job" for x in ast.parse(files["main.py"]).body)

    def doer(fold: Path, dat: dict, twice: bool = False):
        def do(s: Sample, fn: str, args: dict):
            nonlocal breaks
            n = len(s.asked)
            r = call(fold, fn, args, s, now=dat["now"])
            asked.update(s.asked[n:])
            if not r.ok:
                s.forget()
                raise RuntimeError(r.why)
            if twice and breaks < TWICE:  # as if the program had died before anything was written: the step runs again from the same place
                kept = (copy.deepcopy(s.puts), copy.deepcopy(s.jobs), r.value)
                s.forget()
                r = call(fold, fn, args, s, now=dat["now"])
                breaks += 1
                if not r.ok or (s.puts, s.jobs, r.value) != kept:
                    uneven.append(f"{fn} {args.get('name', '')}".strip())
            s.commit()
            return r.value
        return do

    def one(c: dict, group: str, i: int) -> None:
        nonlocal started
        s = Sample(data, d["permissions"])
        try:
            bad, steps = follow(c, s, doer(folder, data, True))
            started += steps
        except RuntimeError as e:
            bad = [str(e)]
        seen.add(c.get("criterion"))
        add(f"{group}.{i}", not bad, str(c.get("name") or c["call"])[:160], "; ".join(bad))
    for i, c in enumerate(d["checks"], 1):
        one(c, "examples", i)
    if not d["checks"]:
        add("examples.none", False, "Examples", "It brings no examples, so there is nothing that shows it works.")
    for i, c in enumerate(hidden, 1):
        one(c, "hidden", i)
    open_ = [c for c in plan["criteria"] if c["how"] == "machine" and c.get("from") != "standard" and c["id"] not in seen]
    add("examples.points", None if open_ else True, "Every point of the request has an example", "No example for: " + "; ".join(f"“{c['text'][:80]}”" for c in open_) + ". Look at these yourself while you try it." if open_ else f"{len(seen)} points shown")

    # permissions
    need = {NEEDS.get(a, a) for a in asked}
    more, idle = need - set(d["permissions"]), set(d["permissions"]) - need
    add("permission.asked", not more, "Asks only for what it says", f"It asked for {', '.join(sorted(more))} without saying so." if more else f"Asked: {', '.join(sorted(asked)) or 'nothing'}")
    if idle:
        add("permission.idle", None, "Permissions it did not use", f"It wants {', '.join(sorted(idle))}, but no example used it. Ask why, or refuse it.")
    beyond = set(d["permissions"]) - {p["id"] for p in plan["permissions"]}
    if beyond:
        add("permission.plan", None, "More than in the plan", f"The plan did not mention {', '.join(sorted(beyond))}. Your approval names it.")

    # recovery
    if has_job:
        add("recovery.started", started > 0, "Its background work was tried", f"{started} steps" if started else "No example starts its background work.")
    add("recovery.again", not uneven and breaks > 0, "The same answer after an interruption", f"Different when repeated: {', '.join(sorted(set(uneven))[:4])}. Do not use chance or the clock of the computer; host.now is the time." if uneven else f"Every step was interrupted once and repeated: {breaks} steps")
    crash = []
    for c in d["checks"]:
        for x in [*c.get("first", []), c]:
            r = call(folder, "call", {"name": x["call"], "data": x.get("data", {})}, Sample(sample.empty(), d["permissions"]), now=data["now"])
            if not r.ok and not r.why.startswith("Refused"):
                crash.append(f"{x['call']}: {r.why}")
    add("recovery.empty", not crash, "Works before there is anything to show", "; ".join(dict.fromkeys(crash)))
    if before is not None:
        add(*take_over(folder, before, d, data, doer, call))
        add(*still(folder, before, d, data, doer))

    # the page
    if "panel.html" in files:
        p = _Panel(text("panel.html"))
        css = "".join(text(n) for n in files if n.endswith(".css"))
        if re.search(r"outline\s*:\s*(none|0)", css) and ":focus" not in css:
            p.bad.append("It hides where the keyboard is.")
        if not p.heads:
            p.bad.append("It has no heading.")
        add("accessibility.page", not p.bad and p.n > 0, "Usable with keyboard and screen reader, as far as reading can tell", " ".join(p.bad[:5]) or f"{p.n} elements read. A person should still try it once.")
    else:
        add("accessibility.page", None, "No page of its own", "It has no page, so nobody can open it.")
    add("regression.app", program() == base, "The app itself is unchanged", "The program files changed during the checks." if program() != base else f"Program {base[:12] or 'not recorded'}")


def _about(folder: Path) -> dict:
    return bundle.about({p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()})


def take_over(folder: Path, before: Path, d: dict, data: dict, doer, call) -> tuple:
    """Fill the version in use with its own examples and stop it in the middle of its work. The new version has to take over the
    entries, finish that work, and answer its own examples without falling over."""
    old, name = _about(before), "Takes over data and half-done work"
    s, do = Sample(data, old["permissions"]), doer(before, data)
    for c in old["checks"]:
        try:
            for x in [*c.get("first", []), c]:
                do(s, "call", {"name": x["call"], "data": x.get("data", {})})
            left, s.queue = s.queue, []
            for j in left:  # one step of each piece of work; the rest waits
                r = do(s, "job", {"data": j["data"]})
                if isinstance(r, dict) and r.get("next") is not None:
                    s.queue.append({**j, "data": r["next"]})
        except RuntimeError:
            pass
    kept, waiting = len(s.kept), len(s.queue)
    new = Sample(data, sorted({*d["permissions"], "store"}), s.kept)
    r = call(folder, "upgrade", {"old": old["version"]}, new, now=data["now"])
    if not r.ok and not r.missing:
        return "recovery.upgrade", False, name, f"From version {old['version']}: {r.why}"
    new.commit()
    new.queue, do = s.queue, doer(folder, data)
    try:
        work(new, do)
    except RuntimeError as e:
        return "recovery.upgrade", False, name, f"It could not finish work that version {old['version']} had started: {e}"
    crash = []
    for c in d["checks"]:
        x = call(folder, "call", {"name": c["call"], "data": c.get("data", {})}, new, now=data["now"])
        new.forget()
        if not x.ok and not x.why.startswith("Refused"):
            crash.append(f"{c['call']}: {x.why}")
    return "recovery.upgrade", not crash, name, "; ".join(crash) or f"From version {old['version']}: {kept} entries and {waiting} pieces of waiting work"


def still(folder: Path, before: Path, d: dict, data: dict, doer) -> tuple:
    """The examples of the version in use, asked again. A changed answer may be wanted, so a person decides about it."""
    other, old = [], _about(before)
    for c in old["checks"]:
        try:
            bad, _ = follow(c, Sample(data, d["permissions"]), doer(folder, data))
        except RuntimeError as e:
            bad = [str(e)]
        if bad:
            other.append(f"{c.get('name') or c['call']} ({bad[0]})")
    return "regression.answers", None if other else True, f"Same answers as version {old['version']}", "Different now, look whether that is wanted: " + "; ".join(other[:5]) if other else f"{len(old['checks'])} examples"
