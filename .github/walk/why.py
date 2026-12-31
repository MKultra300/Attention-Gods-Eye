"""An experiment, not a check: Chrome is frozen for five seconds while it starts or works. Which pages of one press arrive, and how often?"""
import os, signal, subprocess, threading, time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHROME, AT, T0 = ["-b", "com.google.Chrome"], "http://127.0.0.1:9000", time.time()
came: list = []


class H(BaseHTTPRequestHandler):
    def do_GET(s):
        if s.path.count("/") == 2:
            came.append((s.path.strip("/").split("/"), time.time()))
        s.send_response(200); s.send_header("Content-Type", "text/html"); s.send_header("Cache-Control", "no-store"); s.end_headers(); s.wfile.write(f"<title>{s.path}</title>page".encode())

    def log_message(s, *a): pass


def go(urls):
    t = time.time()
    r = subprocess.run(["/usr/bin/open", *CHROME, *urls], capture_output=True, text=True, timeout=60)
    e = r.stderr.strip()
    return r.returncode, round(time.time() - t, 1), (e[e.find("error"):][:14] if r.returncode else "")


def pid():
    x = subprocess.run(["pgrep", "-x", "Google Chrome"], capture_output=True, text=True).stdout.split()
    return int(x[0]) if x else 0


def gone():
    subprocess.run(["pkill", "-x", "Google Chrome"]); end = time.time() + 12
    while time.time() < end and pid():
        time.sleep(0.1)
    time.sleep(1.5)


def freeze(after, how_long):
    while not (p := pid()):
        time.sleep(0.01)
    time.sleep(after); os.kill(p, signal.SIGSTOP); time.sleep(how_long); os.kill(p, signal.SIGCONT)


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 9000), H).serve_forever, daemon=True).start()
subprocess.run(["xattr", "-dr", "com.apple.quarantine", "/Applications/Google Chrome.app"])
print("first start:", go([f"{AT}/start/a"]), flush=True); time.sleep(12)
for n in range(2):
    for name, cold, after in (("starting", True, 0.0), ("starting", True, 0.15), ("starting", True, 0.5), ("running", False, 0.0)):
        for way in ("one", "each"):
            if cold:
                gone()
            k = f"{way}-{name}-{after}-{n}"
            f = threading.Thread(target=freeze, args=(after, 5)); f.start()
            if not cold:
                time.sleep(0.3)
            t = time.time()
            said = [go([f"{AT}/{k}/{x}" for x in "abcd"])] if way == "one" else [go([f"{AT}/{k}/{x}"]) for x in "abcd"]
            f.join(); time.sleep(7)
            got = Counter(p[1] for p, _ in came if p[0] == k); late = {p[1]: round(v - t, 1) for p, v in reversed(came) if p[0] == k}
            print(f"{time.time() - T0:6.1f} s {k:24} {'EACH ONCE' if sorted(got.items()) == [(x, 1) for x in 'abcd'] else 'WRONG'} {dict(sorted(got.items()))} after {dict(sorted(late.items()))} | {said}", flush=True)
