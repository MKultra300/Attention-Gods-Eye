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
# As on every later day: Chrome is closed, then one click on the icon in the Dock, and the page of the app has to come.
pkill -x "Google Chrome" || true; sleep 4; since="$(date +%s)" name="$(basename "$HOME"/Applications/Att*.app .app)" how="A click on the icon in the Dock"
perl -e 'alarm 20; exec @ARGV' osascript -e 'on run a' -e 'tell application "System Events" to tell process "Dock" to click (first UI element of list 1 whose name is item 1 of a)' -e 'end run' "$name" ||
  { how="Opening the icon, because this machine lets nobody click"; open "$HOME/Applications/$name.app"; }
sleep 16; screencapture -x "$t/pics/dock.png" # Chrome writes down where it was only every ten seconds or so
cp "$HOME/Library/Application Support/Google/Chrome/Default/History" "$t/history.db"
n="$(sqlite3 "$t/history.db" "SELECT count(*) FROM visits v JOIN urls u ON u.id = v.url WHERE u.url LIKE 'http://127.0.0.1:8728/%' AND v.from_visit = 0 AND v.visit_time > ($since + 11644473600) * 1000000")"
echo "$how opened the page of the app $n times."; [ "$n" -ge 1 ] || bad=1
pkill -x "Google Chrome" || true; sleep 3
"${CHROMEWEBDRIVER:?}/chromedriver" --port=4477 > "$t/driver.txt" 2>&1 & sleep 2
python3 .github/walk/walk.py http://127.0.0.1:4477 http://127.0.0.1:8728 "$t/pics" chrome 2>&1 | tee "$t/said.txt" || bad=1
echo "$how opened the page of the app $n times." >> "$t/said.txt"
echo "::notice title=The walk::$(paste -sd '~' - < "$t/said.txt" | sed 's/~/%0A/g' | cut -c1-3900)"
for n in opened-3 opened-12 dock 0-missing welcome home screen-slow screen shared page-viral page-money; do if [ -f "$t/pics/$n.png" ]; then show "$n"; fi; done
exit "$bad"
