"""Recordings and clips the way the page uses them: a large file over HTTP, plain buttons, and one list."""
from __future__ import annotations

import json
import socket
from unittest import mock

from attn import clips
from attn.kernel.clock import DAY
from attn.produce import studio
from attn.server import http as server
from tests.clip_support import Cutter, heard
from tests.test_server import Served

J = json.loads
RAW = {"Content-Type": "application/octet-stream"}


class Recordings(Served):
    def setUp(self) -> None:
        super().setUp()
        self.cut = Cutter()
        p = mock.patch.object(studio, "worker", self.cut)
        p.start()
        self.addCleanup(p.stop)

    def send(self, body: bytes, web=None):
        return (web or self.web).post(f"{self.W}/film", raw=body, headers=RAW)

    def film(self, name="My surf trip.mp4", body=b"", **k) -> str:
        s, b, _ = self.send(body or b"film " * 400 + name.encode())
        self.assertEqual(s, 200, b)
        s, r, _ = self.do("film.add", {"upload": b["upload"], "name": name, "mine": True, **k})
        self.assertEqual(s, 200, r)
        self.run_jobs("clip.find", "edition.render")
        return r["film"]

    def clips(self) -> list:
        s, b, _ = self.web.get(f"{self.W}/clips")
        self.assertEqual(s, 200, b)
        return b["films"]


class Films(Recordings):
    def test_from_the_file_to_the_finished_clips(self):
        f = self.film()
        x = self.clips()[0]
        self.assertEqual((x["id"], x["state"], x["title"], len(x["clips"])), (f, "ready", "My surf trip", 2))
        e = x["clips"][0]
        self.assertEqual((e["state"], e["title"]), ("review", "Why does nobody talk about this?"))
        for n in ("video.mp4", "cover.jpg", "subtitles.srt", "quality.json"):
            self.assertEqual(self.web.get(f"{self.W}/file/{e['edition']}/{n}")[0], 200, n)
        for p in (f"edition/{e['edition']}", f"story/{e['story']}"):
            self.assertEqual(self.web.get(f"{self.W}/{p}")[0], 200, p)

    def test_without_the_tick_nothing_is_taken(self):
        up = self.send(b"x" * 900)[1]["upload"]
        s, b, _ = self.do("film.add", {"upload": up, "name": "a.mp4", "mine": False})
        self.assertEqual((s, b["error"]), (422, "rights"))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 0)
        s, b, _ = self.do("film.add", {"upload": up, "name": "a.mp4", "mine": True})
        self.assertEqual(s, 200, "a forgotten tick does not cost the upload")

    def test_a_large_file_is_let_in_at_this_address_only(self):
        self.assertGreater(server.MOST_FILM, 8 << 30)
        for path, word in ((f"{self.W}/film", "completely"), (f"{self.W}/upload", "too large")):
            with socket.create_connection(("127.0.0.1", self.port), 10) as s:
                s.sendall((f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: http://127.0.0.1:{self.port}\r\nCookie: attn={self.web.token}\r\nX-Attn-Token: {self.web.csrf}\r\nContent-Type: application/octet-stream\r\n"
                           f"Content-Length: {600 << 20}\r\n\r\n").encode() + b"x" * 5000)
                s.shutdown(socket.SHUT_WR)
                got = b""
                while b := s.recv(65536):
                    got += b
            self.assertIn(word, got.decode(), path)

    def test_a_change_from_the_page(self):
        self.film()
        e = self.clips()[0]["clips"][0]
        s, f, _ = self.web.get(f"{self.W}/form/clip.edit?id={e['edition']}")
        self.assertEqual(s, 200, f)
        by = {x["name"]: x for x in f["fields"]}
        self.assertEqual(by["said"]["value"].split("\n")[1], "I lost forty thousand dollars in one afternoon.")
        self.assertEqual([len(by[k]["options"]) for k in ("t0", "t1")], [3, 6], "a clip cannot begin after its own end")
        self.assertIn(by["t0"]["value"], [o["value"] for o in by["t0"]["options"]])
        self.assertIn(by["t1"]["value"], [o["value"] for o in by["t1"]["options"]])
        same = {n: x["value"] for n, x in by.items()}
        s, r, _ = self.do("clip.edit", {"id": e["edition"], "version": e["version"], **same})
        self.assertEqual((s, r["message"]), (422, "Nothing was changed."))
        s, r, _ = self.do("clip.edit", {"id": e["edition"], "version": e["version"], **same, "title": "The day I lost it all", "said": same["said"].replace("forty", "fourteen"), "t1": by["t1"]["options"][4]["value"], "tags": "#money, #trading", "x": "0", "frame": "fill"})
        self.assertEqual(s, 200, r)
        self.run_jobs("edition.render")
        n = self.clips()[0]["clips"][0]
        self.assertEqual((n["title"], n["revision"], n["state"]), ("The day I lost it all", 2, "review"))
        p = self.cut.plans[-1]
        self.assertEqual((p["x"], p["frame"], p["words"][-1]["text"]), (0.0, "fill", "morning."))
        self.assertIn("fourteen", [w["text"] for w in p["words"]])
        s, d, _ = self.web.get(f"{self.W}/edition/{n['edition']}")
        self.assertIn("#money #trading", J(d["meta"] if isinstance(d.get("meta"), str) else json.dumps(d["meta"]))["description"])
        f = self.web.get(f"{self.W}/form/clip.edit?id={n['edition']}")[1]
        self.assertEqual({x["name"]: x["value"] for x in f["fields"]}["tags"], "#money #trading")

    def test_somebody_else_changed_it_meanwhile(self):
        self.film()
        e = self.clips()[0]["clips"][0]
        for want in (200, 409):
            s, r, _ = self.do("clip.edit", {"id": e["edition"], "version": e["version"], "title": f"Mine {want}"})
            self.assertEqual(s, want, r)

    def test_the_general_buttons_know_clips(self):
        self.film()
        e = self.clips()[0]["clips"][0]
        self.assertEqual(self.do("edition.edit", {"id": e["edition"], "version": e["version"], "title": "Another"})[0], 200)
        self.run_jobs("edition.render")
        e = self.clips()[0]["clips"][0]
        self.assertEqual(e["title"], "Another")
        self.assertIn("said", [x["name"] for x in self.web.get(f"{self.W}/form/edition.edit?id={e['edition']}")[1]["fields"]])
        s, r, _ = self.do("edition.voice", {"id": e["edition"], "version": e["version"], "voice": "voice:house"})
        self.assertEqual((s, "own voice" in r["message"]), (422, True), r)
        self.assertEqual(self.do("edition.redo", {"id": e["edition"], "version": e["version"]})[0], 200)

    def test_another_clip_from_remembered_words(self):
        f = self.film()
        s, r, _ = self.do("clip.new", {"id": f, "words": "never trade before ten", "seconds": "15"})
        self.assertEqual(s, 200, r)
        self.run_jobs("edition.render")
        self.assertEqual(len(self.clips()[0]["clips"]), 3)
        self.assertEqual(self.do("clip.new", {"id": f, "words": "bananas", "seconds": "15"})[0], 422)

    def test_thrown_away_and_back(self):
        self.film()
        e = self.clips()[0]["clips"][0]["edition"]
        s, r, _ = self.do("clip.drop", {"id": e})
        self.assertEqual((s, r["undo"]), (200, {"do": "clip.back", "args": {"id": e}}))
        self.assertEqual([c["edition"] for c in self.clips()[0]["clips"] if c["state"] == "withdrawn"], [e])
        self.assertEqual(self.do("clip.back", {"id": e})[0], 200)
        self.run_jobs("edition.render")
        self.assertEqual({c["state"] for c in self.clips()[0]["clips"]}, {"review"})

    def test_a_film_can_be_dropped_and_forbidden(self):
        f = self.film()
        self.assertEqual(self.do("film.drop", {"id": f})[0], 200)
        x = self.clips()[0]
        self.assertEqual((x["state"], len(x["clips"]), x["barred"]), ("gone", 2, ""), "a removed file says nothing about the right to it")
        s, r, _ = self.do("film.forbid", {"id": f, "why": "My guest changed their mind."})
        self.assertEqual(s, 200, r)
        self.assertIn("withdrew their agreement", self.clips()[0]["barred"])
        self.assertEqual({c["state"] for c in self.clips()[0]["clips"]}, {"held"})
        self.assertEqual(self.web.get(f"{self.W}/file/{x['clips'][0]['edition']}/video.mp4")[0], 404)

    def test_what_left_nothing_behind_leaves_the_page(self):
        self.cut.unreadable = "This file is damaged."
        f = self.film("broken.mov")
        self.assertEqual(self.clips()[0]["state"], "failed")
        self.assertEqual(self.do("film.drop", {"id": f})[0], 200)
        self.assertEqual(self.clips(), [])
        self.cut.unreadable = ""
        g = self.film()
        self.do("film.forbid", {"id": g, "why": "They changed their mind."})
        self.assertEqual([x["id"] for x in self.clips()], [g], "the answer to the press stays to be read")
        self.clock.advance(DAY + 1000)
        self.assertEqual(self.clips(), [])

    def test_the_form_begins_with_what_most_people_change(self):
        self.film()
        f = self.web.get(f"{self.W}/form/clip.edit?id={self.clips()[0]['clips'][0]['edition']}")[1]["fields"]
        self.assertEqual([x["name"] for x in f if not x.get("more") and x["type"] != "hidden"], ["title", "t0", "t1", "said"])
        self.assertEqual([x["name"] for x in f if x.get("more")], ["hook", "cover", "frame", "x", "tight", "about", "tags"])
        self.assertRegex(next(x for x in f if x["name"] == "t0")["options"][0]["label"], r"^\d+:\d\d  \S", "a place in a film is a whole second to a person")

    def test_trying_again_after_a_fault(self):
        from attn.kernel.errors import Permanent
        self.cut.fail = Permanent("The media engine stopped: boom", "media:engine")
        f = self.film()
        self.assertEqual(self.clips()[0]["state"], "failed")
        self.cut.fail = None
        self.assertEqual(self.do("film.again", {"id": f})[0], 200)
        self.run_jobs("clip.find", "edition.render")
        self.assertEqual((self.clips()[0]["state"], len(self.clips()[0]["clips"])), ("ready", 2))

    def test_clips_do_not_push_the_stories_off_the_board(self):
        self.film()
        s = self.web.get(f"{self.W}/state")[1]
        self.assertEqual([x for x in s["stories"] if x["kind"] == "clip"], [])
        self.assertEqual(len(s["clips"]), 2)
        self.assertEqual({k for k in ("id", "story", "lang", "state", "title", "digest", "version", "film") if k in s["clips"][0]}, {"id", "story", "lang", "state", "title", "digest", "version", "film"})
        self.assertEqual([(x["title"], x["state"], x["ready"], x["making"]) for x in s["films"]], [("My surf trip", "ready", 2, 0)])
        self.assertEqual(s["home"]["ships"]["title"], "2 clips wait for your press")

    def test_a_reader_may_look_but_not_touch(self):
        self.film()
        self.person("readonly")
        w = self.browser("readonly")
        self.assertEqual(w.get(f"{self.W}/clips")[0], 200)
        self.assertEqual(self.send(b"x" * 100, w)[1]["error"], "role")
        self.assertEqual(self.do("film.add", {"upload": "up_x", "name": "a.mp4", "mine": True}, w)[1]["error"], "role")

    def test_a_language_without_captions_can_be_cut_by_the_clock(self):
        self.cut.heard = heard("es")
        f = self.film("cancion.mp4")
        names = [x["name"] for x in self.web.get(f"{self.W}/form/clip.new?id={f}")[1]["fields"]]
        self.assertEqual(names, ["start", "seconds"])
        self.assertEqual(self.do("clip.new", {"id": f, "start": "1:30", "seconds": "30"})[0], 200)
        self.run_jobs("edition.render")
        self.assertEqual((self.cut.plans[-1]["t0"], self.cut.plans[-1]["t1"]), (90.0, 120.0))
        self.assertEqual(self.do("clip.new", {"id": f, "start": "soon", "seconds": "30"})[0], 422)
        e = self.clips()[0]["clips"][0]
        by = {x["name"]: x for x in self.web.get(f"{self.W}/form/clip.edit?id={e['edition']}")[1]["fields"]}
        self.assertNotIn("said", by)
        self.assertEqual((by["t0"]["type"], by["t0"]["value"]), ("text", "0:20"))
        self.assertEqual(self.do("clip.edit", {"id": e["edition"], "version": e["version"], "t0": "0:22.5", "t1": "0:41"})[0], 200)
        self.run_jobs("edition.render")
        self.assertEqual((self.cut.plans[-1]["t0"], self.cut.plans[-1]["t1"]), (22.5, 41.0))


assert clips
