"""An experiment, not a check: on a busy Mac, do all four pages of one press arrive in Chrome, and if not, who loses them?"""
import base64, os, shutil, sqlite3, subprocess, sys, tempfile, threading, time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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

start = {}
for load in (0, 3, 9):
    busy = [subprocess.Popen(["/usr/bin/yes"], stdout=subprocess.DEVNULL) for _ in range(load * os.cpu_count())]
    time.sleep(2)
    for n in range(6):
        for way in ("one", "four"):
            k = f"{way}-{load}-{n}"; start[k] = time.time()
            said = [go([f"{AT}/{k}/{x}" for x in "abcd"])] if way == "one" else [go([f"{AT}/{k}/{x}"]) for x in "abcd"]
            say(f"load {load} per core, {way} command(s): {said}")
            time.sleep(1.5)
    time.sleep(6)
    for p in busy:
        p.kill()
    time.sleep(3)
for k, t in start.items():
    got = {x: round(v - t, 1) for x, v in sorted(came[k].items())}
    print(f"   {k:10} {'ALL ' if len(got) == 4 else 'LOST'} {got}", flush=True)

# the four real pages, three times: which of them does Chrome write into its history?
real = lambda n: [f"https://x.com/intent/tweet?text=A%20test%20{n}&url=https%3A%2F%2Fexample.org%2F{n}", f"https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fexample.org%2F{n}", f"https://www.threads.com/intent/post?text=A%20test%20{n}", f"https://www.youtube.com/?n={n}"]
for n in range(3):
    say("the four networks", n, go(real(n))); time.sleep(12)
d = Path(tempfile.mkdtemp())
f = Path.home() / "Library/Application Support/Google/Chrome/Default/History"
for x in ("", "-wal", "-journal"):
    if Path(str(f) + x).exists():
        shutil.copy(str(f) + x, d / ("h" + x))
c = sqlite3.connect(d / "h")
for u, t in c.execute("SELECT urls.url, visits.visit_time FROM visits JOIN urls ON urls.id = visits.url WHERE urls.url NOT LIKE 'http://127%' ORDER BY visits.visit_time"):
    print(f"   {t / 1e6 - 11644473600 - T0:6.1f} s in the history: {u[:110]}", flush=True)
subprocess.run(["screencapture", "-x", str(d / "a.png")])
subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "60", "-Z", "1100", str(d / "a.png"), "--out", str(d / "a.jpg")], stdout=subprocess.DEVNULL)
print("@@pic networks"); b = base64.b64encode((d / "a.jpg").read_bytes()).decode()
for i in range(0, len(b), 20000):
    print(b[i:i + 20000])
print("@@end", flush=True)
