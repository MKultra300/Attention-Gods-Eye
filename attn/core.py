"""Wires the kernel together. One Core per process."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .kernel import audit, stopfile
from .kernel.authority import Authority
from .kernel.backup import Backup
from .kernel.budget import Budget
from .kernel.clock import Clock
from .kernel.db import Store
from .kernel.files import load_json, save_json, turn
from .kernel.incidents import Incidents
from .kernel.jobs import Jobs
from .kernel.slots import Slots
from .kernel.stop import Stop
from .kernel.vault import Vault


def default_home() -> Path:
    return Path(os.environ.get("ATTN_HOME") or Path.home() / ".attention")


class Core:
    def __init__(self, home: Path, clock: Clock | None = None, *, kdf_n: int = 2 ** 15) -> None:
        self.home, self.clock = Path(home), clock or Clock()
        self.home.mkdir(parents=True, exist_ok=True)
        os.chmod(self.home, 0o700)
        with turn(self.home / ".start"):  # the app and its workers start together: one of them creates the files, the others find them
            fresh = not (self.home / "attention.db").exists()
            self.store = Store(self.home / "attention.db", self.clock)
            self.store.migrate()
            self.anchor = audit.Anchor(self.home / "anchor.json")
            if fresh:  # only a brand-new install may create these two; if one is missing later, publishing is held
                stopfile.create(self.home)
                self.anchor.create()
            self.vault = Vault(self.home, self.clock)
            self.backup = Backup(self)
            self.backup.host()
        self.auth = Authority(self.store, self.clock, kdf_n)
        self.stop = Stop(self.store, self.auth, self.clock, self.home)
        self.budget = Budget(self.store, self.clock)
        self.incidents = Incidents(self.store, self.clock)
        self.jobs = Jobs(self.store, self.clock, self.incidents)
        self.slots = Slots(self.store, self.clock, self.jobs)

    @property
    def blobs(self) -> Path:
        p = self.home / "blobs"
        p.mkdir(exist_ok=True)
        return p

    def hand_over(self) -> None:
        """Leave the gateway what it needs to recognise the owner: the number of this installation and a public key, what the owner signed
        about software, and where the owner wants to be told. Only the last holds a secret: the addresses. The original of all of it is here."""
        if self.store.val("SELECT 1 FROM owner_key WHERE retired_at IS NULL") is None:
            return
        k = self.auth.release_key()

        def put(f: Path, d: dict | list) -> None:
            try:
                if load_json(f) == d:
                    return
            except (OSError, ValueError):
                pass
            f.parent.mkdir(parents=True, exist_ok=True)
            save_json(f, d, 0o600)
        from . import alerts
        rows, f = alerts.hand(self), self.home / "gateway/routes.json"
        if rows or f.exists():
            put(f, rows)
        put(self.home / "gateway/owner.json", {"schema": "attn.owner.v1", "install": k["install"], "public": k["public"].hex(), "salt": k["salt"], "n": k["n"]})
        for name in ("trust", "standing"):
            v = self.store.val("SELECT v FROM meta WHERE k=?", f"release_{name}")
            if v == "null":
                (self.home / f"releases/{name}.json").unlink(missing_ok=True)
            elif v is not None:
                put(self.home / f"releases/{name}.json", json.loads(v))

    def close(self) -> None:
        self.store.close()
