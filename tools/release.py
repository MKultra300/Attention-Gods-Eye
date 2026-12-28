"""Make and sign a version of the app: `python -m tools.release key|app`.

Building and signing are two jobs. Whoever writes the code has no key. This tool takes a committed state of the repository, never the
files lying around, writes down where they came from (in the form of SLSA provenance) and signs the list with the publisher's key,
which stays in a file outside the repository.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from gateway import pack
from gateway.releases import PARTS

ROOT = Path(__file__).resolve().parents[1]
DAY = 86_400_000


def git(*a: str, root: Path = ROOT) -> bytes:
    return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True).stdout


def key(path: Path) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(path.read_text().strip()))


def public(k: Ed25519PrivateKey) -> str:
    return k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def new_key(path: Path) -> str:
    k = Ed25519PrivateKey.generate()
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(k.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()).hex() + "\n")
    return public(k)


def committed(rev: str = "HEAD", root: Path = ROOT) -> tuple[str, dict[str, bytes]]:
    """The files of one commit that belong to a version of the app."""
    commit = git("rev-parse", "--verify", rev + "^{commit}", root=root).decode().strip()
    out = {}
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", commit, root=root))) as t:
        for m in t:
            if m.isfile() and m.name.split("/")[0] in PARTS:
                out[m.name] = t.extractfile(m).read()
            elif not m.isfile() and not m.isdir() and m.name.split("/")[0] in PARTS:
                raise SystemExit(f"{m.name} is a link. A package holds plain files only.")
    return commit, out


def app(out: Path, files: dict[str, bytes], commit: str, sign, *, publisher: str, version: str, number: int, title: str, notes: str = "", migrations: list | None = None, risk: str = "normal", downtime_s: int = 15,
        host: dict | None = None, days: int = 60, now: int | None = None, tests: dict | None = None, runtime: str | None = None) -> str:
    now = now or time.time_ns() // 1_000_000
    files = {**files, "VERSION": version.encode() + b"\n"}
    major = version.split(".")[0]
    doc = {"kind": "app", "id": "app", "title": title, "version": version, "number": number, "built_at": now, "expires_at": now + days * DAY, "host": host or {"min": f"{major}.0.0", "below": f"{int(major) + 1}.0.0"},
           "permissions": [], "migrations": migrations or [], "risk": risk, "downtime_s": downtime_s, "notes": notes, "publisher": publisher,
           "provenance": {"predicateType": "https://slsa.dev/provenance/v1", "predicate": {
               "buildDefinition": {"buildType": "attn/release/v1", "externalParameters": {"version": version}, "resolvedDependencies": [{"uri": "git+local", "digest": {"gitCommit": commit}}]},
               "runDetails": {"builder": {"id": "tools/release.py"}, "metadata": {"startedOn": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now / 1000))}}}, **({"tests": tests} if tests else {})}}
    if runtime:
        doc["runtime"] = runtime
    return pack.write(out, files, doc, sign)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tools.release")
    s = p.add_subparsers(dest="cmd", required=True)
    k = s.add_parser("key", help="make a publisher key; prints the public half, which the owner enters in the Change Center")
    k.add_argument("file", type=Path)
    a = s.add_parser("app", help="package a commit of the app")
    a.add_argument("--rev", default="HEAD")
    a.add_argument("--key", type=Path, required=True)
    a.add_argument("--publisher", required=True)
    a.add_argument("--version", required=True)
    a.add_argument("--number", type=int, required=True)
    a.add_argument("--title", required=True)
    a.add_argument("--notes", default="")
    a.add_argument("--risk", choices=pack.RISKS, default="normal")
    a.add_argument("--migrations", type=json.loads, default=[], help='[{"n": 4, "undo": "code"}]')
    a.add_argument("--out", type=Path, required=True)
    x = p.parse_args(argv)
    if x.cmd == "key":
        print(new_key(x.file))
        return 0
    commit, files = committed(x.rev)
    print(json.dumps({"package": app(x.out, files, commit, key(x.key).sign, publisher=x.publisher, version=x.version, number=x.number, title=x.title, notes=x.notes, risk=x.risk, migrations=x.migrations), "commit": commit, "files": len(files), "bytes": x.out.stat().st_size}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
