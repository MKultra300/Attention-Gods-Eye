"""One workspace with full lists and the open networks beside it: connect one, press Share, let the worker send, and look at what became of it."""
from __future__ import annotations

from attn import work
from attn.deliver import accounts
from attn.viral import lines, share
from tests.open_support import FORMS, networks
from tests.support import PASS
from tests.viral_support import ViralCase

ME, MINUTE = "https://youtube.com/@my-channel", 60_000


class LineCase(ViralCase):
    def setUp(self) -> None:
        super().setUp()
        self.nets = networks(self)
        self.read()
        with self.core.store.tx() as c:
            share.my_channel(self.core, c, self.ws, "youtube.com/@my-channel", self.owner)

    def connect(self, kind: str = "telegram", when: str = "press", phrase: str = PASS, langs=(), **form) -> str:
        base = FORMS.get(kind) or {"address": f"{self.nets.base}/hook/my-flow", "name": "My page on Facebook"}
        return lines.connect(self.core, self.sess["token"], phrase, self.ws, kind, {**base, **form}, when, list(langs))["id"]

    def best(self, n: int = 0) -> dict:
        return share.listing(self.core, self.ws)["clips"][n]

    def out(self, hid: str, *to) -> list:
        with self.core.store.tx() as c:
            return share.out(self.core, c, self.ws, hid, list(to), self.owner)

    def go(self) -> list[str]:
        """What the worker for deliveries does, once the first seconds after a press are over."""
        self.clock.advance(lines.HOLD)
        done = []
        while s := work.one(self.core, "delivery", ["share.send"]):
            done.append(s)
            assert len(done) < 30, "the queue does not drain"
        return done

    def rows(self, place: str) -> list[dict]:
        return [dict(r) for r in self.core.store.all("SELECT * FROM share WHERE workspace_id=? AND place=? ORDER BY rowid", self.ws, place)]

    def acc(self, i: str) -> dict:
        return accounts.get(self.core.store.c, self.ws, i, line=True)

    def later(self, ms: int) -> None:
        self.clock.advance(ms)

    def inbox(self) -> list:
        return self.core.store.all("SELECT * FROM inbox WHERE workspace_id=? AND resolved_at IS NULL AND kind='line'", self.ws)
