"""Local review plane. Nothing in this module has an upload, billing or shell adapter."""

from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
LANG = dict(en="English", ko="Korean", vi="Vietnamese", ja="Japanese", hi="Hindi")
MARKETS = dict(
    en="United States", ko="South Korea", vi="Vietnam", ja="Japan", hi="India"
)
CHANNELS = ["YouTube Shorts", "TikTok", "Instagram", "Facebook Reels", "Podcast"]
SPACES = ("studio", "lab")
ROLES = {
    "viewer": set(),
    "service": {"health"},
    "reviewer": {"note", "hold"},
    "operator": {
        "render",
        "stop",
        "pause",
        "note",
        "hold",
        "correct",
        "trial",
        "reject",
        "propose",
        "backup",
        "recall",
    },
    "owner": {
        "unpause",
        "render",
        "audit",
        "stop",
        "pause",
        "note",
        "hold",
        "correct",
        "trial",
        "reject",
        "propose",
        "apply",
        "undo",
        "resume",
        "revoke",
        "backup",
        "recall",
    },
}
DEFAULT = dict(
    channel=CHANNELS[0],
    mode="Review",
    languages=list(LANG),
    zone="UTC",
    hour=12,
    limit=0,
    review=True,
    captionSpeed=16,
    feature=False,
)


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(x):
    return hashlib.sha256(x).hexdigest()


def media_hash(language):
    return digest(
        b"".join(
            hashlib.sha256((ROOT / f"media/{language}.{ext}").read_bytes()).digest()
            for ext in ["mp4", "jpg", "vtt", "json"]
        )
    )


def source_digest():
    files = [
        *ROOT.glob("*.py"),
        *ROOT.glob("web/*"),
        *ROOT.glob("tests/*.py"),
        ROOT / "evidence/story.json",
        ROOT / "evidence/media.json",
        *ROOT.glob("media/*.py"),
    ]
    return digest(
        encode(
            {
                str(f.relative_to(ROOT)): digest(f.read_bytes())
                for f in sorted(files)
                if f.is_file()
            }
        ).encode()
    )


def validate(config):
    if (
        set(config) != set(DEFAULT)
        or config["mode"] not in ("Observe", "Review")
        or config["review"] is not True
    ):
        raise ValueError("Review cannot be bypassed")
    langs = config["languages"]
    if (
        not isinstance(langs, list)
        or not langs
        or any(type(x) != str or x not in LANG for x in langs)
        or len(set(langs)) != len(langs)
    ):
        raise ValueError("Choose each mapped language once")
    if (
        config["channel"] not in CHANNELS
        or type(config["limit"]) != int
        or config["limit"] != 0
    ):
        raise ValueError("No budget or account grant")
    if (
        type(config["hour"]) != int
        or not 0 <= config["hour"] < 24
        or type(config["feature"]) != bool
        or type(config["captionSpeed"]) != int
        or not 5 <= config["captionSpeed"] <= 30
    ):
        raise ValueError("Invalid hour or caption threshold")
    try:
        ZoneInfo(config["zone"])
    except (ValueError, TypeError, ZoneInfoNotFoundError):
        raise ValueError("Unknown time zone")


def plan(current, request):
    if not isinstance(request, str) or not re.fullmatch(
        r"[a-zA-Z 0-9,.!?-]{3,200}", request
    ):
        raise ValueError("Use a short caption speed request")
    match = re.fullmatch(
        r"(?i)(?:please )?(?:add|compare|highlight|flag|show|check) (?:fast )?caption(?:s| speed)?(?: (?:over|above|at) (\d{1,2})(?: cps| characters per second)?)?[.!]?",
        request.strip(),
    )
    if not match:
        raise ValueError(
            "Outside the trial language. Try “Flag captions over 14 cps”. No code was executed."
        )
    trial = {**current, "captionSpeed": int(match[1] or 16), "feature": True}
    validate(trial)
    return trial


class Desk:
    def __init__(self, base):
        from safety import Safety
        from audit import Audit
        from render_queue import RenderQueue

        self.base = Path(base)
        self.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.base / "desk.sqlite"
        self.audit = Audit(self.base / "audit.sqlite")
        self.renders = RenderQueue(self.base / "renders")
        self.safety = Safety(str(self.base / "safety.sqlite"))
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS accounts(space,role,keyhash,PRIMARY KEY(space,role));
            CREATE TABLE IF NOT EXISTS tickets(hash PRIMARY KEY,expiry);
            CREATE TABLE IF NOT EXISTS sessions(hash PRIMARY KEY,space,role,expiry);
            CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,space,stamp,actor,action,detail);
            CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY,space,config,prior INTEGER);
            CREATE TABLE IF NOT EXISTS offers(space PRIMARY KEY,proposed,base,proof,expires);
            CREATE TABLE IF NOT EXISTS edits(space,lang,status,title,version,PRIMARY KEY(space,lang));
            """)
            for w in SPACES:
                if not db.execute(
                    "SELECT 1 FROM versions WHERE space=?", (w,)
                ).fetchone():
                    db.execute(
                        "INSERT INTO versions(space,config) VALUES(?,?)",
                        (w, encode(DEFAULT)),
                    )
                for role in ROLES:
                    if not db.execute(
                        "SELECT 1 FROM accounts WHERE space=? AND role=?", (w, role)
                    ).fetchone():
                        self.rotate(db, w, role)

    def connect(self):
        return sqlite3.connect(self.path, timeout=1)

    def rotate(self, db, w, role):
        if w not in SPACES or role not in ROLES:
            raise ValueError("Unknown role")
        key = secrets.token_urlsafe(32)
        path = self.base / f"{w}-{role}.key"
        with path.open("w") as f:
            path.chmod(0o600)
            f.write(key)
        db.execute(
            "INSERT OR REPLACE INTO accounts VALUES(?,?,?)",
            (w, role, digest(key.encode())),
        )
        if w == "studio" and role == "operator":
            db.execute("DELETE FROM tickets")
        db.execute("DELETE FROM sessions WHERE space=? AND role=?", (w, role))

    def launch_ticket(self, key):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self.check_key(db, "studio", "operator", key)
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM tickets")
            db.execute(
                "INSERT INTO tickets VALUES(?,?)",
                (digest(token.encode()), time.time() + 60),
            )
        return token

    def claim_ticket(self, ticket):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if (
                db.execute(
                    "DELETE FROM tickets WHERE hash=? AND expiry>?",
                    (digest(ticket.encode()), time.time()),
                ).rowcount
                != 1
            ):
                raise PermissionError("Reopen the desktop icon to sign in again")
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expiry<=?", (time.time(),))
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?)",
                (digest(token.encode()), "studio", "operator", time.time() + 28800),
            )
        return token

    def login(self, w, role, key):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self.check_key(db, w, role, key)
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expiry<=?", (time.time(),))
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?)",
                (digest(token.encode()), w, role, time.time() + 28800),
            )
        return token

    def check_key(self, db, w, role, key):
        result = db.execute(
            "SELECT keyhash FROM accounts WHERE space=? AND role=?", (w, role)
        ).fetchone()
        if not result or not hmac.compare_digest(digest(key.encode()), result[0]):
            raise PermissionError("Check access key")

    def identity(self, db, token):
        row = db.execute(
            "SELECT space,role FROM sessions WHERE hash=? AND expiry>?",
            (digest(token.encode()), time.time()),
        ).fetchone()
        if not row:
            raise PermissionError("Sign in again")
        return row

    def version(self, db, w):
        ident, data, prior = db.execute(
            "SELECT id,config,prior FROM versions WHERE space=? ORDER BY id DESC LIMIT 1",
            (w,),
        ).fetchone()
        return ident, json.loads(data), prior

    def read(self, token):
        with self.connect() as db:
            db.execute("BEGIN")
            w, role = self.identity(db, token)
            if role == "service":
                raise PermissionError("Health access only")
            version, cfg, prior = self.version(db, w)
            edits = {
                lang: dict(status=status, title=title, version=v)
                for lang, status, title, v in db.execute(
                    "SELECT lang,status,title,version FROM edits WHERE space=?", (w,)
                )
            }
            offer = db.execute(
                "SELECT proposed,proof,expires FROM offers WHERE space=?", (w,)
            ).fetchone()
            history = [
                dict(id=i, at=t, actor=a, action=x, detail=d)
                for i, t, a, x, d in db.execute(
                    "SELECT id,stamp,actor,action,detail FROM history WHERE space=? ORDER BY id DESC LIMIT 100",
                    (w,),
                )
            ]
            return dict(
                renders=self.renders.state(w),
                audit=self.audit.state(w),
                space=w,
                role=role,
                allowed=sorted(ROLES[role]),
                version=version,
                config=cfg,
                prior=prior,
                edits=edits,
                offer=dict(
                    config=json.loads(offer[0]), proof=offer[1], expires=offer[2]
                )
                if offer
                else None,
                history=history,
                safe=self.safety.state(w),
            )

    def act(self, token, data):
        action = data["action"]
        if action == "stop":
            # Safety latch is independent of version comparisons and slow review operations.
            with self.connect() as db:
                w, role = self.identity(db, token)
                if action not in ROLES[role]:
                    raise PermissionError("Stop permission required")
                return self.safety.stop(w, role)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            w, role = self.identity(db, token)
            if action not in ROLES[role] or role == "service":
                raise PermissionError("Action outside your role")
            ver, cfg, prior = self.version(db, w)
            epoch = data.get("epoch")
            if (
                type(epoch) != int
                or epoch != self.safety.state(w)["epoch"]
                or ver != data.get("version")
            ):
                raise ValueError("State changed. Refresh and review again.")
            detail = ""
            if action == "resume":
                self.check_key(db, w, "owner", data["key"])
                return self.safety.resume(w, role, epoch)
            if action == "unpause":
                self.check_key(db, w, "owner", data["key"])
                if data["channel"] not in CHANNELS:
                    raise ValueError("Unknown channel")
                return self.safety.unpause(w, role, data["channel"], epoch)
            if action == "pause":
                if data["channel"] not in CHANNELS:
                    raise ValueError("Unknown channel")
                return self.safety.pause(w, role, data["channel"], epoch)
            if action == "backup":
                return self.backup(w)
            if action == "render":
                lang = data["lang"]
                if (
                    lang not in LANG
                    or cfg["mode"] != "Review"
                    or lang not in cfg["languages"]
                ):
                    raise ValueError("Unmapped or observe-only edition")
                if db.execute(
                    "SELECT 1 FROM edits WHERE space=? AND status='Recalled'", (w,)
                ).fetchone():
                    raise ValueError("Shared media recalled")
                if (
                    media_hash(lang)
                    != json.loads((ROOT / "evidence/media.json").read_text())[lang]
                ):
                    raise ValueError("Media mismatch")
                self.safety.invalidate(w, role, epoch)
                self.renders.queue(w, lang)
                detail = lang
            elif action == "audit":
                self.check_key(db, w, "owner", data["key"])
                if data["op"] not in ("enable", "disable", "queue", "remove"):
                    raise ValueError("Unsupported audit operation")
                if db.execute(
                    "SELECT 1 FROM edits WHERE space=? AND status='Recalled'", (w,)
                ).fetchone() and data["op"] in ("queue", "enable"):
                    raise ValueError("Recalled editions cannot be audited")
                self.safety.invalidate(w, role, epoch)
                self.audit.command(w, data["op"], data.get("threshold"))
                detail = data["op"]
            elif action == "revoke":
                self.check_key(db, w, "owner", data["key"])
                if data["role"] not in ROLES:
                    raise ValueError("Unknown role")
                self.safety.invalidate(w, role, epoch)
                self.rotate(db, w, data["role"])
                detail = data["role"]
            elif action in ("trial", "propose"):
                proposed = (
                    plan(cfg, data["request"])
                    if action == "trial"
                    else {**cfg, **data["changes"]}
                )
                validate(proposed)
                if action == "propose" and set(data["changes"]) - {
                    "mode",
                    "channel",
                    "languages",
                    "hour",
                    "zone",
                }:
                    raise ValueError("Outside routing scope")
                nonce = secrets.token_hex(16)
                proof = (
                    digest(encode([source_digest(), w, ver, proposed, nonce]).encode())
                    + nonce
                )
                db.execute(
                    "INSERT OR REPLACE INTO offers VALUES(?,?,?,?,?)",
                    (w, encode(proposed), ver, proof, time.time() + 1800),
                )
                detail = proof[:12]
            elif action == "reject":
                db.execute("DELETE FROM offers WHERE space=?", (w,))
            elif action in ("apply", "undo"):
                self.check_key(db, w, "owner", data["key"])
                if action == "apply":
                    row = db.execute(
                        "SELECT proposed,base,proof,expires FROM offers WHERE space=?",
                        (w,),
                    ).fetchone()
                    if (
                        not row
                        or row[1] != ver
                        or not hmac.compare_digest(row[2], data["proof"])
                        or time.time() >= row[3]
                    ):
                        raise ValueError("Expired or revised proposal")
                    nxt = json.loads(row[0])
                    if (
                        digest(
                            encode([source_digest(), w, ver, nxt, row[2][64:]]).encode()
                        )
                        != row[2][:64]
                    ):
                        raise ValueError("Build or configuration changed")
                    detail = row[2][:12]
                    prev = ver
                else:
                    row = db.execute(
                        "SELECT config,prior FROM versions WHERE space=? AND id=?",
                        (w, prior),
                    ).fetchone()
                    if not row:
                        raise ValueError("No older version")
                    nxt, prev = json.loads(row[0]), row[1]
                    detail = str(prior)
                validate(nxt)
                db.execute(
                    "INSERT INTO versions(space,config,prior) VALUES(?,?,?)",
                    (w, encode(nxt), prev),
                )
                db.execute("DELETE FROM offers WHERE space=?", (w,))
            elif action in ("hold", "correct", "recall", "note"):
                languages = list(LANG) if action == "recall" else [data["lang"]]
                for lang in languages:
                    if lang not in LANG:
                        raise ValueError("Unmapped language")
                    old = db.execute(
                        "SELECT title,version,status FROM edits WHERE space=? AND lang=?",
                        (w, lang),
                    ).fetchone()
                    title, v, prev = old or ("", 0, "Review")
                    if action == "correct":
                        title = data["title"].strip()
                        if not 3 <= len(title) <= 110 or re.search(
                            r"(?i)(?:https?:|[<>\x00-\x1f]|ignore |instruction|system prompt|publish now)",
                            title,
                        ):
                            raise ValueError(
                                "Use a short plain title without links or instructions"
                            )
                        if data["voice"] != "silent":
                            raise ValueError("No voice rights on file")
                    status = {
                        "hold": "Held",
                        "correct": "Recheck",
                        "recall": "Recalled",
                        "note": prev,
                    }[action]
                    if prev == "Recalled":
                        status = prev
                    db.execute(
                        "INSERT OR REPLACE INTO edits VALUES(?,?,?,?,?)",
                        (w, lang, status, title, v + 1),
                    )
                detail = ",".join(languages)
                if action == "note":
                    if data["reason"] not in (
                        "Accuracy",
                        "Timing",
                        "Language",
                        "Consent",
                        "Originality",
                        "Readability",
                    ):
                        raise ValueError("Unknown reason")
                    detail += " · " + data["reason"]
            else:
                raise ValueError("Unsupported operation")
            if action == "recall" and self.audit.state(w)["enabled"]:
                self.audit.command(w, "disable")
            if action not in ("revoke", "audit", "render"):
                self.safety.invalidate(w, role, epoch)
            if action == "recall":
                self.renders.revoke(w)
            db.execute(
                "INSERT INTO history(space,stamp,actor,action,detail) VALUES(?,?,?,?,?)",
                (w, now(), role, action, detail),
            )
            return {"ok": True}

    def backup(self, w):
        # Preserve only editorial work. Never serialize bearer material, latches or grants.
        with self.connect() as db:
            db.execute("BEGIN")
            data = dict(
                at=now(),
                space=w,
                versions=db.execute(
                    "SELECT id,config,prior FROM versions WHERE space=?", (w,)
                ).fetchall(),
                edits=db.execute(
                    "SELECT lang,status,title,version FROM edits WHERE space=?", (w,)
                ).fetchall(),
                history=db.execute(
                    "SELECT stamp,actor,action,detail FROM history WHERE space=?", (w,)
                ).fetchall(),
            )
        encoded = encode(data).encode()
        key = self.base / "recovery.key"
        if not key.exists():
            with key.open("xb") as f:
                key.chmod(0o600)
                f.write(secrets.token_bytes(32))
        result = {
            "payload": data,
            "mac": hmac.digest(key.read_bytes(), encoded, "sha256").hex(),
        }
        tmp = self.base / (w + ".pending")
        tmp.write_text(encode(result))
        tmp.replace(self.base / (w + ".snapshot"))
        return dict(at=data["at"], hash=digest(encoded))

    def recover(self, w):
        obj = json.loads((self.base / (w + ".snapshot")).read_text())
        data = obj["payload"]
        expected = hmac.digest(
            (self.base / "recovery.key").read_bytes(), encode(data).encode(), "sha256"
        ).hex()
        if not hmac.compare_digest(expected, obj["mac"]) or data["space"] != w:
            raise ValueError("Recovery proof mismatch")
        return data
