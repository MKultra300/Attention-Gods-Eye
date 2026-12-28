"""A release or an added feature travels as one file: a zip with a signed list of its contents. Standard library only.

  manifest.json    what this is, for which versions, until when, what it may touch, and the digest of every file
  signature.json   the publisher's signature over the exact bytes of manifest.json
  files/…          the files

Ideas taken from The Update Framework: the owner signs who may build (trust list), publishers sign what they built, every list has
a number that only grows and an end date, and the signature covers a list of digests. Left out on purpose: its snapshot and
timestamp roles, which protect an online repository with many readers. Here a package arrives as one file.

The publisher says what a package is. It never says that it may run: that needs a separate document signed by the owner.
attn/kernel/pack.py is a byte-identical copy, so the recovery service and the app judge alike and neither needs the other.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import stat
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable

from .sig import verify

SCHEMA, TRUST, APPROVAL = "attn.package.v1", "attn.trust.v1", "attn.approval.v1"
MARK, TRUST_MARK, APPROVAL_MARK = b"attn.package.v1\n", b"attn.trust.v1\n", b"attn.approval.v1\n"  # a signature for one kind of document never fits another
MOST_FILES, MOST_BYTES, MOST_LIST = 4000, 256 << 20, 2 << 20
KINDS, RISKS, DAY = ("app", "feature"), ("low", "normal", "high"), 86_400_000
BROKEN = (OSError, EOFError, KeyError, ValueError, TypeError, AttributeError, RuntimeError, NotImplementedError, RecursionError, zipfile.BadZipFile, zlib.error, binascii.Error)  # what damaged input can raise
HEX, VERSION, WORD = re.compile(r"[0-9a-f]{64}"), re.compile(r"\d{1,5}\.\d{1,5}\.\d{1,5}"), re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


class Refused(Exception):
    """Why a package may not be used. The code is for programs, the text for people."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code, self.text = code, text


def canon(doc: Any) -> bytes:
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def name_ok(n: Any) -> bool:
    """A plain relative path that means the same file on every system."""
    return isinstance(n, str) and 0 < len(n) <= 200 and re.fullmatch(r"[A-Za-z0-9_@+ ()-][A-Za-z0-9._@+ ()-]*(/[A-Za-z0-9_@+ ()-][A-Za-z0-9._@+ ()-]*)*", n) is not None


def _shape(d: Any) -> str | None:
    """What is wrong with the list, or None. Everything is checked for type, so later code can rely on it."""
    if not isinstance(d, dict) or d.get("schema") != SCHEMA:
        return "It is not a package of this app."
    whole = lambda v: isinstance(v, int) and not isinstance(v, bool)
    ver = lambda v: isinstance(v, str) and VERSION.fullmatch(v) is not None
    files, host = d.get("files"), d.get("host")
    tests = [(d.get("kind") in KINDS, "kind"), (isinstance(d.get("id"), str) and WORD.fullmatch(d["id"]), "name"), (isinstance(d.get("title"), str) and 0 < len(d["title"]) <= 120, "title"),
             (ver(d.get("version")), "version"), (whole(d.get("number")) and d["number"] > 0, "number"), (whole(d.get("built_at")) and whole(d.get("expires_at")) and d["built_at"] < d["expires_at"], "dates"),
             (isinstance(host, dict) and ver(host.get("min")) and ver(host.get("below")), "host versions"), (d.get("risk") in RISKS, "risk"), (whole(d.get("downtime_s")) and d["downtime_s"] >= 0, "downtime"),
             (isinstance(d.get("permissions"), list) and all(isinstance(x, str) for x in d["permissions"]), "permissions"), (isinstance(d.get("notes"), str) and len(d["notes"]) <= 8000, "notes"),
             (isinstance(d.get("migrations"), list) and all(isinstance(m, dict) and whole(m.get("n")) and m.get("undo") in ("code", "backup") for m in d["migrations"]), "data changes"),
             (isinstance(d.get("publisher"), str) and 0 < len(d["publisher"]) <= 80, "publisher"), (d.get("runtime") is None or (isinstance(d["runtime"], str) and HEX.fullmatch(d["runtime"])), "program parts"),
             (isinstance(files, dict) and 0 < len(files) <= MOST_FILES and all(name_ok(n) and isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and HEX.fullmatch(x[0]) and whole(x[1]) and x[1] >= 0 for n, x in files.items()), "files")]
    bad = next((n for ok, n in tests if not ok), None)
    if bad:
        return f"Its entry about {bad} is missing or not allowed."
    if sum(x[1] for x in files.values()) > MOST_BYTES:
        return "It is too large."
    if len({n.lower() for n in files}) != len(files):
        return "Two of its files have names that are the same on some computers."
    return None


class Package:
    def __init__(self, path: Path, raw: bytes, doc: dict, sig: bytes) -> None:
        self.path, self.raw, self.doc, self.sig = path, raw, doc, sig
        self.digest = hashlib.sha256(raw).hexdigest()

    def names(self) -> list[str]:
        return sorted(self.doc["files"])

    def data(self, name: str) -> bytes:
        """One file, checked against the signed list while it is read. Never reads more than the list allows."""
        want, size = self.doc["files"][name]
        try:
            with zipfile.ZipFile(self.path) as z, z.open("files/" + name) as f:
                b = f.read(size + 1)
        except BROKEN as e:
            raise Refused("tampered", f"“{name}” cannot be read from the package ({type(e).__name__}).") from None
        if len(b) != size or hashlib.sha256(b).hexdigest() != want:
            raise Refused("tampered", f"“{name}” is not the file that was signed.")
        return b

    def unpack(self, to: Path) -> None:
        """Write every file read-only into a new folder. On any fault nothing usable is left behind."""
        to = Path(to)
        to.mkdir(parents=True, exist_ok=False)
        for n in self.names():
            f = to / n
            f.parent.mkdir(parents=True, exist_ok=True)
            b = self.data(n)
            with open(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444), "wb") as out:
                out.write(b)
                out.flush()
                os.fsync(out.fileno())


def write(out: Path, files: dict[str, bytes], doc: dict, sign: Callable[[bytes], bytes]) -> str:
    """The publisher's side. The same content always gives the same list and therefore the same name."""
    doc = {**doc, "schema": SCHEMA, "files": {n: [hashlib.sha256(b).hexdigest(), len(b)] for n, b in files.items()}}
    bad = _shape(doc)
    if bad:
        raise Refused("format", bad)
    raw = canon(doc)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        def put(n: str, b: bytes) -> None:
            i = zipfile.ZipInfo(n, (1980, 1, 1, 0, 0, 0))
            i.compress_type, i.external_attr = zipfile.ZIP_DEFLATED, (stat.S_IFREG | 0o444) << 16
            z.writestr(i, b)
        put("manifest.json", raw)
        put("signature.json", canon({"alg": "ed25519", "sig": base64.b64encode(sign(MARK + raw)).decode()}))
        for n in sorted(files):
            put("files/" + n, files[n])
    return hashlib.sha256(raw).hexdigest()


def read(path: Path) -> Package:
    """Open a package and check its form: exactly the listed files, plain names, one way of writing the list. Says nothing about trust."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            names = [i.filename for i in infos]
            if len(infos) > MOST_FILES + 2 or "manifest.json" not in names or "signature.json" not in names:
                raise Refused("format", "This file is not a package of this app.")
            with z.open("manifest.json") as f:
                raw = f.read(MOST_LIST + 1)
            with z.open("signature.json") as f:
                s = json.loads(f.read(4096))
        doc = json.loads(raw)
        if len(raw) > MOST_LIST or canon(doc) != raw:
            raise Refused("format", "The list of contents is not written in the one form that counts.")
        if s.get("alg") != "ed25519":
            raise Refused("format", "The signature is of an unknown kind.")
        sig = base64.b64decode(s["sig"], validate=True)
    except Refused:
        raise
    except BROKEN as e:
        raise Refused("format", f"This file is not a package of this app, or it is damaged ({type(e).__name__}).") from None
    bad = _shape(doc)
    if bad:
        raise Refused("format", bad)
    want = {"manifest.json", "signature.json", *("files/" + n for n in doc["files"])}
    if len(names) != len(set(names)) or set(names) != want:
        raise Refused("tampered", "The package holds other files than its signed list.")
    for i in infos:
        kind = stat.S_IFMT(i.external_attr >> 16)
        if i.is_dir() or i.flag_bits & 1 or kind not in (0, stat.S_IFREG) or (i.filename.startswith("files/") and i.file_size != doc["files"][i.filename[6:]][1]):
            raise Refused("tampered", f"“{i.filename}” is not the plain file that was signed.")
    return Package(path, raw, doc, sig)


def trusted(t: Any, owner_public: bytes, at_least: int = 0) -> dict[str, dict]:
    """Publishers the owner trusts, from a list the owner signed. An older list never replaces a newer one."""
    try:
        doc, sig = t["doc"], base64.b64decode(t["sig"], validate=True)
        good = doc["schema"] == TRUST and isinstance(doc["version"], int) and verify(owner_public, TRUST_MARK + canon(doc), sig)
        out = {b["id"]: {"name": str(b["name"]), "public": bytes.fromhex(b["public"]), "kinds": list(b["kinds"]), "until": int(b["until"])} for b in doc["publishers"]} if good else {}
    except BROKEN:
        good, out, doc = False, {}, {}
    if not good:
        raise Refused("untrusted", "The list of trusted publishers is missing or was not signed by the owner.")
    if doc["version"] < at_least:
        raise Refused("obsolete", "The list of trusted publishers is older than the one used before.")
    return out


def check(p: Package, *, trust: dict[str, dict], now: int, active: str, newest: int = 0, kind: str | None = None, runtime: str | None = None) -> None:
    """Who built it, is it unchanged, is it in time, is it newer, does it fit. Raises Refused with the first reason."""
    d = p.doc
    if kind and d["kind"] != kind:
        raise Refused("kind", "This is an added feature, not an update of the app." if d["kind"] == "feature" else "This is an update of the app, not an added feature.")
    b = trust.get(d["publisher"])
    if b is None:
        raise Refused("untrusted", f"“{d['publisher'][:60]}” is not on your list of trusted publishers.")
    if not verify(b["public"], MARK + p.raw, p.sig):
        raise Refused("signature", f"The signature is not from {b['name']}. The package was changed or somebody else made it.")
    if d["kind"] not in b["kinds"]:
        raise Refused("untrusted", f"{b['name']} may not build {'updates of the app' if d['kind'] == 'app' else 'features'}.")
    if b["until"] <= now:
        raise Refused("untrusted", f"Your trust in {b['name']} has ended. Renew it or remove the publisher.")
    if d["built_at"] > now + DAY:
        raise Refused("format", "It claims to be built in the future.")
    if d["expires_at"] <= now:
        raise Refused("expired", "This package is out of date. Ask the publisher for a current one.")
    if not version(d["host"]["min"]) <= version(active) < version(d["host"]["below"]):
        raise Refused("incompatible", f"It is made for versions {d['host']['min']} to below {d['host']['below']}. This is {active}.")
    if runtime and d.get("runtime") and d["runtime"] != runtime:
        raise Refused("incompatible", "It needs other program parts than the ones installed here. Use the full installation package.")
    if d["number"] <= newest:
        raise Refused("obsolete", "It is not newer than what already ran here. To go back to an earlier version, use “Go back”.")
    for n in p.names():
        p.data(n)


def measure(folder: Path) -> dict[str, list]:
    """The same list as in a package, made from the files on disk now."""
    folder, out = Path(folder), {}
    for r, ds, fs in os.walk(folder):
        ds[:] = sorted(d for d in ds if d != "__pycache__")
        for f in sorted(fs):
            p = Path(r) / f
            if p.is_symlink() or not p.is_file():
                raise Refused("tampered", f"“{p.relative_to(folder)}” is not a plain file.")
            with open(p, "rb") as h:
                out[p.relative_to(folder).as_posix()] = [hashlib.file_digest(h, "sha256").hexdigest(), p.stat().st_size]
    return out


def approved(a: Any, owner_public: bytes, now: int, **want: Any) -> dict:
    """The owner's yes to exactly this package, here, for this scope, until then. Returns the document."""
    try:
        doc, sig = a["doc"], base64.b64decode(a["sig"], validate=True)
        good = doc["schema"] == APPROVAL and verify(owner_public, APPROVAL_MARK + canon(doc), sig)
    except BROKEN:
        good, doc = False, {}
    if not good:
        raise Refused("approval", "The owner has not signed this.")
    for k, v in want.items():
        if doc.get(k) != v:
            raise Refused("approval", f"The owner’s approval is for another {k.replace('_', ' ')}. Any change needs a new approval.")
    if not isinstance(doc.get("until"), int) or doc["until"] <= now:
        raise Refused("approval", "The owner’s approval has ended.")
    return doc
