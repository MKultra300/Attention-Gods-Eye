"""Which version of the app runs, which one ran before, and the only code that may change that. Standard library only.

A new version needs two signatures that no program here can make: the publisher's on the package, and the owner's on a small document
that names this package, this installation and the version it was tested against. Everything is checked again right before a switch,
from the files on disk. Going back needs no package and no publisher, only the owner.

  home/releases/<digest>/app/…       one version, read-only
  home/releases/<digest>/about.json  its signed list, or for the first version the list made at installation
  home/releases/current.json         which one is active, which one was before (with a copy beside it)
  home/releases/trust.json           publishers the owner trusts        signed by the owner
  home/releases/standing.json        small patches allowed in advance signed by the owner
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import pack, sig
from .pack import Refused

PARTS = ("attn", "web", "assets", "docs", "checks", "tests", "gateway", "packaging", "tools", "VERSION")
NEEDED = ("VERSION", "attn/__init__.py", "web/index.html")
SKIP = ("__pycache__", ".pyc", ".times.json", ".DS_Store")


def save(path: Path, obj: Any, mode: int = 0o600) -> None:
    """Write beside, flush, swap. A crash leaves the old file or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, sort_keys=True, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None


def owner_card(home: Path) -> dict:
    """The public half of the owner's key, written by the app whenever it changes. Empty before the first owner exists."""
    c = load(Path(home) / "gateway/owner.json")
    try:
        return {"install": str(c["install"]), "public": bytes.fromhex(c["public"]), "salt": bytes.fromhex(c["salt"]), "n": int(c["n"])}
    except (KeyError, TypeError, ValueError):
        return {}


def unlock(card: dict, phrase: str) -> bool:
    """Is this the owner's passphrase? It is turned into the signing key, and only the public half is compared."""
    if not card or not phrase or not 2 ** 10 <= card["n"] <= 2 ** 20:
        return False
    seed = hashlib.scrypt(phrase.encode(), salt=card["salt"], n=card["n"], r=8, p=1, maxmem=256 << 20, dklen=32)
    return hmac.compare_digest(sig.public(seed), card["public"])


class Releases:
    def __init__(self, home: Path, base: Path, now: Callable[[], int] = lambda: time.time_ns() // 1_000_000, sole: bool = True) -> None:
        self.home, self.base, self.now = Path(home), Path(base), now
        self.dir, self.sole = self.home / "releases", sole  # only the supervisor writes which version runs; the app looks and stores packages

    # what is there ------------------------------------------------------------------------------------------------
    def state(self) -> dict:
        for f in ("current.json", "current.copy.json"):
            s = load(self.dir / f)
            if isinstance(s, dict) and s.get("schema") == "attn.releases.v1" and (self.dir / str(s.get("active")) / "about.json").exists():
                return s
        return {}

    def _write(self, s: dict) -> None:
        save(self.dir / "current.json", s)
        save(self.dir / "current.copy.json", s)

    def folder(self, digest: str) -> Path:
        return self.dir / digest / "app"

    def info(self, digest: str) -> dict:
        a = load(self.dir / digest / "about.json")
        if not isinstance(a, dict) or not pack.HEX.fullmatch(digest):
            raise Refused("format", "This version is not stored here.")
        return a

    def all(self) -> list[dict]:
        s, out = self.state(), []
        for p in self.dir.iterdir() if self.dir.exists() else ():
            if p.is_dir() and pack.HEX.fullmatch(p.name) and (p / "about.json").exists():
                a = self.info(p.name)
                out.append({k: a.get(k) for k in ("version", "number", "title", "notes", "built_at", "publisher", "migrations", "risk", "origin")} | {"digest": p.name, "active": p.name == s.get("active"), "previous": p.name == s.get("previous")})
        return sorted(out, key=lambda x: (x["number"], x["version"]))

    def whole(self, digest: str) -> dict:
        """Every file on disk is still exactly the listed one."""
        a = self.info(digest)
        if pack.measure(self.folder(digest)) != a["files"]:
            raise Refused("tampered", f"The program files of version {a['version']} were changed on this computer.")
        return a

    # the first version ----------------------------------------------------------------------------------------------
    def start(self) -> dict:
        """Called at every start. Registers the installed program once, or again when a newer one was installed over it. That one is on trial, like
        every update: `settle` is written when it has answered."""
        s, have = self.state(), (self.base / "VERSION").exists()
        if have:
            v = (self.base / "VERSION").read_text().strip()
            newer = not s or pack.version(v) > max(pack.version(x["version"]) for x in self.all())
            if newer:
                d = self._copy(v, s.get("newest", 0) + 1)
                self._write({"schema": "attn.releases.v1", "active": d, "previous": s.get("active"), "newest": s.get("newest", 0) + 1, "trust": s.get("trust", 0),
                             **({"trial": True} if s else {}), "log": [*s.get("log", []), {"at": self.now(), "what": "installed", "version": v, "digest": d}][-200:]})
        s = self.state()
        if not s:
            raise Refused("format", "No version of the app is installed here.")
        return s

    def _copy(self, version: str, number: int) -> str:
        tmp = self.dir / f".new-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        (tmp / "app").mkdir(parents=True)
        for part in PARTS:
            src = self.base / part
            if src.is_dir():
                shutil.copytree(src, tmp / "app" / part, ignore=lambda _, ns: [n for n in ns if n.endswith(SKIP)], symlinks=False)
            elif src.exists():
                shutil.copyfile(src, tmp / "app" / part)
        files = pack.measure(tmp / "app")
        if not all(n in files for n in NEEDED):
            raise Refused("format", "The installation folder is not complete.")
        about = {"schema": pack.SCHEMA, "origin": "installed", "kind": "app", "id": "app", "title": "Installed version", "version": version, "number": number, "built_at": self.now(), "files": files, "notes": "", "migrations": [], "permissions": [], "risk": "normal", "publisher": ""}
        d = hashlib.sha256(pack.canon({"version": version, "files": files})).hexdigest()
        save(tmp / "about.json", about)
        self._place(tmp, d)
        return d

    def _place(self, tmp: Path, digest: str) -> None:
        for r, _, fs in os.walk(tmp / "app"):
            for f in fs:
                os.chmod(Path(r) / f, 0o444)
        if (self.dir / digest).exists():
            shutil.rmtree(self.dir / digest)
        os.replace(tmp, self.dir / digest)

    # packages ---------------------------------------------------------------------------------------------------------
    def trust(self) -> dict[str, dict]:
        card = owner_card(self.home)
        if not card:
            raise Refused("untrusted", "There is no owner yet, so nobody is trusted to build.")
        t = load(self.dir / "trust.json")
        out = pack.trusted(t, card["public"], self.state().get("trust", 0))
        s = self.state()
        if self.sole and t["doc"]["version"] > s.get("trust", 0):
            self._write({**s, "trust": t["doc"]["version"]})
        return out

    def runtime(self) -> str:
        """One digest for the installed program parts that are not in a release: the pinned Python packages."""
        h = hashlib.sha256()
        for f in sorted((self.folder(self.state()["active"]) / "packaging").glob("requirements-*.txt")):
            h.update(f.name.encode() + b"\0" + f.read_bytes())
        return h.hexdigest()

    def _check(self, p: pack.Package) -> None:
        s = self.state()
        again = (self.dir / p.digest / "about.json").exists()
        pack.check(p, trust=self.trust(), now=self.now(), active=self.info(s["active"])["version"], newest=0 if again else s["newest"], kind="app", runtime=self.runtime())

    def add(self, path: Path) -> dict:
        """Check a package and store it beside the running version. Nothing changes for anyone yet."""
        p = pack.read(path)
        if (self.dir / p.digest / "about.json").exists():
            self.whole(p.digest)
            return {**self.info(p.digest), "digest": p.digest}
        self._check(p)
        if not all(n in p.doc["files"] for n in NEEDED) or not all(n.split("/")[0] in PARTS for n in p.names()):
            raise Refused("format", "This package does not hold a whole program.")
        if p.data("VERSION").decode("ascii", "replace").strip() != p.doc["version"]:
            raise Refused("format", "The version in the package differs from its list.")
        tmp = self.dir / f".new-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            p.unpack(tmp / "app")
            save(tmp / "about.json", {**p.doc, "origin": "package"})
            shutil.copyfile(path, tmp / "package.attnpkg")
            self._place(tmp, p.digest)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return {**self.info(p.digest), "digest": p.digest}

    def signed(self, approval: Any, action: str, **want: Any) -> dict:
        """The owner of this installation has said yes to exactly this, and the yes has not ended."""
        card = owner_card(self.home)
        if not card:
            raise Refused("approval", "There is no owner yet.")
        return pack.approved(approval, card["public"], self.now(), action=action, install=card["install"], **want)

    def allow(self, digest: str, approval: Any, action: str = "activate") -> dict:
        """May this version run now? Both signatures, the installation, the version it was approved on, and every byte on disk."""
        card, s = owner_card(self.home), self.state()
        if not card:
            raise Refused("approval", "There is no owner yet.")
        doc = pack.approved(approval, card["public"], self.now(), action=action, package=digest, install=card["install"], **{"from": s["active"]})
        if action == "activate" and doc.get("one_way") is not True and any(m["undo"] != "code" for m in self.info(digest).get("migrations", [])):
            raise Refused("one_way", "After this update the earlier version cannot read your data any more. That needs its own yes.")
        if action == "activate" and self.info(digest).get("origin") == "package":
            p = pack.read(self.dir / digest / "package.attnpkg")
            if p.digest != digest:
                raise Refused("tampered", "The stored package was exchanged.")
            self._check(p)
        self.whole(digest)
        return doc

    def unattended(self, digest: str) -> str:
        """Empty when the owner allowed this patch in advance, otherwise the reason why a person must decide."""
        a, s, st = self.info(digest), self.state(), load(self.dir / "standing.json")
        if st is None:
            return "Patches are not allowed in advance."
        card = owner_card(self.home)
        try:
            doc = pack.approved(st, card.get("public", b""), self.now(), action="patches", install=card.get("install"))
        except Refused as e:
            return e.text
        now, cur = self.now(), self.info(s["active"])["version"]
        t = datetime.fromtimestamp(now / 1000, timezone.utc) + timedelta(minutes=doc["tz_offset_min"])
        h0, h1 = doc["hours"]
        if a["publisher"] not in doc["publishers"]:
            return "This publisher is not included in the advance permission."
        if pack.version(a["version"])[:2] != pack.version(cur)[:2]:
            return f"{a['version']} is more than a small patch of {cur}."
        if a["risk"] != "low":
            return "Its risk is not marked as low."
        if a["migrations"]:
            return "It changes how data is stored."
        if a["permissions"]:
            return "It wants to touch more than before."
        if a["downtime_s"] > 60:
            return "It takes too long."
        if not h0 <= t.hour < h1:
            return f"Small patches run between {h0:02d}:00 and {h1:02d}:00."
        try:
            self._check(pack.read(self.dir / digest / "package.attnpkg"))
            self.whole(digest)
        except Refused as e:
            return e.text
        return ""

    # the switch -----------------------------------------------------------------------------------------------------------
    def settle(self) -> None:
        """The new version answered in every part. Until this is written, a restart takes it back to the test."""
        s = self.state()
        s.pop("trial", None)
        self._write(s)

    def point(self, digest: str, what: str, trial: bool = False, **more: Any) -> dict:
        """Make this version the active one. The caller has checked `allow`, or is returning to a version that ran before."""
        s, a = self.state(), self.info(digest)
        s.pop("trial", None)
        if trial:
            s["trial"] = True
        s = {**s, "active": digest, "previous": s["active"] if digest != s["active"] else s["previous"], "newest": max(s["newest"], a["number"]),
             "log": [*s.get("log", []), {"at": self.now(), "what": what, "version": a["version"], "digest": digest, **more}][-200:]}
        self._write(s)
        return s

    def tidy(self, keep: int = 4) -> None:
        """Remove the oldest stored versions. The active one and the way back always stay."""
        s = self.state()
        old = [x["digest"] for x in self.all() if x["digest"] not in (s["active"], s["previous"])]
        for d in old[:max(0, len(old) + 2 - keep)]:
            for r, _, _ in os.walk(self.dir / d):
                os.chmod(r, 0o700)
            shutil.rmtree(self.dir / d, ignore_errors=True)
