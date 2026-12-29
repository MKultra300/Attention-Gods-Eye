"""Copies on another disk, and the way back.

Three things live in the backup folder, all locked with a key that only the owner's passphrase opens:

  whole/<time>.attn   the whole database, every 15 minutes, read back and compared after writing
  now.attn            one small file, rewritten within seconds of every decision: what was revoked, stopped, deleted, sent and
                     charged since the last whole copies, and the only copy of the data keys. A key destroyed here is gone from
                     the backup too, so old copies cannot bring deleted data back.
  objects/           finished media, each stored once

and one readable card, `attention-backup.json`. It says which computer holds the installation. When a copy is brought back on
another computer, the card's number goes up. An old computer that wakes up again sees that and stays read-only.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import time
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from . import audit, events, seal, stopfile
from .clock import DAY, HOUR, MINUTE, new_id
from .db import MIGRATIONS, J, Store
from .errors import AttnError, Conflict, Denied, Invalid, NeedsDecision
from .files import digest_of, load_json, save, save_json

CARD, NOW = "attention-backup.json", "now.attn"
EVERY = 15 * MINUTE
KEEP_ALL, KEEP_HOURLY, KEEP_DAILY = 2 * HOUR, DAY, 7 * DAY
KEEP_DAYS = 7  # nothing deleted from the database survives longer than this in a whole copy

# Small tables that decide what is allowed: always taken whole, and replaced whole on the way back.
RULES = ("workspace", "principal", "membership", "owner_key", "grant_", "stop_state", "consent", "tombstone", "source", "right_", "account", "budget", "asset",
         "recall", "setting", "workflow", "change_", "change_event", "package", "proposal", "feature", "feature_kv", "schedule", "experiment", "film")
# Growing tables: only the rows that changed since the older of the last two whole copies.
SINCE = {"story": "updated_at>=:t", "claim": "updated_at>=:t", "claim_history": "at>=:t", "story_claim": "story_id IN(SELECT id FROM story WHERE updated_at>=:t)",
         "evidence": "claim_id IN(SELECT id FROM claim WHERE updated_at>=:t)", "edition": "updated_at>=:t", "edition_dep": "edition_id IN(SELECT id FROM edition WHERE updated_at>=:t)",
         "review": "at>=:t", "approval": "at>=:t OR revoked_at>=:t", "op": "updated_at>=:t", "op_event": "at>=:t", "receipt": "at>=:t", "reservation": "updated_at>=:t",
         "money": "arrived_at>=:t", "stop_event": "committed_at>=:t", "job": "updated_at>=:t", "job_event": "at>=:t", "slot": "COALESCE(finished_at,started_at,slot_at)>=:t",
         "incident": "updated_at>=:t", "incident_job": "incident_id IN(SELECT id FROM incident WHERE updated_at>=:t)", "alert": "at>=:t OR sent_at>=:t", "inbox": "opened_at>=:t OR resolved_at>=:t",
         "forecast": "frozen_at>=:t OR evaluated_at>=:t", "proof": "at>=:t", "share": "at>=:t OR sent_at>=:t"}


def mode(c) -> str:
    """normal, recovering (brought back, read-only until the owner finishes) or replaced (another computer took over)."""
    r = c.execute("SELECT v FROM meta WHERE k='mode'").fetchone()
    return r[0] if r else "normal"


def set_meta(c, k: str, v: str) -> None:
    c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))


def _plain(v: Any) -> Any:
    return {"$b": base64.b64encode(v).decode()} if isinstance(v, bytes) else v


def _back(v: Any) -> Any:
    return base64.b64decode(v["$b"]) if isinstance(v, dict) else v


def _framed(head: dict, body: Iterable[bytes]) -> Iterator[bytes]:
    h = json.dumps(head, sort_keys=True).encode()
    yield len(h).to_bytes(4, "big") + h
    z = zlib.compressobj(1)
    for b in body:
        yield z.compress(b)
    yield z.flush()


def _unframed(parts: Iterator[bytes]) -> tuple[dict, Iterator[bytes]]:
    buf = b""
    for p in parts:
        buf += p
        if len(buf) >= 4 and len(buf) >= 4 + int.from_bytes(buf[:4], "big"):
            break
    n = int.from_bytes(buf[:4], "big")
    if len(buf) < 4 + n:
        raise Invalid("This backup file is damaged or incomplete.", "backup_damaged")

    def body() -> Iterator[bytes]:
        z = zlib.decompressobj()
        yield z.decompress(buf[4 + n:])
        for p in parts:
            yield z.decompress(p)
        yield z.flush()
        if not z.eof:
            raise Invalid("This backup file is damaged or incomplete.", "backup_damaged")
    return json.loads(buf[4:4 + n]), body()


class Backup:
    def __init__(self, core) -> None:
        self.core, self._seen = core, None

    # where, and whose -----------------------------------------------------------------------------------------
    def _meta(self, k: str) -> str | None:
        return self.core.store.val("SELECT v FROM meta WHERE k=?", k)

    @property
    def folder(self) -> Path:
        return Path(self._meta("backup_folder") or self.core.home / "backup")

    def host(self) -> dict:
        """This computer's own number. It lives outside the database, so a copy never carries it to another computer."""
        p = self.core.home / "host.json"
        if not p.exists():
            save_json(p, {"host": new_id("ho"), "generation": 1}, 0o600)
        return load_json(p)

    def card(self) -> dict | None:
        """None: backups were never set up here. Raises OSError or ValueError when the folder cannot be read."""
        if self._meta("backup_folder") is None:
            return None
        return load_json(self.folder / CARD)

    def _key(self) -> bytes:
        return bytes.fromhex(self.core.vault.get_secret("install", "backup"))

    @contextmanager
    def _lock(self, name: str):
        fd = os.open(self.core.home / f"backup-{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def protect(self, phrase: str, folder: str | Path | None = None, by: str = "system") -> dict:
        """Choose the folder and lock it with the owner's passphrase. Also used after a passphrase change or to move the backup."""
        core = self.core
        p = core.store.one("SELECT p.* FROM principal p JOIN membership m ON m.principal_id=p.id WHERE m.role='owner' ORDER BY p.created_at LIMIT 1")
        core.auth._verify_phrase(p, phrase)
        f = Path(folder).expanduser() if folder else self.folder
        if not f.is_absolute():
            raise Invalid("Give the full path of the backup folder.")
        try:
            f.mkdir(parents=True, exist_ok=True)
            save(f / ".attn-test", b"ok")
            (f / ".attn-test").unlink()
        except OSError as e:
            raise Invalid(f"This folder cannot be written: {e.strerror}.", "backup_unreachable") from None
        install = self._meta("install_id") or new_id("in")
        mine = self.host()
        if (f / CARD).exists():
            old = load_json(f / CARD)
            if old["install"] != install:
                raise Conflict("This folder already holds the backup of another installation. Choose an empty folder.")
            if old["host"] != mine["host"] and old["generation"] >= mine["generation"]:
                raise Conflict("Another computer has taken over this installation.", "replaced")
        if not core.vault.has_secret("install", "backup"):
            core.vault.put_secret("install", "backup", os.urandom(32).hex())
        os.chmod(f, 0o700)
        save_json(f / CARD, {"schema": "attn.backup.v1", "install": install, "generation": mine["generation"], "host": mine["host"], "at": core.clock.now(),
                             "wrap": seal.wrap(self._key(), phrase, core.auth._kdf, core.auth.kdf_n)}, 0o600)
        moved = self._meta("backup_folder") not in (None, str(f))
        with core.store.tx() as c:
            set_meta(c, "install_id", install)
            set_meta(c, "backup_folder", str(f))
            set_meta(c, "backup_apart", self._apart())
            if moved:
                set_meta(c, "backup_copies", "[]")
            audit.append(c, core.clock.now(), None, by, "backup.protected", str(f), {})
            events.emit(c, core.clock.now(), None, "backup", "", {})
        self._seen = None
        return self.status()

    def status(self) -> dict:
        """What the app shows. Never raises."""
        core, out = self.core, {"protected": False, "folder": str(self.folder), "problem": None, "copies": [], "last": None, "same_disk": None}
        try:
            card = self.card()
        except (OSError, ValueError) as e:
            return {**out, "protected": True, "problem": f"The backup folder cannot be read ({type(e).__name__})."}
        if card is None:
            return {**out, "problem": "Backups are not set up yet."}
        copies = self.copies()
        out.update(protected=True, copies=copies, last=copies[-1]["at"] if copies else None, same_disk=os.stat(self.folder).st_dev == os.stat(core.home).st_dev,
                   tested=json.loads(self._meta("backup_tested") or "null"), now_at=int((self.folder / NOW).stat().st_mtime * 1000) if (self.folder / NOW).exists() else None)
        if not copies or core.clock.now() - copies[-1]["at"] > 2 * EVERY + 5 * MINUTE:
            out["problem"] = "The newest copy is older than half an hour." if copies else "No copy has been made yet."
        return out

    def standing(self) -> dict | None:
        """Asked before anything is sent: is this still the computer that may act? A dict says why not."""
        try:
            card = self.card()
        except (OSError, ValueError):
            return {"code": "backup.unreachable", "text": "The backup folder cannot be read, so it is not certain that no other computer took over.", "fix": {"label": "Choose the backup folder", "view": "recovery"}}
        if card is None:
            return None
        mine = self.host()
        if card["host"] != mine["host"] and card["generation"] >= mine["generation"]:
            return {"code": "replaced", "text": "Another computer has taken over this installation. This copy stays read-only.", "fix": {"label": "Open recovery", "view": "recovery"}}
        return None

    def watch(self) -> None:
        """Part of the worker's chores: keep the latest decisions on the other disk, and step back when replaced."""
        core = self.core
        s = self.standing()
        if s and s["code"] == "replaced" and mode(core.store.c) != "replaced":
            with core.store.tx() as c:
                set_meta(c, "mode", "replaced")
                audit.append(c, core.clock.now(), None, "system", "install.replaced", "", {})
                events.emit(c, core.clock.now(), None, "mode", "", {"mode": "replaced"})
        elif s is None:
            self.flush()

    # writing -----------------------------------------------------------------------------------------------------
    def _apart(self) -> str:
        """Does the copy lie on another disk than the work itself? It is written down here, so that no page ever waits for a disk that hangs."""
        return "1" if os.stat(self.folder).st_dev != os.stat(self.core.home).st_dev else "0"

    def copies(self) -> list[dict]:
        return json.loads(self._meta("backup_copies") or "[]")

    def _mark(self) -> str:
        c, f = self.core.store.c, [self.core.home / "vault" / "keys.db", stopfile.path(self.core.home)]
        q = c.execute("SELECT (SELECT max(seq) FROM audit),(SELECT count(*) FROM op_event),(SELECT count(*) FROM receipt),(SELECT count(*) FROM money),(SELECT max(updated_at) FROM reservation),"
                      "(SELECT max(updated_at) FROM op),(SELECT max(updated_at) FROM edition),(SELECT max(updated_at) FROM story),(SELECT count(*) FROM tombstone),(SELECT count(*) FROM approval WHERE revoked_at IS NOT NULL),"
                      "(SELECT max(updated_at) FROM setting),(SELECT v FROM meta WHERE k='authority_epoch'),(SELECT v FROM meta WHERE k='backup_copies'),(SELECT count(*) FROM review)").fetchone()
        return digest_of([list(q), [p.stat().st_mtime_ns if p.exists() else 0 for p in f]])

    def flush(self, force: bool = False) -> bool:
        """Rewrite `now.attn` if anything it protects has changed."""
        if self.card() is None or self.standing():
            return False
        if not force and self._mark() == self._seen:
            return False
        with self._lock("now"):
            seen = self._mark()
            seal.lock(self._key(), NOW, _framed({"schema": "attn.now.v1"}, [json.dumps(self._now(), ensure_ascii=False).encode()]), self.folder / NOW)
            self._seen = seen
        if (apart := self._apart()) != self._meta("backup_apart"):
            with self.core.store.tx() as c:
                set_meta(c, "backup_apart", apart)
        return True

    def _now(self) -> dict:
        core, copies = self.core, self.copies()
        base = copies[-2] if len(copies) > 1 else {"at": 0, "audit": 0}
        c = sqlite3.connect(f"file:{core.home / 'attention.db'}?mode=ro", uri=True, autocommit=True, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            c.execute("BEGIN")  # one moment in time for all tables
            take = lambda sql, *a: [{k: _plain(r[k]) for k in r.keys()} for r in c.execute(sql, *a)]
            rows = {t: take(f"SELECT * FROM {t}") for t in RULES}
            rows |= {t: take(f"SELECT * FROM {t} WHERE {w}", {"t": base["at"] - MINUTE}) for t, w in SINCE.items()}
            out = {"rows": rows, "audit": take("SELECT * FROM audit WHERE seq>? ORDER BY seq", (base["audit"],)), "schema": c.execute("PRAGMA user_version").fetchone()[0],
                   "meta": {r["k"]: r["v"] for r in c.execute("SELECT * FROM meta")}}
        finally:
            c.close()
        k, m = sqlite3.connect(core.vault.path, timeout=20), sqlite3.connect(":memory:")
        try:
            k.backup(m)
            out["keys"], out["master"] = base64.b64encode(m.serialize()).decode(), base64.b64encode(core.vault.master_file.read_bytes()).decode()
        finally:
            k.close()
            m.close()
        try:
            out["stops"] = stopfile.read(core.home)
        except stopfile.Unreadable:
            out["stops"] = None
        return out | {"at": core.clock.now(), "wall": time.time_ns() // 1_000_000, "generation": self.host()["generation"]}

    def make(self) -> dict:
        """One whole copy: consistent, checked, locked, read back, and only then counted."""
        core, now = self.core, self.core.clock.now()
        try:
            card = self.card()
        except (OSError, ValueError) as e:
            raise NeedsDecision(f"The backup folder {self.folder} cannot be read ({type(e).__name__}). Connect the disk or choose another folder.", "backup:unreachable") from None
        if card is None:
            raise NeedsDecision("Backups are not set up yet. Choose a folder and enter your password once to lock the copies.", "backup:unprotected")
        s = self.standing()
        if s:
            raise NeedsDecision(s["text"], "backup:" + s["code"])
        with self._lock("whole"):
            work = core.home / "work"
            work.mkdir(exist_ok=True)
            tmp = work / f"copy-{new_id('bk')}.db"
            t0 = time.monotonic()
            try:
                core.store.c.execute("VACUUM INTO ?", (str(tmp),))
                q = sqlite3.connect(tmp)
                try:
                    bad = q.execute("PRAGMA quick_check(1)").fetchone()[0]
                    head = q.execute("SELECT seq,hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone() or (0, audit.GENESIS)
                    schema = q.execute("PRAGMA user_version").fetchone()[0]
                finally:
                    q.close()
                if bad != "ok":
                    raise NeedsDecision(f"The database failed its own check: {bad[:120]}. The older copies are kept.", "backup:database")
                sha = _sha(tmp)
                name = f"whole/{now}.attn"
                info = {"schema": "attn.whole.v1", "at": now, "db_sha256": sha, "db_bytes": tmp.stat().st_size, "schema_version": schema, "audit": list(head)}
                with open(tmp, "rb") as f:
                    size = seal.lock(self._key(), name, _framed(info, seal.pieces(f)), self.folder / name)
                h, body = _unframed(seal.unlock(self._key(), name, self.folder / name))
                again = hashlib.sha256()
                for b in body:
                    again.update(b)
                if again.hexdigest() != sha:
                    raise OSError("The copy on the backup disk differs from the original.")
            finally:
                tmp.unlink(missing_ok=True)
            media = self._media()
            copies = [x for x in self.copies() if x["at"] != now] + [{"at": now, "bytes": size, "audit": head[0], "schema": schema, "seconds": round(time.monotonic() - t0, 2)}]
            keep, drop = thin(copies, now)
            with core.store.tx() as c:
                set_meta(c, "backup_copies", J(keep))
                events.emit(c, now, None, "backup", "", {"at": now})
            for x in drop:
                (self.folder / f"whole/{x['at']}.attn").unlink(missing_ok=True)
        self.flush(True)
        return {"at": now, "bytes": size, "kept": len(keep), "media": media}

    def _media(self) -> dict:
        """Finished files, each once. Files nobody refers to any more leave the backup as well."""
        core, key, want = self.core, self._key(), set()
        for r in core.store.all("SELECT files FROM edition WHERE files<>'{}'"):
            want |= {v["sha256"] for v in json.loads(r["files"]).values() if isinstance(v, dict) and "sha256" in v}
        want |= {r[0] for r in core.store.all("SELECT file FROM package")}
        root, n = self.folder / "objects", 0
        for d in sorted(want):
            src, dst = core.blobs / d[:2] / d, root / d[:2] / f"{d}.attn"
            if src.is_file() and not dst.exists():
                with open(src, "rb") as f:
                    seal.lock(key, f"objects/{d}", seal.pieces(f), dst)
                n += 1
        gone = 0
        for p in root.glob("*/*.attn"):
            if p.stem not in want:
                p.unlink()
                gone += 1
        return {"added": n, "removed": gone, "files": len(want)}

    def rehearse(self) -> dict:
        """Bring the newest copy back into an empty folder, look at it, and throw it away. Proves the backup, not the disk's age."""
        core = self.core
        work = core.home / "work" / new_id("rehearsal")
        try:
            r = restore(self.folder, work, key=self._key(), clock=core.clock, kdf_n=core.auth.kdf_n, rehearsal=True)
            out = {"ok": True, "at": core.clock.now(), "copy_at": r["copy_at"], "decisions": r["decisions"], "seconds": r["seconds"], "skipped": r["skipped"], "media": r["media"]}
        except AttnError as e:
            out = {"ok": False, "at": core.clock.now(), "why": e.message}
        finally:
            shutil.rmtree(work, ignore_errors=True)
        with core.store.tx() as c:
            set_meta(c, "backup_tested", J(out))
            events.emit(c, core.clock.now(), None, "backup", "", {"tested": out["ok"]})
        return out


def _sha(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def thin(copies: list[dict], now: int) -> tuple[list[dict], list[dict]]:
    """Keep every copy of the last two hours, one an hour for a day, one a day for a week."""
    keep, seen = [], set()
    for x in sorted(copies, key=lambda x: -x["at"]):
        age = now - x["at"]
        slot = ("all", x["at"]) if age <= KEEP_ALL else ("h", x["at"] // HOUR) if age <= KEEP_HOURLY else ("d", x["at"] // DAY) if age <= KEEP_DAILY else None
        if slot and slot not in seen:
            seen.add(slot)
            keep.append(x)
    keep.reverse()
    return keep, [x for x in copies if x not in keep]


# the way back ---------------------------------------------------------------------------------------------------------
def look(folder: str | Path) -> dict:
    """What a backup folder says about itself without a passphrase."""
    f = Path(folder).expanduser()
    try:
        card = load_json(f / CARD)
    except (OSError, ValueError):
        raise Invalid("There is no backup of this app in this folder.", "no_backup") from None
    if card.get("schema") != "attn.backup.v1":
        raise Invalid("This backup was written by a version this one does not know.", "backup_unknown")
    return {"card": card, "copies": sorted(int(p.stem) for p in (f / "whole").glob("*.attn") if p.stem.isdigit())}


def restore(folder: str | Path, home: str | Path, phrase: str | None = None, *, key: bytes | None = None, clock=None, kdf_n: int = 2 ** 15, rehearsal: bool = False) -> dict:
    """Bring an installation back into an empty data folder. It starts read-only, stopped, signed out and without any valid authorization."""
    from ..core import Core
    from .authority import Authority
    from .clock import Clock
    t0, clock = time.monotonic(), clock or Clock()
    f, home = Path(folder).expanduser(), Path(home)
    seen = look(f)
    if (home / "attention.db").exists():
        raise Conflict("This data folder is already in use. Choose an empty one.")
    if key is None:
        key = seal.unwrap(seen["card"]["wrap"], phrase or "", Authority(None, clock, kdf_n)._kdf)
        if key is None:
            raise Denied("That password does not open this backup.", "bad_passphrase")
    home.mkdir(parents=True, exist_ok=True)
    os.chmod(home, 0o700)
    skipped, last = [], None
    try:
        _, body = _unframed(seal.unlock(key, NOW, f / NOW))
        last = json.loads(b"".join(body))
    except (OSError, ValueError, AttnError, zlib.error):
        skipped.append("The file with the latest decisions is missing or damaged. Everything after the whole copy must be checked by hand.")
    if last and last["schema"] > Store.migrations(MIGRATIONS)[-1][0]:
        raise Invalid("This backup was written by a newer version. Install that version first.", "backup_newer")
    info = None
    for at in reversed(seen["copies"]):  # the newest copy that opens and checks out
        try:
            info = _whole(f, key, at, home / "attention.db")
            break
        except (OSError, ValueError, AttnError, zlib.error, sqlite3.DatabaseError) as e:
            (home / "attention.db").unlink(missing_ok=True)
            skipped.append(f"Copy {at} was skipped: {getattr(e, 'message', None) or type(e).__name__}.")
    if info is None:
        raise Invalid("No whole copy in this folder could be read. " + " ".join(skipped[-2:]), "backup_damaged")
    if last:
        vault = home / "vault"
        vault.mkdir(exist_ok=True)
        save(vault / "master.key", base64.b64decode(last["master"]), 0o600)
        save(vault / "keys.db", base64.b64decode(last["keys"]), 0o600)
    stopfile.create(home)
    core = Core(home, clock, kdf_n=kdf_n)
    try:
        report = _settle(core, last, info, skipped, rehearsal)
        report["media"] = _bring_media(core, f, key, rehearsal)
        if not rehearsal:
            save_json(home / "host.json", {"host": new_id("ho"), "generation": seen["card"]["generation"] + 1}, 0o600)
            core.vault.put_secret("install", "backup", key.hex())
            with core.store.tx() as c:
                set_meta(c, "backup_folder", str(f))
                set_meta(c, "install_id", seen["card"]["install"])
            try:
                h = core.backup.host()
                save_json(f / CARD, {**seen["card"], "generation": h["generation"], "host": h["host"], "at": clock.now()}, 0o600)
                core.backup.flush(True)
            except OSError as e:
                report["skipped"].append(f"The backup folder could not be marked ({type(e).__name__}): an old computer that starts again would not know it was replaced. Keep it off.")
        return report | {"seconds": round(time.monotonic() - t0, 2)}
    finally:
        core.close()


def adopt(home: str | Path, file: str | Path, at: int, *, clock=None, kdf_n: int = 2 ** 15) -> dict:
    """Back to the database from before an update, with everything decided and sent since then laid over it. It starts read-only,
    like a restored backup, because the newer version may have known things this one cannot read."""
    from ..core import Core
    from .clock import Clock
    home, file, clock = Path(home), Path(file), clock or Clock()
    db = home / "attention.db"
    c = sqlite3.connect(f"file:{file}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        if c.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok" or not audit.verify(c)["ok"]:
            raise Invalid("The copy from before the update is damaged.", "backup_damaged")
        if c.execute("PRAGMA user_version").fetchone()[0] > Store.migrations(MIGRATIONS)[-1][0]:
            raise Invalid("The copy was written by a newer version.", "backup_newer")
        head = audit.head(c)[0]
    except sqlite3.DatabaseError as e:
        raise Invalid(f"The copy from before the update cannot be read ({type(e).__name__}).", "backup_damaged") from None
    finally:
        c.close()
    last, skipped = _latest(db, at, head, clock), []
    skipped += last.pop("skipped")
    aside = home / "aside" / str(clock.now())
    aside.mkdir(parents=True, exist_ok=True)
    os.chmod(home / "aside", 0o700)
    moved = []
    try:
        for x in ("", "-wal", "-shm"):
            if Path(f"{db}{x}").exists():
                os.replace(f"{db}{x}", aside / f"attention.db{x}")
                moved.append(x)
        shutil.copyfile(file, home / ".adopt.db")
        os.chmod(home / ".adopt.db", 0o600)
        os.replace(home / ".adopt.db", db)
        core = Core(home, clock, kdf_n=kdf_n)
        try:
            return _settle(core, last, {"at": at}, skipped, False) | {"aside": str(aside)}
        finally:
            core.close()
    except BaseException:
        for x in ("", "-wal", "-shm"):
            Path(f"{db}{x}").unlink(missing_ok=True)
        for x in moved:
            os.replace(aside / f"attention.db{x}", f"{db}{x}")
        raise


def _latest(db: Path, since: int, seq: int, clock) -> dict:
    """The latest decisions straight from a database that a newer version may have reshaped. What cannot be read is named, not guessed."""
    out, rows = {"skipped": [], "meta": {}, "audit": [], "stops": None, "at": clock.now()}, {}
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=20)
    c.row_factory = sqlite3.Row
    try:
        c.execute("BEGIN")
        for t, w in {**dict.fromkeys(RULES, "1"), **SINCE}.items():
            try:
                rows[t] = [{k: _plain(r[k]) for k in r.keys()} for r in c.execute(f"SELECT * FROM {t} WHERE {w}", {"t": since - MINUTE} if ":t" in w else {})]
            except sqlite3.OperationalError:
                out["skipped"].append(f"What changed in “{t}” since the update cannot be read by this version.")
        out["meta"] = {r["k"]: r["v"] for r in c.execute("SELECT * FROM meta")}
        out["audit"] = [{k: _plain(r[k]) for k in r.keys()} for r in c.execute("SELECT * FROM audit WHERE seq>? ORDER BY seq", (seq,))]
    except sqlite3.DatabaseError as e:
        out["skipped"].append(f"The newer data cannot be read ({type(e).__name__}). Everything after the copy must be checked by hand.")
    finally:
        c.close()
    return out | {"rows": rows}


def _whole(f: Path, key: bytes, at: int, to: Path) -> dict:
    info, body = _unframed(seal.unlock(key, f"whole/{at}.attn", f / f"whole/{at}.attn"))
    h = hashlib.sha256()
    with open(os.open(to, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
        for b in body:
            h.update(b)
            out.write(b)
        out.flush()
        os.fsync(out.fileno())
    if h.hexdigest() != info["db_sha256"]:
        raise Invalid("its content does not match its digest", "backup_damaged")
    c = sqlite3.connect(to)
    c.row_factory = sqlite3.Row
    try:
        if c.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok" or not audit.verify(c)["ok"]:
            raise Invalid("its content failed the check", "backup_damaged")
    finally:
        c.close()
    return info


def _put(c, table: str, rows: list[dict]) -> None:
    cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
    for r in rows:
        r = {k: _back(v) for k, v in r.items() if k in cols}
        c.execute(f"INSERT OR REPLACE INTO {table}({','.join(r)}) VALUES({','.join('?' * len(r))})", list(r.values()))


def _settle(core, last: dict | None, info: dict, skipped: list[str], rehearsal: bool) -> dict:
    """Lay the latest decisions over the whole copy, then take every permission away until the owner gives it again."""
    now, store = core.clock.now(), core.store
    c = store.c
    c.execute("PRAGMA foreign_keys=OFF")  # rows arrive table by table; everything is checked before the commit
    gap = False
    with store.tx() as c:
        if last:
            for t in RULES:
                if t in last["rows"]:
                    c.execute(f"DELETE FROM {t}")
                    _put(c, t, last["rows"][t])
            for t in SINCE:
                _put(c, t, last["rows"].get(t, []))
            seq, h = audit.head(c)
            for r in last["audit"]:
                if r["seq"] <= seq:
                    continue
                if r["seq"] != seq + 1 or r["prev"] != h:
                    gap = True
                    skipped.append(f"Decisions {seq + 1} to {r['seq'] - 1} are missing from the history.")
                    break
                _put(c, "audit", [r])
                seq, h = r["seq"], r["hash"]
            for k in ("backup_copies", "install_id"):
                if k in last["meta"]:
                    set_meta(c, k, last["meta"][k])
            set_meta(c, "authority_epoch", str(max(int(last["meta"].get("authority_epoch", 1)), core.auth.epoch(c))))
        loose = [tuple(r) for r in c.execute("PRAGMA foreign_key_check")]
        for t, rowid, *_ in loose:
            c.execute(f"DELETE FROM {t} WHERE rowid=?", (rowid,))
        if loose:
            skipped.append(f"{len(loose)} rows pointed at something that was not in the copy and were left out.")
        from ..data import records
        buried = records.bury_again(core, c)
        if not last:
            records.rekey(core, c)
        closed = c.execute("UPDATE session SET revoked_at=? WHERE revoked_at IS NULL", (now,)).rowcount
        held = c.execute("SELECT count(*) FROM grant_ WHERE revoked_at IS NULL AND expires_at>?", (now,)).fetchone()[0]
        core.auth.bump_epoch(c, "Brought back from a backup")
        # Work the old computer was doing: nobody holds it now. Deliveries wait for the platform's answer.
        c.execute("UPDATE job SET state='queued',lease_owner=NULL,lease_until=NULL,fence=fence+1,updated_at=? WHERE state='leased'", (now,))
        ops = [dict(r) for r in c.execute("SELECT id,state FROM op WHERE state IN('planned','dispatching','unknown','uploaded','processing')")]
        why = "Brought back from a backup. The platform is asked first; then check and send again."
        for o in ops:
            if o["state"] in ("planned", "dispatching"):
                sent = c.execute("SELECT 1 FROM op_event WHERE op_id=? AND json_extract(detail,'$.commit')='upload'", (o["id"],)).fetchone()
                to = "unknown" if sent else "held"  # the last piece may have arrived: only the platform can say
                c.execute("UPDATE op SET state=?,hold_reason=?,updated_at=? WHERE id=?", (to, why, now, o["id"]))
                n = c.execute("SELECT COALESCE(max(seq),0)+1 FROM op_event WHERE op_id=?", (o["id"],)).fetchone()[0]
                c.execute("INSERT INTO op_event VALUES(?,?,?,?,?,?)", (o["id"], n, now, o["state"], to, J({"why": why, "codes": ["restored"]})))
        c.execute("UPDATE share SET state='unclear',said='Brought back from a backup. It may be there. Look before you send it again.' WHERE state='sending'")
        c.execute("UPDATE share SET state='refused',said='Brought back from a backup. It was not sent.' WHERE state='waiting'")
        c.execute("UPDATE op SET dispatched_at=COALESCE(dispatched_at,updated_at) WHERE state='ready' AND kind='publish'")  # by hand: it may have been posted since this copy was made, so the person is asked and nothing is offered twice
        set_meta(c, "mode", "recovering")
        c.execute("DELETE FROM meta WHERE k='release_standing'")  # what was allowed in advance on the old computer is asked again on this one
        c.execute("DELETE FROM heartbeat")
        lost = max(0, last["at"] - info["at"]) if last else None
        body = {"copy_at": info["at"], "latest_at": last["at"] if last else None, "sessions_closed": closed, "authorizations_suspended": held, "deliveries_held": len(ops), "buried": buried, "gap": gap}
        set_meta(c, "restored", J({"at": now, **body, "skipped": skipped}))
        audit.append(c, now, None, "system", "install.restored", "", body)
        events.emit(c, now, None, "mode", "", {"mode": "recovering"})
    c.execute("PRAGMA foreign_keys=ON")
    core.anchor.create()
    core.anchor.update(store.c)
    if last and last.get("stops"):
        for s, e in last["stops"].items():
            stopfile.put(core.home, s, e["epoch"], e["stopped"], e["by"], e["reason"], e["at"])
        core.stop.sync()
    if not rehearsal:
        core.stop.stop("install", "system", "recovery", "Brought back from a backup. Look at the recovery page, then resume.")
    records.purge_due(core)
    core.anchor.update(store.c)
    v = audit.verify(store.c)
    if not v["ok"]:
        raise Invalid(f"The history of this copy is damaged at decision {v['bad_seq']}.", "backup_damaged")
    return {**body, "decisions": v["count"], "skipped": skipped, "may_miss_ms": lost}


def _bring_media(core, f: Path, key: bytes, rehearsal: bool) -> dict:
    """Finished files come back too; a rehearsal opens only the newest few to keep it short."""
    want = [r[0] for r in core.store.all("SELECT file FROM package ORDER BY added_at DESC")]  # added features first: without them the app is not the same
    for r in core.store.all("SELECT files FROM edition WHERE files<>'{}' AND state NOT IN('withdrawn','failed') ORDER BY updated_at DESC"):
        want += [v["sha256"] for v in json.loads(r["files"]).values() if isinstance(v, dict) and "sha256" in v]
    want, ok, missing = list(dict.fromkeys(want)), 0, 0
    for d in want[:6] if rehearsal else want:
        src, dst = f / "objects" / d[:2] / f"{d}.attn", core.blobs / d[:2] / d
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            h, part = hashlib.sha256(), dst.with_suffix(".part")
            with open(part, "wb") as out:
                for b in seal.unlock(key, f"objects/{d}", src):
                    h.update(b)
                    out.write(b)
            if h.hexdigest() != d:
                raise Invalid("digest", "backup_damaged")
            part.replace(dst)
            ok += 1
        except (OSError, AttnError):
            dst.with_suffix(".part").unlink(missing_ok=True)
            missing += 1
    return {"back": ok, "missing": missing, "listed": len(want)}
