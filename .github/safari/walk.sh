#!/bin/bash
# On a throwaway Mac: the published line, pasted as a person pastes it, then the first minutes in Safari.
set -eu
t="$RUNNER_TEMP"; mkdir -p "$t/pics"; cd "$(dirname "$0")/../.."
line="$(sed -n 's/^#   \(curl -fsSL .*install.sh | bash\)$/\1/p' install.sh)"; test -n "$line"
[ "${REF:-main}" = main ] || line="${line/\/main\//\/$REF\/}"
echo "$line"; s=$SECONDS; bash -c "$line"; echo "::notice title=The line::$((SECONDS - s)) s until the app ran, version $(curl -s http://127.0.0.1:8728/api/session | sed 's/.*"version": *"\([^"]*\)".*/\1/')"
sleep 6; screencapture -x "$t/pics/opened.png"  # the installer opens the browser by itself
safaridriver -p 4477 > "$t/driver.txt" 2>&1 & sleep 2
python3 .github/safari/walk.py http://127.0.0.1:4477 http://127.0.0.1:8728 "$t/pics" | tee "$t/said.txt" || { tail -5 "$t/driver.txt"; bad=1; }
sleep 1; screencapture -x "$t/pics/screen.png"
while IFS= read -r x; do echo "::notice title=The walk::$x"; done < <(paste -sd '~' - < "$t/said.txt" | sed 's/~/%0A/g')
exit "${bad:-0}"
