"""The one database. Every write runs inside tx(): BEGIN IMMEDIATE, then all or nothing."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .errors import Conflict, NotFound

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def J(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


class Store:
    def __init__(self, path: Path, clock) -> None:
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._all: dict[int, tuple[sqlite3.Connection, threading.Thread]] = {}
        self._lock, self.closed = threading.Lock(), False

    @property
    def c(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            if self.closed:
                raise sqlite3.ProgrammingError("The database is closed.")
            c = sqlite3.connect(self.path, timeout=20, autocommit=True, check_same_thread=False)
            c.row_factory = sqlite3.Row
            for p in ("journal_mode=WAL", "synchronous=FULL", "fullfsync=ON", "checkpoint_fullfsync=ON", "foreign_keys=ON", "secure_delete=ON"):  # fullfsync counts on a Mac: there a plain sync stops at the memory of the disk
                c.execute(f"PRAGMA {p}")
            self._local.c = c
            with self._lock:
                self._all[id(c)] = (c, threading.current_thread())
        return c

    def release_thread(self) -> None:
        c = getattr(self._local, "c", None)
        if c is not None:
            self._local.c = None
            with self._lock:
                self._all.pop(id(c), None)
            c.close()

    def close(self) -> None:
        """No new connections. Another thread's connection is closed only when that thread has ended: closing it in the middle of a query crashes the process."""
        self.closed = True
        self.release_thread()
        with self._lock:
            gone = [k for k, (_, t) in self._all.items() if not t.is_alive()]
            for k in gone:
                self._all.pop(k)[0].close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.c
        if c.in_transaction:
            raise RuntimeError("A transaction is already open on this thread; pass its connection instead.")
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        c.execute("COMMIT")

    # reads ------------------------------------------------------------------------------
    def one(self, sql: str, *a) -> sqlite3.Row | None:
        return self.c.execute(sql, a).fetchone()

    def all(self, sql: str, *a) -> list[sqlite3.Row]:
        return self.c.execute(sql, a).fetchall()

    def val(self, sql: str, *a) -> Any:
        r = self.c.execute(sql, a).fetchone()
        return r[0] if r else None

    # schema -----------------------------------------------------------------------------
    def schema_version(self) -> int:
        return self.c.execute("PRAGMA user_version").fetchone()[0]

    @staticmethod
    def migrations(folder: Path = MIGRATIONS) -> list[tuple[int, Path]]:
        out = [(int(re.match(r"(\d+)_", p.name)[1]), p) for p in sorted(folder.glob("[0-9]*_*.sql"))]
        if not out or [n for n, _ in out] != list(range(1, len(out) + 1)):
            raise RuntimeError("Migrations must be numbered 1..n with no gaps.")
        return out

    def migrate(self, folder: Path = MIGRATIONS) -> list[int]:
        done = []
        plan = self.migrations(folder)
        # The gateway sets this when every later change of the data was made so that this version can still work with it.
        if self.schema_version() > max(plan[-1][0], int(os.environ.get("ATTN_SCHEMA_OK") or 0)):
            raise RuntimeError("This data was written by a newer version. Install that version or restore its backup.")
        for n, path in plan:
            if n <= self.schema_version():
                continue
            c = self.c
            c.execute("BEGIN IMMEDIATE")
            try:
                if self.schema_version() < n:
                    for stmt in split_sql(path.read_text()):
                        c.execute(stmt)
                    c.execute(f"PRAGMA user_version={n}")
                    done.append(n)
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")
        return done

    # settings carry a version so two tabs cannot overwrite each other -------------------------
    def setting(self, ws: str, k: str, default: Any = None) -> tuple[Any, int]:
        r = self.one("SELECT v,version FROM setting WHERE workspace_id=? AND k=?", ws, k)
        return (json.loads(r["v"]), r["version"]) if r else (default, 0)

    def put_setting(self, c, ws: str, k: str, v: Any, expect: int, by: str) -> int:
        if expect == 0:
            cur = c.execute("INSERT INTO setting VALUES(?,?,?,1,?,?) ON CONFLICT DO NOTHING", (ws, k, J(v), by, self.clock.now()))
        else:
            cur = c.execute("UPDATE setting SET v=?,version=version+1,updated_by=?,updated_at=? WHERE workspace_id=? AND k=? AND version=?",
                            (J(v), by, self.clock.now(), ws, k, expect))
        if cur.rowcount != 1:
            raise Conflict("Someone changed this after you opened it. Your change was not saved; review the new version first.")
        return expect + 1


def ins(c, table: str, **f) -> str:
    """Insert by column name. dict and list values are stored as JSON."""
    v = [J(x) if isinstance(x, (dict, list, tuple)) else int(x) if isinstance(x, bool) else x for x in f.values()]
    c.execute(f"INSERT INTO {table}({','.join(f)}) VALUES({','.join('?' * len(f))})", v)
    return f.get("id", "")


def split_sql(text: str) -> list[str]:
    out, buf = [], ""
    for line in text.splitlines(True):
        buf += line
        if sqlite3.complete_statement(buf):
            if re.sub(r"--[^\n]*", "", buf).strip():
                out.append(buf)
            buf = ""
    if re.sub(r"--[^\n]*", "", buf).strip():
        raise ValueError("Unfinished SQL at the end of a migration.")
    return out


def row(c, table: str, ws: str, id_: str) -> sqlite3.Row:
    """Fetch by id inside one workspace. Another workspace's id looks the same as a missing one."""
    r = c.execute(f"SELECT * FROM {table} WHERE id=? AND workspace_id=?", (id_, ws)).fetchone()
    if r is None:
        raise NotFound(f"No such {table.strip('_')} in this workspace.")
    return r


def bump(c, table: str, ws: str, id_: str, expect: int | None, **fields) -> int:
    """Versioned update. expect=None is for the system's own writes, which already hold the lock."""
    sets = ",".join(f"{k}=?" for k in fields)
    sql = f"UPDATE {table} SET {sets},version=version+1 WHERE id=? AND workspace_id=?"
    args = [*fields.values(), id_, ws]
    if expect is not None:
        sql += " AND version=?"
        args.append(expect)
    if c.execute(sql, args).rowcount != 1:
        row(c, table, ws, id_)
        raise Conflict("Someone changed this after you opened it. Your change was not saved; review the new version first.")
    return c.execute(f"SELECT version FROM {table} WHERE id=?", (id_,)).fetchone()[0]
