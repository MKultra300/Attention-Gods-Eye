#!/bin/bash
# An experiment, not a check: what does macOS do when several pages are to open in Chrome with one command?
set -u
t="$RUNNER_TEMP"; U=http://127.0.0.1:9000
cat > "$t/srv.py" <<'X'
import sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(s):
        if s.path != "/favicon.ico":
            ua = s.headers.get("User-Agent", ""); who = "Chrome" if "Chrome/" in ua else "Safari" if "Safari/" in ua else ua[:40]
            print(f"   {time.time() - float(open(sys.argv[1]).read()):5.1f} s: {who} asks for {s.path}", flush=True)
        s.send_response(200); s.send_header("Content-Type", "text/html"); s.end_headers(); s.wfile.write(b"<title>" + s.path.encode() + b"</title>page")
    def log_message(s, *a): pass
ThreadingHTTPServer(("127.0.0.1", 9000), H).serve_forever()
X
echo 0 > "$t/t0"; python3 "$t/srv.py" "$t/t0" & sleep 1
try() {
  echo "=== $1"; local w=$2; shift 2; python3 -c 'import time; print(time.time())' > "$t/t0"
  python3 -c '
import subprocess, sys, time
t = time.time()
try:
    r = subprocess.run(["/usr/bin/open", *sys.argv[1:]], capture_output=True, text=True, timeout=30); print(f"   open said {r.returncode} after {time.time() - t:.1f} s {r.stderr.strip()[:300]}", flush=True)
except subprocess.TimeoutExpired: print("   open gave no answer in 30 s", flush=True)' "$@"
  sleep "$w"; ps -Ao pid,etime,comm | grep -E "MacOS/(Google Chrome|Google Chrome for Testing|Safari)$"
}
C="-b com.google.Chrome"; ls -d /Applications/*Chrome* ~/Library/Application\ Support/Google/Chrome 2>&1; xattr -l "/Applications/Google Chrome.app" | cut -c1-120
try "Chrome was never opened: macOS asks first" 1 $C $U/0
ls -d ~/Library/Application\ Support/Google/Chrome 2>&1; pkill -x CoreServicesUIAgent; pkill -x "Google Chrome"; sleep 2
xattr -dr com.apple.quarantine "/Applications/Google Chrome.app"
try "cold, first time, one page" 10 $C $U/1
ls -d ~/Library/Application\ Support/Google/Chrome 2>&1
try "warm, four pages" 8 $C $U/2a $U/2b $U/2c $U/2d
pkill -x "Google Chrome"; sleep 3
try "cold, four pages" 12 $C $U/3a $U/3b $U/3c $U/3d
try "warm, the four networks" 14 $C "https://x.com/intent/tweet?text=A%20test&url=https%3A%2F%2Fexample.org%2Fa" "https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fexample.org%2Fa" "https://www.threads.com/intent/post?text=A%20test" "https://www.youtube.com/"
cp ~/Library/Application\ Support/Google/Chrome/Default/History "$t/h.db" && sqlite3 "$t/h.db" "select '   in the history: ' || substr(url, 1, 90) from urls"
screencapture -x "$t/a.png"; sips -s format jpeg -s formatOptions 60 -Z 1100 "$t/a.png" --out "$t/a.jpg" > /dev/null; echo "@@pic networks"; base64 -b 20000 -i "$t/a.jpg"; echo "@@end"
try "the usual browser, four pages" 10 $U/5a $U/5b $U/5c $U/5d
kill %1; exit 0
