"""Deleted means deleted everywhere. The data also lives outside the database in use: in what was set aside when a backup came back, in the copy from before an update,
in finished films, drawn plates and left-over work. Every deletion is carried into each of them, and each of them ends after a week."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from ..kernel import audit
from ..kernel.clock import DAY
from ..kernel.errors import AttnError
from ..kernel.vault import Vault
from . import records

KEEP = 7 * DAY  # as long as the oldest copy in the backup, so that one deadline holds for all of them
WORK_S = 86_400  # nothing in the work folder is needed for longer than a day


def tend(core) -> dict:
    """A chore of the worker, also done at once after a deletion. New deletions go into every copy; a copy that cannot be cleaned, or is too old, goes altogether."""
    c, out = core.store.c, {"cleaned": 0, "removed": []}
    mark = list(c.execute("SELECT count(*),coalesce(max(at),0) FROM tombstone").fetchone())
    done = json.loads(core.store.val("SELECT v FROM meta WHERE k='copies'") or "{}")
    seen = {}
    for name, at, clean, drop in [("in use", None, _files, None), *_places(core)]:
        why = "It was older than a week." if at is not None and core.clock.now() - at > KEEP else ""
        if not why and done.get(name) != mark:
            since = done.get(name, [0, 0])[1]
            try:
                clean(core, c.execute("SELECT * FROM tombstone WHERE at>=? ORDER BY at", (since,)).fetchall())
                out["cleaned"] += 1
            except (OSError, sqlite3.Error, AttnError, ValueError) as e:
                if drop is None:
                    raise
                why = f"A deletion could not be carried into it ({type(e).__name__})."
        if why:
            drop()
            out["removed"].append(name)
            with core.store.tx() as w:
                audit.append(w, core.clock.now(), None, "system", "copy.removed", name, {"copy": name, "why": why})
        else:
            seen[name] = mark
    if seen != done:
        with core.store.tx() as w:
            w.execute("INSERT INTO meta VALUES('copies',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (json.dumps(seen),))
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # the journal still holds the pages from before the deletion
    _work(core)
    return out


def _places(core):
    """Every old copy: its name, its age, how it is cleaned, and how it goes."""
    for d in sorted((core.home / "aside").glob("*")):
        for x in ("cache", "work"):
            shutil.rmtree(d / x, ignore_errors=True)
        yield f"aside/{d.name}", int(d.name) if d.name.isdigit() else _age(d), lambda core, stones, d=d: _aside(core, d, stones), lambda d=d: shutil.rmtree(d)
    for f in sorted((core.home / "releases/before").glob("*.db")):
        try:
            at = int(json.loads(f.with_suffix(".json").read_text("utf-8"))["at"])
        except (OSError, ValueError, KeyError, TypeError):
            at = _age(f)
        yield f"releases/before/{f.name}", at, lambda core, stones, f=f: _database(f, stones), lambda f=f: [Path(f"{f}{x}").unlink(missing_ok=True) for x in ("", "-wal", "-shm")] + [f.with_suffix(".json").unlink(missing_ok=True)]


def _age(p: Path) -> int:
    return int(p.stat().st_mtime * 1000)


def _database(f: Path, stones: list) -> None:
    with closing(sqlite3.connect(f, timeout=10, isolation_level=None)) as c:
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=DELETE")
        c.execute("PRAGMA secure_delete=ON")
        c.execute("BEGIN IMMEDIATE")
        records.bury(c, stones)
        c.execute("COMMIT")
        c.execute("VACUUM")


def _aside(core, d: Path, stones: list) -> None:
    if (d / "attention.db").exists():
        _database(d / "attention.db", stones)
    if (d / "vault/keys.db").exists():
        v = Vault(d, core.clock)
        for t in stones:
            if t["kind"] == "source":
                v.destroy(t["vault_key"], t["reason"])
    for t in stones:
        if t["kind"] == "file":
            (d / "blobs" / t["ref"][:2] / t["ref"]).unlink(missing_ok=True)
        if t["kind"] == "source":
            records.purge_exports(d / "exports", t["workspace_id"], t["ref"])


def _files(core, stones: list) -> None:
    """The files in use. A film that was made again since then has a new entry that names it, and what was heard in a recording may be shared with another workspace: both stay."""
    from ..produce import studio
    for t in stones:
        if t["kind"] == "file" and not core.store.val("SELECT 1 FROM edition WHERE instr(files,?1) UNION ALL SELECT 1 FROM film WHERE heard=?1 LIMIT 1", t["ref"]):
            (core.blobs / t["ref"][:2] / t["ref"]).unlink(missing_ok=True)
        if t["kind"] == "source":
            records.purge_exports(core.home / "exports", t["workspace_id"], t["ref"])
            shutil.rmtree(studio.cache(core), ignore_errors=True)  # plates drawn from its pictures; everything else in there is made again in seconds


def _work(core) -> None:
    """What a crash left behind, and drawn or spoken pieces that nobody used for a week."""
    from ..produce import studio
    now = time.time()
    for p in (core.home / "work").glob("*"):
        if p.name != "strangers" and now - p.stat().st_mtime > WORK_S:
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    for r, _, ff in os.walk(studio.cache(core)):
        for f in ff:
            if now - os.stat(os.path.join(r, f)).st_mtime > 7 * WORK_S:
                os.unlink(os.path.join(r, f))
