"""The places that say what people watch, played back from recorded answers. What was asked is written down."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from attn import tasks, work
from attn.data import rights, sources
from attn.kernel.errors import NotFound, Permanent, StaleLease, Transient
from attn.viral import board
from tests.clip_support import ClipCase

DATA = Path(__file__).parent / "data" / "viral"
NOW = 1798250400000  # 26 December 2026, 02:00 UTC
JPEG = (DATA / "picture.jpg").read_bytes()  # a real one, so that a browser can show it
file = lambda n: (DATA / f"{n}.json").read_bytes()
FILM = b"\x1aE\xdf\xa3 a film of the free world " * 4000


class Places:
    """Rules are a word in the address and its answer: bytes, None (not there), an exception, or a function of the address."""

    def __init__(self) -> None:
        self.rules, self.asked, self.heads, self.saved, self.waits = [], [], [], [], []
        self.films: dict[str, object] = {}
        for r in ((r"languages=ko", file("dailymotion_ko")), (r"languages=ja", file("dailymotion_ja")), (r"api\.dailymotion\.com/videos\?.*sort=trending", file("dailymotion_all")), (r"api\.dailymotion\.com/videos", b'{"list": []}'),
                  (r"mediarequests/top/.*/12/24$", file("commons_top")), (r"mediarequests/top/", None), (r"commons.wikimedia.org/w/api.php", file("commons_info")), (r"nasa.gov/recent.json", file("nasa_recent")), (r"nasa.gov/popular.json", file("nasa_popular")),
                  (r"images-api.nasa.gov/search", file("nasa_search")), (r"nasa.gov/video/.*collection.json", file("nasa_files")), (r"video.blender.org/api/v1/videos\?", file("blender")), (r"youtube/v3/search", file("youtube_search")), (r"youtube/v3/videos", file("youtube_videos")),
                  (r"youtube.com/oembed", file("youtube_oembed")), (r"tiktok.com/oembed", b'{"version": "1.0", "type": "video", "provider_name": "TikTok", "html": "<blockquote></blockquote>"}'), (r"dmcdn.net|ytimg.com|\.jpg", JPEG)):
            self.rules.append(r)

    def on(self, word: str, answer) -> None:
        self.rules.insert(0, (word, answer))

    def get(self, url, hosts, source, cap=None, headers=None, patience=0):
        from urllib.parse import urlsplit
        self.asked.append(url)
        self.heads.append(headers or {})
        self.waits.append(patience)
        if urlsplit(url).hostname not in hosts:
            raise Permanent(f"{urlsplit(url).hostname} is not on this source's list.", f"source:{source}")
        for word, a in self.rules:
            if re.search(word, url):
                a = a(url) if callable(a) else a
                if isinstance(a, Exception):
                    raise a
                if a is not None and cap and len(a) > cap:
                    raise Permanent("The answer was larger than allowed.", f"source:{source}")
                return a
        return None

    def save(self, url, hosts, source, path, cap, on=None, headers=None, patience=60):
        from urllib.parse import urlsplit
        self.saved.append(url)
        assert urlsplit(url).hostname in hosts, url
        a = self.films.get(url, self.films.get("*", FILM))
        a = a(url, path) if callable(a) else a
        if isinstance(a, Exception):
            raise a
        if a is None:
            raise NotFound("This file does not exist any more.")
        path.write_bytes(a[:len(a) // 2])
        if on and on(len(a) // 2, len(a)) is False:
            raise StaleLease("Nobody waits for this film any more.")
        path.write_bytes(a)
        if on:
            on(len(a), len(a))
        return len(a)


def commons(sha1_of: bytes = FILM, **change) -> bytes:
    """The recorded details of Commons, with checksums that fit the film of these tests."""
    d = json.loads(file("commons_info"))
    for p in d["query"]["pages"]:
        for v in p.get("videoinfo", []):
            if v.get("sha1"):
                v["sha1"] = hashlib.sha1(sha1_of).hexdigest()
            if p["title"].removeprefix("File:") in change:
                v["extmetadata"].update(change[p["title"].removeprefix("File:")])
    return json.dumps(d).encode()


def recorded(case, alone: bool = False) -> Places:
    """Turn the clock to the day of the recordings and give the app their answers in place of the internet."""
    from unittest import mock
    case.clock.set(NOW)
    with case.core.store.tx() as c:
        if alone:  # a new app takes no film by itself; here somebody has switched it on
            case.core.store.put_setting(c, case.ws, "viral", {"per_day": 1}, 0, case.owner)
        c.execute("UPDATE right_ SET checked_at=?,recheck_at=?", (NOW, NOW + 30 * 86_400_000))  # the terms were read on another day than the one of these tests
    net = Places()
    net.on(r"commons.wikimedia.org/w/api.php", commons())
    p = mock.patch.object(tasks, "NET", net)
    p.start()
    case.addCleanup(p.stop)
    return net


class ViralCase(ClipCase):
    alone = False  # whether the app takes one film a day by itself

    def setUp(self) -> None:
        super().setUp()
        self.net = recorded(self, self.alone)

    def read(self, **k) -> dict:
        return board.collect(self.core, self.net, self.ws, self.core.clock.now(), **k)

    def board(self, window: str = "day", **k) -> dict:
        return board.listing(self.core, self.ws, window, **k)

    def hot(self, word: str = "", **k):
        """One line of the board by a word of its title."""
        q = "SELECT * FROM hot WHERE workspace_id=?" + (" AND title LIKE ?" if word else "") + "".join(f" AND {x}=?" for x in k)
        return self.core.store.one(q, self.ws, *([f"%{word}%"] if word else []), *k.values())

    def rows(self) -> int:
        return self.core.store.val("SELECT count(*) FROM hot WHERE workspace_id=?", self.ws)

    def clip(self, word: str, **k) -> str:
        return board.reclip(self.core, self.ws, self.owner, self.hot(word)["id"], **k)["film"]

    def run_all(self) -> list[str]:
        out = []
        while s := work.one(self.core, "test", ["clip.find", "edition.render", "viral.hour"]):
            out.append(s)
            assert len(out) < 80, "the queue does not drain"
        return out

    def key(self) -> None:
        """What happens when the owner connects a YouTube key."""
        with self.core.store.tx() as c:
            sources.connect_key(self.core, c, self.ws, self.owner, "youtube_trends", "AIza-test-key-0123456789")

    def allowed(self, key: str, use: str = "access") -> bool:
        return rights.check(self.core.store.c, self.core.clock.now(), self.ws, "source", key, use)[0]


__all__ = ["DATA", "FILM", "JPEG", "NOW", "Permanent", "Places", "StaleLease", "Transient", "ViralCase", "commons", "file", "recorded"]
