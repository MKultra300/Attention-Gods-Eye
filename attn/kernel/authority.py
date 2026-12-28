"""Who may do what. Default deny, checked on the server every time.

A role lets a person use a control. It never lets anything leave the building: publishing and spending also need a
grant, a small document signed with the owner's key. The key is derived from the owner's passphrase each time and is
never stored, so no job, builder or model can write itself more authority.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from . import audit, events, pack
from .files import stable, digest
from .clock import DAY, MINUTE, new_id
from .db import J
from .errors import Conflict, Denied, Invalid, NotFound

READ = {"view"}
REVIEW = READ | {"stop", "review.write", "feature.use"}
OPERATE = REVIEW | {"story.write", "edition.write", "edition.approve", "incident.write", "recall.write", "change.propose",
                    "workflow.write", "experiment.write", "export", "proof.run", "source.run", "op.cancel"}
OWN = OPERATE | {"resume", "account.write", "budget.write", "grant.issue", "grant.revoke", "member.write", "secret.write",
                 "rights.write", "workflow.activate", "change.approve", "experiment.approve", "settings.write", "backup", "restore",
                 "money.write", "audit.view", "session.revoke_any"}
ROLES = {"readonly": READ, "reviewer": REVIEW, "operator": OPERATE, "owner": OWN, "service": set()}
STEP_UP = {"resume", "budget.write", "grant.issue", "member.write", "secret.write", "change.approve", "restore", "account.write",
           "workflow.activate", "rights.write", "session.revoke_any"}
ALL_PERMS = set().union(*ROLES.values())

GRANT_ACTIONS = {"publish", "withdraw", "approve", "spend", "schedule"}
MAY = {"publish": "publish", "withdraw": "take posts down", "approve": "approve editions", "spend": "spend money", "schedule": "plan posts"}
VISIBILITY = ("private", "unlisted", "public")
SESSION_MS, IDLE_MS, STEP_UP_MS, LOCK_MS, MAX_FAILS = 30 * DAY, 14 * DAY, 5 * MINUTE, 5 * MINUTE, 5
MAX_GRANT_DAYS, MIN_PASSPHRASE = 90, 12


@dataclass
class Decision:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    grant_id: str | None = None
    limits: dict = field(default_factory=dict)


class Authority:
    def __init__(self, store, clock, kdf_n: int = 2 ** 15) -> None:
        self.store, self.clock, self.kdf_n = store, clock, kdf_n

    # passphrases and the owner key ------------------------------------------------------------
    def _kdf(self, phrase: str, salt: bytes, n: int | None = None) -> bytes:
        return hashlib.scrypt(phrase.encode(), salt=salt, n=n or self.kdf_n, r=8, p=1, maxmem=256 << 20, dklen=32)

    @staticmethod
    def _strong(phrase: str) -> None:
        if len(phrase) < MIN_PASSPHRASE or len(set(phrase)) < 5:
            raise Invalid(f"Use at least {MIN_PASSPHRASE} characters, and not the same one again and again.", "short", field="phrase")

    def _owner_key(self, ws: str, phrase: str) -> tuple[Ed25519PrivateKey, str]:
        k = self.store.one("SELECT * FROM owner_key WHERE workspace_id=? AND retired_at IS NULL", ws)
        if k is None:
            raise Denied("This workspace has no owner key.")
        sk = Ed25519PrivateKey.from_private_bytes(self._kdf(phrase, bytes.fromhex(k["salt"]), json.loads(k["kdf"])["n"]))
        if sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex() != k["public"]:
            raise Denied("That is not the owner password.", "bad_passphrase")
        return sk, k["id"]

    def _counted(self, pid: str, phrase: str) -> None:
        """A wrong passphrase counts the same wherever it is typed: after five, every place waits."""
        try:
            self._verify_phrase(self.store.one("SELECT * FROM principal WHERE id=?", pid), phrase)
        except Denied as e:
            raise e if e.code == "locked" else Denied("That is not the owner password.", "bad_passphrase") from None

    def sign(self, token: str, phrase: str, ws: str, doc: dict) -> dict:
        """Owner signature over a document. Used for grants and for release and feature approvals."""
        s = self.require(token, ws, "grant.issue", step_up=False)
        if s["role"] != "owner":
            raise Denied("Only the owner can sign.")
        self._counted(s["principal_id"], phrase)
        sk, kid = self._owner_key(ws, phrase)
        return {"alg": "ed25519", "key_id": kid, "sig": base64.b64encode(sk.sign(stable(doc))).decode()}

    def sign_release(self, token: str, phrase: str, ws: str, doc: dict) -> dict:
        """Owner signature for the gateway: which builder is trusted, which package may run. Marked with its purpose, so that a
        publishing permission can never pass as a release or the other way round. Signed with the key of the installation."""
        mark = {pack.TRUST: pack.TRUST_MARK, pack.APPROVAL: pack.APPROVAL_MARK}.get(doc.get("schema"))
        if mark is None:
            raise Invalid("Only trust and approval documents are signed here.")
        s = self.require(token, ws, "change.approve", step_up=False)
        if s["role"] != "owner":
            raise Denied("Only the owner can sign.")
        self._counted(s["principal_id"], phrase)
        sk, _ = self._owner_key(self.release_key()["workspace"], phrase)
        return {"doc": doc, "sig": base64.b64encode(sk.sign(mark + pack.canon(doc))).decode()}

    def release_key(self) -> dict:
        """Which installation this is, and the public key its owner signs software with: the one of the first workspace."""
        k = self.store.one("SELECT k.* FROM owner_key k JOIN workspace w ON w.id=k.workspace_id WHERE k.retired_at IS NULL ORDER BY w.created_at,w.rowid LIMIT 1")
        if k is None:
            raise Denied("This installation has no owner yet.")
        install = self.store.val("SELECT v FROM meta WHERE k='install_id'")
        if install is None:
            with self.store.tx() as c:
                c.execute("INSERT INTO meta VALUES('install_id',?) ON CONFLICT(k) DO NOTHING", (new_id("in"),))
                install = c.execute("SELECT v FROM meta WHERE k='install_id'").fetchone()[0]
        return {"install": install, "public": bytes.fromhex(k["public"]), "workspace": k["workspace_id"], "salt": k["salt"], "n": json.loads(k["kdf"])["n"]}

    def verify(self, c, ws: str, doc: dict, sig: dict) -> bool:
        k = c.execute("SELECT public FROM owner_key WHERE id=? AND workspace_id=? AND retired_at IS NULL",
                      (sig.get("key_id"), ws)).fetchone()
        if k is None or sig.get("alg") != "ed25519":
            return False
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(k["public"])).verify(base64.b64decode(sig["sig"], validate=True), stable(doc))
            return True
        except (InvalidSignature, ValueError, KeyError):
            return False

    # people ---------------------------------------------------------------------------------------
    def _principal(self, c, name: str, login: str | None, phrase: str | None, kind: str) -> str:
        pid, salt = new_id("pr"), os.urandom(16)
        if login is not None:
            login = login.strip().lower()
            if not login:
                raise Invalid("Type a name.", "missing", field="name")
            if c.execute("SELECT 1 FROM principal WHERE login=?", (login,)).fetchone():
                raise Conflict(f"Somebody already signs in as “{login}”. Give this person another sign-in name.", "taken", field="login")
        c.execute("INSERT INTO principal(id,kind,name,login,pw_salt,pw_hash,created_at) VALUES(?,?,?,?,?,?,?)",
                  (pid, kind, name.strip()[:80] or "Unnamed", login, salt if phrase else None,
                   self._kdf(phrase, salt) if phrase else None, self.clock.now()))
        return pid

    def setup_owner(self, ws_name: str, tz: str, name: str, login: str, phrase: str, practice: bool = False) -> tuple[str, str]:
        """The first owner of this installation. The check is inside the transaction, so of ten people pressing at once one wins."""
        self._strong(phrase)
        with self.store.tx() as c:
            if c.execute("SELECT 1 FROM workspace LIMIT 1").fetchone():
                raise Conflict("This installation already has an owner. Sign in instead.", "already")
            pid = self._principal(c, name, login, phrase, "human")
            return self._workspace(c, pid, phrase, ws_name, tz, practice), pid

    def add_workspace(self, token: str, ws: str, phrase: str, ws_name: str, tz: str, practice: bool = False) -> str:
        """A further workspace of the same owner. Nothing is shared: not the accounts, the members, the authorizations or the keys."""
        s = self.require(token, ws, "member.write")
        self._verify_phrase(self.store.one("SELECT * FROM principal WHERE id=?", s["principal_id"]), phrase)
        with self.store.tx() as c:
            return self._workspace(c, s["principal_id"], phrase, ws_name, tz, practice)

    def _workspace(self, c, pid: str, phrase: str, name: str, tz: str, practice: bool) -> str:
        if not name.strip():
            raise Invalid("Give the workspace a name.")
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            raise Invalid("Unknown time zone.") from None
        now, ws, salt = self.clock.now(), new_id("ws"), os.urandom(16)
        pub = Ed25519PrivateKey.from_private_bytes(self._kdf(phrase, salt)).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        c.execute("INSERT INTO workspace(id,name,tz,created_at,practice) VALUES(?,?,?,?,?)", (ws, name.strip()[:80], tz, now, int(practice)))
        c.execute("INSERT INTO membership VALUES(?,?,'owner','[\"en\"]')", (ws, pid))
        c.execute("INSERT INTO owner_key VALUES(?,?,?,?,?,?,?,NULL)", (new_id("ok"), ws, pid, pub.hex(), salt.hex(), J({"kdf": "scrypt", "n": self.kdf_n}), now))
        svc = self._principal(c, "Autopilot", None, None, "service")
        c.execute("INSERT INTO membership VALUES(?,?,'service','[]')", (ws, svc))
        audit.append(c, now, ws, pid, "workspace.created", ws, {"name": name, "practice": practice})
        return ws

    def add_member(self, token: str, ws: str, name: str, login: str, phrase: str, role: str, langs: list[str] | None = None) -> str:
        s = self.require(token, ws, "member.write")
        if role not in ("operator", "reviewer", "readonly"):
            raise Denied("A workspace has one owner. New people can be operator, reviewer or read-only.")
        self._strong(phrase)
        with self.store.tx() as c:
            pid = self._principal(c, name, login, phrase, "human")
            c.execute("INSERT INTO membership VALUES(?,?,?,?)", (ws, pid, role, J(langs or [])))
            audit.append(c, self.clock.now(), ws, s["principal_id"], "member.added", pid, {"role": role, "langs": langs or []})
            events.emit(c, self.clock.now(), ws, "members", pid, {})
        return pid

    def disable_member(self, token: str, ws: str, pid: str) -> None:
        s = self.require(token, ws, "member.write")
        with self.store.tx() as c:
            m = c.execute("SELECT role FROM membership WHERE workspace_id=? AND principal_id=?", (ws, pid)).fetchone()
            if m is None:
                raise NotFound("No such person in this workspace.")
            if m["role"] == "owner":
                raise Denied("The owner cannot be removed.")
            now = self.clock.now()
            c.execute("DELETE FROM membership WHERE workspace_id=? AND principal_id=?", (ws, pid))
            c.execute("UPDATE grant_ SET revoked_at=?,revoke_reason='member removed' WHERE workspace_id=? AND principal_id=? AND revoked_at IS NULL",
                      (now, ws, pid))
            if not c.execute("SELECT 1 FROM membership WHERE principal_id=?", (pid,)).fetchone():
                c.execute("UPDATE principal SET disabled_at=? WHERE id=?", (now, pid))
                c.execute("UPDATE session SET revoked_at=? WHERE principal_id=? AND revoked_at IS NULL", (now, pid))
            audit.append(c, now, ws, s["principal_id"], "member.removed", pid, {})
            events.emit(c, now, ws, "members", pid, {})

    def service(self, ws: str) -> str:
        return self.store.val("SELECT principal_id FROM membership WHERE workspace_id=? AND role='service'", ws)

    # sessions ----------------------------------------------------------------------------------------
    def alone(self) -> bool:
        """Only one person can sign in here. Then the password is enough."""
        return self.store.val("SELECT count(*) FROM principal WHERE kind='human' AND disabled_at IS NULL") == 1

    def _person(self, name: str):
        """Who wants to sign in: the only person there is, the one with this sign-in name, or the only one with this name."""
        people, name = self.store.all("SELECT * FROM principal WHERE kind='human' AND disabled_at IS NULL"), name.strip().lower()
        if not name:
            if len(people) != 1:
                raise Invalid("Type your name too.", "missing", field="login")
            return people[0]
        same = [p for p in people if p["login"] == name] or [p for p in people if p["name"].lower() == name]
        return same[0] if len(same) == 1 else None

    def _verify_phrase(self, p, phrase: str, named: bool = False) -> None:
        now, wrong = self.clock.now(), Denied("The name or the password is wrong." if named else "That is not the right password.", "bad_login")
        if p is None or p["pw_hash"] is None or p["disabled_at"]:
            self._kdf(phrase, b"\0" * 16)  # same cost whether or not the name exists
            raise wrong
        if p["locked_until"] > now:
            raise Denied("Too many wrong tries. Wait five minutes.", "locked")
        if not hmac.compare_digest(self._kdf(phrase, p["pw_salt"]), p["pw_hash"]):
            with self.store.tx() as c:
                fails = c.execute("UPDATE principal SET fails=fails+1 WHERE id=? RETURNING fails", (p["id"],)).fetchone()[0]
                if fails >= MAX_FAILS:
                    c.execute("UPDATE principal SET fails=0,locked_until=? WHERE id=?", (now + LOCK_MS, p["id"]))
                    audit.append(c, now, None, p["id"], "login.locked", p["id"], {})
            raise wrong
        if p["fails"]:
            with self.store.tx() as c:
                c.execute("UPDATE principal SET fails=0 WHERE id=?", (p["id"],))

    def login(self, login: str, phrase: str, device: str) -> dict:
        p = self._person(login)
        self._verify_phrase(p, phrase, bool(login.strip()))
        now, token, csrf = self.clock.now(), secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        h = digest(token)
        with self.store.tx() as c:
            c.execute("INSERT INTO session VALUES(?,?,?,?,?,?,?,0,NULL)", (h, p["id"], csrf, device[:80], now, now + SESSION_MS, now))
            audit.append(c, now, None, p["id"], "session.opened", h[:12], {"device": device[:80]})
        return {"token": token, "csrf": csrf, "id": h, "principal_id": p["id"]}

    def session(self, token: str | None) -> dict | None:
        if not token:
            return None
        now, h = self.clock.now(), digest(token)
        s = self.store.one("SELECT s.*,p.name,p.disabled_at FROM session s JOIN principal p ON p.id=s.principal_id WHERE id_hash=?", h)
        if s is None or s["revoked_at"] or s["disabled_at"] or s["expires_at"] <= now or s["last_seen"] + IDLE_MS <= now:
            return None
        if now - s["last_seen"] > 10 * MINUTE:
            with self.store.tx() as c:
                c.execute("UPDATE session SET last_seen=? WHERE id_hash=?", (now, h))
        return {"id": h, "principal_id": s["principal_id"], "name": s["name"], "csrf": s["csrf"], "device": s["device"],
                "stepped_up": s["stepup_until"] > now, "stepup_until": s["stepup_until"]}

    def step_up(self, token: str, phrase: str) -> int:
        s = self.session(token)
        if s is None:
            raise Denied("Sign in first.", "signed_out")
        self._verify_phrase(self.store.one("SELECT * FROM principal WHERE id=?", s["principal_id"]), phrase)
        until = self.clock.now() + STEP_UP_MS
        with self.store.tx() as c:
            c.execute("UPDATE session SET stepup_until=? WHERE id_hash=?", (until, s["id"]))
        return until

    def revoke_session(self, token: str, session_id: str) -> None:
        s = self.session(token)
        if s is None:
            raise Denied("Sign in first.", "signed_out")
        with self.store.tx() as c:
            t = c.execute("SELECT principal_id FROM session WHERE id_hash=?", (session_id,)).fetchone()
            if t is None or t["principal_id"] != s["principal_id"]:
                raise NotFound("No such session.")
            c.execute("UPDATE session SET revoked_at=? WHERE id_hash=? AND revoked_at IS NULL", (self.clock.now(), session_id))
            audit.append(c, self.clock.now(), None, s["principal_id"], "session.revoked", session_id[:12], {})

    def revoke_member_sessions(self, token: str, ws: str, pid: str) -> int:
        s = self.require(token, ws, "session.revoke_any")
        with self.store.tx() as c:
            if not c.execute("SELECT 1 FROM membership WHERE workspace_id=? AND principal_id=?", (ws, pid)).fetchone():
                raise NotFound("No such person in this workspace.")
            n = c.execute("UPDATE session SET revoked_at=? WHERE principal_id=? AND revoked_at IS NULL AND id_hash<>?",
                          (self.clock.now(), pid, s["id"])).rowcount
            audit.append(c, self.clock.now(), ws, s["principal_id"], "session.revoked_all", pid, {"count": n})
        return n

    def change_phrase(self, token: str, old: str, new: str, keep_grants: bool = True) -> dict:
        """A new passphrase, a new signing key, every other session closed. Authorizations and software approvals that are still valid
        are signed again with the new key, or all of them end if the old passphrase may be known to someone else (keep_grants=False)."""
        s = self.session(token)
        if s is None:
            raise Denied("Sign in first.", "signed_out")
        p = self.store.one("SELECT * FROM principal WHERE id=?", s["principal_id"])
        self._verify_phrase(p, old)
        self._strong(new)
        if new == old:
            raise Invalid("The new password is the same as the old one.")
        now, salt, signed, ended, first = self.clock.now(), os.urandom(16), 0, 0, self.release_key()
        owned = self.store.all("SELECT workspace_id FROM membership WHERE principal_id=? AND role='owner'", p["id"])
        keys = {}
        for r in owned:
            self._owner_key(r[0], old)  # the old key must still open, or nothing changes
            ks = os.urandom(16)
            keys[r[0]] = (new_id("ok"), ks, Ed25519PrivateKey.from_private_bytes(self._kdf(new, ks)))
        with self.store.tx() as c:
            c.execute("UPDATE principal SET pw_salt=?,pw_hash=? WHERE id=?", (salt, self._kdf(new, salt), p["id"]))
            for ws, (kid, ks, sk) in keys.items():
                live = [g for g in c.execute("SELECT * FROM grant_ WHERE workspace_id=? AND revoked_at IS NULL AND expires_at>? AND epoch=?", (ws, now, self.epoch(c))).fetchall()
                        if self.verify(c, ws, json.loads(g["doc"]), json.loads(g["signature"]))]
                c.execute("UPDATE owner_key SET retired_at=? WHERE workspace_id=? AND retired_at IS NULL", (now, ws))
                c.execute("INSERT INTO owner_key VALUES(?,?,?,?,?,?,?,NULL)", (kid, ws, p["id"], sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex(), ks.hex(), J({"kdf": "scrypt", "n": self.kdf_n}), now))
                for g in live:
                    if keep_grants:
                        sig = {"alg": "ed25519", "key_id": kid, "sig": base64.b64encode(sk.sign(stable(json.loads(g["doc"])))).decode()}
                        c.execute("UPDATE grant_ SET signature=? WHERE id=?", (J(sig), g["id"]))
                        signed += 1
                    else:
                        c.execute("UPDATE grant_ SET revoked_at=?,revoke_reason='password changed' WHERE id=?", (now, g["id"]))
                        ended += 1
            if first["workspace"] in keys:
                a, b = self._software(c, first["public"], keys[first["workspace"]][2] if keep_grants else None)
                signed, ended = signed + a, ended + b
            closed = c.execute("UPDATE session SET revoked_at=? WHERE principal_id=? AND revoked_at IS NULL AND id_hash<>?", (now, p["id"], s["id"])).rowcount
            audit.append(c, now, None, p["id"], "credential.rotated", p["id"], {"sessions_closed": closed, "authorizations_signed_again": signed, "authorizations_ended": ended})
        return {"sessions_closed": closed, "signed_again": signed, "ended": ended}

    def _software(self, c, old: bytes, sk) -> tuple[int, int]:
        """Everything the old key had signed about software: trusted publishers, the standing permission, approvals in use or waiting.
        Only what really carries the old signature is signed again. Without a new key all of it ends."""
        marks, done, ended = {pack.TRUST: pack.TRUST_MARK, pack.APPROVAL: pack.APPROVAL_MARK}, 0, 0

        def again(text: str) -> str | None:
            try:
                d = json.loads(text)
                mark = marks[d["doc"]["schema"]] + pack.canon(d["doc"])
                Ed25519PublicKey.from_public_bytes(old).verify(base64.b64decode(d["sig"], validate=True), mark)
            except (InvalidSignature, ValueError, KeyError, TypeError):
                return None
            return J({"doc": d["doc"], "sig": base64.b64encode(sk.sign(mark)).decode()}) if sk else None
        for r in c.execute("SELECT k,v FROM meta WHERE k IN('release_trust','release_standing') AND v<>'null'").fetchall():
            new = again(r["v"])
            c.execute("UPDATE meta SET v=? WHERE k=?", (new or "null", r["k"]))
            done, ended = done + bool(new), ended + (not new)
        for r in c.execute("SELECT id,approval FROM change_ WHERE approval IS NOT NULL AND approval<>'null' AND state NOT IN('undone','cancelled','returned','refused')").fetchall():
            new = again(r["approval"])
            c.execute("UPDATE change_ SET approval=? WHERE id=?", (new, r["id"]))
            done, ended = done + bool(new), ended + (not new)
        return done, ended

    # permission ------------------------------------------------------------------------------------------
    def role(self, ws: str, pid: str) -> str | None:
        return self.store.val("SELECT role FROM membership WHERE workspace_id=? AND principal_id=?", ws, pid)

    def require(self, token: str | None, ws: str, perm: str, step_up: bool | None = None) -> dict:
        s = self.session(token)
        if s is None:
            raise Denied("Sign in first.", "signed_out")
        role = self.role(ws, s["principal_id"])
        if role is None:
            raise Denied("You do not belong to this workspace.")
        if perm not in ROLES[role]:
            raise Denied(f"Your role ({role}) cannot do this.", "role")
        if (perm in STEP_UP if step_up is None else step_up) and not s["stepped_up"]:
            raise Denied("Enter your password again to do this.", "step_up")
        return {**s, "role": role}

    # grants ----------------------------------------------------------------------------------------------
    def epoch(self, c) -> int:
        r = c.execute("SELECT v FROM meta WHERE k='authority_epoch'").fetchone()
        return int(r[0]) if r else 1

    def bump_epoch(self, c, why: str) -> int:
        """Suspends every existing grant until the owner signs again. Used after a restore."""
        e = self.epoch(c) + 1
        c.execute("INSERT INTO meta VALUES('authority_epoch',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(e),))
        audit.append(c, self.clock.now(), None, "system", "authority.suspended", str(e), {"why": why})
        return e

    def issue_grant(self, token: str, phrase: str, ws: str, principal: str, action: str, account: str, *, environment: str,
                    visibility: list[str], languages: list[str], limits: dict, starts_at: int, expires_at: int) -> dict:
        s = self.require(token, ws, "grant.issue", step_up=False)
        now = self.clock.now()
        if action not in GRANT_ACTIONS or environment not in ("live", "test"):
            raise Invalid("Unknown action or environment.")
        if not visibility or any(v not in VISIBILITY for v in visibility) or not languages:
            raise Invalid("Choose at least one visibility and one language.")
        if expires_at <= now or expires_at - now > MAX_GRANT_DAYS * DAY:
            raise Invalid(f"A grant must end within {MAX_GRANT_DAYS} days.")
        if action == "spend":
            if not isinstance(limits.get("spend_micro"), int) or limits["spend_micro"] <= 0:
                raise Invalid("A spending grant needs a money limit.")
        elif not (isinstance(limits.get("per_day"), int) and isinstance(limits.get("total"), int)
                  and 0 < limits["per_day"] <= 100 and 0 < limits["total"] <= 5000):
            raise Invalid("Set how many a day and how many in total.")
        if environment == "live" and account == "*":
            raise Invalid("Live authority names one account.")
        if not self.role(ws, principal):
            raise Invalid("The person or service is not in this workspace.")
        gid = new_id("gr")
        doc = {"schema": "attn.grant.v1", "id": gid, "workspace": ws, "principal": principal, "action": action, "account": account,
               "environment": environment, "visibility": sorted(set(visibility)), "languages": sorted(set(languages)), "limits": limits,
               "starts_at": starts_at, "expires_at": expires_at, "epoch": self.epoch(self.store.c), "nonce": secrets.token_hex(8)}
        sig = self.sign(token, phrase, ws, doc)
        with self.store.tx() as c:
            c.execute("INSERT INTO grant_ VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)",
                      (gid, ws, principal, action, account, J(doc), J(sig), doc["epoch"], starts_at, expires_at, now))
            audit.append(c, now, ws, s["principal_id"], "grant.issued", gid, {k: doc[k] for k in
                         ("principal", "action", "account", "environment", "visibility", "languages", "limits", "expires_at")})
            events.emit(c, now, ws, "authority", gid, {})
        return doc

    def revoke_grant(self, token: str, ws: str, gid: str, reason: str) -> None:
        s = self.require(token, ws, "grant.revoke")
        with self.store.tx() as c:
            if c.execute("UPDATE grant_ SET revoked_at=?,revoke_reason=? WHERE id=? AND workspace_id=? AND revoked_at IS NULL",
                         (self.clock.now(), reason[:200], gid, ws)).rowcount != 1:
                raise NotFound("No such active grant.")
            audit.append(c, self.clock.now(), ws, s["principal_id"], "grant.revoked", gid, {"reason": reason[:200]})
            events.emit(c, self.clock.now(), ws, "authority", gid, {})

    def check(self, c, *, ws: str, principal: str, action: str, account: str, environment: str, visibility: str, lang: str) -> Decision:
        now, epoch, why = self.clock.now(), self.epoch(c), []
        if not c.execute("SELECT 1 FROM membership m JOIN principal p ON p.id=m.principal_id WHERE m.workspace_id=? AND m.principal_id=? "
                         "AND p.disabled_at IS NULL", (ws, principal)).fetchone():
            return Decision(False, ["The person or service no longer belongs to this workspace."])
        for g in c.execute("SELECT * FROM grant_ WHERE workspace_id=? AND principal_id=? AND action=? AND account_id IN(?,'*') "
                           "ORDER BY issued_at DESC", (ws, principal, action, account)):
            doc = json.loads(g["doc"])
            if g["revoked_at"]:
                p = "was taken back"
            elif not self.verify(c, ws, doc, json.loads(g["signature"])):
                p = "was changed after the owner signed it, so it does not count"
            elif (doc["workspace"], doc["principal"], doc["action"], doc["id"]) != (ws, principal, action, g["id"]) or \
                    doc["account"] not in (account, "*"):
                p = "is for something else"
            elif doc["epoch"] != epoch:
                p = "is suspended after a restore; the owner must confirm it again"
            elif doc["starts_at"] > now:
                p = "starts later"
            elif doc["expires_at"] <= now:
                p = "has ended"
            elif doc["environment"] != environment:
                p = "is for practice channels only" if doc["environment"] == "test" else "is for real channels only"
            elif visibility not in doc["visibility"]:
                p = f"does not include {visibility} posts"
            elif lang not in doc["languages"] and "*" not in doc["languages"]:
                p = f"does not include this language ({lang})"
            else:
                return Decision(True, [], g["id"], doc["limits"])
            why.append(f"The permission to {MAY.get(action, action)} here {p}.")
        return Decision(False, why[:3] or [f"The owner has not given permission to {MAY.get(action, action)} here yet."])
