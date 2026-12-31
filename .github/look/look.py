"""Runs the test that hung, and the opening of pages itself, over and over in processes of their own. One that stands still is looked at from inside (Python) and from outside (macOS)."""
from __future__ import annotations

import collections
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

END, PATIENCE, LOCK = time.monotonic() + 540, 40, threading.Lock()
HEAD = "import faulthandler, sys, os; faulthandler.dump_traceback_later(25, repeat=False)\n"
TEST = HEAD + "import unittest; unittest.main(module=None, argv=['x', '-v', *sys.argv[1:]])\n"
APP = HEAD + r'''
import hashlib, json, sqlite3, tempfile, threading, time
from pathlib import Path
from unittest import mock
from attn import browse
d = Path(tempfile.mkdtemp()); (d / "open").write_text(f'#!/bin/sh\necho "$*" >> {d}/got\n'); (d / "open").chmod(0o755)
over = False
def busy():
    c = sqlite3.connect(":memory:"); c.execute("CREATE TABLE a(b)")
    while not over:
        c.execute("INSERT INTO a VALUES (?)", (hashlib.sha256(os.urandom(1 << 14)).hexdigest(),)); json.loads(json.dumps([{"a": i} for i in range(200)])); time.sleep(0.001)
for _ in range(8): threading.Thread(target=busy, daemon=True).start()
slow = 0
with mock.patch.object(browse, "way", lambda: [str(d / "open")]):
    for i in range(150):
        t = time.monotonic(); browse.pages(["https://x.com/a", "https://www.threads.com/"]); slow = max(slow, time.monotonic() - t)
over = True; time.sleep(0.5)
n = len((d / "got").read_text().splitlines()); print(f"150 presses, {n} pages, the slowest press {slow:.2f} s"); sys.exit(n != 300)
'''
ONE = "tests.test_share_server.Pages.test_a_mac_opens_them_in_chrome_and_without_chrome_in_its_own_browser"
JOBS = {"the whole class": (TEST, "tests.test_share_server.Pages"), "the one that hung": (TEST, ONE), "the app": (APP,)}
ran, bad, long = collections.Counter(), collections.Counter(), collections.defaultdict(float)


def look(name: str, n: int) -> None:
    code, *more = JOBS[name]
    while time.monotonic() < END:
        with tempfile.TemporaryFile() as f:
            t = time.monotonic()
            p = subprocess.Popen([sys.executable, "-c", code, *more], stdin=subprocess.DEVNULL, stdout=f, stderr=f, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            try:
                p.wait(PATIENCE)
                still = ""
            except subprocess.TimeoutExpired:
                still = subprocess.run(["sudo", "sample", str(p.pid), "1", "-mayDie"], capture_output=True, text=True).stdout
                tree = subprocess.run(["ps", "-axo", "pid,ppid,pgid,stat,etime,command"], capture_output=True, text=True).stdout
                still += "\n" + "\n".join(x[:200] for x in tree.splitlines() if str(p.pid) in x or "/open" in x)
                p.kill()
                p.wait()
            f.seek(0)
            said = f.read().decode(errors="replace")
        with LOCK:
            ran[name] += 1
            long[name] = max(long[name], time.monotonic() - t)
            if still or p.returncode:
                bad[name] += 1
                if bad[name] <= 2:
                    print(f"\n######## {name}, run {ran[name]}, {time.monotonic() - t:.1f} s, code {p.returncode}\n{said[-5000:]}\n-------- from outside\n{still[:14000]}", flush=True)


ts = [threading.Thread(target=look, args=(k, i)) for i, k in enumerate(["the whole class", "the whole class", "the one that hung", "the one that hung", "the app"])]
for x in ts:
    x.start()
for x in ts:
    x.join()
for k in JOBS:
    print(f"{k}: {ran[k]} runs, {bad[k]} bad, the longest {long[k]:.1f} s")
print(f"::notice title=Look::" + ", ".join(f"{k}: {ran[k]} runs, {bad[k]} bad" for k in JOBS))
