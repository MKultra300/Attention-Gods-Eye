#!/bin/bash
# The program is installed as a person does it, so its own Python does the looking.
set -uo pipefail
cd "$(dirname "$0")/../.."
xattr -dr com.apple.quarantine "/Applications/Google Chrome.app" || true # as in the check: Chrome starts without a question
bash install.sh --no-browser > "$RUNNER_TEMP/install.txt" 2>&1 || { tail -20 "$RUNNER_TEMP/install.txt"; exit 1; }
app="$HOME/Library/Application Support/attention-gods-eye/app"
for x in .venv .venv-media bin models; do ln -s "$app/$x" "$x"; done
sw_vers; sysctl -n hw.ncpu machdep.cpu.brand_string; .venv/bin/python -VV
PYTHONPATH=. .venv/bin/python .github/look/look.py
