"""What each kind of job does. Handlers raise Transient, Permanent or NeedsDecision; anything else is treated as a bug."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone

from . import alerts, clips, flow
from .change.newer import Newer
from .data import records, sources
from .data.fetch import Fetcher
from .deliver import dispatch
from .discover import hourly
from .kernel.backup import EVERY
from .kernel.clock import DAY, HOUR, MINUTE
from .kernel.errors import Permanent, Transient
from .produce import studio
from .story import stories
from .viral import board, costs, lines, pen, share

NET = Fetcher()
NO_FILMS = "No films are made here, so nobody needs a picture of the Sun."


def slot_done(core, job, state: str, detail: dict) -> None:
    if job["payload"].get("schedule_id"):
        with core.store.tx() as c:
            core.slots.finish(c, job["payload"]["schedule_id"], job["payload"]["slot_at"], state, detail)


def discover_hour(core, job) -> dict:
    p = job["payload"]
    r = hourly.run(core, NET, job["workspace_id"], p["slot_at"], p.get("schedule_id"), job)
    with core.store.tx() as c:
        core.jobs.enqueue(c, job["workspace_id"], "story.refresh", f"refresh:{job['workspace_id']}:{p['slot_at']}", {"slot_at": p["slot_at"]}, trace_id=job["trace_id"])
    if r["retry"] and job["retries"] < job["max_retries"]:
        raise Transient(f"Could not read: {', '.join(r['retry'])}.", f"source:{r['retry'][0]}")
    return {"state": r["state"]}


def viral_hour(core, job) -> dict:
    p = job["payload"]
    state = board.collect(core, NET, job["workspace_id"], p.get("slot_at") or core.clock.now(), p.get("schedule_id"), bool(p.get("force")))["state"]
    return {"state": state, "sent": lines.tick(core, job["workspace_id"], ask=True)}  # what goes out by itself follows a fresh list


def clip_find(core, job) -> dict:
    return clips.find(core, job, NET)


def sun_image(core, ws: str, s, day: int) -> dict:
    """One long-exposure Sun image near noon UTC, and our measurement of it stored under the same source."""
    from .produce.fits_head import exposure
    at, host = datetime.fromtimestamp(day / 1000, timezone.utc), sources.HOSTS["noaa_goes"]
    name = f"suvi195/{at:%Y-%m-%d}"
    row = core.store.one("SELECT id FROM record WHERE source_id=? AND external_id=? AND superseded_by IS NULL AND purged_at IS NULL", s["id"], name)
    rid, out, body = (row["id"], "duplicate", None) if row else (None, "", None)
    if rid is None:
        listing = NET.get(f"{s['url']}?list-type=2&prefix=SUVI-L1b-Fe195/{at:%Y/%j}/12/", host, "noaa_goes", cap=4 << 20)
        for k in re.findall(rb"<Key>([^<]+\.fits)</Key>", listing or b"")[:6]:
            body = NET.get(s["url"] + k.decode(), host, "noaa_goes", cap=16 << 20)
            if body and "long_exposure" in exposure(body):
                with core.store.tx() as c:
                    rid, out = records.ingest(core, c, ws, s, name, day // DAY * DAY + 12 * HOUR, body)
                break
        if rid is None:
            raise Transient(f"No long-exposure image for {at:%d %b} was available yet.", "source:noaa_goes")
    if core.store.val("SELECT 1 FROM record WHERE source_id=? AND external_id=? AND purged_at IS NULL", s["id"], name + "#measure") is None:
        work = core.home / "work" / f"sun-{rid}"
        work.mkdir(parents=True, exist_ok=True)
        try:
            (work / "sun.fits").write_bytes(body or records.read(core, rid))
            studio.worker(["measure", str(work / "m.json"), str(work / "sun.fits")], studio.ROOT, 120)
            m = json.loads((work / "m.json").read_text())[0]
            with core.store.tx() as c:
                records.ingest(core, c, ws, s, name + "#measure", day // DAY * DAY + 12 * HOUR, json.dumps(m).encode())
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return {"record": rid, "outcome": out}


def goes_day(core, job) -> dict:
    ws = job["workspace_id"]
    if not flow.makes(core.store.c, ws):
        slot_done(core, job, "ok", {"why": NO_FILMS})
        return {"images": 0}
    s = sources.get(core.store.c, ws, "noaa_goes")
    if not s or not s["enabled"]:
        raise Permanent("The Sun image source is off.", "source:noaa_goes")
    r = sun_image(core, ws, s, job["payload"]["slot_at"])
    with core.store.tx() as c:
        sources.mark(c, core.clock.now(), ws, "noaa_goes", True, f"Image for {datetime.fromtimestamp(job['payload']['slot_at'] / 1000, timezone.utc):%d %b} stored and measured.")
    slot_done(core, job, "ok", {"record": r["record"]})
    return r


def goes_backfill(core, job) -> dict:
    """The first films of a workspace: the last images, so a story about the turning Sun can be told at once."""
    ws, n = job["workspace_id"], 0
    if not flow.makes(core.store.c, ws):
        return {"images": 0}
    s = sources.get(core.store.c, ws, "noaa_goes")
    noon = (core.clock.now() - 13 * HOUR) // DAY * DAY + 12 * HOUR
    for k in range(4):
        try:
            sun_image(core, ws, s, noon - k * DAY)
            n += 1
        except Transient:
            continue
    if not n:
        raise Transient("None of the last Sun images could be read.", "source:noaa_goes")
    with core.store.tx() as c:
        core.jobs.enqueue(c, ws, "story.refresh", f"refresh:{ws}:backfill:{job['id']}", {"slot_at": core.clock.now()}, trace_id=job["trace_id"])
    return {"images": n}


def data_purge(core, job) -> dict:
    r = {**records.purge_due(core), "recordings": clips.tend(core)["gone"], "leads": board.tend(core), "names": share.tend(core), "newer": Newer(core).tend()}
    lines.tend(core)
    costs.tend(core)
    slot_done(core, job, "ok", r)
    return r


def reconcile(core, job) -> dict:
    r = dispatch.reconcile(core, job)
    slot_done(core, job, "ok", r)
    return r


def backup_make(core, job) -> dict:
    """A whole copy; once a day also a full rehearsal of bringing it back."""
    ws, last = job["workspace_id"], core.backup.copies()[-1:]
    if last and core.backup.standing() is None and 0 <= core.clock.now() - last[0]["at"] < EVERY - 2 * MINUTE:  # another workspace's turn already covered everything
        slot_done(core, job, "ok", {"at": last[0]["at"], "shared": True})
        return {"at": last[0]["at"], "shared": True}
    r = core.backup.make()
    with core.store.tx() as c:
        for x in c.execute("SELECT cause_key FROM incident WHERE workspace_id=? AND cause_key LIKE 'backup:%' AND state<>'resolved'", (ws,)).fetchall():
            core.incidents.resolve(c, ws, x[0], "A new copy was made and read back.")
    t = json.loads(core.store.val("SELECT v FROM meta WHERE k='backup_tested'") or '{"at":0}')
    if core.clock.now() - t["at"] > DAY:
        t = core.backup.rehearse()
        if not t["ok"]:
            raise Permanent(f"The newest copy could not be brought back in a rehearsal: {t['why']}", "backup:rehearsal")
    slot_done(core, job, "ok", {"at": r["at"], "bytes": r["bytes"]})
    return r


def feature_run(core, job) -> dict:
    from .change.features import Features
    return Features(core).work(job)


def change_check(core, job) -> dict:
    from .change.center import Center
    return Center(core).check(job)


def update_rehearse(core, job) -> dict:
    from .change.updates import Updates
    return Updates(core).rehearsal(job)


def proof_run(core, job) -> dict:
    from . import proof
    return proof.run(core, job)


HANDLERS = {"alert.send": alerts.send, "share.send": lines.send, "share.words": pen.write, "proof.run": proof_run, "clip.find": clip_find, "viral.hour": viral_hour, "feature.run": feature_run, "change.check": change_check, "update.rehearse": update_rehearse, "backup.make": backup_make, "discover.hour": discover_hour, "goes.day": goes_day, "goes.backfill": goes_backfill, "data.purge": data_purge, "story.refresh": stories.refresh, "edition.render": studio.render,
            "op.dispatch": dispatch.handle, "op.reconcile": reconcile}
