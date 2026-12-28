"""Deleted means deleted everywhere: also in what was set aside, in the copy from before an update, in films, caches and remembered screens."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
import zlib
from contextlib import closing
from pathlib import Path

from attn import install, work
from attn.data import copies, records, sources
from attn.kernel.clock import DAY, HOUR
from attn.kernel.errors import KeyDestroyed
from attn.kernel.vault import Vault
from attn.produce import studio
from attn.server import state
from tests.story_support import StoryCase
from tests import test_data
from tests.test_data import SLOT, pages
from tests.support import CoreCase

CANARY = "Zebracanary"


def found(home: Path, text: str = CANARY) -> list[str]:
    """Every file below the data folder that still holds the text, also inside the remembered screens, which are compressed."""
    out = []
    for p in sorted(x for x in home.rglob("*") if x.is_file()):
        if text.lower().encode() in p.read_bytes().lower():
            out.append(str(p.relative_to(home)))
        if p.suffix == ".db":
            with closing(sqlite3.connect(p)) as c:
                try:
                    out += [f"{p.relative_to(home)}: screen" for (b,) in c.execute("SELECT body FROM moment") if text.lower().encode() in zlib.decompress(b).lower()]
                except sqlite3.DatabaseError:
                    pass
    return out


def set_aside(core, name: str) -> Path:
    """What the recovery page leaves behind when a backup comes back: the whole old data folder with its own keys."""
    to = core.home / "aside" / name
    to.mkdir(parents=True)
    with closing(sqlite3.connect(to / "attention.db")) as c:
        core.store.c.backup(c)
    for d in ("vault", "blobs", "exports"):
        if (core.home / d).exists():
            shutil.copytree(core.home / d, to / d)
    return to


def before(core, name: str) -> Path:
    """What an update leaves behind: the database as it was just before."""
    d = core.home / "releases/before"
    d.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(d / f"{name}.db")) as c:
        core.store.c.backup(c)
    (d / f"{name}.json").write_text(json.dumps({"at": core.clock.now(), "file": str(d / f"{name}.db"), "from": "a" * 64, "to": name, "schema": 4}))
    return d / f"{name}.db"


class Words(CoreCase):
    news, run_hour = test_data.Discovery.news, test_data.Discovery.run_hour

    def setUp(self):
        super().setUp()
        self.clock.set(SLOT + 60_000)
        install.workspace(self.core, self.ws)

    def lead(self):
        self.run_hour({**pages(), **self.news(SLOT - HOUR, [(f"Comet {CANARY} {t}", "en", [f"site{i}{j}.com" for j in range(4)]) for i, t in enumerate(("seen again", "explained by experts"))])})
        self.assertGreater(self.core.store.val("SELECT count(*) FROM opportunity WHERE title LIKE ?", f"%{CANARY}%"), 0)
        state.remember(self.core)

    def test_nothing_of_a_revoked_source_is_left_in_any_file(self):
        self.lead()
        with self.core.store.tx() as c:
            rid = records.ingest(self.core, c, self.ws, sources.get(c, self.ws, "gdelt"), "page", SLOT, f"all about {CANARY}".encode())[0]
        old, copy = set_aside(self.core, str(self.clock.now())), before(self.core, "b" * 16)
        self.assertGreaterEqual(len(found(self.home)), 5, "the text is in the data, both copies and the remembered screens")
        row = self.core.store.one("SELECT * FROM record WHERE id=?", rid)
        records.revoke_source(self.core, self.ws, "gdelt", self.owner, "The terms changed.")
        self.assertEqual(found(self.home), [])
        with self.assertRaises(KeyDestroyed):
            Vault(old, self.clock).open(row["vault_key"], row["sealed"], b"")
        for f in (old / "attention.db", copy):
            with closing(sqlite3.connect(f)) as c:
                self.assertEqual(c.execute("SELECT count(*) FROM record WHERE sealed IS NOT NULL AND source_id=?", (row["source_id"],)).fetchone()[0], 0)
                self.assertGreater(c.execute("SELECT count(*) FROM record WHERE sealed IS NOT NULL").fetchone()[0], 0, "other sources stay")
                self.assertEqual(c.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_a_deletion_date_reaches_the_copies_within_one_round(self):
        src = sources.get(self.core.store.c, self.ws, "noaa_swpc")
        with self.core.store.tx() as c:
            rid = records.ingest(self.core, c, self.ws, src, "short", SLOT, b"until tomorrow", delete_by=self.clock.now() + DAY)[0]
        copy = before(self.core, "b" * 16)
        sealed = lambda: closing(sqlite3.connect(copy))
        copies.tend(self.core)
        with sealed() as c:
            self.assertIsNotNone(c.execute("SELECT sealed FROM record WHERE id=?", (rid,)).fetchone()[0])
        self.clock.advance(DAY + 1)
        records.purge_due(self.core)
        work.housekeeping(self.core)
        with sealed() as c:
            self.assertIsNone(c.execute("SELECT sealed FROM record WHERE id=?", (rid,)).fetchone()[0])

    def test_a_copy_that_cannot_be_cleaned_goes_altogether(self):
        self.lead()
        bad = self.core.home / "releases/before/broken.db"
        bad.parent.mkdir(parents=True)
        bad.write_bytes(f"not a database, but it holds {CANARY}".encode())
        records.revoke_source(self.core, self.ws, "gdelt", self.owner, "The terms changed.")
        self.assertFalse(bad.exists())
        self.assertIn("broken.db", self.core.store.val("SELECT body FROM audit WHERE action='copy.removed' ORDER BY seq DESC LIMIT 1"))

    def test_every_copy_ends_after_a_week(self):
        old, copy = set_aside(self.core, str(self.clock.now())), before(self.core, "b" * 16)
        left = self.core.home / "work" / "ed_1-7"
        left.mkdir(parents=True)
        (left / "sun.fits").write_bytes(b"left behind by a crash")
        self.clock.advance(6 * DAY)
        copies.tend(self.core)
        self.assertEqual((old.exists(), copy.exists()), (True, True))
        self.clock.advance(DAY + 1)
        copies.tend(self.core)
        self.assertEqual((old.exists(), copy.exists(), copy.with_suffix(".json").exists()), (False, False, False))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='copy.removed'"), 2)
        self.assertTrue(left.exists(), "written this minute, so it may still be in use")
        os.utime(left, (time.time() - 90_000,) * 2)
        copies.tend(self.core)
        self.assertFalse(left.exists())


class Films(StoryCase):
    def files(self, e) -> list[Path]:
        return [self.core.blobs / v["sha256"][:2] / v["sha256"] for v in json.loads(e["files"]).values()]

    def test_the_film_of_a_revoked_source_goes_and_the_record_of_it_stays(self):
        e = self.make()
        ff, old = self.files(e), set_aside(self.core, str(self.clock.now()))
        self.assertTrue(ff and all(p.exists() for p in ff))
        cache = studio.cache(self.core) / "plates"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "sun.png").write_bytes(b"a picture of the source")
        r = records.revoke_source(self.core, self.ws, "noaa_goes", self.owner, "The licence ended.")
        self.assertEqual(r["films"], 1)
        now = self.edition()
        self.assertEqual((now["state"], now["files"], now["digest"]), ("held", "{}", e["digest"]))
        self.assertIn("The licence ended.", json.loads(now["meta"])["film_deleted"]["why"])
        self.assertEqual([p.name for p in ff if p.exists()], [])
        self.assertEqual([p.name for p in ff if (old / "blobs" / p.parent.name / p.name).exists()], [])
        self.assertFalse((cache / "sun.png").exists())
        self.assertGreater(len(json.loads(now["qc"])), 0, "what the checks found stays as evidence")

    def test_a_film_that_does_not_use_the_source_stays(self):
        e = self.make("moon")
        records.revoke_source(self.core, self.ws, "noaa_goes", self.owner, "The licence ended.")
        self.assertTrue(all(p.exists() for p in self.files(e)))
        self.assertEqual(self.edition("moon")["state"], "review")
