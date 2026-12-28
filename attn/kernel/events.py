"""The change feed. A row is written in the same transaction as the change, so a screen can never show an uncommitted one."""
from __future__ import annotations

import json

from .db import J

KEEP = 20_000


def emit(c, at: int, ws: str | None, topic: str, ref: str, body: dict) -> None:
    c.execute("INSERT INTO event(at,workspace_id,topic,ref,body) VALUES(?,?,?,?,?)", (at, ws, topic, ref, J(body)))


def head(c) -> int:
    r = c.execute("SELECT seq FROM sqlite_sequence WHERE name='event'").fetchone()
    return r[0] if r else 0


def since(c, ws: str, cursor: int, limit: int = 500) -> dict:
    """Events after cursor. gap=True tells the client its cursor is too old and it must reload everything."""
    low = c.execute("SELECT min(seq) FROM event").fetchone()[0]
    top = head(c)
    gap = cursor > top or (low is not None and cursor + 1 < low) or (low is None and cursor < top)
    if gap:
        return {"gap": True, "head": top, "events": []}
    rows = c.execute("SELECT * FROM event WHERE seq>? AND (workspace_id=? OR workspace_id IS NULL) ORDER BY seq LIMIT ?",
                     (cursor, ws, limit)).fetchall()
    return {"gap": False, "head": top,
            "events": [{"seq": r["seq"], "at": r["at"], "topic": r["topic"], "ref": r["ref"], "body": json.loads(r["body"])} for r in rows]}


def prune(c, keep: int = KEEP) -> int:
    return c.execute("DELETE FROM event WHERE seq<=?", (head(c) - keep,)).rowcount
