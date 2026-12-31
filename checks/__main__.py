"""One command for somebody from outside: python -m checks

It runs every group of tests that the list of 27 checks names (checks/scope.json), judges the checks from nothing but what it has just seen, and prints
what is proven and what is not. It needs no account, no key and no network, and it changes nothing outside of its own empty folders.

  python -m checks                       everything
  python -m checks --only B11 test_box   only these checks or groups of tests
  python -m checks --hidden FOLDER       also tests of your own (test_*.py), which the builder has never seen
  python -m checks -j 3 --out r.json     how many at once, and where to write the report

It ends with 0 when everything that ran has passed, with 1 when something failed, and with 2 when nothing could be tried.
For the maker: “keep” puts reports of such runs beside the program, “gather” fetches them from GitHub, “checkpoint” writes the state of the work into docs/PLAN.md."""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from attn import install, proof  # noqa: E402
from attn.brand import NAME  # noqa: E402
from attn.core import Core  # noqa: E402
from tests.run import run  # noqa: E402

PLAN, SCHEMA = ROOT / "docs" / "PLAN.md", "attn.evidence.v1"
WORD = {"pass": "passed", "fail": "FAILED", "blocked": "blocked", "untested": "not tested"}


def now() -> int:
    return int(time.time() * 1000)


def where() -> str:
    """This computer, as a reader wants to know it."""
    if platform.system() == "Darwin":
        name = f"Mac, macOS {platform.mac_ver()[0]}"
    else:
        f = Path("/etc/os-release")
        name = next((x.split("=", 1)[1].strip().strip('"') for x in (f.read_text().splitlines() if f.exists() else []) if x.startswith("PRETTY_NAME=")), platform.system())
    return f"{name}, {platform.machine()}, {os.cpu_count()} cores" + (", at GitHub" if os.environ.get("GITHUB_ACTIONS") else "")


def fact(r: dict) -> dict:
    """One result of tests.run as a fact. What was only skipped has not been seen."""
    seen = r["tests"] - r["skipped"]
    return {"name": r["name"].removeprefix("tests."), "result": "fail" if not r["ok"] else "pass" if seen else "untested", "at": now(), "s": r["s"], "tests": seen, "where": where(), "by": "maker", "say": "" if seen or not r["ok"] else "This computer lacks what these tests need."}


def report(f: Path) -> dict:
    """A file as a report: one of this command, the results of tests.run, or the life of an installation."""
    d = json.loads(f.read_text("utf-8"))
    if d["schema"] == SCHEMA:
        return d
    if d["schema"] == "attn.tests.v1":
        facts = [fact(r) for r in d["classes"]]
        if d["all"]:
            bad = [x["name"] for x in facts if x["result"] == "fail"]
            facts.append({"name": "run:clean", "result": "fail" if bad else "pass", "at": now(), "s": d["s"], "tests": sum(x["tests"] for x in facts), "where": where(), "by": "maker", "say": f"Failed: {', '.join(bad)}." if bad else f"{len(facts)} groups of tests."})
    else:
        if d["version"] != (here := (ROOT / "VERSION").read_text().strip()):
            raise SystemExit(f"This is proof about another program: {f.name} is about version {d['version']}, and here is {here}.")
        good = sum(s["ok"] for s in d["steps"])
        facts = [{"name": "run:installed", "result": "pass" if d["ok"] else "fail", "at": now(), "s": round(sum(s["seconds"] for s in d["steps"]), 1), "tests": len(d["steps"]), "where": where(), "by": "maker", "say": f"{good} of {len(d['steps'])} steps went well."}]
    return {"schema": SCHEMA, "program": proof.program(), "facts": facts}


def own(folder: Path) -> dict:
    """The tests of an independent checker, against the program in this folder."""
    files = sorted(folder.rglob("*.py"))
    h = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()
    t = time.monotonic()
    p = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(folder), "-t", str(folder)], cwd=ROOT, capture_output=True, text=True, timeout=7200, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"})
    m = re.search(r"Ran (\d+) tests?", p.stderr)
    n = int(m[1]) if m else 0
    if p.returncode or not n:
        print(p.stdout[-3000:] + p.stderr[-6000:] + ("" if n else "\nThis folder holds no tests, and that is no proof."))
    return {"name": "run:hidden", "result": "pass" if n and not p.returncode else "fail", "at": now(), "s": round(time.monotonic() - t, 1), "tests": n, "where": where(), "by": "independent", "say": f"{n} tests in {len(files)} files, fingerprint {h[:12]}."}


def judged(facts: list[dict], maker: bool = False) -> dict:
    """The 27 checks as the app itself judges them, in an empty installation that knows these facts and nothing else."""
    with tempfile.TemporaryDirectory(prefix="attn-checks-") as d, mock.patch.object(proof, "EVIDENCE", proof.EVIDENCE if maker else Path(d) / "none.json"):
        core = Core(Path(d) / "home", kdf_n=2 ** 10)
        try:
            ws, _ = core.auth.setup_owner("Checks", "UTC", "Checker", "checker", "an empty installation for checks", practice=True)
            install.workspace(core, ws)
            with core.store.tx() as c:
                for f in facts:
                    proof.put(core, c, f["name"], f["result"], {k: f[k] for k in ("s", "tests", "say")}, mode="independent" if f["by"] == "independent" else "controlled")
            return proof.judge(core, ws)
        finally:
            core.close()


def table(d: dict) -> str:
    out = []
    for x in d["checks"]:
        out.append(f"{x['id']} {x['title']}: {WORD[x['result']]}, {x['done']} of {x['of']} parts")
        out += [f"      {p['id']}  {WORD[p['result']]}: {p['what']}. {p['say']}" for p in x["parts"] if p["result"] != "pass"]
    out.append("")
    out += [f"{g['title']}: {'go' if g['go'] else 'hold'}" + ("" if g["go"] else f", {g['of'] - len(g['missing'])} of {g['of']} proven. {g['why']}".rstrip()) for g in d["gates"]]
    return "\n".join(out)


# reports --------------------------------------------------------------------------------------------------------------------------
def notes(r: dict) -> list[str]:
    """A report as notes beside a change at GitHub: short, without a line break, and at most ten of them."""
    out, groups = [], {}
    for f in r["facts"]:
        groups.setdefault((f["where"], f["by"]), []).append(f)
    for (w, by), fs in groups.items():
        part, size = {}, 0
        for f in [*fs, None]:
            one = f and [f["result"], f["tests"], f["s"], *([f["say"]] if f["say"] else [])]
            n = len(json.dumps([f["name"], one], ensure_ascii=True)) if f else 0
            if part and (f is None or size + n > 3500):
                out.append(json.dumps({"program": r["program"], "where": w, "by": by, "at": max(x["at"] for x in fs), "facts": part}, separators=(",", ":")))
                part, size = {}, 0
            if f:
                part[f["name"]], size = one, size + n
    return [f"::notice title=proof {i + 1} of {len(out)}::" + x.replace("%", "%25") for i, x in enumerate(out)]


def back(annotations: list[dict]) -> list[dict]:
    """The reports in such notes."""
    out = []
    for a in annotations:
        if re.fullmatch(r"proof \d+ of \d+", a.get("title") or ""):
            m = json.loads(a["message"])
            out.append({"schema": SCHEMA, "program": m["program"], "facts": [{"name": n, "result": v[0], "at": m["at"], "s": v[2], "tests": v[1], "where": m["where"], "by": m["by"], "say": v[3] if len(v) > 3 else ""} for n, v in m["facts"].items()]})
    return out


def keep(reports: list[dict]) -> str:
    """Put reports beside the program. Proof about any other program is refused, and what stands there about an earlier one is dropped."""
    p = proof.program()
    if any(r["program"] != p for r in reports):
        raise SystemExit(f"This is proof about another program. Here is {p[:12]}, the report says {next(r['program'] for r in reports if r['program'] != p)[:12]}.")
    try:
        have = json.loads(proof.EVIDENCE.read_text("utf-8"))
    except (OSError, ValueError):
        have = {}
    best = {(f["name"], f["where"]): f for f in (have["facts"] if have.get("program") == p else [])}
    for f in (f for r in reports for f in r["facts"]):
        k = (f["name"], f["where"])
        if k not in best or best[k]["at"] <= f["at"]:
            best[k] = f
    head = {"schema": SCHEMA, "program": p, "version": (ROOT / "VERSION").read_text().strip()}
    lines = ",\n".join(json.dumps(best[k], ensure_ascii=False, sort_keys=True) for k in sorted(best))
    proof.EVIDENCE.write_text(json.dumps(head, sort_keys=True)[:-1] + ', "facts": [\n' + lines + "\n]}\n", "utf-8")
    bad = sorted(f"{f['name']} on {f['where']}" for f in best.values() if f["result"] == "fail")
    return f"{len(best)} facts about program {p[:12]} from {len({f['where'] for f in best.values()})} computers. " + (f"FAILED: {'; '.join(bad)}" if bad else "None of them failed.")


def gather(run_id: str) -> list[dict]:
    """The reports of one run at GitHub, read from the notes beside the change."""
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    repo = "/".join(url.removesuffix(".git").split("/")[-2:])

    def ask(path: str) -> dict | list:
        return json.loads(subprocess.run(["gh", "api", f"repos/{repo}/{path}"], capture_output=True, text=True, check=True, timeout=60).stdout)
    return [r for j in ask(f"actions/runs/{int(run_id)}/jobs")["jobs"] if j["status"] == "completed" for r in back(ask(f"check-runs/{j['id']}/annotations?per_page=100"))]


def checkpoint() -> None:
    """Where the work stands, for whoever goes on."""
    d = judged([], maker=True)
    rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or "none"
    todo = [f"{x['id']}.{p['id']}" for x in d["checks"] for p in x["parts"] if not p["built"]]
    lines = [f"Written on {time.strftime('%Y-%m-%d %H:%M', time.gmtime())} UTC. Revision {rev} or the one after it, version {d['version']}, program {d['program']}.", "",
             f"{d['sum']['pass']} of {len(d['checks'])} checks passed, {d['sum']['fail']} failed, {d['sum']['blocked']} blocked, {d['sum']['untested']} not tested, judged from checks/evidence.json alone.", "",
             "| Check | Result | Parts proven | What is open |", "|---|---|---|---|"]
    for x in d["checks"]:
        gone = "; ".join(f"{p['id']}: {p['say']}" for p in x["parts"] if p["result"] != "pass")
        lines.append(f"| {x['id']} {x['title']} | {WORD[x['result']]} | {x['done']} of {x['of']} | {gone.replace('|', '/')} |")
    lines += ["", f"Next: {'build ' + ', '.join(todo) if todo else 'nothing is left to build; what is open needs time, people or a real channel'}."]
    a, b = "<!-- checkpoint:start -->", "<!-- checkpoint:end -->"
    t = PLAN.read_text("utf-8")
    PLAN.write_text(t[:t.index(a) + len(a)] + "\n" + "\n".join(lines) + "\n" + t[t.index(b):], "utf-8")


# running --------------------------------------------------------------------------------------------------------------------------
def groups(words: list[str]) -> list[str]:
    all_ = [(x["id"], n) for x in proof.scope()["checks"] for p in x["parts"] for n in p["need"] if n.startswith("test_")]
    if words == ["none"]:
        return []
    lost = [w for w in words if not any(w == i or w in n for i, n in all_)]
    if lost:
        raise SystemExit(f"Neither a check nor a group of tests is called: {', '.join(lost)}")
    return list(dict.fromkeys(n for i, n in all_ if not words or any(w == i or w in n for w in words)))


def main(argv: list[str]) -> int:
    if argv[:1] == ["checkpoint"]:
        checkpoint()
        return 0
    if argv[:1] == ["keep"]:
        print(keep([report(Path(f)) for f in argv[1:]]))
        return 0
    if argv[:1] == ["gather"]:
        print(keep([r for i in argv[1:] for r in gather(i)]))
        return 0
    if argv[:1] == ["say"]:
        for f in argv[1:]:
            print("\n".join(notes(report(Path(f)))) if Path(f).exists() else f"There is no report {Path(f).name}.")
        return 0
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    opt, words, i = {"-j": str(max(1, (os.cpu_count() or 2) - 1)), "--out": "", "--hidden": ""}, [], 0
    while i < len(argv):
        if argv[i] in opt:
            opt[argv[i]], i = argv[i + 1], i + 2
        elif argv[i] == "--only":
            i += 1
        else:
            words, i = [*words, argv[i]], i + 1
    todo = groups(words)
    print(f"{NAME} {(ROOT / 'VERSION').read_text().strip()}, program {proof.program()[:12]}\n{where()}, Python {platform.python_version()}\nList of checks: revision {proof.scope()['revision']}, frozen on {proof.scope()['frozen_at']}, fingerprint {proof.scope()['sha256'][:12]}\n{len(todo)} groups of tests.\n", flush=True)
    facts = []
    with cf.ThreadPoolExecutor(int(opt["-j"])) as ex:
        for r in ex.map(run, [f"tests.{n}" for n in todo]):
            facts.append(fact(r))
            if not r["ok"]:
                print(f"──── {r['name']} ({r['s']} s)\n{r['out'][-6000:]}\n", flush=True)
    if opt["--hidden"]:
        facts.append(own(Path(opt["--hidden"]).resolve()))
    seen = {"schema": SCHEMA, "program": proof.program(), "version": (ROOT / "VERSION").read_text().strip(), "scope": proof.scope()["sha256"], "where": where(), "python": platform.python_version(), "facts": facts}
    if opt["--out"]:
        Path(opt["--out"]).write_text(json.dumps(seen, ensure_ascii=False, indent=1), "utf-8")
    print(table(judged(facts)))
    bad, good = [f["name"] for f in facts if f["result"] == "fail"], sum(f["result"] == "pass" for f in facts)
    print(f"\n{sum(f['tests'] for f in facts)} tests in {len(facts)} groups. " + (f"FAILED: {', '.join(bad)}" if bad else "Everything that ran has passed." if good else "Nothing could be tried, and that is no proof.")
          + " What only real use, real people or a real channel can show stays open here; the app shows it on its page Checks.")
    return 1 if bad else 0 if good else 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
