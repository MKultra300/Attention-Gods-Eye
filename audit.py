"""Local caption-width review. No credentials, publisher, billing, or network clients."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import unicodedata

MEDIA = Path(__file__).resolve().parent / "media"
PINS = {
    "en": "0de5119ec70b392cb3cefee5669fe146cbdcc1d6de2136f3a64d1997a72946cd",
    "ko": "b5a6d602ec7d66226a51ff82b3f89a5f9e859cd93825a5bb2df77685e06a0d83",
    "vi": "b3d186fc677ae7aed23214c3d8e25c12ecab16c9d26a110ed2c516cf6c38f347",
    "ja": "3bf85000481c17a6d516e06f0a83765294c082ad3dd96042330534394a8b1867",
    "hi": "b4d9436e3325d0f3b83cd50260c4e9d9f1e8198e1e88f9917d9bab023d364bb5",
}
RULE = "columns-1"
MIGRATIONS = (
    (
        """CREATE TABLE line_schema(version INTEGER NOT NULL)""",
        """INSERT INTO line_schema VALUES(1)""",
        """CREATE TABLE line_settings(
        space TEXT PRIMARY KEY, enabled INTEGER DEFAULT 0, removed INTEGER DEFAULT 0,
        threshold INTEGER DEFAULT 20, generation INTEGER DEFAULT 1, revision INTEGER DEFAULT 0)""",
        """CREATE TABLE line_jobs(
        id INTEGER PRIMARY KEY, space TEXT, generation INTEGER, threshold INTEGER,
        lang TEXT, source TEXT, rule TEXT, status TEXT, created TEXT, finished TEXT,
        findings TEXT DEFAULT '[]',
        UNIQUE(space,generation,threshold,lang,source,rule))""",
        """CREATE INDEX line_pending ON line_jobs(space,status,id)""",
    ),
    (
        """ALTER TABLE line_jobs ADD COLUMN widest INTEGER""",
        """ALTER TABLE line_jobs ADD COLUMN issue TEXT""",
        """CREATE TABLE line_events(
        space TEXT, revision INTEGER, at TEXT, action TEXT, threshold INTEGER,
        PRIMARY KEY(space,revision))""",
        """UPDATE line_schema SET version=2""",
    ),
)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _migrate(db, target=len(MIGRATIONS)):
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='line_schema'"
    ).fetchone()
    version = (
        db.execute("SELECT version FROM line_schema").fetchone()[0] if exists else 0
    )
    if version not in range(target + 1):
        raise ValueError("Unsupported caption audit schema")
    for migration in MIGRATIONS[version:target]:
        for statement in migration:
            db.execute(statement)


def columns(line):
    """Estimate text-cell width, not pixels or spoken duration."""
    return sum(
        2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        for char in unicodedata.normalize("NFC", line)
        if unicodedata.category(char) not in ("Mn", "Me", "Cf")
    )


def _inspect(job):
    lang = job["lang"]
    if job["rule"] != RULE or PINS.get(lang) != job["source"]:
        raise ValueError("Revision unavailable")
    parts = []
    for extension in ("json", "vtt"):
        path = MEDIA / f"{lang}.{extension}"
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing caption file")
        with path.open("rb") as stream:
            parts.append(stream.read(65537))
    if sha256(b"\0".join(parts)).hexdigest() != job["source"]:
        raise ValueError("Source changed")
    segments = json.loads(parts[0])["segments"]
    expected = (
        "WEBVTT\n\n"
        + "\n\n".join(
            f"00:00:{seg['start']:02}.000 --> 00:00:{seg['end']:02}.000\n{seg['text']}"
            for seg in segments
        )
        + "\n"
    )
    if parts[1].decode() != expected:
        raise ValueError("Timing or text mismatch")
    over, widest = [], 0
    for seg in segments:
        for number, line in enumerate(seg["text"].splitlines(), 1):
            width = columns(line)
            widest = max(width, widest)
            if width > job["threshold"]:
                over.append(dict(start=seg["start"], line=number, width=width))
    return over, widest


class Audit:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as db:
            _migrate(db)
            db.executemany(
                "INSERT OR IGNORE INTO line_settings(space) VALUES(?)",
                [("studio",), ("lab",)],
            )

    @contextmanager
    def _transaction(self, write=True):
        db = sqlite3.connect(self.path, timeout=1)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    @staticmethod
    def _settings(db, space):
        if space not in ("studio", "lab"):
            raise ValueError("Unknown workspace")
        return db.execute(
            "SELECT * FROM line_settings WHERE space=?", (space,)
        ).fetchone()

    @staticmethod
    def _log(db, space, action):
        db.execute(
            "UPDATE line_settings SET revision=revision+1 WHERE space=?", (space,)
        )
        db.execute(
            """INSERT INTO line_events SELECT space,revision,?,?,threshold FROM line_settings
        WHERE space=?""",
            (_now(), action, space),
        )

    def _state(self, db, space):
        settings = dict(self._settings(db, space))
        settings["enabled"] = bool(settings["enabled"])
        settings["removed"] = bool(settings["removed"])
        settings["pending"] = db.execute(
            "SELECT count(*) FROM line_jobs WHERE space=? AND status='queued'", (space,)
        ).fetchone()[0]
        jobs = []
        for row in db.execute(
            """SELECT * FROM line_jobs WHERE space=?
                ORDER BY created DESC,id ASC LIMIT 20""",
            (space,),
        ):
            item = dict(row)
            item["over"] = json.loads(item.pop("findings"))
            jobs.append(item)
        settings["jobs"] = jobs
        settings["history"] = [
            dict(r)
            for r in db.execute(
                "SELECT * FROM line_events WHERE space=? ORDER BY revision DESC LIMIT 20",
                (space,),
            )
        ]
        return settings

    def state(self, space):
        with self._transaction(False) as db:
            return self._state(db, space)

    def command(self, space, op, threshold=None):
        if threshold is not None and (
            op != "enable" or type(threshold) is not int or not 8 <= threshold <= 64
        ):
            raise ValueError("Enable with an integer limit from 8 to 64 columns")
        with self._transaction() as db:
            settings = self._settings(db, space)
            limit = settings["threshold"]
            if op == "enable":
                desired = limit if threshold is None else threshold
                if settings["enabled"] and limit == desired:
                    return self._state(db, space)
                db.execute(
                    """UPDATE line_settings SET enabled=1,threshold=?,generation=generation+removed,
                        removed=0 WHERE space=?""",
                    (desired, space),
                )
            elif op == "disable":
                if not settings["enabled"]:
                    return self._state(db, space)
                db.execute("UPDATE line_settings SET enabled=0 WHERE space=?", (space,))
            elif op == "remove":
                if settings["removed"]:
                    return self._state(db, space)
                db.execute(
                    "UPDATE line_settings SET enabled=0,removed=1 WHERE space=?",
                    (space,),
                )
                db.execute(
                    """UPDATE line_jobs SET status='cancelled',finished=?
                        WHERE space=? AND status='queued'""",
                    (_now(), space),
                )
            elif op == "queue":
                if not settings["enabled"]:
                    raise ValueError("Enable the caption audit first")
                stamp = _now()
                batch = [
                    (space, settings["generation"], limit, lang, pin, RULE, stamp)
                    for lang, pin in PINS.items()
                ]
                inserted = db.executemany(
                    """INSERT INTO line_jobs(space,generation,threshold,
                        lang,source,rule,created,status) VALUES(?,?,?,?,?,?,?,'queued')
                        ON CONFLICT DO NOTHING""",
                    batch,
                ).rowcount
                if not inserted:
                    return self._state(db, space)
                if self._state(db, space)["pending"] > len(PINS):
                    raise ValueError("Finish the existing five-edition batch first")
            else:
                raise ValueError("Unknown audit operation")
            self._log(db, space, op)
            return self._state(db, space)

    def tick(self, space):
        with self._transaction() as db:
            if self._settings(db, space)["enabled"]:
                job = db.execute(
                    """SELECT * FROM line_jobs WHERE space=? AND status='queued'
                        ORDER BY id LIMIT 1""",
                    (space,),
                ).fetchone()
                if job:
                    try:
                        over, widest = _inspect(job)
                        status, issue = "complete", None
                    except (OSError, ValueError, KeyError, TypeError):
                        status, issue, over, widest = (
                            "failed",
                            "Check caption source and timing",
                            [],
                            None,
                        )
                    db.execute(
                        """UPDATE line_jobs SET status=?,issue=?,findings=?,widest=?,finished=?
                            WHERE id=? AND space=?""",
                        (
                            status,
                            issue,
                            json.dumps(over),
                            widest,
                            _now(),
                            job["id"],
                            space,
                        ),
                    )
                    self._log(db, space, status)
            return self._state(db, space)
