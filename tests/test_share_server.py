"""The share loop the way the page uses it: one press, the right people, and nothing after a stop."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from attn import browse
from attn.viral import share
from tests.test_server import Served
from tests.viral_support import recorded

ME = "https://www.youtube.com/@my-channel"


class Sharing(Served):
    def setUp(self) -> None:
        super().setUp()
        self.net = recorded(self)
        self.web = self.browser("owner")
        self.run_jobs("viral.hour")

    def list(self, ask: str = "", web=None) -> dict:
        s, b, _ = (web or self.web).get(f"{self.W}/share{ask}")
        self.assertEqual(s, 200, b)
        return b

    def test_one_press_shares_and_the_next_clip_comes(self):
        d = self.list()
        a, b = d["clips"][:2]
        s, r, _ = self.do("share.out", {"id": a["id"], "to": ["x", "threads"]}, self.web)
        self.assertEqual((s, r["shared"], r["undo"]), (200, ["x", "threads"], {"do": "share.undo", "args": {"id": a["id"], "to": ["x", "threads"]}}))
        self.assertEqual(r["said"], "Open now: X and Threads.")
        self.assertEqual(self.list()["clips"][0]["id"], b["id"])
        self.assertEqual(self.do("share.undo", r["undo"]["args"], self.web)[0], 200)
        self.assertEqual(self.list()["clips"][0]["id"], a["id"])

    def test_skip_and_back(self):
        a = self.list()["clips"][0]
        s, r, _ = self.do("share.skip", {"id": a["id"]}, self.web)
        self.assertEqual((s, r["undo"]["do"]), (200, "share.back"))
        self.assertNotEqual(self.list()["clips"][0]["id"], a["id"])
        self.assertEqual(self.do("share.back", {"id": a["id"]}, self.web)[0], 200)
        self.assertEqual(self.list()["clips"][0]["id"], a["id"])

    def test_the_channel_the_networks_and_the_learning_are_kept(self):
        self.assertEqual(self.do("share.channel", {"url": "nonsense"}, self.web)[0], 422)
        self.assertEqual(self.do("share.channel", {"url": ME}, self.web)[0], 200)
        self.assertEqual(self.do("share.to", {"to": "telegram", "on": True}, self.web)[0], 200)
        self.assertEqual(self.do("share.learn", {"on": False}, self.web)[0], 200)
        d = self.list("?window=week")
        self.assertEqual((d["channel"], d["window"], d["learned"]["on"], "telegram" in d["on"]), (ME, "week", False, True))
        self.assertTrue(d["clips"][0]["text"].endswith(ME))
        self.assertEqual(self.do("share.forget", {}, self.web)[0], 200)
        self.assertEqual(self.web.get(f"{self.W}/share?window=century")[0], 422)

    def test_after_stop_all_the_press_is_refused(self):
        a = self.list()["clips"][0]
        self.assertEqual(self.do("stop.all", {"reason": "test"}, self.web)[0], 200)
        s, r, _ = self.do("share.out", {"id": a["id"], "to": ["x"]}, self.web)
        self.assertEqual((s, r["error"]), (409, "stopped"))

    def test_a_pasted_link_is_ready_to_share_at_once(self):
        s, r, _ = self.do("viral.look", {"text": "Look https://www.tiktok.com/@scout2015/video/6718335390845095173 #fyp"}, self.web)
        self.assertEqual((s, r["go"]), (200, f"#/home?clip={r['added']}"))
        x = self.list(f"?clip={r['added']}")["clip"]
        self.assertEqual((x["links"][0]["key"], x["links"][0]["name"], x["player"].split("?")[0]), ("repost", "TikTok", "https://www.tiktok.com/player/v1/6718335390845095173"))
        s, r, _ = self.do("viral.look", {"text": "https://commons.wikimedia.org/wiki/File:Деления_инфузорий_Colpidium.webm"}, self.web)
        self.assertEqual((s, r["reuse"], r["go"]), (200, "free", "#/viral"), "the video of a free film may stand on your own channel: that is offered there")

    def test_the_page_post_keeps_the_book(self):
        a = self.list()["clips"][0]
        self.do("share.out", {"id": a["id"], "to": ["x"]}, self.web)
        s, d, _ = self.web.get(f"{self.W}/post")
        self.assertEqual((s, d["shared"][0]["title"], d["shared"][0]["to"]), (200, a["title"], ["X"]))
        self.assertEqual((d["learned"]["choices"], d["learned"]["least"], d["learned"]["on"]), (1, 6, True))

    def test_who_may_share(self):
        a = self.list()["clips"][0]
        for role, may, own in (("operator", 200, 403), ("reviewer", 403, 403), ("readonly", 403, 403)):
            self.person(role)
            w = self.browser(role)
            self.assertEqual(len(self.list(web=w)["clips"]), 12)
            self.assertEqual(self.do("share.out", {"id": a["id"], "to": ["x"]}, w)[0], may, role)
            self.assertEqual(self.do("share.to", {"to": "reddit", "on": True}, w)[0], may, role)
            self.assertEqual(self.do("share.channel", {"url": ME}, w)[0], own, role)

    def test_only_the_players_of_the_networks_may_open_in_the_page(self):
        csp = {k: v for k, _, v in (x.strip().partition(" ") for x in self.web.get("/")[2]["Content-Security-Policy"].split(";"))}
        self.assertEqual(csp["frame-src"].split(), ["'self'", *share.FRAMES])
        self.assertEqual((csp["script-src"], csp["img-src"], csp["connect-src"]), ("'self'", "'self' blob: data:", "'self'"))
        self.assertTrue(all(x["player"].startswith(share.FRAMES) for x in self.list()["clips"]))

    def test_the_computer_opens_every_network_at_once(self):
        with mock.patch.object(browse, "way", lambda: ["open"]), mock.patch.object(browse, "pages") as go:
            d = self.list()
            self.assertTrue(d["opens"])
            a = d["clips"][0]
            body = {"id": a["id"], "to": d["on"][:3], "open": True, "request_id": "one-press"}
            for _ in range(2):  # the answer got lost and the page asks again
                s, r, _ = self.do("share.out", body, self.web)
                self.assertEqual((s, r["opened"]), (200, True))
            go.assert_called_once_with([next(k["address"] for k in a["links"] if k["key"] == p) for p in d["on"][:3]])
            self.assertIn("X, Facebook and Threads", r["said"])

    def test_when_nothing_opens_nothing_is_written_down(self):
        with mock.patch.object(browse, "way", lambda: ["open"]), mock.patch.object(browse, "pages", side_effect=OSError("no browser")):
            a = self.list()["clips"][0]
            s, r, _ = self.do("share.out", {"id": a["id"], "to": ["x"], "open": True}, self.web)
            self.assertEqual((s, r["error"]), (409, "browser"))
            d = self.list()
            self.assertEqual((d["clips"][0]["id"], d["today"]["clips"]), (a["id"], 0))

    def test_practice_opens_nothing(self):
        with self.core.store.tx() as c:
            c.execute("UPDATE workspace SET practice=1 WHERE id=?", (self.ws,))
        with mock.patch.object(browse, "way", lambda: ["open"]), mock.patch.object(browse, "pages") as go:
            d = self.list()
            self.assertEqual((d["opens"], d["practice"]), (False, True))
            s, r, _ = self.do("share.out", {"id": d["clips"][0]["id"], "to": ["x"], "open": True}, self.web)
            self.assertEqual((s, r["opened"]), (200, False))
            go.assert_not_called()


class Pages(unittest.TestCase):
    """Opening pages in the person's own browser, from the computer itself."""
    ADDRESS = "https://x.com/intent/tweet?text=%EC%95%88%EB%85%95%20%26%20%3B%20%24%28id%29&url=https%3A%2F%2Fexample.org%2Fa"

    def test_only_pages_of_the_web_are_opened(self):
        with mock.patch.object(browse, "way", lambda: ["false"]):
            for bad in ("file:///etc/passwd", "http://127.0.0.1:1/", "javascript:alert(1)", "-a", "https://x.com/ a", "https://x.com/\n"):
                with self.assertRaises(ValueError):
                    browse.pages([self.ADDRESS, bad])

    TWO, CHROME = [ADDRESS, "https://www.threads.com/"], ["-b", "com.google.Chrome"]

    def mac(self, chrome: str, other: str = "exit 0") -> list[list[str]]:
        """What a Mac was told when its command answers like this. The answers are those of a real one (macOS 26.7)."""
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        (d / "open").write_text(f'#!/bin/sh\necho "$*" >> {d}/got\nif [ "$1" = -b ]; then {chrome}; else {other}; fi\n')
        (d / "open").chmod(0o755)
        try:
            with mock.patch.object(browse.sys, "platform", "darwin"), mock.patch.object(browse, "way", lambda: [str(d / "open")]), mock.patch.object(browse, "WAIT", 1.5):
                browse.pages(self.TWO)
        finally:
            self.told = [x.split(" ") for x in (d / "got").read_text().splitlines()]
        return self.told

    def test_a_mac_opens_them_in_chrome_and_without_chrome_in_its_own_browser(self):
        self.assertEqual(self.mac("exit 0"), [[*self.CHROME, *self.TWO]])
        none = "echo 'LSCopyApplicationURLsForBundleIdentifier() failed while trying to determine the application with bundle identifier com.google.Chrome.' >&2; exit 1"
        self.assertEqual(self.mac(none), [[*self.CHROME, *self.TWO], self.TWO])
        with self.assertRaises(OSError):
            self.mac(none, "exit 1")

    def test_a_busy_browser_does_not_get_the_pages_twice(self):
        """It answers too late for the command of the Mac, which then speaks of an error. The pages open all the same."""
        self.assertEqual(self.mac("echo '_LSOpenURLsWithCompletionHandler() failed with error -1712 for the URLs https://x.com/ and https://www.threads.com/.' >&2; exit 1"), [[*self.CHROME, *self.TWO]])

    def test_nobody_waits_for_a_browser_that_starts_or_for_a_question_of_the_mac(self):
        t = time.time()
        self.assertEqual(self.mac("exec sleep 6"), [[*self.CHROME, *self.TWO]])
        self.assertLess(time.time() - t, 4)

    @unittest.skipIf(sys.platform == "darwin", "a Mac has its own command")
    def test_a_computer_with_a_screen_gets_each_page_once_and_word_for_word(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d)
        (d / "xdg-open").write_text(f'#!/bin/sh\nprintf "%s\\n" "$#" "$1" >> {d}/got\n')
        (d / "xdg-open").chmod(0o755 | stat.S_IXUSR)
        with mock.patch.dict(os.environ, {"PATH": f"{d}:{os.environ['PATH']}", "DISPLAY": ":0"}), mock.patch.object(browse, "wsl", lambda: False):
            browse.pages([self.ADDRESS, "https://www.threads.com/"])
            end = time.time() + 10
            while time.time() < end and (not (d / "got").exists() or len((d / "got").read_text().split()) < 4):
                time.sleep(0.02)
        self.assertCountEqual((d / "got").read_text().splitlines(), ["1", self.ADDRESS, "1", "https://www.threads.com/"])

    @unittest.skipIf(sys.platform == "darwin", "a Mac always has a screen")
    def test_without_a_screen_the_page_in_the_browser_does_it(self):
        with mock.patch.dict(os.environ, clear=False):
            for k in ("DISPLAY", "WAYLAND_DISPLAY"):
                os.environ.pop(k, None)
            self.assertEqual(browse.way(), [])
            with self.assertRaises(OSError):
                browse.pages([self.ADDRESS])

    @unittest.skipUnless(sys.platform == "darwin" and os.environ.get("CI"), "opens real windows: only on a Mac at which nobody sits")
    def test_a_mac_opens_both_pages_with_one_command(self):
        got = []

        class Web(BaseHTTPRequestHandler):
            def do_GET(self):
                got.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), Web)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        with mock.patch.object(browse, "SAFE", __import__("re").compile(r"http://127\.0\.0\.1:\d+/[ab]")):
            browse.pages([f"http://127.0.0.1:{srv.server_port}/{k}" for k in "ab"])
        end = time.time() + 90
        while time.time() < end and not {"/a", "/b"} <= set(got):
            time.sleep(0.2)
        self.assertLessEqual({"/a", "/b"}, set(got))


del Served
