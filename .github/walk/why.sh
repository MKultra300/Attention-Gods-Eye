#!/bin/bash
# An experiment, not a check: the walk with the press on Share again and again, and what macOS and Chrome say each time.
set -uo pipefail
cd "$(dirname "$0")/../.."
python3 - <<'X'
p = "attn/browse.py"; t = open(p).read(); a = "                said = p.communicate(timeout=WAIT)[1]\n"; assert t.count(a) == 1
open(p, "w").write(t.replace(a, a + "                open('/tmp/open.log', 'a').write(f'{by} -> {p.returncode} {said!r}; ')\n"))
X
AGAIN=5 .github/walk/walk.sh; code=$?
for f in "$RUNNER_TEMP"/pics/again-*.png; do
  sips -s format jpeg -s formatOptions 50 -Z 1000 "$f" --out "${f%.png}.jpg" > /dev/null
  echo "@@pic $(basename "${f%.png}")"; base64 -b 20000 -i "${f%.png}.jpg"; echo "@@end"
done
exit "$code"
