"""First start of a workspace: sources, rights, schedules, a zero budget and safe defaults. Running it again changes nothing."""
from __future__ import annotations

from . import flow, work
from .data import assets, sources
from .deliver import accounts, hand
from .data.rights import policy
from .kernel.backup import mode, set_meta
from .kernel.clock import DAY
from .kernel.files import digest_of


def catalogue() -> str:
    """Changes when a version of the app brings other sources, terms or schedules."""
    return digest_of([[[*k] for k in sources.CATALOG], policy(), "viral.hour"])[:16]


def renew(core) -> int:
    """After an update: every workspace gets the sources, terms and schedules the new version knows. What the owner switched off or changed stays that way."""
    if mode(core.store.c) != "normal" or core.store.val("SELECT v FROM meta WHERE k='catalogue'") == catalogue():
        return 0
    with core.store.tx() as c:
        every = [r[0] for r in c.execute("SELECT id FROM workspace").fetchall()]
        for ws in every:
            sources.seed(core, c, ws, renew=True)
            hand.seed(c, core.clock.now(), ws)
            work.schedules(core, c, ws)
            core.jobs.enqueue(c, ws, "viral.hour", f"viral:{ws}:{catalogue()}", {}, priority=4)
        set_meta(c, "catalogue", catalogue())
    return len(every)


def workspace(core, ws: str) -> dict:
    with core.store.tx() as c:
        n, now = sources.seed(core, c, ws), core.clock.now()
        assets.seed(core, c, ws)
        accounts.seed_export(c, now, ws, ["en"])  # further languages are switched on one by one
        hand.seed(c, now, ws)
        if c.execute("SELECT 1 FROM setting WHERE workspace_id=? AND k='flow'", (ws,)).fetchone() is None:
            core.store.put_setting(c, ws, "flow", {**flow.settings(c, ws), "stories_per_day": 0}, 0, "system")  # the app finds and shares; films of its own are made when somebody switches that on
        flow.begin(c, now, ws)
        work.schedules(core, c, ws)
        core.jobs.enqueue(c, ws, "goes.backfill", f"backfill:{ws}", {}, priority=5)
        core.jobs.enqueue(c, ws, "viral.hour", f"viral:{ws}:{catalogue()}", {}, priority=4)  # the first page is not empty
        set_meta(c, "catalogue", catalogue())
        if c.execute("SELECT 1 FROM budget WHERE workspace_id=?", (ws,)).fetchone() is None:
            core.budget.create(c, ws, "Monthly budget", "USD", 0, now, now + 31 * DAY)  # spending is off until the owner sets a limit
        core.auth.service(ws)
    return {"sources": n}
