#!/bin/bash
# On a throwaway Mac with Chrome: puts the app on it as a person does, and then the first minutes: name, password, channel, the first share, every page.
# On main it takes the published line, elsewhere the program as it stands here. Nobody is signed in at any network, so nothing is posted.
set -euo pipefail
t="$RUNNER_TEMP" bad=0; mkdir -p "$t/pics"; cd "$(dirname "$0")/../.."
show() { # a picture goes into the log as letters, small enough to read back
  sips -s format jpeg -s formatOptions 60 -Z 1100 "$t/pics/$1.png" --out "$t/pics/$1.jpg" > /dev/null
  echo "@@pic $1"; base64 -b 20000 -i "$t/pics/$1.jpg"; echo "@@end"
}
# Nobody has opened Chrome on this machine yet, and macOS would ask first. Somebody who uses Chrome answered that long ago.
xattr -dr com.apple.quarantine "/Applications/Google Chrome.app" || true
line="bash install.sh"
if [ "${GITHUB_REF_NAME:-}" = main ]; then line="$(sed -n 's/^#   \(curl -fsSL .*install.sh | bash\)$/\1/p' install.sh)"; test -n "$line"; fi
echo "$line"; s=$SECONDS; bash -c "$line"
echo "::notice title=The line::$((SECONDS - s)) s until the app ran, version $(curl -s http://127.0.0.1:8728/api/session | sed 's/.*"version": *"\([^"]*\)".*/\1/')"
for n in 3 12; do sleep "$n"; screencapture -x "$t/pics/opened-$n.png"; done # the installer opens the app by itself
pgrep -x "Google Chrome" > /dev/null || { echo "The app did not open in Chrome."; bad=1; }
pkill -x "Google Chrome" || true; sleep 3
"${CHROMEWEBDRIVER:?}/chromedriver" --port=4477 > "$t/driver.txt" 2>&1 & sleep 2
python3 .github/walk/walk.py http://127.0.0.1:4477 http://127.0.0.1:8728 "$t/pics" chrome 2>&1 | tee "$t/said.txt" || bad=1
echo "::notice title=The walk::$(paste -sd '~' - < "$t/said.txt" | sed 's/~/%0A/g' | cut -c1-3900)"
for n in opened-3 opened-12 0-missing welcome home screen-slow screen shared page-viral page-money; do if [ -f "$t/pics/$n.png" ]; then show "$n"; fi; done
exit "$bad"
