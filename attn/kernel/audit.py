"""Append-only, hash-chained record of decisions, written in the same transaction as the decision.

A small anchor file outside the database remembers how far the chain had got. If the database comes back
shorter than its anchor (an old copy was put in place), the difference is visible and publishing holds.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .files import load_json, digest_of, save_json
from .db import J
from .errors import Invalid

GENESIS = "0" * 64
_BAD_KEY = re.compile(r"(?i)^(pass(phrase|word)?|secret|token|authorization|cookie|api_?key|refresh_token|access_token|client_secret|seed|private_key)$")
_BAD_VAL = re.compile(r"(?i)(bearer\s+[a-z0-9._-]{16,}|ya29\.[\w-]{10,}|sk-[a-z0-9-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY)")


def assert_clean(obj, path: str = "") -> None:
    """Refuse to record anything that looks like a credential."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _BAD_KEY.match(str(k)) and v not in (None, "", False, True):
                raise Invalid(f"A secret may not be recorded ({path}{k}).")
            assert_clean(v, f"{path}{k}.")
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            assert_clean(v, path)
    elif isinstance(obj, str) and _BAD_VAL.search(obj):
        raise Invalid(f"A secret may not be recorded (inside {path or 'text'}).")


def _rec(seq, at, ws, actor, action, ref, body, prev) -> dict:
    return {"seq": seq, "at": at, "ws": ws, "actor": actor, "action": action, "ref": ref, "body": body, "prev": prev}


def head(c) -> tuple[int, str]:
    r = c.execute("SELECT seq,hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
    return (r["seq"], r["hash"]) if r else (0, GENESIS)


def append(c, at: int, ws: str | None, actor: str, action: str, ref: str, body: dict) -> int:
    assert_clean(body)
    seq, prev = head(c)
    rec = _rec(seq + 1, at, ws, actor, action, ref, body, prev)
    c.execute("INSERT INTO audit VALUES(?,?,?,?,?,?,?,?,?)", (seq + 1, at, ws, actor, action, ref, J(body), prev, digest_of(rec)))
    return seq + 1


def verify(c) -> dict:
    prev, n = GENESIS, 0
    for r in c.execute("SELECT * FROM audit ORDER BY seq"):
        n += 1
        rec = _rec(r["seq"], r["at"], r["workspace_id"], r["actor"], r["action"], r["ref"], json.loads(r["body"]), r["prev"])
        if r["seq"] != n or r["prev"] != prev or r["hash"] != digest_of(rec):
            return {"ok": False, "count": n, "bad_seq": r["seq"]}
        prev = r["hash"]
    return {"ok": True, "count": n, "bad_seq": None}


class Anchor:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def create(self) -> None:
        save_json(self.path, {"seq": 0, "hash": ""}, 0o600)

    def update(self, c) -> None:
        seq, h = head(c)
        old = load_json(self.path) if self.path.exists() else {"seq": 0}
        if seq > old["seq"]:
            save_json(self.path, {"seq": seq, "hash": h}, 0o600)

    def accept(self, c) -> None:
        """The owner looked at the history and takes it as it is. Used only by the recovery page."""
        seq, h = head(c)
        save_json(self.path, {"seq": seq, "hash": h}, 0o600)

    def problem(self, c) -> str | None:
        if not self.path.exists():
            return "The history anchor is missing."
        a = load_json(self.path)
        if a["seq"] == 0:
            return None
        r = c.execute("SELECT hash FROM audit WHERE seq=?", (a["seq"],)).fetchone()
        if r is None:
            return f"The database is older than its anchor (decision {a['seq']} is missing)."
        return None if r["hash"] == a["hash"] else "The database history differs from its anchor."
