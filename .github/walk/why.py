"""An experiment, not a check: when Chrome is closed and the Mac is busy, do all four pages of one press arrive?"""
import os, subprocess, threading, time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHROME, AT, T0 = ["-b", "com.google.Chrome"], "http://127.0.0.1:9000", time.time()
came: dict = defaultdict(dict)


def say(*a):
    print(f"{time.time() - T0:6.1f} s", *a, flush=True)


class H(BaseHTTPRequestHandler):
    def do_GET(s):
        p = s.path.strip("/").split("/")
        if len(p) == 2:
            came[p[0]].setdefault(p[1], time.time())
        s.send_response(200); s.send_header("Content-Type", "text/html"); s.end_headers(); s.wfile.write(f"<title>{s.path}</title>page".encode())

    def log_message(s, *a): pass


def go(urls, s=40):
    t = time.time()
    try:
        r = subprocess.run(["/usr/bin/open", *CHROME, *urls], capture_output=True, text=True, timeout=s)
        return r.returncode, round(time.time() - t, 1), (r.stderr.strip()[-60:] if r.returncode else "")
    except subprocess.TimeoutExpired:
        return "none", s, ""


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 9000), H).serve_forever, daemon=True).start()
subprocess.run(["xattr", "-dr", "com.apple.quarantine", "/Applications/Google Chrome.app"])
say("cores", os.cpu_count(), "| first start:", go([f"{AT}/start/a"])); time.sleep(12)

def gone():
    subprocess.run(["pkill", "-x", "Google Chrome"]); end = time.time() + 10
    while time.time() < end and subprocess.run(["pgrep", "-x", "Google Chrome"], stdout=subprocess.DEVNULL).returncode == 0:
        time.sleep(0.2)
    time.sleep(1.5)


start = {}
for n in range(5):
    for load in (0, 4):
        for way in ("one", "each"):
            gone()
            busy = [subprocess.Popen(["/usr/bin/yes"], stdout=subprocess.DEVNULL) for _ in range(load * os.cpu_count())]
            time.sleep(1)
            k = f"{way}-{load}-{n}"; start[k] = time.time()
            said = [go([f"{AT}/{k}/{x}" for x in "abcd"])] if way == "one" else [go([f"{AT}/{k}/{x}"]) for x in "abcd"]
            end = time.time() + 9
            while time.time() < end and len(came[k]) < 4:
                time.sleep(0.2)
            say(f"cold, load {load} per core, {way}: {said}, {len(came[k])} pages")
            for p in busy:
                p.kill()
for k, t in start.items():
    got = {x: round(v - t, 1) for x, v in sorted(came[k].items())}
    print(f"   {k:10} {'ALL ' if len(got) == 4 else 'LOST'} {got}", flush=True)
