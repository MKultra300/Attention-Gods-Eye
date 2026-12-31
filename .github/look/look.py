"""The test that stood still in the check of 1.0.27, over and over on a real Mac: in turns with the small server it had, which takes one connection after the other, and with the one it has now.
Two other programs keep the computer as busy as the check does. Every second pair begins with Chrome closed."""
from __future__ import annotations

import collections
import os
import re
import subprocess
import sys
import tempfile
import time

END = time.monotonic() + 530
CODE = r'''
import faulthandler, http.server, sys, threading, time, unittest
faulthandler.dump_traceback_later(60, exit=True)
import tests.test_share_server as t
t.ThreadingHTTPServer, open_ = getattr(http.server, sys.argv[1]), {}
class Seen(http.server.BaseHTTPRequestHandler):
    """Writes down each connection on which nothing was said."""
    def setup(self):
        super().setup(); self.at, self.said = time.time(), False; open_[id(self)] = self
    def handle_one_request(self):
        super().handle_one_request(); self.said = self.said or bool(self.raw_requestline)
    def finish(self):
        super().finish(); open_.pop(id(self), None)
        if not self.said: print(f"@silent {time.time() - self.at:.1f}", file=sys.stderr, flush=True)
t.BaseHTTPRequestHandler = Seen
r = unittest.main(module=None, argv=["x", "-v", "tests.test_share_server.Pages.test_a_mac_opens_every_page_once_also_while_chrome_hangs"], exit=False).result
for x in open_.values():
    if not x.said: print(f"@silent {time.time() - x.at:.1f} and still open", file=sys.stderr, flush=True)
sys.stderr.flush(); import os; os._exit(not (r.wasSuccessful() and r.testsRun == 1 and not r.skipped))
'''
load = [subprocess.Popen([sys.executable, "-c", "while True: sum(range(10 ** 6))"]) for _ in range(2)]
ran, bad, quiet, still = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
n = 0
while time.monotonic() < END:
    kind = ("HTTPServer", "ThreadingHTTPServer")[n % 2]
    if n % 4 < 2:
        subprocess.run(["pkill", "-x", "Google Chrome"])
        time.sleep(3)
    n += 1
    with tempfile.TemporaryFile() as f:
        t = time.monotonic()
        code = subprocess.run([sys.executable, "-c", CODE, kind], stdin=subprocess.DEVNULL, stdout=f, stderr=f, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}).returncode
        f.seek(0)
        said = f.read().decode(errors="replace")
    silent = re.findall(r"@silent (.*)", said)
    ran[kind] += 1
    bad[kind] += code != 0
    quiet[kind] += bool(silent)
    stood = "Timeout (" in said
    still[kind] += stood
    print(f"{n:3} {kind:20} {time.monotonic() - t:5.1f} s {'STOOD STILL' if stood else 'failed' if code else 'ok':12} silent: {silent}", flush=True)
    if code:
        print("\n".join("      | " + x for x in said.strip().split("\n")[-46:]), flush=True)
for p in load:
    p.kill()
say = [f"{k}: {ran[k]} runs, {still[k]} stood still, {bad[k] - still[k]} failed otherwise, in {quiet[k]} a silent connection" for k in ("HTTPServer", "ThreadingHTTPServer")]
print("\n".join(say))
print("::notice title=Look::" + "%0A".join(say))
