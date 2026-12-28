"""Everything that arrives from outside: sealed per source, revised instead of overwritten, deleted on time, and gone for good on revocation."""
from __future__ import annotations

import json
import shutil
import sqlite3

from ..kernel import audit, events
from ..kernel.clock import iso, new_id
from ..kernel.db import J, ins
from ..kernel.errors import KeyDestroyed, NotFound


def _aad(ws: str, source_id: str, ext: str, rev: int) -> bytes:
    return f"{ws}|{source_id}|{ext}|{rev}".encode()


def ingest(core, c, ws: str, source, external_id: str, event_at: int, payload: bytes, delete_by: int | None = None) -> tuple[str, str]:
    """Returns (record id, outcome): new, duplicate, corrected or late."""
    now, vault = core.clock.now(), core.vault
    mac = vault.mac(source["vault_key"], payload)
    last = c.execute("SELECT * FROM record WHERE source_id=? AND external_id=? ORDER BY revision DESC LIMIT 1", (source["id"], external_id)).fetchone()
    twin = c.execute("SELECT id FROM record WHERE source_id=? AND external_id=? AND mac=?", (source["id"], external_id, mac)).fetchone()
    if twin is not None:
        return twin["id"], "duplicate"
    if last is None and c.execute("SELECT 1 FROM tombstone WHERE workspace_id=? AND kind='record' AND ref=?", (ws, f"{source['key']}/{external_id}")).fetchone():
        return "", "deleted"  # deleted data does not come back through a replay
    newest = c.execute("SELECT * FROM record WHERE source_id=? AND external_id=? AND superseded_by IS NULL", (source["id"], external_id)).fetchone()
    late = int(newest is not None and event_at < newest["event_at"])  # older than what we already hold: keep it, but never let it win
    rev, rid = (last["revision"] + 1 if last else 1), new_id("rc")
    ins(c, "record", id=rid, workspace_id=ws, source_id=source["id"], external_id=external_id, revision=rev, event_at=event_at, arrived_at=now,
        sealed=vault.seal(source["vault_key"], payload, _aad(ws, source["id"], external_id, rev)), vault_key=source["vault_key"], mac=mac, delete_by=delete_by, late=late,
        superseded_by=newest["id"] if late else None)
    if newest is not None and not late:
        c.execute("UPDATE record SET superseded_by=? WHERE id=?", (rid, newest["id"]))
    c.execute("UPDATE source SET last_event_at=MAX(COALESCE(last_event_at,0),?) WHERE id=?", (event_at, source["id"]))
    return rid, "late" if late else "corrected" if last else "new"


def read(core, rid: str) -> bytes:
    r = core.store.one("SELECT * FROM record WHERE id=?", rid)
    if r is None:
        raise NotFound("No such record.")
    if r["purged_at"] or r["sealed"] is None:
        raise KeyDestroyed(f"This record was deleted on {iso(r['purged_at'])[:10]}: {r['purge_reason']}")
    return core.vault.open(r["vault_key"], r["sealed"], _aad(r["workspace_id"], r["source_id"], r["external_id"], r["revision"]))


def purge(core, c, where: str, args: tuple, reason: str, bury: bool = True) -> int:
    """Remove payloads and leave a tombstone so neither a replay nor a backup brings them back."""
    now = core.clock.now()
    rows = c.execute(f"SELECT r.*,s.key skey FROM record r JOIN source s ON s.id=r.source_id WHERE r.purged_at IS NULL AND {where}", args).fetchall()
    for r in rows:
        c.execute("UPDATE record SET sealed=NULL,mac='',purged_at=?,purge_reason=? WHERE id=?", (now, reason, r["id"]))
        if bury:
            ins(c, "tombstone", id=new_id("tb"), workspace_id=r["workspace_id"], kind="record", ref=f"{r['skey']}/{r['external_id']}", vault_key=r["vault_key"], reason=reason, at=now)
    return len(rows)


def bury(c, stones: list) -> int:
    """Carry deletions into an older state of the data. A table that an older version does not know is not an error."""
    n = 0

    def do(sql: str, *args) -> int:
        try:
            return c.execute(sql, args).rowcount
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                return 0
            raise
    for t in stones:
        ws, at = t["workspace_id"], t["at"]
        if t["kind"] == "record":
            key, ext = t["ref"].split("/", 1)
            n += do("UPDATE record SET sealed=NULL,mac='',purged_at=?,purge_reason=? WHERE purged_at IS NULL AND workspace_id=? AND external_id=? AND arrived_at<=? AND source_id IN(SELECT id FROM source WHERE workspace_id=? AND key=?)", at, t["reason"], ws, ext, at, ws, key)
        elif t["kind"] == "source":
            s = c.execute("SELECT id,platform,kind FROM source WHERE workspace_id=? AND key=?", (ws, t["ref"])).fetchone()
            if s is None:
                continue
            n += do("UPDATE record SET sealed=NULL,mac='',purged_at=?,purge_reason=? WHERE purged_at IS NULL AND source_id=? AND arrived_at<=?", at, t["reason"], s["id"], at)
            do("DELETE FROM topic_hour WHERE source_id=?", s["id"])
            do("DELETE FROM hot WHERE source_id=?", s["id"])
            do("DELETE FROM hot_day WHERE workspace_id=? AND source=?", ws, t["ref"])
            do("UPDATE evidence SET value='{}',locator='(removed)' WHERE source_id=? AND retrieved_at<=?", s["id"], at)
            if s["kind"] != "imagery":  # pictures make no suggestions, so those of the same platform are not theirs
                do("UPDATE opportunity SET title='(removed)',key=id,why='{}',state='removed' WHERE workspace_id=? AND platform=? AND created_at<=?", ws, s["platform"], at)
            do("DELETE FROM moment WHERE workspace_id=? AND at<=?", ws, at)
        elif t["kind"] == "file":
            do("UPDATE edition SET files='{}',meta=json_set(meta,'$.film_deleted',json_object('at',?,'why',?)) WHERE workspace_id=? AND instr(files,?) AND updated_at<=?", at, t["reason"], ws, t["ref"], at)
    return n


def bury_again(core, c) -> int:
    """After a restore: whatever was deleted since the copy was made is deleted again, before anyone can read it."""
    return bury(c, c.execute("SELECT * FROM tombstone ORDER BY at").fetchall())


def rekey(core, c) -> int:
    """After a restore without the key file: sealed data stays unreadable, sources get new keys, and accounts must sign in again."""
    now, n = core.clock.now(), 0
    for s in c.execute("SELECT * FROM source WHERE revoked_at IS NULL").fetchall():
        if not core.vault.has(s["vault_key"]):
            n += c.execute("UPDATE record SET sealed=NULL,mac='',purged_at=?,purge_reason='Its key was lost with the old computer.' WHERE purged_at IS NULL AND source_id=?", (now, s["id"])).rowcount
            core.vault.new_key(s["vault_key"])
    c.execute("UPDATE account SET status='not_connected',status_detail='Sign in again: the stored sign-in was lost with the old computer.',version=version+1 WHERE status='connected' AND adapter<>'export'")
    return n


def purge_due(core) -> dict:
    """Run on a schedule. Counts what reached its deadline."""
    now = core.clock.now()
    with core.store.tx() as c:
        n = purge(core, c, "r.delete_by IS NOT NULL AND r.delete_by<=?", (now,), "Reached its deletion date.")
        m = c.execute("DELETE FROM metric WHERE delete_by IS NOT NULL AND delete_by<=?", (now,)).rowcount
        if n or m:
            audit.append(c, now, None, "system", "data.expired", "", {"records": n, "metrics": m})
    return {"records": n, "metrics": m}


def revoke_source(core, ws: str, source_key: str, actor: str, reason: str) -> dict:
    """Stop using a source and destroy everything it gave us: records, topics, suggestions, remembered screens, films made from it that are not out, and all of this in every copy."""
    from ..deliver import recall
    from . import assets, copies
    now, reason = core.clock.now(), reason[:300]
    with core.store.tx() as c:
        s = c.execute("SELECT * FROM source WHERE workspace_id=? AND key=?", (ws, source_key)).fetchone()
        if s is None:
            raise NotFound("No such source.")
        c.execute("UPDATE source SET enabled=0,status='revoked',status_detail=?,revoked_at=?,version=version+1 WHERE id=?", (reason, now, s["id"]))
        hit = [r[0] for r in c.execute("SELECT DISTINCT claim_id FROM evidence WHERE source_id=?", (s["id"],))]
        stone = ins(c, "tombstone", id=new_id("tb"), workspace_id=ws, kind="source", ref=source_key, vault_key=s["vault_key"], reason=reason, at=now)
        out = {"records": bury(c, c.execute("SELECT * FROM tombstone WHERE id=?", (stone,)).fetchall())}
        c.execute("UPDATE right_ SET status='denied',conditions=?,version=version+1 WHERE workspace_id=? AND subject_kind='source' AND subject=?", (reason, ws, source_key))
        used = recall.dependents(c, ws, claims=hit, sources=[s["id"]])
        out["films"] = purge_films(core, c, ws, [e["id"] for e in used], reason)
        out["recall"] = recall.open_recall(core, c, ws, "source", source_key, f"{s['name']} may no longer be used: {reason}", actor, claims=hit, sources=[s["id"]]) if used else None
        for a in c.execute("SELECT a.key FROM film f JOIN asset a ON a.id=f.asset_id WHERE f.workspace_id=? AND json_extract(f.want,'$.from.source')=? AND a.status<>'blocked'", (ws, source_key)).fetchall():
            assets.block(core, c, ws, actor, a["key"], f"{s['name']} may no longer be used: {reason}")  # films that were fetched there, with every clip cut from them
        audit.append(c, now, ws, actor, "source.revoked", s["id"], {"source": source_key, "reason": reason, "records": out["records"], "films": out["films"]})
        events.emit(c, now, ws, "sources", s["id"], {"revoked": True})
    core.vault.destroy(s["vault_key"], reason)
    from .. import clips
    from ..viral import board
    clips.tend(core)
    board.tend(core)
    copies.tend(core)
    return out


def purge_films(core, c, ws: str, editions: list[str], reason: str) -> int:
    """Delete the files of these editions, unless the post is still out: then they stay until its withdrawal is confirmed. What was checked and signed stays on record."""
    from ..deliver.recall import OUTSIDE
    now, n = core.clock.now(), 0
    for eid in editions:
        e = c.execute("SELECT * FROM edition WHERE id=? AND workspace_id=? AND files<>'{}'", (eid, ws)).fetchone()
        if e is None or c.execute(f"SELECT 1 FROM op WHERE edition_id=? AND kind='publish' AND state IN({','.join('?' * len(OUTSIDE))})", (eid, *OUTSIDE)).fetchone():
            continue
        for v in json.loads(e["files"]).values():
            ins(c, "tombstone", id=new_id("tb"), workspace_id=ws, kind="file", ref=v["sha256"], vault_key=None, reason=reason, at=now)
        c.execute("UPDATE edition SET files='{}',meta=?,version=version+1,updated_at=? WHERE id=?", (J({**json.loads(e["meta"] or "{}"), "film_deleted": {"at": now, "why": reason}}), now, eid))
        events.emit(c, now, ws, "editions", eid, {"film": "deleted"})
        n += 1
    return n


def purge_exports(root, ws: str, source_key: str) -> int:
    """Remove controlled exports that carry this source's data."""
    n = 0
    for m in root.glob("*/manifest.json") if root.exists() else []:
        d = json.loads(m.read_text("utf-8"))
        if d.get("workspace") == ws and source_key in d.get("sources", []):
            shutil.rmtree(m.parent)
            n += 1
    return n
