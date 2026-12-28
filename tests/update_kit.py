"""Packages of the app itself for tests: signed once per kind, because packing the whole program each time only costs time."""
from __future__ import annotations

from pathlib import Path

from tests.test_package import Key
from tools import release

PUB, MADE = Key(), {}


def package(rel, now: int, to: Path, version: str = "1.0.1", number: int = 2, change: dict | None = None, key=None, publisher: str = "maker", **kw) -> Path:
    """The version in use with `change` applied, signed by `key` or the usual publisher."""
    base = rel.state()["active"]
    kw = {"title": "Clearer captions", "notes": "Captions stay a little longer.", "risk": "low", "now": now, "runtime": rel.runtime(), **kw}
    k = None if key else repr((base, version, number, publisher, sorted((change or {}).items()), sorted(kw.items(), key=lambda x: x[0])))
    if k is None or k not in MADE:
        f = rel.folder(base)
        release.app(to, {**{str(x.relative_to(f)): x.read_bytes() for x in f.rglob("*") if x.is_file()}, **(change or {})}, "1" * 40, key or PUB, publisher=publisher, version=version, number=number, **kw)
        if k:
            MADE[k] = Path(to).read_bytes()
    else:
        Path(to).write_bytes(MADE[k])
    return Path(to)
