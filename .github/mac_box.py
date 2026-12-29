"""On a Mac at GitHub: does the box for added code close, and what does the system say it refused?"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from attn.change import box  # noqa: E402


def note(title: str, text: str) -> None:
    text = text.strip()[-3900:]
    print(f"== {title}\n{text}\n", flush=True)
    print(f"::notice title={title}::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"), flush=True)


start = time.strftime("%Y-%m-%d %H:%M:%S")
note("The box", json.dumps(box.tight(), indent=1))
time.sleep(2)
log = subprocess.run(["/usr/bin/log", "show", "--start", start, "--style", "compact", "--predicate", 'eventMessage CONTAINS "deny("'], capture_output=True, text=True, timeout=100).stdout
note("Refused", "\n".join(dict.fromkeys(x[x.find("deny("):][:300] for x in log.splitlines() if "python" in x.lower())))
