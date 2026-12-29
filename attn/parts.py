"""The parts that listen and speak. They are large, and whoever only shares never needs them, so they come when a video asks for them.
Work that needs a missing part waits for it and loses none of its tries. What got lost or cut short comes again in the same way."""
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
TOGETHER = {"voices": ("listen",)}  # a film with a voice in it needs the second right after the first
LOOK, LATER, PAUSES = 3.0, 600.0, (10.0, 30.0, 60.0, 120.0, 300.0)  # seconds: how often to look whether work asks for something, and the rests after a round without luck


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


def wanted(c) -> list[str]:
    """What the work in line waits for."""
    q = {r[0].partition(":")[2] for r in c.execute("SELECT DISTINCT cause_key FROM job WHERE state IN ('queued','leased') AND error_kind='wait' AND cause_key LIKE 'parts:%'")}
    return lacks(*(n for n in ORDER if n in q or any(n in TOGETHER.get(k, ()) for k in q))) if q else []


def status(core) -> dict | None:
    """What is not here, what of it is on its way and how far that is, or nothing when everything is here."""
    if not os.environ.get("ATTN_MODELS") or not (gone := lacks(*ORDER)):
        return None
    m, want = json.loads(core.store.val("SELECT v FROM meta WHERE k='parts'") or "{}"), wanted(core.store.c)
    way = m.get("names") if want and m.get("names") else want or list(ORDER)
    return {"gone": gone, "wanted": want, "done": m.get("done", 0.0), "why": m.get("why", "") if want else "", "bytes": sum(_list()[n]["bytes"] for n in way)}


class Bring(threading.Thread):
    """Runs beside the work that makes the films. It never gives up, never hurries, and stops at once when the app is switched off."""

    def __init__(self, core, stop: threading.Event, plain: bool = False) -> None:
        super().__init__(daemon=True)
        self.core, self.stop, self.plain, self.fails, self._said, self.names = core, stop, plain, 0, None, []

    def rest(self, seconds: float) -> bool:
        return self.stop.wait(seconds)

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                good = self.round()
            except Exception:
                traceback.print_exc()
                good = False
            if self.rest(LOOK if good else LATER if self.fails > len(PAUSES) else PAUSES[max(self.fails, 1) - 1]):
                break
        self.core.store.release_thread()

    def round(self) -> bool:
        """Fetch what work in line asks for. True when nothing is left to fetch."""
        want = wanted(self.core.store.c)
        if not want:
            return self.well()
        self.names = [n for n in ORDER if n in {*self.names, *want}]  # what came a moment ago still counts: the number on the page only rises
        folder().mkdir(parents=True, exist_ok=True)
        with open(folder() / ".lock", "w") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return False  # another copy of this thread is at it
            bad = None
            for n in want:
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
        whole = {n: _list()[n]["bytes"] * 1.25 for n in self.names}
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
            set_meta(c, "parts", json.dumps({"done": done, "why": why, "names": self.names}))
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
        self._said, self.names = None, []
        return True

    def ill(self, e: parts.Bad) -> bool:
        self.fails += 1
        if self.fails >= 2 or not e.again:
            with self.core.store.tx() as c:
                ws = c.execute("SELECT id FROM workspace ORDER BY practice,created_at LIMIT 1").fetchone()
                if ws:
                    self.core.incidents.report(c, ws["id"], "parts", f"{e.text} Films with speech wait for it. The app goes on trying by itself.")
        return False
