"""Shared fixtures. Everything runs in a throwaway home with a controllable clock."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from attn.core import Core
from attn.kernel.clock import FakeClock

PASS = "correct horse battery staple"
T0 = 1_798_000_000_000  # 2026-12-23T04:26:40Z
HOUR = 3_600_000
DAY = 24 * HOUR


class CoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="attn-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.clock = FakeClock(T0)
        self.core = self.open()
        self.ws, self.owner = self.core.auth.setup_owner("Sky Desk", "UTC", "Owner", "owner", PASS)
        self.sess = self.core.auth.login("owner", PASS, "desk")

    def open(self, home: Path | None = None) -> Core:
        core = Core(home or self.home, self.clock, kdf_n=2 ** 10)
        self.addCleanup(core.close)
        return core

    def step_up(self):
        self.core.auth.step_up(self.sess["token"], PASS)

    def account(self, **kw) -> str:
        from attn.deliver import accounts
        d = dict(platform="youtube", label="Test channel", environment="test", adapter="youtube", langs=["en"],
                 visibility_max="public", spacing_ms=0, daily_cap=50)
        d.update(kw)
        with self.core.store.tx() as c:
            aid = accounts.create(c, self.clock.now(), self.ws, self.owner, **d)
            accounts.set_status(c, self.clock.now(), self.ws, aid, "connected", "test fixture")
        return aid

    def grant(self, action="publish", account="*", principal=None, **kw):
        d = dict(environment="test", visibility=["private", "unlisted", "public"], languages=["en"],
                 limits={"per_day": 50, "total": 500}, days=7)
        d.update(kw)
        days = d.pop("days")
        now = self.clock.now()
        return self.core.auth.issue_grant(self.sess["token"], PASS, self.ws, principal or self.owner, action, account,
                                          starts_at=d.pop("starts_at", now), expires_at=now + days * DAY, **d)
