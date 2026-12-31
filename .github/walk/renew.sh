#!/bin/bash
# On a throwaway Mac with Chrome: the version that people had until now, put there as they did it, and then one press on its button Update now.
# What they entered has to stay, and afterwards one icon has to stand in the Dock and open the app.
set -euo pipefail
cd "$(dirname "$0")/../.."; bad=0
. .github/walk/mac.sh
icons() { python3 -c 'from checks.installed import dock; print(dock())'; }
new="$(cat VERSION)"
git worktree add -q --detach "$t/before" "${BEFORE:?the commit that main gave until now}"
bash "$t/before/install.sh"
echo "Version $(cat "$t/before/VERSION") runs. Icons of the app in the Dock: $(icons)." | tee "$t/said.txt"
python3 .github/walk/renew.py http://127.0.0.1:8728 "$new" 2>&1 | tee -a "$t/said.txt" || bad=1
n="$(icons)"; echo "Icons of the app in the Dock now: $n." | tee -a "$t/said.txt"; [ "$n" = 1 ] || bad=1
press || bad=1
cat "$t/pressed.txt" >> "$t/said.txt" || true
echo "::notice title=The Update button::$(paste -sd '~' - < "$t/said.txt" | sed 's/~/%0A/g' | cut -c1-3900)"
if [ -f "$t/pics/dock.png" ]; then show dock; fi
exit "$bad"
