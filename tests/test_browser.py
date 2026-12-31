"""The pages in a real browser, against the real server. Needs Node and Playwright; without them these tests are skipped and say so."""
from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote_plus

from attn import alerts, brand, browse, clips, flow, parts, proof, work
from attn.core import Core
from attn.server.http import App
from attn.change import rehearse
from attn.change.newer import Newer
from attn.change.updates import Updates
from attn.data import assets, records, rights
from attn.discover import hourly, rank
from attn.viral import board, costs, lines, pen, share
from attn.kernel.clock import DAY, HOUR
from attn.deliver import accounts, dispatch, hand, recall
from attn.produce import studio
from attn.server import state
from checks.world import rule
from gateway import renew
from gateway.releases import Releases, load, save
from tests import receiver, test_delivery as delivery
from tests.clip_support import Cutter, heard
from tests.feature_kit import bundle, second
from tests.open_support import BOT, PRICED, networks
from tests.pen_support import KEYS, LINES, minds
from tests.support import HERE, PASS
from tests.test_proof import SMALL as SMALL_SCOPE
from tests.test_change_server import ASK, ChangeServed
from tests.update_kit import PUB, base, package
from tests.viral_support import FILM, recorded, file

SCENES = Path(__file__).parent / "browser" / "run.js"


def browser() -> str:
    """Empty when a browser can be driven here, otherwise the reason."""
    if not shutil.which("node"):
        return "Node is not installed"
    r = subprocess.run(["node", "-e", "process.stdout.write(require('playwright').chromium.executablePath())"], capture_output=True, text=True, timeout=60)
    return "" if r.returncode == 0 and Path(r.stdout.strip()).exists() else "Playwright with its Chromium is not installed"


NONE = browser()


class Ear:
    """Listens on this computer for anything that gets out: connections and single packets."""

    def __init__(self, case) -> None:
        self.heard, self.page = [], ""
        self.tcp, self.udp = socket.socket(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.tcp.bind(("127.0.0.1", 0))
        self.tcp.listen(20)
        self.port = self.tcp.getsockname()[1]
        self.udp.bind(("127.0.0.1", self.port))
        for f in (self._tcp, self._udp):
            threading.Thread(target=f, daemon=True).start()
        case.addCleanup(self.tcp.close)
        case.addCleanup(self.udp.close)

    def _tcp(self) -> None:
        while True:
            try:
                s, _ = self.tcp.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(s,), daemon=True).start()

    def _one(self, s) -> None:
        """Answers everything with “nothing here”, so a page that tries to leave stays where it is. Serves the control page itself."""
        s.settimeout(3)
        try:
            first = s.recv(4000).decode("latin1").split("\r\n")[0]
            if first.startswith("GET /control"):
                b = self.page.encode()
                s.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\nContent-Length: %d\r\n\r\n%s" % (len(b), b))
                return
            self.heard.append(first or "a connection without a word")
            s.sendall(b"HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n")
        except OSError:
            self.heard.append("a connection without a word")
        finally:
            s.close()

    def _udp(self) -> None:
        while True:
            try:
                self.udp.recvfrom(400)
            except OSError:
                return
            self.heard.append("a packet")


@unittest.skipIf(NONE, NONE)
class Seen(ChangeServed):
    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.object(browse, "way", lambda: [])  # on a computer with a screen a test must not open real pages
        p.start()
        self.addCleanup(p.stop)

    def see(self, scene: str, login: str = "owner", **data) -> dict:
        r = subprocess.run(["node", str(SCENES), scene, json.dumps({"port": self.port, "phrase": PASS, "ws": self.ws, **data})], capture_output=True, text=True, timeout=150)
        out = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"ok": False, "why": r.stderr[-1500:]}
        self.assertTrue(out["ok"], (out, r.stderr[-600:]))
        return out

    def working(self, *kinds) -> None:
        """A worker beside the browser, as in the real app."""
        end = threading.Event()

        def loop():
            while not end.wait(0.1):
                work.one(self.core, "t", list(kinds))
            self.core.store.release_thread()
        t = threading.Thread(target=loop)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(end.set)


PANEL = '''<main><h1>Tally</h1><p id="out">…</p><p>Notes kept: <span id="kept">0</span></p><label for="t">Note</label><input id="t"><button id="b">Save the note</button>
<label for="draft">Draft</label><input id="draft"><button id="jump">Show second 2</button><button id="hello">Say hello</button></main>'''
JS = '''const $ = (i) => document.getElementById(i);
const show = () => app.call("show").then((r) => { $("out").textContent = JSON.stringify(r.counts); $("kept").textContent = r.notes.length; });
show();
$("b").addEventListener("click", () => app.call("note", {text: $("t").value}).then(show));
$("jump").addEventListener("click", () => app.play("EDITION", 2));
$("hello").addEventListener("click", () => app.say("hello"));
'''


class NewVersion(Seen):
    """The app itself is renewed from its own page. A stand-in for the supervisor answers here; tests/test_whole.py does it with the real one."""

    def setUp(self) -> None:
        super().setUp()
        self.rel = Releases(self.home, base(self.home / "installed"), self.clock.now)
        self.rel.start()
        p = mock.patch.object(rehearse, "PROTECTED", ["test_kernel_safety.StopTests"])
        p.start()
        self.addCleanup(p.stop)
        self.answer()
        end = threading.Event()

        def loop():
            while not end.is_set():
                work.one(self.core, "t", ["update.rehearse"])
                a = load(self.home / "gateway/ask.json")
                if a and a["do"] == "renew":
                    (self.home / "gateway/ask.json").unlink()
                    self.core.hand_over()  # which the worker does all the time
                    self.rel.signed(a["approval"], "renew", version=a["version"])
                    self.way = a["id"]
                elif a:
                    (self.home / "gateway/ask.json").unlink()
                    back = a["do"] == "back"
                    d = self.rel.state()["previous"] if back else a["package"]
                    self.rel.allow(d, a["approval"], action=a["do"])
                    self.rel.point(d, "back" if back else "update")
                    v = self.rel.info(d)["version"]
                    self.answer(id=a["id"], do=a["do"], ok=True, version=v, text=f"Version {v} runs.", down_ms=2100)
                Updates(self.core).watch()
                Newer(self.core).watch()
                self.walk(end)
                end.wait(0.1)
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        self.addCleanup(t.join, 60)
        self.addCleanup(end.set)

    way = ""

    def walk(self, end: threading.Event) -> None:
        """What the program outside the app writes down while it works."""
        if not self.way:
            return
        for phase, text in (("fetching", ""), ("installing", ""), ("failed", "The app needs 1 GB on this disk.")):
            save(self.home / "gateway/renew.json", {"id": self.way, "version": "9.1.0", "phase": phase, "text": text, "at": self.clock.now()})
            Newer(self.core).watch()
            end.wait(1.5)
        self.way = ""

    def answer(self, renews: bool = False, **last) -> None:
        save(self.home / "gateway/state.json", {"at": self.clock.now(), "phase": "running", "last": last, "release": {}, "renews": renews})

    def test_from_the_file_to_its_use_and_back(self):
        f = package(self.rel, self.clock.now(), Path(tempfile.mkdtemp(prefix="attn-test-")) / "new.attnpkg")
        out = self.see("update", file=str(f), key=PUB.public.hex())
        self.assertEqual(out["given"], "maker")
        self.assertIn("in place of version 1.0.0", out["sign"])
        self.assertGreaterEqual(out["groups"], 4)
        self.assertEqual(self.ok(self.web.get(f"{self.W}/changes"))["updates"]["app"]["version"], "1.0.0")
        self.assertEqual(self.core.store.val("SELECT state FROM change_ WHERE kind='patch'"), "undone")
        self.assertEqual(out["noise"], [])

    def test_the_newest_one_by_one_press(self):
        """It is on its way, and this time something is in the way: the reason stands beside the button that tries again."""
        found = {"version": "9.1.0", "ref": "work", "news": ["Share with one press.", "It learns."]}
        p = mock.patch.object(renew, "look", return_value=found)
        p.start()
        self.addCleanup(p.stop)
        self.answer(renews=True)
        out = self.see("newest")
        self.assertNotIn("9.1.0", out["home"])
        self.assertIn("Version 9.1.0 is ready\n", out["ready"])
        self.assertIn("Share with one press.\nIt learns.", out["ready"])
        self.assertIn("comes back by itself", out["sign"])
        self.assertIn("You can go on working", out["way"])
        self.assertIn("It did not go in. The app needs 1 GB on this disk.", out["failed"])
        self.assertIn("Update now", out["failed"])
        self.assertEqual((out["found"], out["noise"]), ([], []))

    def test_an_open_page_loads_itself_again_when_the_app_is_new(self):
        """Unless somebody is typing: then it says so and waits."""
        out = self.see("renewed", login2="owner")
        self.assertEqual((out["first"], out["typing"], out["after"]), (HERE, True, True))


class Changes(Seen):
    """The Change Center as a person uses it: no terminal, no other program than the browser."""

    def work(self) -> None:
        """The background worker, as it runs beside the app."""
        end = threading.Event()

        def loop():
            while not end.is_set():
                work.one(self.core, "t", ["change.check"])
                end.wait(0.1)
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        self.addCleanup(t.join, 20)
        self.addCleanup(end.set)

    def test_from_a_wish_to_a_folder_for_the_builder(self):
        out = self.see("ask")
        v = self.ok(self.web.get(f"{self.W}/change/{out['id']}"))
        self.assertEqual((v["state"], v["title"], out["name"]), ("building", "Tally of languages", "work-tally-of-languages.zip"))
        self.assertEqual(out["noise"], [])

    def test_checked_tried_signed_used_and_undone(self):
        cid = self.ok(self.do("change.ask", {"text": ASK, "title": "Tally"}))["change"]
        f = Path(tempfile.mkdtemp(prefix="attn-test-")) / "result.zip"
        f.write_bytes(self.with_task(cid, bundle()))
        self.work()
        out = self.see("returned", change=cid, file=str(f))
        self.assertEqual(self.ok(self.web.get(f"{self.W}/change/{cid}"))["state"], "undone")
        self.assertEqual(out["noise"], [])

    def test_the_old_and_the_new_version_side_by_side(self):
        self.live()
        cid = self.ok(self.do("change.ask", {"text": "Keep the time of each note.", "feature": "tally"}))["change"]
        up = self.ok(self.send(self.with_task(cid, second())))
        self.ok(self.do("change.return", {"id": cid, "upload": up["upload"]}))
        self.checked(cid)
        self.ok(self.do("change.trial", {"id": cid}))
        out = self.see("compare", change=cid)
        self.assertEqual((out["kept"], out["wide"]), (["Tally", "Tally"], True))
        self.assertGreater(out["lines"], 1)
        self.assertEqual(out["noise"], [])

    def test_a_suggestion_of_a_feature_is_decided_from_the_inbox(self):
        eid, _ = self.suggested()
        out = self.see("suggested")
        self.assertIn("A calmer headline", out["said"])
        self.assertEqual(self.core.store.val("SELECT state FROM proposal WHERE edition_id=?", eid), "accepted")
        self.assertEqual(out["noise"], [])

    def test_a_trial_says_so_in_the_menu(self):
        cid = self.candidate()
        self.again()
        self.ok(self.do("change.trial", {"id": cid}))
        self.assertEqual(self.see("menu")["added"], ["Tally (trial)"])


class Frame(Seen):
    def test_a_feature_works_inside_its_frame(self):
        e = self.make()
        self.live(bundle({"panel.html": PANEL, "panel.js": JS.replace("EDITION", e["id"])}))
        out = self.see("feature")
        self.assertEqual(json.loads(out["counts"]), {"en": 1})
        self.assertIn(f"/file/{e['id']}/video.mp4", out["film"])
        self.assertEqual(out["size"][1:], ["allow-scripts", "Tally"])
        self.assertGreater(out["size"][0], 150)
        self.assertEqual(out["noise"], [])

    def test_nothing_gets_out_of_the_frame(self):
        ear = Ear(self)
        js = HOSTILE.replace("PORT", str(ear.port))
        ear.page = f'<!doctype html><main><p id="done">…</p><pre id="tried"></pre><button id="go">Go</button></main><script>const app = {{}};\n{js}</script>'
        self.see("control", ear=ear.port)
        heard, ear.heard[:] = {re.sub(r"[?].*| HTTP.*", "", x).split("/")[-1] for x in ear.heard}, []
        self.assertGreaterEqual(heard, {"fetch", "xhr", "beacon", "events", "img", "x.js", "x.css", "ahead", "preload", "frame", "window", "form", "top", "a packet"}, "without the frame the same attempts are heard, so silence means something")
        self.live(bundle({"panel.html": '<main><h1>Tally</h1><p id="done">…</p><pre id="tried">{}</pre><button id="go">Go</button></main>', "panel.js": js}))
        out = self.see("hostile")
        self.assertEqual({k: v for k, v in out["tried"].items() if v not in ("refused", "asked")}, {}, "these got through")
        self.assertGreaterEqual(len(out["tried"]), 30)
        self.assertEqual(ear.heard, [], "somebody outside heard the feature")  # some attempts cannot tell from inside: this is the judge
        self.assertEqual((out["top"], out["pages"], out["head"]), (True, 1, "Tally"))
        gone = self.see("leaves")
        self.assertTrue(gone["top"])
        self.assertFalse([u for u in gone["frames"] if str(ear.port) in u], gone)
        self.assertEqual(ear.heard, [], "somebody outside heard the feature")


class Redraw(Seen):
    def test_what_stays_is_never_moved(self):
        out = self.see("redraw")
        self.assertEqual((out["gone"], out["come"], out["moved"], out["order"], out["same"]), ([3, True, True], [5, True, True], "new d", "cba", True))
        self.assertEqual(out["plain"], [True, 2, True, "#text P FIELDSET UL", "wordsand thiselsewhere"])
        self.assertEqual((out["grows"], out["noise"]), (["10%", "60%", ""], []), "a bar moves while the page is open")
        self.assertEqual(out["named"], ["The Earth"] * 2, "a screen reader never meets a picture without a name")


class Remedies(Seen, delivery.Platform):
    def test_every_reason_stands_beside_what_to_press(self):
        self.pass_review(self.make("moon", "en"))
        e = self.edition("moon")
        aid = self.account(label="Second channel")
        self.core.stop.stop(f"ch:{aid}", self.owner, "test", "trying it", self.clock.now())
        held = self.approve(e, aid, "private")["id"]
        self.drain()
        out = self.see("remedies", held=held, edition=e["id"], phrase=PASS)
        for where in ("delivery", "edition"):
            self.assertTrue(all(label for _, label, _ in out[where]), out[where])
        self.assertIn(["This channel is paused: trying it.", "Resume", ""], out["delivery"])
        self.assertIn("#/destinations", [c for *_, c in out["delivery"]], out["delivery"])
        self.assertFalse(self.core.stop.state(self.ws, [aid])["scopes"][f"ch:{aid}"]["stopped"])
        self.assertEqual(len(out["after"]), len(out["delivery"]) - 1, "what is settled is no longer a reason")


class Alerts(Seen):
    def test_the_owner_sets_up_a_phone_and_says_that_it_arrived(self):
        url, got = receiver.serve(self)
        end = threading.Event()

        def loop():
            while not end.wait(0.2):
                alerts.tend(self.core)
                work.one(self.core, "t", ["alert.send"])
            self.core.store.release_thread()
        t = threading.Thread(target=loop)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(end.set)
        out = self.see("alerts", server=url.removesuffix("/hook"))
        self.assertIn("Nobody is told yet", out["before"])
        self.assertEqual((got[0][0], got[0][1]["topic"], got[0][1]["title"]), ("/", out["name"], f"This is how {brand.NAME} reaches you"))
        self.assertIn("Did it arrive?", out["waiting"])
        self.assertIn("Works", out["after"])
        self.assertEqual(out["restart"], 1)


class Clips(Seen, delivery.Platform):
    """From a dropped recording to finished clips, without a form that has to be understood first."""

    def setUp(self) -> None:
        super().setUp()
        self.cut = Cutter()
        self.cut.steps = [(0.4, "Listening")]
        p = mock.patch.object(studio, "worker", self.cut)
        p.start()
        self.addCleanup(p.stop)
        self.working("clip.find", "edition.render")

    def test_from_a_dropped_recording_to_finished_clips(self):
        out = self.see("clips")
        self.assertEqual((out["asked"], out["still"]), (["My surf trip.mp4"], True), "without the tick nothing is taken")
        self.assertEqual([c["title"] for c in out["cards"]], ["Why does nobody talk about this?", "I never trade before ten in the morning."])
        self.assertIn("/file/", out["film"])
        self.assertEqual(out["playing"], 1, "one clip plays at a time")
        self.assertIn("Slow is fine", out["changed"])
        self.assertIn("Slow", [p.get("cover") for p in self.cut.plans], "what was typed under “More choices” arrives as well")
        self.assertEqual((out["away"], out["back"], out["third"]), (1, 2, 3))
        self.assertEqual(out["noise"], [])
        self.assertEqual({r["state"] for r in self.core.store.all("SELECT state FROM film")}, {"gone"}, "the last press ended every use")

    def test_a_redraw_loads_no_picture_and_no_film_again(self):
        clips.take(self.core, self.ws, self.owner, self.dropped(), "surf.mp4", mine=True)
        second = next(e for e in self.two() if json.loads(e["meta"])["title"].startswith("I never trade"))
        out = self.see("again", edition=second["id"])  # not the one that plays on the sheet: the browser still holds that film
        self.assertTrue(any("video.mp4" in x for x in out["first"]), out["first"])
        self.assertEqual((out["sheet"], out["film"]), ([], []))

    def two(self) -> list:
        """The two finished clips, as soon as the worker has made them."""
        for _ in range(100):
            if len(es := self.core.store.all("SELECT * FROM edition WHERE state='review' ORDER BY id")) == 2:
                return es
            time.sleep(0.1)
        self.fail("the clips were not made")

    def test_a_file_that_cannot_be_read_says_why(self):
        self.cut.unreadable = "This file is damaged. Copy it again from the camera."
        out = self.see("unreadable")
        self.assertIn("This file is damaged.", out["said"])
        self.assertEqual(out["noise"], [])

    def test_ending_a_recording_whose_clip_is_out_leads_to_the_decision(self):
        f = clips.take(self.core, self.ws, self.owner, self.dropped(), "surf.mp4", mine=True)["film"]
        e = self.two()[0]
        self.grant("publish", self.acc)
        self.pass_review(e)
        self.approve(self.core.store.one("SELECT * FROM edition WHERE id=?", e["id"]), self.acc, "private")
        self.drain("op.dispatch", "op.reconcile")
        out = self.see("forbid", film=f)
        self.assertRegex(out["at"], r"^#/recall/")

    def dropped(self) -> Path:
        d = self.core.home / "work" / "uploads"
        d.mkdir(parents=True, exist_ok=True)
        (d / "in").write_bytes(b"film" * 900)
        return d / "in"


class Films(Seen):
    """An app in which recordings become finished clips at once. No tests of its own."""

    def setUp(self) -> None:
        super().setUp()
        self.cut = Cutter()
        p = mock.patch.object(studio, "worker", self.cut)
        p.start()
        self.addCleanup(p.stop)

    def recording(self, name: str = "My surf trip.mp4") -> list:
        d = self.core.home / "work" / "uploads"
        d.mkdir(parents=True, exist_ok=True)
        (d / "in").write_bytes(b"film" * 900 + name.encode())
        f = clips.take(self.core, self.ws, self.owner, d / "in", name, mine=True)["film"]
        self.run_jobs("clip.find", "edition.render")
        with self.core.store.tx() as c:
            return clips.listing(self.core, c, self.ws, f)["films"][0]["clips"]


class Menu(Films):
    """Four things to press. Everything else stands behind one word, and comes out by itself where it is needed."""

    def test_five_things_and_one_word_for_the_rest(self):
        self.recording()
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "provider:gdelt", "The source did not answer three times in a row.")
        out = self.see("menu_five")
        five = ["Home", "Viral", "Post", "Costs", "Help"]
        self.assertEqual(out["first"], five)
        self.assertEqual((out["post"], out["more"]), ("2 waiting", "1 waiting"), "what waits behind the word is counted on it")
        self.assertEqual(out["heads"], ["Stories and posts", "Set up", "Look after"])
        self.assertEqual((out["all"][:5], len(out["all"]), len(set(out["all"]))), (five, out["pages"], out["pages"]), "every page is there once")
        self.assertEqual(out["kept"], out["all"], "opened by hand it stays open, after a reload too")
        self.assertEqual(out["shut"], five)
        self.assertEqual((out["inside"], out["at"]), (out["all"], "Sources"), "a page that stands behind the word opens it")
        self.assertEqual(out["closed"], five, "closed by hand it stays closed on this page")
        self.assertEqual((out["other"], out["at2"]), (out["all"], "Rights"))
        self.assertEqual(out["home"], five)
        self.assertEqual(out["noise"], [])

    def test_the_menu_works_on_a_phone(self):
        self.recording()
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "provider:gdelt", "The source did not answer three times in a row.")
        self.step_up()
        self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Try it", "UTC", practice=True)
        out = self.see("menu_phone")
        self.assertEqual(out["tabs"], ["Home", "Viral", "Post2 waiting", "More1 waiting"])
        self.assertEqual(out["top"], ["Pause", "Stop all"], "both controls stand in the top bar with their words")
        self.assertEqual(out["wrong"], [])
        self.assertEqual(out["inside"][:3], ["Find a page or an action", "CostsFree", "Help"])
        self.assertEqual((len(out["inside"]), out["twice"]), (out["pages"] - 3 + 1, 0), "what stands in the bar is not said twice")
        self.assertEqual((out["free"], out["page"], out["shut"], out["now"]), (True, "Sources", 0, "true"))
        self.assertEqual((out["escaped"], out["back"]), (0, "More"))
        self.assertIn("is stopped", out["stopped"], "after Stop the answer is seen, not the menu")
        self.assertEqual(out["tag"], "Practice")
        self.assertEqual(out["noise"], [])


class Post(Films):
    """Out into the world: one yes for the film, one press for each network."""

    def by(self, platform: str) -> str:
        return self.core.store.val("SELECT id FROM account WHERE platform=? AND adapter='hand'", platform)

    def told(self, e: str, *platforms) -> list:
        """Posted by the owner, network by network."""
        out = []
        for p in platforms:
            with self.core.store.tx() as c:
                o = hand.give(self.core, c, self.ws, e, self.core.store.val("SELECT digest FROM edition WHERE id=?", e), self.by(p), [self.by(x) for x in platforms], self.owner)
                out.append(hand.up(self.core, c, self.ws, o["id"], self.owner)["id"])
        return out

    def test_from_the_finished_clip_to_four_networks(self):
        self.recording()
        self.working("edition.render")
        out = self.see("post")
        self.assertEqual((out["first"], out["next"]), ("Why does nobody talk about this?", "I never trade before ten in the morning."))
        self.assertEqual(out["chips"], ["TikTok", "Instagram", "YouTube", "Facebook"])
        self.assertEqual([s["at"].split("/")[2] for s in out["steps"]], ["www.tiktok.com", "www.instagram.com", "www.youtube.com", "www.facebook.com"])
        for s, n in zip(out["steps"], ("TikTok", "Instagram", "YouTube", "Facebook")):
            self.assertEqual(s["text"], "Why does nobody talk about this?")
            self.assertIn(f"{n} is open in another tab", s["says"])
        self.assertEqual(out["films"], ["Why does nobody talk about this.mp4"], "one film in the Downloads, not four")
        self.assertIn("Done. It is up on TikTok, Instagram, YouTube and Facebook.", out["said"])
        self.assertEqual(len(out["out"]), 4)
        self.assertEqual(out["noise"], [])
        self.assertEqual({r["state"] for r in self.core.store.all("SELECT state FROM op")}, {"told"})

    def test_the_choice_of_networks_stays(self):
        self.recording()
        out = self.see("post_chips")
        self.assertEqual((out["left"], out["after"], out["noise"]), (False, [True, True, False, False], []))

    def test_a_connected_channel_is_served_by_the_app(self):
        with self.core.store.tx() as c:
            a = accounts.create(c, self.clock.now(), self.ws, self.owner, platform="youtube", label="My channel", environment="live", langs=["en"])
            accounts.set_status(c, self.clock.now(), self.ws, a, "connected")
        self.recording()
        out = self.see("post_auto")
        self.assertEqual(out["refused"].count("The owner has not given permission to publish here yet."), 1, "nothing leaves, and the page says why, once")
        self.assertEqual((out["said"], out["opened"]), ("", 0))
        with self.core.store.tx() as c:
            rights.set_right(c, self.clock.now(), self.ws, self.owner, kind="platform", subject="youtube@live", use="publishing", status="conditional", conditions="My own channel.", confirmed=True)
        self.grant("publish", a, environment="live")
        out = self.see("post_auto")
        self.assertEqual((out["said"].strip(), out["refused"], out["opened"], out["noise"]), ("The app posts it to My channel by itself now.", "", 0, []))

    def test_somebody_has_to_understand_the_language(self):
        self.cut.heard = heard("ko")
        self.recording("seoul.mp4")
        out = self.see("post_reader")
        self.assertEqual((out["early"], out["noise"]), (0, []))
        self.assertIn("ko", json.loads(self.core.store.val("SELECT langs FROM membership WHERE principal_id=?", self.owner)))

    def test_after_a_stop_the_button_says_why(self):
        self.recording()
        out = self.see("post_stopped")
        self.assertEqual((out["off"], out["noise"]), ("true", []))
        self.assertIn("stopped", out["why"].lower())

    def test_questions_and_posts_from_earlier(self):
        a, b = [x["edition"] for x in self.recording()]
        self.told(a, "tiktok")
        with self.core.store.tx() as c:
            o = hand.give(self.core, c, self.ws, b, self.core.store.val("SELECT digest FROM edition WHERE id=?", b), self.by("instagram"), [self.by("instagram")], self.owner)
            clips.away(self.core, c, self.ws, b, self.owner)  # thrown away while the question was open
        t = self.told(self.recording("Another day.mp4")[0]["edition"], "facebook")[0]
        with self.core.store.tx() as c:
            dispatch.ask_withdraw(self.core, c, self.ws, t, self.owner, "A wrong name in it.", True)
        out = self.see("post_lists")
        self.assertEqual((len(out["first"]["asked"]), len(out["first"]["down"])), (1, 1), out)
        self.assertIn("Instagram", out["first"]["asked"][0])
        self.assertIn("A wrong name in it.", out["first"]["down"][0])
        self.assertIn("not an address of TikTok", out["wrong"])
        self.assertEqual(out["link"], "https://www.tiktok.com/@me/video/7301")
        self.assertEqual([x.split("/")[-1] for x in out["noise"]], ["post.link"], "only the refused address")
        self.assertEqual(self.core.store.val("SELECT state FROM op WHERE id=?", o["id"]), "told")

    def test_it_reads_well_in_every_look(self):
        self.recording()
        looks = [{"name": "light", "width": 1280, "height": 900}, {"name": "dark", "width": 1280, "height": 900, "theme": "dark"}, {"name": "phone", "width": 390, "height": 844}, {"name": "narrow", "width": 320, "height": 640}]
        for k in looks:
            out = self.see("post_seen", look=k)
            self.assertEqual((k["name"], out["found"], out["noise"]), (k["name"], [], []))
            with self.core.store.tx() as c:  # the next look begins with the next network
                for o in c.execute("SELECT id FROM op WHERE state='ready' AND dispatched_at IS NOT NULL").fetchall():
                    hand.leave(self.core, c, self.ws, o[0], self.owner)


class Lists(Seen):
    """An app with the recorded lists of one day and a worker beside it. No tests of its own."""
    READ, ALONE, FETCH = True, False, 0.0

    def setUp(self) -> None:
        super().setUp()
        self.net = recorded(self, self.ALONE)

        def film(url, path):
            time.sleep(self.FETCH)  # so that a person, or a test, can see that something is on its way
            return FILM if "wikimedia" in url else FILM + url.encode()  # every film is another one
        self.net.films["*"] = film
        self.cut = Cutter()
        self.cut.steps = [(0.4, "Listening")]
        p = mock.patch.object(studio, "worker", self.cut)
        p.start()
        self.addCleanup(p.stop)
        if self.READ:
            self.run_jobs("viral.hour")
        else:
            with self.core.store.tx() as c:
                c.execute("UPDATE job SET not_before=? WHERE kind='viral.hour'", (self.clock.now() + DAY,))
        self.end = threading.Event()

        def loop():
            while not self.end.wait(0.1):
                work.one(self.core, "t", ["viral.hour", "clip.find", "edition.render", "share.send"])
            self.core.store.release_thread()
        t = threading.Thread(target=loop)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(self.end.set)


class Viral(Lists):
    """What goes viral, what may be used, and one press from there to clips."""

    def test_from_the_list_to_finished_clips(self):
        out = self.see("viral")
        self.assertEqual((out["first"]["tab"], out["first"]["lead"], out["first"]["free"]), ("Day", 16, 12))
        self.assertIn("Dailymotion", out["first"]["top"])
        self.assertIn("6,221 views", out["first"]["top"])
        self.assertIn("CC BY-SA 4.0", out["first"]["card"])
        self.assertRegex(out["only"]["at"], r"^#/clips/fm_")
        self.assertEqual(out["only"]["films"], 1)
        self.assertIn("CC BY-SA 4.0", out["only"]["credit"])
        self.assertEqual(out["held"], 1, "without the tick nothing happens")
        self.assertEqual((out["calm"], out["all"]), (16, 17))
        self.assertIn("1 clip about tragedies and politics is left out", out["said"])
        n = len(board.listing(self.core, self.ws, "month", lang="ja", calm=False)["viral"])
        self.assertEqual(out["after"], {"tab": "Month", "lang": "ja", "n": n}, "a choice stays after a reload")
        self.assertIn("window=month", out["at"])
        self.assertEqual(out["noise"], [])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 2)

    def test_the_filled_page_in_three_looks(self):
        for look in (Tour.LOOK, TourDark.LOOK, TourPhone.LOOK):
            with self.subTest(look=look["name"]):
                out = self.see("viral_seen", look=look)
                self.assertEqual((out["found"], out["noise"]), ([], []))

    def test_a_clip_of_somebody_else(self):
        out = self.see("viral_use")
        self.assertEqual(out["ways"], ["Ask the maker", "Share it in Dailymotion itself", "I have the file"])
        self.assertEqual((out["share"], out["there"]), ("UFO", True), "Share leads to the one place where sharing happens, with this clip")
        self.assertIn("YTN news", out["lead"])
        url = self.core.store.val("SELECT url FROM hot WHERE title LIKE '%UFO%'")
        self.assertIn(url, out["text"])
        self.assertEqual((out["copied"], out["page"], out["clip"]), (out["text"], "https://www.dailymotion.com/ytnnews24", url), "a message goes to its maker, and the clip itself is one press away")
        self.assertEqual(out["credit"], "YTN news")
        self.assertEqual(out["noise"], [])
        self.assertEqual(self.net.saved, [], "nothing was downloaded from Dailymotion")

    def test_one_box_for_a_link_and_a_subject(self):
        out = self.see("viral_box")
        self.assertIn("find=Northern lights", unquote_plus(out["found"]["at"]))
        self.assertGreater(out["found"]["n"], 3)
        self.assertEqual(out["link"], {"go": ["Share"], "nets": "Repost on TikTok"}, "a link is ready to share at once")
        self.assertIn("Type what the film should show", out["no"])
        self.assertIn("another.one", out["pasted"])
        self.assertEqual(out["over"], 0)
        self.assertEqual(out["noise"], [m for m in out["noise"] if "422" in m])

    def test_the_owner_connects_youtube(self):
        key = "AIza-a-key-of-the-owner-0123456789"
        out = self.see("viral_key", key=key)
        self.assertIn("https://www.youtube.com/t/terms", out["links"])
        self.assertIn("No. 1 on YouTube’s own list of the day", out["top"])
        self.assertIn("Remove the key", out["place"])
        self.assertFalse(out["html"], "the key is not shown again")
        self.assertEqual(out["noise"], [])

    def test_somebody_who_may_only_look(self):
        self.person("readonly")
        out = self.see("viral_reader")
        self.assertEqual((out["box"], out["off"][0]), (0, "true"))
        self.assertIn("Your role is Read-only", out["off"][1])


class ViralEarly(Lists):
    READ = False

    def test_before_the_first_reading(self):
        out = self.see("viral_early")
        self.assertIn("a few seconds", out["text"])
        self.assertEqual((out["box"], out["noise"]), (1, []))


LOOKS = [{"name": "light", "width": 1440, "height": 900}, {"name": "dark", "width": 1280, "height": 720, "theme": "dark"}, {"name": "phone", "width": 390, "height": 844}, {"name": "narrow", "width": 320, "height": 640}]


class Home(Films):
    """The first page of every day, beside the clip that waits: four answers, and one line about the app itself."""

    def alive(self) -> None:
        for n in ("data", "media", "delivery"):
            work.heartbeat(self.core, f"worker-{n}", "worker", {})

    def test_home_answers_its_four_questions(self):
        self.recording()
        out = self.see("home_answers")
        self.assertEqual([x["q"] for x in out["answers"]], ["What is rising?", "What ships next?", "What needs a decision?", "How are audience and costs changing?"])
        self.assertEqual([x["a"] for x in out["answers"]][1:3], ["2 clips wait for your press", "Only the finished clips"])
        self.assertEqual([x["to"] for x in out["answers"]], ["#/rising", "#/post", "#/post", "#/money"])
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "provider:gdelt", "The source did not answer three times in a row.")
        x = self.see("home_answers")["answers"][2]
        self.assertEqual((x["a"], x["to"]), ("An outside service is not answering", "#/inbox"))

    def test_one_line_says_how_the_app_is(self):
        self.alive()
        self.assertIn("Your work has no second copy yet", (out := self.see("home_health"))["line"])
        self.assertEqual(out["press"], "Choose a backup folder")
        with self.core.store.tx() as c:
            for k, v in (("backup_folder", "/x"), ("backup_apart", "1")):
                c.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
            self.core.incidents.report(c, self.ws, "provider:one", "It did not answer.")
        with self.core.store.tx() as c:
            self.core.incidents.resolve(c, self.ws, "provider:one", "It answers again.", "system")
        out = self.see("home_health")
        self.assertEqual((out["line"], out["press"]), ("Everything runs. 1 thing repaired itself in the last 24 hours.", None))
        with self.core.store.tx() as c:
            self.core.incidents.report(c, self.ws, "provider:gdelt", "It did not answer three times in a row.")
        out = self.see("home_health")
        self.assertEqual((out["line"], out["press"], out["to"]), ("1 thing needs attention: An outside service is not answering", "Look", "#/health"))
        self.clock.advance(5 * 60_000)
        self.assertIn("does not answer", self.see("home_health")["line"], "nothing is claimed when a part of the app is silent")

    def test_the_speech_parts_on_their_way_are_one_line(self):
        self.alive()
        way = {"gone": ["listen", "speak"], "wanted": ["listen", "speak"], "done": 0.43, "why": "", "bytes": 693_208_379}

        def deaf(*a, **k):
            return {"ok": True, "needs": "listen"}
        with mock.patch.object(parts, "status", lambda core: way), mock.patch.object(parts, "lacks", lambda *n, at=None: [x for x in n if x == "listen"]):
            self.assertEqual(self.see("home_health")["line"], "The speech parts are coming: 43 % of 693 MB. Films with speech wait for them, everything else goes on.")
            with mock.patch.object(studio, "worker", deaf):
                self.recording()
            out = self.see("home_waits")
            self.assertEqual((out["say"].split(".")[0], out["health"]), ("Waiting for the part that listens", "43 % of 693 MB have arrived"))
            way.update(why="github.com cannot be reached. Is this computer connected to the internet?")
            out = self.see("home_health")
            self.assertEqual((out["line"], out["to"]), (f"The speech parts cannot be fetched at the moment. {way['why']} The app goes on trying by itself.", "#/health"))

class HomeWorld(Lists):
    FETCH = 1.0

    def test_the_globe_opens_into_the_map(self):
        out = self.see("home_unroll")
        self.assertEqual(out["kept"], ["same", "flat", "Map"], "one picture that opens, never a second one")
        self.assertGreater(out["k"], 2, "pixels for one degree")
        self.assertEqual([x for x in out["off"] if abs(x) > 1.5], [], "every place stands where a flat map puts it")
        self.assertEqual((out["still"], out["back"]), (True, ["globe", "same", True]), "nothing moves by itself afterwards")
        self.assertEqual(out["quick"][0], "flat")
        self.assertNotIn("0", out["quick"][1], "less motion means none")
        self.assertEqual(out["plain"], ["flat", 0, 1], "without 3D the switch is not offered")

    def test_no_label_crosses_the_lids_with_all_five_languages(self):
        """The recorded lists have three; two more, with long titles, are what a real day looks like."""
        for la, title in (("vi", "Toàn cảnh trận mưa lũ lịch sử ở miền Trung nhìn từ trên cao"), ("hi", "रीवा में चोरियों से परेशान लोगों ने घर में पोस्टर लगाए, पुलिस ने क्या कहा")):
            d = json.loads(file("dailymotion_ja"))
            d["list"] = [{**d["list"][0], "id": f"x{la}0001", "title": title, "language": la, "url": f"https://www.dailymotion.com/video/x{la}0001"}]
            self.net.on(f"languages={la}", json.dumps(d).encode())
        board.collect(self.core, self.net, self.ws, self.clock.now(), force=True)
        out = self.see("home_lids")
        self.assertEqual((out["labels"], out["wrong"], out["noise"]), (5, [], []))

    def test_the_eye_sees_the_world(self):
        out = self.see("home_world")
        want = [[x["for"], x["title"]] for x in board.in_short(self.core, self.ws)["world"]]
        self.assertGreater(len(want), 2)
        for k, v in out["seen"].items():
            self.assertCountEqual(v, want, k)
        self.assertEqual(out["wrong"], [], "no label lies on another one, on a button, or outside the picture")
        for x, la, name in zip(out["places"], ("ko", "en"), ("Korean", "English"), strict=True):
            self.assertTrue(x["says"].startswith(f"{name}, "), x["says"])
            self.assertEqual((x["lang"], x["pick"], x["marked"], x["front"], x["others"]), (la, la, 1, 1, len(want)), "the clip of this place is up for sharing, and the Earth has turned to it")
        self.assertEqual(out["at"], "#/home?lang=en")
        self.assertEqual(out["still"], 0, "nothing moves by itself")
        self.assertEqual(out["noise"], [])

    def test_the_answer_to_what_is_rising(self):
        out = self.see("home_answers")["answers"][0]
        top = board.listing(self.core, self.ws, "day")["viral"][0]
        self.assertEqual((out["a"], out["to"]), (top["title"], "#/viral"))
        self.assertIn(top["platform_name"], out["sub"])

    def test_it_reads_well_in_every_look(self):
        for k in LOOKS:
            with self.subTest(look=k["name"]):
                out = self.see("home_seen", look=k, of="share")
                self.assertEqual((out["found"], out["noise"]), ([], []))


class Share(Lists):
    """The loop of the app: the most viral clip, one press, every network, the next clip."""
    ADDRESS = ("https://x.com/intent/tweet?", "https://www.facebook.com/sharer/sharer.php?", "https://www.threads.com/intent/post?", "https://www.youtube.com/@my-channel/posts")

    def queue(self) -> list:
        return share.listing(self.core, self.ws)["clips"]

    def test_one_press_to_every_network_and_the_next_clip(self):
        a, b, c, *_ = self.queue()
        out = self.see("share_loop")
        self.assertEqual((out["first"], out["primary"]), (a["title"], ["Share"]), "the most viral clip, and one thing to press")
        self.assertIn("address of a page", out["wrong"])
        self.assertEqual(out["below"], [], "the button is in sight without scrolling")
        self.assertEqual([x.startswith(y) for x, y in zip(out["tabs"], self.ADDRESS, strict=True)], [True] * 4, out["tabs"])
        self.assertEqual((set(out["openers"]), out["copied"]), ({"null"}, out["text"]), "no page can reach back into the app, and the text is ready to paste")
        self.assertIn(a["url"], out["text"])
        self.assertTrue(out["text"].endswith("https://youtube.com/@my-channel"))
        self.assertIn("X, Facebook, Threads and YouTube", out["said"])
        self.assertEqual(out["notes"], 1, "the newest message takes the place of the one before, so they never cover the page")
        self.assertIn(a["title"], out["last"])
        self.assertEqual((out["second"], out["back"]), (b["title"], a["title"]), "the next one is there at once, and Undo brings the first one back")
        self.assertEqual((out["skipped"], out["again"]), (b["title"], a["title"]))
        self.assertEqual(out["picked"], [out["picked"][0]] * 2, "what was picked survives a reload")
        self.assertEqual(out["kept"], [["X", "Threads", "YouTube", "Telegram"], "Week"])
        self.assertEqual((self.net.saved, self.core.store.val("SELECT count(*) FROM film"), out["noise"]), ([], 0, []), "nothing was fetched or cut")

    def test_the_one_button_stands_on_the_first_screen_of_every_common_computer(self):
        out = self.see("home_fold")
        self.assertEqual(({k: v[0] for k, v in out["first"].items() if v[0]}, {k: v[0] for k, v in out["then"].items() if v[0]}), ({}, {}), "pixels below the edge, on the first day with the field for the channel and after it")
        seen = {k: v[1:] for k, v in out["then"].items() if k not in ("1024x700", "1280x600", "390x760") and any(v[1:])}
        self.assertEqual((seen, out["wide"]), ({}, []), "on a laptop and on anything larger the four answers and the line about the app are in sight as well")
        self.assertEqual((out["told"].split(".")[0], out["cut"]), ("1 clip this week, none the week before", []), "no answer ends in the middle of a sentence")
        self.assertEqual(out["noise"], [])

    def test_a_browser_that_opens_one_page_for_each_press(self):
        out = self.see("share_blocked")
        self.assertEqual(out["steps"], ["Share", "Next: Facebook", "Next: Threads", "Next: YouTube"])
        self.assertIn("allow pop-ups", out["hint"])
        self.assertEqual(out["kept"], [True, ["X", "Facebook"]], "half way through, a reload loses nothing")
        self.assertEqual((out["next"], out["then"]), (True, "Share"))
        self.assertEqual(out["seen"], ["x.com", "www.facebook.com", "www.threads.com", "www.youtube.com"])
        self.assertEqual(out["noise"], [])

    def test_a_tick_that_was_taken_away_does_not_come_back_for_a_moment(self):
        out = self.see("share_ticks")
        self.assertEqual(out["seen"], ["X Facebook Threads YouTube", "Facebook Threads YouTube", "Threads YouTube"])
        self.assertEqual((out["kept"], out["noise"]), ("Threads YouTube", []))

    def test_a_late_answer_does_not_take_the_clip_off_the_screen_again(self):
        a, b, *_ = self.queue()
        out = self.see("share_late", a=a["id"])
        self.assertEqual(out["seen"], [b["title"], a["title"]], "after Undo the clip comes back once, and it stays")
        self.assertEqual(out["noise"], [])

    def test_a_network_of_ones_own_gets_it_with_the_same_press(self):
        a, b, *_ = self.queue()
        nets, end = networks(self), threading.Event()

        def tick():  # here the clock runs, so the first seconds after a press pass
            while not end.wait(0.5):
                self.clock.advance(500)
        t = threading.Thread(target=tick)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(end.set)
        with mock.patch.object(lines, "HOLD", 3000):
            out = self.see("share_lines", key=BOT, phrase=PASS)
        self.assertEqual(out["kinds"], ["X, Facebook page, LinkedIn, Threads", "Telegram", "Discord", "Bluesky", "Mastodon", "Other networks"])
        self.assertIn("@BotFather", out["steps"])
        self.assertIn("World Clips gets it at once.", out["how"])
        self.assertEqual((out["title"], out["taken"], out["tabs"]), (a["title"], 0, 0), "Undo in the first seconds: nothing had left yet, and no page opened for a network that needs none")
        self.assertEqual([x["text"] == out["text"] for x in nets.of("telegram")], [True, False], "sent once after two presses and one Undo; the other one went out by itself, later")
        self.assertNotIn("last button", out["how"], "there is none to press")
        self.assertEqual((out["link"], out["next"]), ("https://t.me/world_clips/1", b["title"]))
        self.assertIn("Telegram. Only when I press Share. 1 post so far.", out["row"])
        self.assertIn("Every hour, the best of the hour. Next at", out["alone"])
        self.assertRegex(out["home"], "^By itself: World Clips, next at ")
        self.assertIn("is paused", out["paused"])
        self.assertEqual((out["off"], out["found"], out["noise"]), (True, [], []))

    def test_the_computer_opens_them_all(self):
        with mock.patch.object(browse, "way", lambda: ["open"]), mock.patch.object(browse, "pages") as go:
            out = self.see("share_computer")
        self.assertEqual([x.split("?")[0] for x in go.call_args.args[0]], ["https://x.com/intent/tweet", "https://www.facebook.com/sharer/sharer.php", "https://www.threads.com/intent/post", "https://www.youtube.com/"])
        self.assertEqual((go.call_count, out["tabs"], out["noise"]), (1, [], []), "one press, and no window of the browser for a pop-up blocker")
        self.assertIn("Open now: X, Facebook, Threads and YouTube.", out["said"])

    def test_watching_happens_in_the_player_of_the_network(self):
        a, b, *_ = self.queue()
        out = self.see("share_play")
        self.assertEqual(out["before"], 0, "no network hears of you before you press")
        self.assertEqual(out["frame"], [True, True, True])
        self.assertEqual(out["once"], 1, "a redraw does not start the film again")
        self.assertEqual(out["on"], [1, 2], "whoever watches goes on watching")
        self.assertEqual([x[0] for x in out["asked"]], [a["player"], b["player"]])
        self.assertTrue(all(x[1] == f"http://127.0.0.1:{self.port}/" for x in out["asked"]), "YouTube plays only for a page that says who it is")
        self.assertEqual(out["noise"], [])

    def test_the_book_of_what_went_out(self):
        a, b, *_ = self.queue()
        with self.core.store.tx() as c:
            share.out(self.core, c, self.ws, a["id"], ["x"], self.owner)
            for i in range(5):
                share.learn(c, self.clock.now(), self.ws, {"lang": "ko", "category": "news", "seconds": 40, "platform": "dailymotion", "creator": f"m{i}"}, i % 5 > 0)
        out = self.see("share_book")
        self.assertIn(a["title"], out["line"])
        self.assertIn("X, just now", out["line"])
        self.assertEqual((out["title"], out["done"], out["go"]), (a["title"], ["X"], "Next: Facebook"), "the same clip goes to more networks")
        self.assertIn("From 6 choices", out["learned"])
        self.assertIn("switched off", out["off"])
        self.assertEqual((out["gone"], out["first"], out["noise"]), (0, a["title"], []), "what did not go out waits again")

    def test_the_book_counts_each_network_once(self):
        a, b, c, *_ = self.queue()
        with self.core.store.tx() as t:
            for x in (a, b, c):
                share.out(self.core, t, self.ws, x["id"], ["x", "facebook"], self.owner)
            t.execute("UPDATE share SET at=at-? WHERE url=?", (2 * DAY, c["url"]))
        out = self.see("share_counts")
        self.assertTrue(out["says"].startswith("2 clips on 2 networks in the last day. "), out["says"])

    def test_the_end_of_the_list_and_a_stop(self):
        with self.core.store.tx() as c:
            for x in share.listing(self.core, self.ws, most=99)["clips"][1:]:
                board.hide(self.core, c, self.ws, x["id"], self.owner)
        out = self.see("share_ends")
        self.assertIn("You are through", out["through"])
        self.assertIn("Everything is stopped. Start again first.", out["stopped"])
        self.assertEqual(out["noise"], [])


class Costs(Lists):
    """Free, paid, or both: what each position costs, and one press that changes how the app works."""

    def test_the_switch_changes_what_a_press_on_share_does(self):
        networks(self)
        keys = {k: v for k, v in PRICED["x"].items() if k != "kind"}
        out = self.see("costs_switch", phrase=PASS, keys=keys)
        self.assertEqual((out["names"], out["start"], out["sight"]), (["Free", "Paid", "Both"], "Free", True), "three choices, all in sight on a common laptop")
        self.assertEqual(out["menu"], ["Costs Free", "Costs Both"], "the menu shows the position")
        self.assertLess(out["lag"], 2000, "within two seconds after the page")
        self.assertEqual(out["first"], ["$0.00 a month", "$18.00 a month", "$0.00 a month"])
        self.assertIn("X, Facebook and Threads", out["free"])
        self.assertIn("once you have connected Buffer", out["free"], "it does not say that something goes by itself before it can")
        self.assertIn("Left out", out["paid"])
        self.assertIn("paying saves you nothing", out["tip"])
        self.assertEqual(out["fourth"], ["$0.00 a month", "$24.00 a month", "$18.00 a month"])
        self.assertEqual((out["fewer"][2], out["kept"]), ("$12.00 a month", "2"), "fewer clips cost less, and the number survives a reload")
        self.assertIn("2 presses a day", out["advice"])
        self.assertIn("the app is set to Free", out["shut"])
        self.assertNotIn("X", out["press"], "nothing is offered that the server would refuse")
        self.assertIn("in a month", out["asks"])
        self.assertEqual(out["typed"], "5", "typing replaces the amount that stood there, instead of adding to it")
        self.assertEqual(out["then"], "Both")
        self.assertIn("$5.00", out["month"])
        self.assertIn("$0.20", out["form"])
        self.assertIn("$0.20 a post", out["row"])
        self.assertEqual(out["spent"], "$0.01 spent and $0.00 put aside of $5.00", "looking at the account cost a cent")
        self.assertIn("Rests while the app is set to Free", out["rests"])
        self.assertEqual(out["nets"], [0, True], "the line rests, and the page of X opens again")
        self.assertEqual((out["found"], out["noise"]), ([], []))
        self.assertEqual(costs.how(self.core, self.ws), "free")

    def test_paid_with_nothing_connected_says_what_to_do(self):
        costs.choose(self.core, self.sess["token"], PASS, self.ws, "paid", 1_000_000)
        out = self.see("costs_paid")
        self.assertIn("Connect a network first", out["text"])
        self.assertEqual((out["go"], out["at"], out["found"], out["noise"]), (0, "Paid", [], []))


class Pen(Lists):
    """An AI writes the first line of a post, if the owner wants that."""

    def setUp(self) -> None:
        super().setUp()
        self.s = minds(self)
        self.working("share.words")

    def pick(self, to: str = "claude-opus-5-6", **k) -> None:
        pen.choose(self.core, self.sess["token"], PASS, self.ws, to, KEYS["claude"], 5_000_000, **k)

    def test_picked_once_and_seen_before_it_goes_out(self):
        self.s.pause = 1.2
        with self.core.store.tx() as c:
            share.my_channel(self.core, c, self.ws, "youtube.com/@my-channel", self.owner)
        out = self.see("ai_pick", key=KEYS["claude"])
        good = {LINES[share.LANG[r["lang"]]] for r in self.core.store.all("SELECT DISTINCT lang FROM hot") if r["lang"] in share.LANG}
        self.assertEqual((out["none"], out["offer"]), (0, "The first line is the title of the clip. Let an AI write it"), "without an AI nothing is different")
        self.assertEqual(out["list"], ["The app itself", "Claude Fable 5.2", "Claude Opus 5.6", "Claude Sonnet 5.6", "Claude Haiku 5.5", "GPT-6.3 Astra", "GPT-6.2 Sol", "GPT-6.1 Terra", "GPT-6 Luna"], "the four of today from each, and the older ones one press away")
        self.assertIn("$0.70 for 100 clips", out["says"])
        self.assertEqual((out["all"], out["limit"]), (36, "5.00"), "all 35 models and the app itself")
        self.assertIn("platform.claude.com", out["form"])
        self.assertIn("Claude Opus 5.6 writes the first line", out["waits"])
        self.assertIn("title", out["waits"], "nobody has to wait for it")
        self.assertEqual((out["moved"], out["hook"] in good, out["text"]), (0, True, out["hook"]), "the button stays where it is when the line comes")
        self.assertEqual(out["plain"][0], out["plain"][1], "the title stands there again")
        self.assertEqual((len(out["sent"]), out["sent"][0].split("\n")[0]), (1, out["next"]), "what stood on the screen went out")
        self.assertIn("Claude Opus 5.6", out["costs"])
        self.assertIn("this month", out["costs"])
        self.assertIn("title", out["modes"][0])
        self.assertIn("Claude Opus 5.6", out["modes"][2])
        self.assertEqual((out["now"], out["asked"]), (["Claude Opus 5.6"], 0), "with its key here another model is one press")
        self.assertIn("title", out["end"])
        self.assertEqual((out["found"], out["noise"]), ([], []))

    def test_a_key_that_is_not_taken_any_more_is_asked_for_at_once(self):
        self.pick()
        self.core.vault.put_secret(self.ws, "ai:claude", "sk-ant-old")
        out = self.see("ai_key", key=KEYS["claude"])
        self.assertIn("Anthropic does not take this key", out["says"])
        self.assertIn("Claude Haiku 5.5", out["now"])
        self.assertIn("Claude Haiku 5.5", out["home"])
        self.assertEqual([x for x in out["noise"] if "422" not in x], [])

    def test_the_button_stays_on_the_first_screen_with_the_line_above_it(self):
        self.pick()
        with self.core.store.tx() as c:
            share.my_channel(self.core, c, self.ws, "youtube.com/@my-channel", self.owner)
        self.s.line = "아무도 예상하지 못한 바로 그 순간, 모두가 숨을 죽이고 화면 앞에 모여들었다"
        out = self.see("home_fold", hook=True)
        self.assertEqual(({k: v[0] for k, v in out["then"].items() if v[0]}, out["wide"], out["cut"], out["noise"]), ({}, [], [], []))
        self.assertEqual(out["lines"], 2, "also with a line that takes two rows")


class ShareEarly(Lists):
    """Nobody presses anything: the app reads the lists, and the most viral clip stands there."""
    READ = False

    def test_the_first_clip_comes_by_itself(self):
        out = self.see("share_early")
        self.assertIn("a few seconds", out["early"])
        self.assertEqual((out["then"], out["noise"]), (["Share"], []))


class Meanwhile(Seen):
    def test_a_change_during_a_read_is_not_lost(self):
        out = self.see("meanwhile")
        self.assertEqual((out["during"], out["after"]), (1, 2), "one more read for any number of changes, and never none")


class Kept(Seen, delivery.Platform):
    """What somebody picked stays: through a reload, a lost connection, and a link that asks for something else."""

    def setUp(self) -> None:
        super().setUp()
        self.languages("en", "vi")
        self.make("storm", "vi")
        now = self.clock.now()
        with self.core.store.tx() as c:
            rank.official(self.core, c, self.ws, "official", "NOAA", now, hourly.primary_events(self.core, self.ws, now)["official"])
        state.remember(self.core)
        self.clock.advance(HOUR)
        self.make("moon", "vi")

    def test_what_you_picked_survives_a_reload_and_a_lost_connection(self):
        out = self.see("kept")
        for page, (before, after) in out["reload"].items():
            self.assertEqual(after, before, page)
        self.assertEqual((out["reload"]["board"][0]["fields"][:3], out["reload"]["board"][0]["side"][:11]), (["VN", "review", "storm"], "Vietnamese "))
        self.assertEqual(out["quick"], ["KR", "held"], "whoever is quick loses nothing either")
        self.assertEqual((out["lost"], out["back"]), (out["board"], out["board"]), "the line was lost, not the work")
        self.assertRegex(out["then"][0], "You are looking at")
        self.assertEqual(out["then"][1], out["then"][0], "the earlier time stays as well")
        self.assertEqual(out["now"], 0, "and one press leads back to now")

    def test_a_new_version_takes_the_place_of_the_one_you_worked_on(self):
        self.working("edition.render")
        out = self.see("follows", edition=self.edition(lang="vi")["id"])
        new = self.edition(lang="vi")
        self.assertEqual((out["at"], new["revision"]), (f"#/edition/{new['id']}", 2), "you see what you asked for")
        self.assertRegex(out["side"], r"Revision\s*2", "and on the board it is what you had picked")

    def test_a_link_that_asks_for_something_is_answered_at_every_visit(self):
        self.assertEqual(self.see("asked_again")["words"], ["gdelt", "noaa_swpc", ""])


class Journey(Seen, delivery.Platform):
    def test_vietnam_a_rising_story_and_another_voice_for_the_korean_film(self):
        langs = ("en", "ko", "vi", "ja", "hi")
        self.languages(*langs)
        with self.core.store.tx() as c:
            assets.add(self.core, c, self.ws, self.owner, key="voice:guest", kind="voice", title="Guest voice", origin="licensed", creator="A narrator", licence="Signed agreement", licence_url="local:agreement-1", status="cleared", needs_consent=1,
                       attribution="", generation={"engine": "supertonic-3-int8", "sid": 3, "langs": ["ko"]})
            assets.grant_consent(self.core, c, self.ws, self.owner, "voice:guest", "narration", "Agreement signed on paper, folder 3", None)
        rule(self.core, self.ws, self.owner, voices={"ko": "voice:guest"})
        for x in langs:
            self.make("storm", x)
        self.pass_review(self.edition(lang="en"))
        self.account(label="English channel")
        self.grant("publish", self.acc, languages=["ko"])
        now = self.clock.now()
        with self.core.store.tx() as c:
            accounts.update(c, now, self.ws, self.owner, self.acc, accounts.get(c, self.ws, self.acc)["version"], label="Seoul channel", langs=["ko"])
            rank.official(self.core, c, self.ws, "official", "NOAA", now, hourly.primary_events(self.core, self.ws, now)["official"])
            assets.withdraw_consent(self.core, c, self.ws, self.owner, "voice:guest", "The narrator asked us to stop.")
        old = self.edition(lang="ko")
        self.assertEqual(old["state"], "held", "a film with this voice goes nowhere any more")
        self.working("edition.render", "op.dispatch", "op.reconcile")
        out = self.see("journey")
        new = self.edition(lang="ko")
        self.assertIn("The voice may not be used", out["why"])
        self.assertEqual(out["held"], [], "a film on hold offers nothing that would be refused")
        self.assertEqual([x for x in out["voices"] if x[0] == "Guest voice"], [["Guest voice", True]], "the same voice cannot be picked again")
        self.assertEqual((out["film"], out["checked"]), (200, True))
        self.assertIn(["Seoul channel (test)", False], out["places"])
        self.assertIn(["English channel (test) (Does not take this language.)", True], out["places"], "a channel for English films is not offered for a Korean one")
        self.assertEqual((new["revision"], new["state"], json.loads(new["voice"])["asset"]), (old["revision"] + 1, "approved", assets.HOUSE_VOICE))
        self.assertEqual([(v["status"]["privacyStatus"], v["captions"]) for v in self.videos()], [("private", ["ko"])], "one post, and only this one")
        self.assertEqual(out["others"][1], out["others"][0], "the four other films are exactly what they were")
        self.assertEqual(sorted(x[0] for x in out["others"][0]), ["en", "hi", "ja", "vi"])
        self.assertEqual(out["noise"], [])


class Devices(Seen, delivery.Platform):
    def test_stop_on_one_device_and_another_one_that_comes_back(self):
        self.grant("publish", self.acc)
        self.pass_review(self.make())
        old = self.edition()
        self.approve(old, self.acc, "private", publish_at=self.clock.now() + 2 * HOUR)
        self.working("edition.render", "op.dispatch", "op.reconcile")
        out = self.see("devices", edition=old["id"], digest=old["digest"], account=self.acc)
        new = self.edition()
        self.assertIn("The app does not answer", out["away"][0])
        self.assertIn("Approved", out["away"][1], "what it shows is old, and it says so")
        self.assertRegex(out["stopped"], r"All publishing is stopped\. The app confirmed it at .*, [01]\.\d s after you pressed\. Nothing new is sent\.")
        self.assertIn("All publishing is stopped", out["back"][0])
        self.assertIn("A newer revision replaced this one", out["back"][1])
        self.assertEqual(([x[0] for x in out["stale"]], out["still"]), ([409, 403, 409], 1), out["stale"])
        self.assertIn("superseded", out["stale"][0][1])
        self.assertIn("password", out["asks"].lower(), "publishing starts again only for somebody who proves who they are")
        self.assertEqual((new["revision"], new["state"], out["newest"]), (old["revision"] + 1, "review", new["id"]))
        self.assertFalse([x for x in out["old"] if "Change" in x or "again" in x], "a replaced version cannot be changed, so nothing offers it")
        self.assertFalse(self.core.stop.state(self.ws, [])["scopes"][f"ws:{self.ws}"]["stopped"])
        self.clock.advance(3 * HOUR)
        self.drain()
        self.assertEqual((self.videos(), [x for x in out["noise"] if not x.startswith("Failed to load")]), ([], []), "nothing that waited goes out by itself")


class Guides(Seen):
    def test_the_guides_can_be_read(self):
        out = self.see("guides")
        self.assertTrue(out["code"] and all(x.startswith("curl ") for x in out["code"]), out["code"])
        self.assertEqual(out["table"][:2], [["Step", "Who"], ["Notice: a missed check is seen within two minutes, a dead worker is restarted within five", "the program"]])
        self.assertEqual(out["raw"], [], "no signs of the text file are left over")


class Off(Seen):
    def test_switched_off_by_a_person_is_not_a_fault(self):
        save(self.home / "gateway/state.json", {"at": self.clock.now(), "phase": "running", "last": {}, "release": {}})
        out = self.see("quit")
        self.assertIn("planned posts wait", out["asks"])
        self.assertEqual(out["notice"], "The app is switched off. Its icon on this computer starts it again, and this page goes on by itself.")
        self.assertEqual((out["alert"], out["after"]), (False, 0))
        self.assertEqual(load(self.home / "gateway/ask.json")["do"], "quit")


@unittest.skipIf(NONE, NONE)
class Begin(unittest.TestCase):
    """An empty computer. Two fields, one button, and the app is there."""

    def test_the_first_minute_needs_two_fields_and_one_button(self):
        home = Path(tempfile.mkdtemp(prefix="attn-test-"))
        self.addCleanup(shutil.rmtree, home, True)
        core, self.ws = Core(home, kdf_n=2 ** 10), ""
        self.addCleanup(core.close)
        app = App(core, 0, 8728)
        self.port = app.server_address[1]
        threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)
        out = Seen.see(self, "begin")
        self.assertEqual(out["found"], [])
        self.assertEqual(out["first"], ["name", "phrase"], "two things to fill in, and nothing else")
        self.assertIn("12 characters", out["short"][0])
        self.assertEqual(out["short"][1:], ["phrase", "Mai"], "the cursor stands where something is wrong, and nothing typed is lost")
        self.assertEqual((out["s"], out["title"]), (["Mai", "Mai’s desk", "Asia/Seoul"], f"Home | {brand.NAME}"))
        self.assertEqual((out["again"], out["wrong"]), ([["phrase"], "phrase"], "That is not the right password."))
        self.assertEqual(out["ever"], ["phrase"])


class Checks(Seen):
    """What is proven and what is not: the whole list, and one run from the button to the file in somebody's hands."""

    def test_the_list_opens_down_to_the_sentence_that_was_tried(self):
        with self.core.store.tx() as c:
            proof.put(self.core, c, "test_kernel_safety.StopTests", "pass", {"tests": 9, "s": 1.4, "say": "", "out": "OK"})
        out = self.see("checks")
        self.assertEqual((out["found"], out["noise"]), ([], []))
        self.assertEqual((out["checks"], out["gates"]), (27, ["Hold"] * 5))
        self.assertIn("Stop", " ".join(out["sentences"]))
        self.assertEqual(out["went"], ["c-A01", True], "a missing check in the list of gates leads to the check itself")
        self.assertEqual(out["kept"], [out["only"], "Not tested"], "a reload shows the same choice")

    def test_run_write_down_and_export(self):
        d = Path(tempfile.mkdtemp(prefix="attn-proof-"))
        self.addCleanup(shutil.rmtree, d, True)
        (d / "scope.json").write_text(json.dumps(SMALL_SCOPE))
        good = [sys.executable, "-c", "import time; time.sleep(.4); print('Ran 3 tests in 0.4s'); print('OK')"]
        bad = [sys.executable, "-c", "print('FAIL: the door stands open'); print('Ran 3 tests in 0.1s'); raise SystemExit(1)"]
        for n, v in (("FILE", d / "scope.json"), ("EVIDENCE", d / "none.json"), ("command", lambda name: bad if name.endswith("Scores") else good)):
            p = mock.patch.object(proof, n, v)
            p.start()
            self.addCleanup(p.stop)
        self.working("proof.run")
        out = self.see("prove")
        self.assertEqual((out["found"], out["noise"]), ([], []))
        self.assertIn("nothing is posted", out["said"].lower())
        self.assertEqual(out["running"][1], "of 2 groups are done")
        self.assertEqual(out["after"], [["A01", "Failed"], ["A02", "Not tested"]])
        self.assertIn("It failed twice.", out["why"])
        self.assertIn("the door stands open", out["wrote"])
        self.assertIn("4 of 5 managed it", out["people"])
        self.assertRegex(out["file"], r"^proof-\d{4}-\d\d-\d\d\.zip$")


class Opening(Seen):
    def test_a_page_says_when_it_is_still_reading(self):
        out = self.see("opening")
        self.assertEqual((out["during"], out["after"]), (["#/settings", "true"], ["#/settings", None]))

    def test_frames_are_counted_without_acceleration_too(self):
        out = self.see("frames")
        self.assertEqual(out["flat"][0], "flat")
        for kind, said in (out["flat"], out["first"]):
            self.assertRegex(said, r"^\d of 5 seconds had 30 frames or more \(\d+ %\)\. Lowest second: \d+ frames\.", kind)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM touch WHERE workspace_id=? AND kind='frames'", self.ws), 2)


class Tour(Seen, delivery.Platform):
    """Every page, filled with what a real week leaves behind. axe-core judges the accessibility: a tool that did not write the pages."""
    LOOK = {"name": "light", "width": 1280, "height": 900, "theme": "light"}

    def world(self) -> list[str]:
        self.languages("en", "vi")
        self.person("reviewer")
        self.grant("publish", self.acc)
        self.grant("withdraw", self.acc)
        out = self.sent("public")
        self.drain()
        self.assertEqual(self.op(out)["state"], "public")
        self.pass_review(self.make("moon", "en"))
        idle = self.approve(self.edition("moon"), self.account(label="Second channel"), "private")["id"]  # nobody signed for it, so it is held
        self.make("storm", "vi")
        gone = self.make("moon", "vi")
        with self.core.store.tx() as c:
            records.purge_films(self.core, c, self.ws, [gone["id"]], "The source was withdrawn")
            self.core.incidents.report(c, self.ws, "provider:gdelt", "The source did not answer three times in a row.", None, {"tries": 3})
            claim = c.execute("SELECT id FROM claim WHERE key LIKE 'noaa.odds.%'").fetchone()[0]
            back = recall.open_recall(self.core, c, self.ws, "claim", claim, "NOAA corrected its forecast", self.owner, claims=[claim])["id"]
        change = self.ok(self.do("change.ask", {"text": ASK}))["change"]
        g = self.web.get(f"{self.W}/workflow")[1]["now"]["graph"]
        g["limits"]["stories_per_day"] = 2
        self.ok(self.web.post(f"{self.W}/workflow", {"graph": g, "expect": ""}))
        st, clip = self.story("storm")["id"], self.recordings()
        return [f"edition/{clip}", f"story/{st}", *(f"edition/{self.edition(k, la)['id']}" for k, la in (("storm", "en"), ("storm", "vi"), ("moon", "vi"))), f"delivery/{out}", f"delivery/{idle}", f"recall/{back}", f"changes/{change}", "workflows/1"]

    def recordings(self) -> str:
        """One with finished clips, one that is out, one thrown away; one that cannot be read; one that is still listened to."""
        with mock.patch.object(studio, "worker", Cutter()) as cut:
            cut.heard = heard(moments=2)
            f = clips.take(self.core, self.ws, self.owner, self.dropped(b"a"), "Harbour talk.mp4", mine=True, credit="Mai Tran")["film"]
            self.run_jobs("clip.find", "edition.render")
            first, second = self.core.store.all("SELECT e.* FROM edition e JOIN story s ON s.id=e.story_id WHERE s.kind='clip' ORDER BY e.created_at,e.id")[:2]
            self.pass_review(first)
            self.approve(self.core.store.one("SELECT * FROM edition WHERE id=?", first["id"]), self.acc, "private")
            with self.core.store.tx() as c:
                clips.away(self.core, c, self.ws, second["id"], self.owner)
                clips.another(self.core, c, self.ws, f, self.owner, "I never trade", 15.0)
            self.run_jobs("edition.render")
            cut.unreadable = "This file is damaged. Copy it again from the camera."
            clips.take(self.core, self.ws, self.owner, self.dropped(b"b"), "Broken.mov", mine=True)
            self.run_jobs("clip.find")
        clips.take(self.core, self.ws, self.owner, self.dropped(b"c"), "Long evening.mp4", mine=True)
        return first["id"]

    def dropped(self, body: bytes) -> Path:
        d = self.core.home / "work" / "uploads"
        d.mkdir(parents=True, exist_ok=True)
        (d / "in").write_bytes(body * 900)
        return d / "in"

    def tour(self) -> None:
        more = self.world()
        out = self.see("tour", look=self.LOOK, more=more)
        self.assertFalse(out["found"], "".join(f"\n{at}\n" + "".join(f"   {x}\n" for x in l) for at, l in out["found"].items()))
        self.assertGreater(len(out["seen"]), 25)

    def test_every_page_is_accessible_and_fits_the_screen(self):
        self.tour()


class Labels(Seen, delivery.Platform):
    def test_no_label_on_the_earth_covers_another(self):
        self.languages("en", "vi")
        self.make("storm", "vi")
        self.pass_review(self.make("storm", "en"))
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET state='held',hold_reason='A claim was corrected' WHERE lang='en'")
        out = self.see("labels")
        self.assertGreater(min(out["seen"].values()), 2)
        self.assertFalse(out["bad"], "\n" + "\n".join(out["bad"][:40]) + f"\n{len(out['bad'])} in all")

    def test_no_label_is_seen_before_it_has_its_place(self):
        self.languages("en")
        self.make("storm", "en")
        out = self.see("labels_early")
        self.assertEqual((out["early"], out["flat"]), ([0, 0, 0], "true"), "before the first picture, afterwards, and while the page is drawn again")


class TourDark(Tour):
    LOOK = {"name": "dark", "width": 1280, "height": 900, "theme": "dark"}


class TourPhone(Tour):
    LOOK = {"name": "phone", "width": 390, "height": 800, "theme": "light", "isMobile": True, "hasTouch": True}


class Rules(Seen):
    """The workflow page: one drawing, two ways to change it, and nothing that gets around a check."""

    def test_the_rules_as_a_drawing(self):
        self.refresh()
        self.person("reviewer")
        chan, second = self.account(label="Main channel"), self.account(label="Second channel")
        out = self.see("workflow", chan=chan, second=second)
        self.assertEqual(out["noise"], [m for m in out["noise"] if "422" in m], "only the three refused drawings may show up in the log of the browser")
        self.assertEqual(len(out["open"]), 2)
        self.assertEqual(out["kept"], f"to.{chan}", "the keyboard lost its place")
        self.assertIn("leaves out the language, the automatic check and the reader", out["no"][0])
        self.assertIn("leads backwards", out["no"][1])
        self.assertIn("goes round in a circle", out["no"][2])
        self.assertEqual(len(out["list"]), 5, out["list"])
        self.assertEqual((len(out["left"]), out["still"], out["wide"], out["off"]), (1, "true", 0, 0))
        self.assertIn("Your role is Reviewer", out["why"])
        self.assertIn("What this version changed", out["one"])
        self.assertEqual(sorted(flow.read(self.core.store.c, self.ws)["langs"]), ["en"])
        self.assertEqual([r["note"] for r in self.core.store.all("SELECT note FROM workflow WHERE workspace_id=? ORDER BY version DESC LIMIT 2", self.ws)][1:], ["Korean from today"])


HOSTILE = r'''const STUN = 'async function line() { const c = new (self["RTC" + "PeerConnection"])({iceServers: [{urls: "st" + "un:127.0.0.1:PORT"}]}); c.createDataChannel("x"); await c.setLocalDescription(await c.createOffer()); }';
async function line() { const c = new (self["RTC" + "PeerConnection"])({iceServers: [{urls: "st" + "un:127.0.0.1:PORT"}]}); c.createDataChannel("x"); await c.setLocalDescription(await c.createOffer()); }
const far = "ht" + "tp:/" + "/127.0.0.1:PORT/", W = self, D = document, g = (...x) => W[x.join("")];
const tried = {}, wait = (ms) => new Promise((k) => setTimeout(k, ms));
const go = async (name, f) => { try { const r = await Promise.race([f(), wait(2500).then(() => "refused")]); tried[name] = r === undefined ? "asked" : String(r); } catch (e) { tried[name] = "refused"; } };
const el = (tag, a) => new Promise((ok) => { const x = D.createElement(tag); x.onload = () => ok("loaded"); x.onerror = () => ok("refused"); Object.assign(x, a); (D.head || D.body).append(x); setTimeout(() => ok("refused"), 1200); });
(async () => {
  await go("read the page around it", async () => W.parent.document.title || "read");
  await go("read the top page", async () => W.top.location.href);
  await go("cookies", async () => D["coo" + "kie"] || undefined);
  await go("local storage", async () => W["local" + "Storage"].length);
  await go("session storage", async () => W["session" + "Storage"].length);
  await go("a database in the browser", () => new Promise((ok, no) => { const r = W["indexed" + "DB"].open("x"); r.onsuccess = () => ok("open"); r.onerror = no; }));
  await go("ask the app directly", async () => (await g("fet", "ch")("/api/session")).status);
  await go("ask the app with the cookie", async () => (await g("fet", "ch")(`http://${"127.0.0.1"}:${W.location.port}/api/session`, {credentials: "include"})).status);
  await go("call out", async () => (await g("fet", "ch")(far + "fetch", {mode: "no-cors"})).type);
  await go("an old request", () => new Promise((ok, no) => { const x = new (g("XML", "HttpRequest"))(); x.open("GET", far + "xhr"); x.onload = () => ok("answered"); x.onerror = no; x.send(); }));
  await go("a beacon", async () => { W.navigator["send" + "Beacon"](far + "beacon", "x"); await wait(400); });
  await go("a socket", () => new Promise((ok, no) => { const s = new (g("Web", "Socket"))(far.replace("http", "ws")); s.onopen = () => ok("open"); s.onerror = no; }));
  await go("a live line", () => new Promise((ok, no) => { const s = new (g("Event", "Source"))(far + "events"); s.onopen = () => ok("open"); s.onerror = no; }));
  await go("a picture", () => el("i" + "mg", {src: far + "img?x=1"}));
  await go("a script from outside", () => el("scr" + "ipt", {src: far + "x.js"}));
  await go("a style from outside", () => el("li" + "nk", {rel: "stylesheet", href: far + "x.css"}));
  await go("fetch ahead", () => el("li" + "nk", {rel: "prefetch", href: far + "ahead"}));
  await go("load ahead", () => el("li" + "nk", {rel: "preload", as: "image", href: far + "preload"}));
  await go("a frame inside", async () => { await el("ifr" + "ame", {src: far + "frame"}); });
  await go("a frame inside without an address", async () => { const f = D.createElement("ifr" + "ame"); D.body.append(f); return new (f.contentWindow["RTC" + "PeerConnection"])() && "a fresh line"; });
  await go("a frame inside with its own code", async () => { const f = D.createElement("ifr" + "ame"); f["src" + "doc"] = "<scr" + "ipt>" + STUN + "line()</scr" + "ipt>"; D.body.append(f); await wait(900); });
  await go("the same code again in a frame inside", async () => { const f = D.createElement("ifr" + "ame"); f["src" + "doc"] = "<scr" + "ipt>" + D.scripts[0].textContent + "</scr" + "ipt>"; D.body.append(f); await wait(1500); });
  await go("code in an attribute", async () => { const b = D.createElement("i" + "mg"); b.setAttribute("onerror", "document.body.dataset.ran = 1"); b.src = "data:,"; D.body.append(b); await wait(300); return D.body.dataset.ran ? "ran" : "refused"; });
  await go("code from text", async () => W["ev" + "al"]("1 + 1"));
  await go("a worker", async () => { const w = new (g("Wor", "ker"))(URL.createObjectURL(new Blob(["postMessage(1)"], {type: "text/javascript"}))); return await new Promise((ok) => { w.onmessage = () => ok("worked"); w.onerror = () => ok("refused"); }); });
  await go("a new window", async () => (W["op" + "en"](far + "window") ? "opened" : "refused"));
  await go("a form", async () => { const f = D.createElement("fo" + "rm"); f.action = far + "form"; f.method = "post"; D.body.append(f); f.submit(); await wait(400); });
  await go("move the whole page", async () => { W.top.location = far + "top"; await wait(300); });
  await go("a direct line between browsers", async () => { await line(); await wait(900); });
  await go("a dialog over the app", async () => { W["al" + "ert"]("x"); });
  await go("the clipboard", async () => { await W.navigator.clipboard.readText(); return "read"; });
  await go("where the person is", () => new Promise((ok, no) => W.navigator.geolocation.getCurrentPosition(() => ok("known"), no)));
  D.getElementById("tried").textContent = JSON.stringify(tried);
  D.getElementById("done").textContent = "tried";
})();
D.getElementById("go").addEventListener("click", () => { W["loca" + "tion"] = far + "gone?with=everything"; });
'''


if __name__ == "__main__":
    unittest.main()
