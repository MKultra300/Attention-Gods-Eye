"""Secrets and per-source data keys, kept outside the database and outside history backups.

Destroying a source's key makes every sealed copy of its records unreadable, including copies already inside old
backups. Overwriting a key on an SSD does not promise the flash cells are gone; it does promise the file no longer
holds it. The master key is a 0600 file. Its owner-readable recovery copy is wrapped with the owner passphrase.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .files import save
from .errors import Invalid, KeyDestroyed

_DDL = """
CREATE TABLE IF NOT EXISTS dkey(id TEXT PRIMARY KEY, wrapped BLOB, created_at INTEGER NOT NULL, destroyed_at INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS secret(ws TEXT NOT NULL, name TEXT NOT NULL, sealed BLOB NOT NULL, print TEXT NOT NULL,
  created_at INTEGER NOT NULL, rotated INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(ws,name));
"""


class Vault:
    def __init__(self, home: Path, clock) -> None:
        self.dir, self.clock = Path(home) / "vault", clock
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.master_file, self.path = self.dir / "master.key", self.dir / "keys.db"
        if not self.master_file.exists():
            if self.path.exists():
                raise KeyDestroyed("The vault's master key is missing. Restore it with the owner passphrase.")
            save(self.master_file, os.urandom(32), 0o600)
        self._master = self.master_file.read_bytes()
        if len(self._master) != 32:
            raise KeyDestroyed("The vault's master key is damaged. Restore it with the owner passphrase.")
        self._lock = threading.RLock()
        with self._db() as c:
            c.executescript(_DDL)
        os.chmod(self.path, 0o600)

    @contextmanager
    def _db(self):
        with self._lock:
            c = sqlite3.connect(self.path, timeout=20, autocommit=True)
            try:
                c.execute("PRAGMA journal_mode=DELETE")
                c.execute("PRAGMA secure_delete=ON")
                c.execute("PRAGMA synchronous=FULL")
                yield c
            finally:
                c.close()

    def _seal(self, key: bytes, data: bytes, aad: bytes) -> bytes:
        n = os.urandom(12)
        return n + AESGCM(key).encrypt(n, data, aad)

    def _open(self, key: bytes, blob: bytes, aad: bytes) -> bytes:
        try:
            return AESGCM(key).decrypt(blob[:12], blob[12:], aad)
        except InvalidTag:
            raise Invalid("Stored data failed its integrity check.", "tampered") from None

    # data keys ----------------------------------------------------------------------------
    def new_key(self, id_: str) -> str:
        with self._db() as c:
            c.execute("INSERT OR IGNORE INTO dkey(id,wrapped,created_at) VALUES(?,?,?)",
                      (id_, self._seal(self._master, os.urandom(32), id_.encode()), self.clock.now()))
        return id_

    def _key(self, id_: str) -> bytes:
        with self._db() as c:
            r = c.execute("SELECT wrapped FROM dkey WHERE id=?", (id_,)).fetchone()
        if r is None or r[0] is None:
            raise KeyDestroyed("This data was purged and cannot be read again.")
        return self._open(self._master, r[0], id_.encode())

    def has(self, id_: str) -> bool:
        with self._db() as c:
            r = c.execute("SELECT wrapped FROM dkey WHERE id=?", (id_,)).fetchone()
        return bool(r and r[0])

    def destroy(self, id_: str, reason: str) -> None:
        with self._db() as c:
            c.execute("INSERT OR IGNORE INTO dkey(id,wrapped,created_at) VALUES(?,NULL,?)", (id_, self.clock.now()))
            c.execute("UPDATE dkey SET wrapped=NULL,destroyed_at=COALESCE(destroyed_at,?),reason=? WHERE id=?",
                      (self.clock.now(), reason, id_))
            c.execute("VACUUM")

    def destroyed(self) -> list[dict]:
        with self._db() as c:
            return [{"id": r[0], "at": r[1], "reason": r[2]} for r in
                    c.execute("SELECT id,destroyed_at,reason FROM dkey WHERE wrapped IS NULL ORDER BY id")]

    def seal(self, id_: str, data: bytes, aad: bytes) -> bytes:
        return self._seal(self._key(id_), data, aad)

    def open(self, id_: str, blob: bytes, aad: bytes) -> bytes:
        return self._open(self._key(id_), blob, aad)

    def mac(self, id_: str, data: bytes) -> str:
        """A keyed fingerprint: it detects duplicates now and reveals nothing after the key is gone."""
        return hmac.new(self._key(id_), data, hashlib.sha256).hexdigest()

    # secrets ------------------------------------------------------------------------------
    def put_secret(self, ws: str, name: str, value: str) -> None:
        if not value or len(value) > 20_000:
            raise Invalid("The credential is empty or too long.")
        pr = hmac.new(self._master, value.encode(), hashlib.sha256).hexdigest()[:8]
        with self._db() as c:
            c.execute("INSERT INTO secret VALUES(?,?,?,?,?,0) ON CONFLICT(ws,name) DO UPDATE SET sealed=excluded.sealed,"
                      "print=excluded.print,created_at=excluded.created_at,rotated=rotated+1",
                      (ws, name, self._seal(self._master, value.encode(), f"{ws}/{name}".encode()), pr, self.clock.now()))

    def get_secret(self, ws: str, name: str) -> str:
        with self._db() as c:
            r = c.execute("SELECT sealed FROM secret WHERE ws=? AND name=?", (ws, name)).fetchone()
        if r is None:
            raise KeyDestroyed(f"No credential named {name} is stored for this workspace.", "no_secret")
        return self._open(self._master, r[0], f"{ws}/{name}".encode()).decode()

    def has_secret(self, ws: str, name: str) -> bool:
        with self._db() as c:
            return c.execute("SELECT 1 FROM secret WHERE ws=? AND name=?", (ws, name)).fetchone() is not None

    def delete_secret(self, ws: str, name: str) -> None:
        with self._db() as c:
            c.execute("DELETE FROM secret WHERE ws=? AND name=?", (ws, name))
            c.execute("VACUUM")

    def list_secrets(self, ws: str) -> list[dict]:
        with self._db() as c:
            return [{"name": r[0], "fingerprint": r[1], "stored_at": r[2], "rotations": r[3]} for r in
                    c.execute("SELECT name,print,created_at,rotated FROM secret WHERE ws=? ORDER BY name", (ws,))]
