"""The worker loop: heartbeats, due slots, one job at a time, honest failure kinds. Start as many as you like."""
from __future__ import annotations

import json
import os
import signal
import sqlite3
import sys
import threading
import time
import traceback

from .kernel.clock import DAY, HOUR, MINUTE, SECOND
from .kernel.errors import AttnError, NeedsDecision, Permanent, StaleLease, Transient, Wait
from .kernel.jobs import OFF

LEASE = 90 * SECOND
BEAT = 5  # seconds between two signs of life
GONE = 90 * SECOND  # without a sign of life for so long, a part of the app is an incident
READ = 10 * MINUTE  # after a start or a sleep every source is old. For so long they are read again, before anybody hears that one is silent
LANES = {"data": ["discover.hour", "viral.hour", "share.words", "goes.day", "goes.backfill", "data.purge", "story.refresh", "forecast.score", "metrics.pull", "backup.make", "alert.send", "feature.run", "change.check"],
         "media": ["clip.find", "edition.render", "update.rehearse", "proof.run"], "delivery": ["share.send", "op.dispatch", "op.reconcile", "alert.send"]}  # a message to the owner goes out with whoever is free first


def handlers() -> dict:
    from . import tasks
    return tasks.HANDLERS


class Beat(threading.Thread):
    """Renews the lease while the work runs. If the lease is lost, the result will be refused."""

    def __init__(self, core, job) -> None:
        super().__init__(daemon=True)
        self.core, self.job, self.done, self.lost = core, job, threading.Event(), False

    def run(self) -> None:
        while not self.done.wait(LEASE / SECOND / 4):
            if not self.core.jobs.beat(self.job["id"], self.job["fence"], LEASE):
                self.lost = True
                break
        self.core.store.release_thread()


def heartbeat(core, name: str, kind: str, detail: dict) -> None:
    with core.store.tx() as c:
        c.execute("INSERT INTO heartbeat VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET pid=excluded.pid,at=excluded.at,detail=excluded.detail,every_ms=excluded.every_ms",
                  (name, kind, os.getpid(), core.clock.now(), 10 * SECOND, json.dumps(detail)))


def one(core, name: str, kinds: list[str], ws: str | None = None) -> str | None:
    """Take and finish a single job. Returns its state, or None when there was nothing to do."""
    job = core.jobs.lease(name, kinds, LEASE, ws)
    if job is None:
        return None
    b = Beat(core, job)
    b.start()
    try:
        r = handlers()[job["kind"]](core, job)
        b.done.set()
        if not (r or {}).get("finished"):
            core.jobs.complete(job["id"], job["fence"], r or {})
        return "done"
    except StaleLease:
        return "lost"
    except Wait as e:
        kind, message, cause, rest = "wait", e.message, e.cause, e.detail.get("seconds", Wait.seconds)
    except (Transient, Permanent, NeedsDecision) as e:
        kind = "transient" if isinstance(e, Transient) else "permanent" if isinstance(e, Permanent) else "hold"
        message, cause = e.message, e.cause
    except AttnError as e:
        kind, message, cause = "permanent", e.message, ""
    except (OSError, sqlite3.OperationalError) as e:
        kind, message, cause = "transient", f"{type(e).__name__}: {e}", "disk"
    except Exception as e:  # a bug in our own code is not worth three tries, and must not kill the worker
        kind, message, cause = "permanent", f"{type(e).__name__}: {e}", f"job:{job['kind']}"
        traceback.print_exc()
    finally:
        b.done.set()
    try:
        return core.jobs.wait(job["id"], job["fence"], rest, message, cause) if kind == "wait" else core.jobs.fail(job["id"], job["fence"], kind, message, cause)
    except StaleLease:
        return "lost"


def housekeeping(core) -> None:
    from . import alerts, flow
    from .change import newer, updates
    from .data import copies, sources
    from .deliver import dispatch
    from .kernel.backup import mode
    from .server import state
    core.backup.watch()
    core.hand_over()
    if mode(core.store.c) != "normal":  # read-only: keep the stop record and the history anchor, start nothing
        core.stop.sync()
        core.anchor.update(core.store.c)
        return
    core.slots.tick()
    core.jobs.reap()
    if core.stop.sync():
        stopped(core)
    sources.watch(core, tell=False)
    dispatch.sweep(core)
    state.remember(core)
    copies.tend(core)
    flow.tend(core)
    updates.Updates(core).watch()
    newer.Newer(core).watch()
    alerts.tend(core)
    core.anchor.update(core.store.c)


def stopped(core) -> None:
    """A stop that came in through the recovery service also cancels what the platforms would publish by themselves."""
    from .deliver import dispatch
    for w in core.store.all("SELECT id FROM workspace"):
        for a in core.store.all("SELECT id FROM account WHERE workspace_id=?", w["id"]):
            if core.stop.blocked(core.store.c, w["id"], a["id"])[0]:
                dispatch.on_stop(core, w["id"], a["id"])


def missing(core) -> None:
    """A part of the app that shows no sign of life is one incident, until it is back. The supervisor restarts it; this is for the day it cannot."""
    now = core.clock.now()
    at = {r["name"]: r["at"] for r in core.store.all("SELECT name,at FROM heartbeat")}
    for lane in LANES:
        key, seen = f"worker:{lane}", max(at.get(f"worker-{lane}", 0), at.get("worker-all", 0))
        gone = now - seen > GONE
        known = core.store.one("SELECT workspace_id FROM incident WHERE cause_key=? AND state<>'resolved'", key)
        if gone == bool(known):
            continue
        with core.store.tx() as c:
            if known:
                core.incidents.resolve(c, known["workspace_id"], key, "It works again.")
            else:
                ws = c.execute("SELECT id FROM workspace ORDER BY practice,created_at LIMIT 1").fetchone()
                if ws:
                    core.incidents.report(c, ws["id"], key, f"The part “{lane}” of the app " + (f"has shown no sign of life for {round((now - seen) / 1000)} seconds." if seen else "never started."), detail={"part": lane})


def silent(core) -> None:
    """Sources that gave no answer although they were asked."""
    from .data import sources
    from .kernel.backup import mode
    if mode(core.store.c) == "normal":
        sources.watch(core)


class Watch(threading.Thread):
    """Due slots, lost workers, stale sources, backups, messages to the owner. It has a thread of its own, so that a long job never hides a fault."""
    EVERY, STUCK = 5.0, 120.0

    def __init__(self, core, stop: threading.Event) -> None:
        super().__init__(daemon=True)
        self.core, self.stop, self.began, self._mono, self._wall, self._since = core, stop, None, None, 0, 0.0

    def steady(self, mono: float, wall: int, long: int = GONE) -> bool:
        """After a sleep or a change of the clock everybody's last sign of life looks old. They get time to wake up first."""
        if self._mono is None or abs((wall - self._wall) - (mono - self._mono) * 1000) > 20 * SECOND:
            self._since = mono
        self._mono, self._wall = mono, wall
        return (mono - self._since) * 1000 >= long

    def round(self, mono: float, wall: int) -> list:
        """What is looked after now."""
        return [housekeeping, *([missing] if self.steady(mono, wall) else []), *([silent] if self.steady(mono, wall, READ) else [])]

    def run(self) -> None:
        while not self.stop.is_set():
            self.began = time.monotonic()
            for f in self.round(self.began, self.core.clock.now()):
                try:
                    f(self.core)
                except Exception:
                    traceback.print_exc()
            self.began = None
            self.stop.wait(self.EVERY)
        self.core.store.release_thread()

    def works(self) -> bool:
        t = self.began
        return self.is_alive() and (t is None or time.monotonic() - t < self.STUCK)


def bring(core, lane: str, stop: threading.Event) -> None:
    """Beside the work that makes the films, one thread fetches the speech parts that work asks for, if the app was given a folder for them."""
    if lane in ("media", "all") and os.environ.get("ATTN_MODELS"):
        from . import parts
        parts.Bring(core, stop).start()


def loop(core, lane: str, kinds: list[str], chores: bool, every: float = 1.0) -> int:
    name, stop = f"worker-{lane}", threading.Event()
    watch = Watch(core, stop) if chores else None
    OFF.clear()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: (OFF.set(), stop.set()))
    done = 0

    def beat():
        while not stop.wait(BEAT):
            if watch is None or watch.works():  # a watch that hangs is worse than none: without a sign of life the supervisor starts this part again
                heartbeat(core, name, "worker", {"lane": lane, "done": done})
        core.store.release_thread()

    heartbeat(core, name, "worker", {"lane": lane, "done": 0})
    if watch:
        watch.start()
    threading.Thread(target=beat, daemon=True).start()
    bring(core, lane, stop)
    while not stop.is_set():
        try:
            state = one(core, name, kinds)
        except Exception:
            traceback.print_exc()
            state = None
        if state is None:
            stop.wait(every)
        else:
            done += 1
            print(json.dumps({"at": core.clock.now(), "worker": name, "state": state}), flush=True)
    if watch:
        watch.join(10)
    print("stopped", flush=True)
    return 0


def schedules(core, c, ws: str) -> None:
    """The standing schedule of a new workspace."""
    now = core.clock.now()
    h = now // HOUR * HOUR + HOUR
    core.slots.define(c, ws, "discover.hour", HOUR, h)
    core.slots.define(c, ws, "viral.hour", HOUR, h + 5 * MINUTE, catchup_max=1)  # what was viral three hours ago is not worth reading now
    core.slots.define(c, ws, "goes.day", DAY, now // DAY * DAY + 12 * HOUR + 40 * MINUTE, catchup_max=2)
    core.slots.define(c, ws, "data.purge", HOUR, h + 0, catchup_max=1)
    core.slots.define(c, ws, "op.reconcile", HOUR, h + 20 * MINUTE, catchup_max=1)
    core.slots.define(c, ws, "backup.make", 15 * MINUTE, now // (15 * MINUTE) * 15 * MINUTE + 15 * MINUTE, catchup_max=1)


def main(core, lane: str) -> int:
    if lane in ("all", "data"):
        from . import install
        install.renew(core)
    kinds = sorted({k for v in LANES.values() for k in v}) if lane == "all" else LANES[lane]
    known = handlers()
    return loop(core, lane, [k for k in kinds if k in known], chores=lane in ("all", "data"))


if __name__ == "__main__":
    from .core import Core, default_home
    raise SystemExit(main(Core(default_home()), sys.argv[1] if len(sys.argv) > 1 else "all"))
