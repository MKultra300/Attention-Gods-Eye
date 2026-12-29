"""A workspace on the afternoon of 23 December 2026 with the real NOAA bulletins of that day and real measurements of three Sun images."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from attn import install, tasks, work
from attn.data import records, sources
from attn.discover.hourly import event_time
from attn.kernel.clock import HOUR
from attn.produce import studio
from attn.story import stories
from checks.world import films, rule
from tests.media_stub import Stub
from tests.support import CoreCase

FX = Path(__file__).parent / "fixtures"
NOW = 1_798_032_600_000  # 2026-12-23T13:30Z
DAYS = ("2026-12-20", "2026-12-21", "2026-12-23")
SCORES = {k: 4 for k in ("originality", "accuracy", "promise", "payoff", "pronunciation", "naturalness", "timing", "readability")}


def ms(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() * 1000)


class StoryCase(CoreCase):
    bulletin = "three_day.1230.txt"

    def setUp(self) -> None:
        super().setUp()
        self.clock.set(NOW)
        films(self.core, self.ws)
        install.workspace(self.core, self.ws)
        self.sess = self.core.auth.login("owner", "correct horse battery staple", "desk")
        self.stub = Stub()
        p = mock.patch.object(studio, "worker", self.stub)
        p.start()
        self.addCleanup(p.stop)
        self.load(self.bulletin)

    def put(self, src: str, ext: str, at: int, body: bytes):
        s = sources.get(self.core.store.c, self.ws, src)
        with self.core.store.tx() as c:
            r = records.ingest(self.core, c, self.ws, s, ext, at, body)
            sources.mark(c, self.clock.now(), self.ws, src, True, "fixture")
        return r

    def load(self, bulletin: str) -> None:
        for n, f in {"alerts": "alerts.json", "three_day": bulletin, "geomag": "geomag.txt", "flares": "flares.json"}.items():
            b = (FX / "noaa" / f).read_bytes()
            self.put("noaa_swpc", n, event_time(n, b), b)
        for day, m in zip(DAYS, json.loads((FX / "goes" / "measure.json").read_text())):
            at = ms(day) + 12 * HOUR
            self.put("noaa_goes", f"suvi195/{day}", at, b"SIMPLE  = T " + day.encode())
            self.put("noaa_goes", f"suvi195/{day}#measure", at, json.dumps(m).encode())

    def languages(self, *langs) -> None:
        rule(self.core, self.ws, self.owner, langs)

    def refresh(self) -> dict:
        return stories.refresh(self.core, {"workspace_id": self.ws, "payload": {}})

    def run_jobs(self, *kinds, limit=200) -> list[str]:
        out = []
        for _ in range(limit):
            s = work.one(self.core, "test", list(kinds) or ["edition.render", "op.dispatch"])
            if s is None:
                return out
            out.append(s)
        raise AssertionError("The queue does not drain.")

    def drain(self, *kinds, steps=60) -> None:
        """Run jobs and move the clock to the next one, as a worker would over the following minutes."""
        for _ in range(steps):
            self.run_jobs(*kinds)
            t = self.core.store.val("SELECT MIN(not_before) FROM job WHERE state='queued' AND kind IN('edition.render','op.dispatch')")
            if t is None:
                return
            if t > self.clock.now() + 2 * HOUR:
                return
            self.clock.set(max(t, self.clock.now()))
        raise AssertionError("The queue does not drain.")

    def story(self, kind="storm"):
        return self.core.store.one("SELECT * FROM story WHERE workspace_id=? AND kind=? ORDER BY created_at DESC LIMIT 1", self.ws, kind)

    def edition(self, kind="storm", lang="en"):
        return self.core.store.one("SELECT * FROM edition WHERE story_id=? AND lang=? ORDER BY revision DESC LIMIT 1", self.story(kind)["id"], lang)

    def make(self, kind="storm", lang="en"):
        """Verified story, rendered edition waiting for review."""
        stories.refresh_kind(self.core, self.ws, kind)
        with self.core.store.tx() as c:
            studio.create(self.core, c, self.ws, self.story(kind)["id"], lang, self.owner)
        self.run_jobs("edition.render")
        return self.edition(kind, lang)

    def pass_review(self, e, who=None):
        from attn.deliver import desk
        with self.core.store.tx() as c:
            return desk.review(self.core, c, self.ws, e["id"], e["digest"], who or self.owner, "pass", SCORES)

    def approve(self, e, account, visibility="private", **k):
        from attn.deliver import desk
        with self.core.store.tx() as c:
            return desk.approve(self.core, c, self.ws, e["id"], e["digest"], account, visibility, self.owner, **k)

    def op(self, oid):
        from attn.deliver import ops
        return ops.get(self.core.store.c, oid)


__all__ = ["StoryCase", "SCORES", "NOW", "ms", "tasks"]
