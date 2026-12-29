"""Starts everything: `python -m gateway`. This is the one program that runs all the time."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import parts, renew, tell
from .keeper import Busy, Keeper
from .web import Gate

BASE = Path(__file__).resolve().parents[1]


def brand() -> str:
    m = re.search(r'^NAME\s*=\s*"([^"]+)"', (BASE / "attn/brand.py").read_text(), re.M) if (BASE / "attn/brand.py").exists() else None
    return m[1] if m else "The app"


def routes(home: Path) -> list[dict]:
    """Where the owner wants to be told when the app itself cannot do it."""
    try:
        return list(json.loads((home / "gateway/routes.json").read_text()))
    except (OSError, ValueError):
        return []


class Teller:
    """Sends beside the supervisor, at most six messages an hour, each to every confirmed address once."""

    def __init__(self, home: Path, name: str) -> None:
        self.home, self.name, self.sent = home, name, []

    def __call__(self, title: str, text: str, urgency: int = 4) -> None:
        now = time.monotonic()
        self.sent = [t for t in self.sent if now - t < 3600]
        if len(self.sent) < 6:
            self.sent.append(now)
            threading.Thread(target=self._go, args=(title, text, urgency), daemon=True).start()

    def _go(self, title: str, text: str, urgency: int) -> None:
        for r in {(r.get("kind"), r.get("url")): r for r in routes(self.home)}.values():
            why = tell.send(r, self.name, title, text, urgency)
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} alert {r.get('kind')}: {why or 'sent'}", flush=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gateway", description="Runs the app and answers on one address.")
    p.add_argument("--home", type=Path, default=Path(os.environ.get("ATTN_HOME") or Path.home() / ".attention"), help="data folder")
    p.add_argument("--port", type=int, default=8728, help="the address people open")
    p.add_argument("--app-port", type=int, default=8729, help="where the app itself listens, behind it")
    p.add_argument("--open", action="store_true", help="open the app in the browser")
    a = p.parse_args(argv)
    parts.trust()
    name, url = brand(), f"http://127.0.0.1:{a.port}"
    k = Keeper(a.home, BASE, app_port=a.app_port, public=a.port, tell=Teller(a.home, name))
    k.renew = renew.ready(BASE, a.home)
    try:
        k.take()
    except Busy:
        print(f"{name} already runs: {url}")
        if a.open:
            webbrowser.open(url)
        return 0
    try:
        gate = Gate(k, a.port, name)
    except OSError as e:
        print(f"Port {a.port} is used by another program ({e.strerror}). Close it, or start with --port and another number.", file=sys.stderr)
        k.close()
        return 1
    stop = threading.Event()
    k.off = stop.set
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_: stop.set())
    threading.Thread(target=gate.serve_forever, args=(0.2,), daemon=True, name="gate").start()
    print(f"{name}: {url}", flush=True)
    try:
        k.open()
        if a.open:
            webbrowser.open(url)
        while not stop.wait(1.0):
            pass
    finally:  # the lock last: whoever waits for it may take the address at once
        gate.shutdown()
        gate.server_close()
        k.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
