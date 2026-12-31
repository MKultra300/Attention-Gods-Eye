"""Run the test suite on all processor cores: python -m tests.run [-j N] [--out results.json] [--limit seconds] [name …]

Every test class runs in its own process, so classes cannot influence each other. A run that finds no tests fails."""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMES = ROOT / "tests" / ".times.json"  # how long each class took last time, only to start the slow ones first


def classes(names: list[str]) -> list[str]:
    """Test classes whose dotted name contains one of the given words. Only the files a word can mean are loaded, and every word has to find something."""
    out: dict[str, int] = {}
    meant = [re.search(r"test_\w+", n) for n in names]
    files = sorted(f.stem for f in (ROOT / "tests").glob("test_*.py") if not meant or not all(meant) or any(m[0] in f.stem for m in meant))

    def walk(s) -> None:
        for t in s:
            if isinstance(t, unittest.TestSuite):
                walk(t)
            elif type(t).__name__ == "_FailedTest":
                raise SystemExit(f"Cannot load {t.id()}: {getattr(t, '_exception', '')}")
            else:
                k = f"{type(t).__module__}.{type(t).__qualname__}"
                out[k] = out.get(k, 0) + 1
    walk(unittest.defaultTestLoader.loadTestsFromNames([f"tests.{f}" for f in files]))
    lost = [n for n in names if not any(n in k for k in out)]
    if lost:
        raise SystemExit(f"No test is called: {', '.join(lost)}")
    return [k for k in out if not names or any(n in k for n in names)]


def run(k: str, limit: int = 900) -> dict:
    t = time.monotonic()
    p = subprocess.Popen([sys.executable, "-X", "faulthandler", "-m", "unittest", k], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        out, err = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        p.send_signal(signal.SIGABRT)  # now it says where each of its threads stands
        try:
            err = p.communicate(timeout=10)[1]
        except subprocess.TimeoutExpired as e:  # something that it started is still there and holds the line
            err = (e.stderr or b"").decode(errors="replace")
            p.kill()
        return {"name": k, "ok": False, "tests": 0, "skipped": 0, "s": round(time.monotonic() - t, 1), "out": f"Not finished after {limit} seconds. It stood here:\n{err[-6000:]}"}
    m = re.search(r"Ran (\d+) tests?", err)
    skipped = re.search(r"skipped=(\d+)", err)
    return {"name": k, "ok": p.returncode == 0 and bool(m) and int(m[1]) > 0, "tests": int(m[1]) if m else 0, "skipped": int(skipped[1]) if skipped else 0, "s": round(time.monotonic() - t, 1), "out": out[-4000:] + err}


def main(argv: list[str]) -> int:
    how: dict = {"-j": os.cpu_count() or 2, "--out": "", "--limit": 900}
    while argv and argv[0] in how:
        how[argv[0]], argv = type(how[argv[0]])(argv[1]), argv[2:]
    j, keep, limit = how.values()
    old = json.loads(TIMES.read_text()) if TIMES.exists() else {}
    todo = sorted(classes(argv), key=lambda k: -old.get(k, 5))
    t = time.monotonic()
    with cf.ThreadPoolExecutor(j) as ex:
        done = list(ex.map(lambda k: run(k, limit), todo))
    for r in done:
        if not r["ok"]:
            print(f"\n──── {r['name']} ({r['s']} s)\n{r['out']}")
    TIMES.write_text(json.dumps({**old, **{r["name"]: r["s"] for r in done}}))
    if os.environ.get("GITHUB_ACTIONS"):  # there, a note beside the change can be read without the log
        for r in done:
            if not r["ok"]:
                print(f"::error title={r['name']}::" + r["out"][-3500:].replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
    if keep:
        Path(keep).write_text(json.dumps({"schema": "attn.tests.v1", "all": not argv, "s": round(time.monotonic() - t, 1), "classes": [{k: v for k, v in r.items() if k != "out"} for r in done]}, indent=1))
    n, bad = sum(r["tests"] for r in done), [r["name"] for r in done if not r["ok"]]
    print(f"\n{n} tests in {len(done)} classes, {time.monotonic() - t:.0f} s, {sum(r['skipped'] for r in done)} skipped. " + (f"FAILED: {', '.join(bad)}" if bad else "OK" if n else "No tests found: this is a failure."))
    return 0 if n and not bad else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
