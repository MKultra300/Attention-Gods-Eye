#!/bin/bash
# An experiment, not a check: why does the first page stay empty in Safari on this Mac?
set -u
t="$RUNNER_TEMP"; mkdir -p "$t/pics" "$t/plain"; cd "$(dirname "$0")/../.."; s0=$SECONDS
pic() { screencapture -x "$t/pics/$1.png"; sips -s format jpeg -s formatOptions 60 -Z 900 "$t/pics/$1.png" --out "$t/pics/$1.jpg" > /dev/null 2>&1; echo "@@pic $1"; base64 -b 20000 -i "$t/pics/$1.jpg"; echo "@@end"; }
now() { echo "=== $1, $((SECONDS - s0)) s"; perl -e 'alarm 12; exec @ARGV' osascript -e 'tell application "Safari" to get (URL of document 1) & " | " & (text of document 1)' 2>&1 | head -c 500; echo; ps -Ao pcpu,pid,comm -r | sed -n 2,7p; pic "$1"; }
cat > "$t/plain/plain.html" <<'X'
<!doctype html><title>plain</title><body style="background:#eef3f4;font:24px sans-serif"><h1>Plain words</h1><p>Nothing else.</p>
X
cat > "$t/plain/gl.html" <<'X'
<!doctype html><title>gl</title><body style="background:#eef3f4;font:24px sans-serif"><h1>Words and a WebGL canvas</h1><canvas id=c width=400 height=300></canvas><p id=o></p><script>
const t = performance.now(), g = c.getContext("webgl2", {antialias: true, alpha: true}); if (g) { g.clearColor(0, .5, 1, 1); g.clear(g.COLOR_BUFFER_BIT); const p = new Uint8Array(4); g.readPixels(0, 0, 1, 1, g.RGBA, g.UNSIGNED_BYTE, p);
const d = g.getExtension("WEBGL_debug_renderer_info"); o.textContent = `${g.getParameter(g.RENDERER)} | ${d && g.getParameter(d.UNMASKED_RENDERER_WEBGL)} | ${[...p]} | ${Math.round(performance.now() - t)} ms`; } else o.textContent = "no webgl2";</script>
X
(cd "$t/plain" && exec python3 -m http.server 9000 --bind 127.0.0.1 > /dev/null 2>&1) &
if [ "$1" = person ]; then
  curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/main/install.sh | bash; s0=$SECONDS
  sleep 3; now a03; sleep 4; now a08
  for p in com.apple.WebKit.WebContent com.apple.WebKit.GPU Safari; do id="$(ps -Ao pcpu,pid,comm -r | grep "$p" | head -1 | awk '{print $2}')"; [ -n "$id" ] && { echo "--- sample of $p $id"; perl -e 'alarm 25; exec @ARGV' sample "$id" 2 -file "$t/s.txt" > /dev/null 2>&1; grep -A45 "^Call graph" "$t/s.txt" | cut -c1-190; }; done
  sleep 6; now a30; sleep 15; now a50
  open http://127.0.0.1:8728/recovery; sleep 6; now recovery
  open http://127.0.0.1:9000/plain.html; sleep 5; now plain
  open http://127.0.0.1:9000/gl.html; sleep 8; now gl
  open http://127.0.0.1:8728/; sleep 12; now again
else
  open http://127.0.0.1:9000/plain.html; sleep 8; now plain
  open http://127.0.0.1:9000/gl.html; sleep 8; now gl
  osascript -e 'quit app "Safari"'; sleep 4
  curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/main/install.sh | bash
  osascript -e 'quit app "Safari"'; sleep 5; pkill -x Safari; sleep 2
  safaridriver -p 4477 > "$t/driver.txt" 2>&1 & sleep 3
  python3 .github/safari/walk.py http://127.0.0.1:4477 http://127.0.0.1:8728 "$t/pics" 2>&1; echo "the walk ended with $?"; tail -5 "$t/driver.txt"
  now after
  for x in 0-missing welcome home shared page-viral page-money; do [ -f "$t/pics/$x.png" ] && { sips -s format jpeg -s formatOptions 60 -Z 900 "$t/pics/$x.png" --out "$t/pics/$x.jpg" > /dev/null 2>&1; echo "@@pic $x"; base64 -b 20000 -i "$t/pics/$x.jpg"; echo "@@end"; }; done
fi
exit 0
