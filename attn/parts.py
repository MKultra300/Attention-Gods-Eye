"""The parts that listen and speak. They are large, so they come after the installation, in the background, while the app already works.
Work that needs a missing part waits for it and loses none of its tries. What got lost or cut short comes again by itself."""
from __future__ import annotations

import fcntl
import functools
import json
import os
import threading
import traceback
from pathlib import Path

from .kernel import parts
from .kernel.errors import Wait

ROOT = Path(__file__).resolve().parents[1]
ORDER = ("voices", "listen", "speak")  # clips need the first two, so these come first
WORDS = {"voices": "the part that finds voices", "listen": "the part that listens", "speak": "the part that speaks"}
LOOK, PAUSES = 600.0, (10.0, 30.0, 60.0, 120.0, 300.0)  # seconds: how often to look whether all is here, and the rests after a round without luck


@functools.cache
def _list() -> dict:
    return parts.listed(ROOT / "packaging" / "parts.json")["models"]


def folder() -> Path:
    return Path(os.environ.get("ATTN_MODELS") or ROOT / "models")


def lacks(*names: str, at: Path | None = None) -> list[str]:
    """Which of these are not here, or not whole."""
    return [n for n in names if not parts.there(_list()[n], (at or folder()) / _list()[n]["folder"])]


def need(*names: str) -> None:
    for n in lacks(*names):
        raise Wait(f"Waiting for {WORDS[n]}.", f"parts:{n}")


def status(core) -> dict | None:
    """What is still on its way and how far all of it is, or nothing when everything is here."""
    if not os.environ.get("ATTN_MODELS") or not (gone := lacks(*ORDER)):
        return None
    m = json.loads(core.store.val("SELECT v FROM meta WHERE k='parts'") or "{}")
    return {"gone": gone, "done": m.get("done", 0.0), "why": m.get("why", ""), "bytes": sum(p["bytes"] for p in _list().values())}


class Bring(threading.Thread):
    """Runs beside the work that makes the films. It never gives up, never hurries, and stops at once when the app is switched off."""

    def __init__(self, core, stop: threading.Event, plain: bool = False) -> None:
        super().__init__(daemon=True)
        self.core, self.stop, self.plain, self.fails, self._said = core, stop, plain, 0, None

    def rest(self, seconds: float) -> bool:
        return self.stop.wait(seconds)

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                good = self.round()
            except Exception:
                traceback.print_exc()
                good = False
            if self.rest(LOOK if good or self.fails > len(PAUSES) else PAUSES[max(self.fails, 1) - 1]):
                break
        self.core.store.release_thread()

    def round(self) -> bool:
        """Fetch what is missing. True when everything is here."""
        if not lacks(*ORDER):
            return self.well()
        folder().mkdir(parents=True, exist_ok=True)
        with open(folder() / ".lock", "w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return False  # another copy of this thread is at it
            bad = None
            for n in lacks(*ORDER):
                try:
                    parts.get(_list()[n], folder() / _list()[n]["folder"], functools.partial(self.on, n), pause=self.rest, plain=self.plain)
                except parts.Off:
                    return False
                except parts.Bad as e:
                    bad = bad if bad and not bad.again else e
                    self.tell(why=e.text)
                    continue
                with self.core.store.tx() as c:
                    self.core.jobs.wake(c, f"parts:{n}")
            return self.ill(bad) if bad else self.well()

    def on(self, name: str, step: str, done: int, of: int) -> bool:
        """How far all of it is: fetching counts by its bytes, unpacking a quarter of that."""
        whole = {n: p["bytes"] * 1.25 for n, p in _list().items()}
        have = sum(v for n, v in whole.items() if n != name and n not in lacks(n))
        self.tell(done=(have + _list()[name]["bytes"] * (done / of if step == "fetch" else 1 + 0.25 * done / of if step == "unpack" else 1)) / sum(whole.values()))
        return not self.stop.is_set()

    def tell(self, done: float | None = None, why: str = "") -> None:
        """Written down for the page, a hundred times at most on the way."""
        done = round(done, 2) if done is not None else (self._said or (0.0, ""))[0]
        if (done, why) == self._said:
            return
        self._said = (done, why)
        from .kernel import events
        from .kernel.backup import set_meta
        with self.core.store.tx() as c:
            set_meta(c, "parts", json.dumps({"done": done, "why": why}))
            events.emit(c, self.core.clock.now(), None, "parts", "parts", {"done": done})

    def well(self) -> bool:
        self.fails = 0
        if self.core.store.val("SELECT v FROM meta WHERE k='parts'"):
            from .kernel import events
            with self.core.store.tx() as c:
                c.execute("DELETE FROM meta WHERE k='parts'")
                events.emit(c, self.core.clock.now(), None, "parts", "parts", {"done": 1})
                for i in c.execute("SELECT workspace_id FROM incident WHERE cause_key='parts' AND state<>'resolved'").fetchall():
                    self.core.incidents.resolve(c, i["workspace_id"], "parts", "Everything has arrived.")
        self._said = None
        return True

    def ill(self, e: parts.Bad) -> bool:
        self.fails += 1
        if self.fails >= 2 or not e.again:
            with self.core.store.tx() as c:
                ws = c.execute("SELECT id FROM workspace ORDER BY practice,created_at LIMIT 1").fetchone()
                if ws:
                    self.core.incidents.report(c, ws["id"], "parts", f"{e.text} Films with speech wait for it. The app goes on trying by itself.")
        return False
