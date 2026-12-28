"""One way to reach the owner when the app is closed: a notice on this computer, or a message to an address the owner confirmed.
Standard library only. attn/kernel/tell.py is a byte-identical copy.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request


class _Stay(urllib.request.HTTPRedirectHandler):
    """A message goes to the confirmed address and nowhere else."""

    def redirect_request(self, *a, **kw):
        return None


def send(route: dict, app: str, title: str, text: str, urgency: int = 3) -> str:
    """Empty when it was handed over, otherwise what went wrong. Urgency goes from 1 (silent) to 5 (wakes people); only a phone knows the difference."""
    if route.get("authorized") is not True:
        return "The owner has not confirmed this address."
    title, text = title[:120], text[:600]
    if route.get("kind") == "desktop":
        if sys.platform == "darwin":
            cmd = ["osascript", "-e", "on run a", "-e", "display notification (item 1 of a) with title (item 2 of a) subtitle (item 3 of a)", "-e", "end run", "--", text, app, title]
        else:
            cmd = ["notify-send", "--app-name", app, "--", title, text]
        if not shutil.which(cmd[0]):
            return "This computer has no way to show notifications."
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            return f"The notice could not be shown ({type(e).__name__})."
        return "" if r.returncode == 0 else "The notice could not be shown."
    if route.get("kind") in ("web", "phone"):
        u = str(route.get("url") or "")
        if not u.startswith("https://"):
            return "The address has to start with https://"
        body = {"app": app, "title": title, "text": text, "content": f"{title}\n{text}", "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if route["kind"] == "phone":  # ntfy: the secret name travels inside the message, because servers write down the addresses they are asked for
            u, _, name = u.rpartition("/")
            u, body = u + "/", {"topic": name, "title": title, "message": text, "priority": max(1, min(5, urgency))}
        body = json.dumps(body, ensure_ascii=False).encode()
        try:
            req = urllib.request.Request(u, body, {"Content-Type": "application/json", "User-Agent": "media-desk/1.0"})
            with urllib.request.build_opener(_Stay).open(req, timeout=10):
                return ""
        except urllib.error.HTTPError as e:
            return f"The address answered {e.code}."
        except (OSError, ValueError) as e:
            return f"The address did not answer ({type(getattr(e, 'reason', e)).__name__})."
    return "This kind of alert is not known."
