"""Clips from the owner's own recordings, and from recordings everybody may use. The cutting itself is tested in test_clip_media.py with a real picture and voice."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from attn import clips, flow, install
from attn.data import assets, copies
from attn.deliver import desk, gate, accounts
from attn.kernel.clock import DAY, HOUR
from attn.kernel.errors import Conflict, Invalid, NotFound, Permanent
from attn.produce import spoken as S, studio
from attn.story import stories
from tests.clip_support import ClipCase, heard, spoken
from tests.support import PASS

FREE = {"origin": "licensed", "creator": "Blender Foundation", "licence": "CC BY 3.0", "licence_url": "https://creativecommons.org/licenses/by/3.0/", "attribution": "(CC) Blender Foundation, mango.blender.org, CC BY 3.0"}
J = json.loads


class Taking(ClipCase):
    def test_a_dropped_recording_becomes_finished_clips(self):
        f = self.take("My surf trip.mp4")
        x = self.film(f)
        self.assertEqual((x["state"], x["title"]), ("listening", "My surf trip"))
        self.assertTrue(self.path(f).is_file())
        self.assertEqual(set(self.jobs()), {"done"})
        x, es = self.film(f), self.made(f)
        self.assertEqual((x["state"], x["lang"], x["seconds"], x["done"]), ("ready", "en", 300.0, 1.0))
        self.assertEqual([e["state"] for e in es], ["review", "review"])
        self.assertEqual([r[0] for r in self.cut.runs], ["find", "clip", "clip"])
        m = J(es[0]["meta"])
        self.assertEqual((m["title"], m["cover"], m["language"]), ("Why does nobody talk about this?",) * 2 + ("en",))
        self.assertEqual((m["disclosures"]["ai_voice"], m["disclosures"]["synthetic"]), (False, False), "it is the person's own voice")
        self.assertIsNone(studio.verify(self.core, self.core.store.c, es[0]))
        a = assets.get(self.core.store.c, self.ws, f"film.{f}")
        self.assertEqual([tuple(r)[1:] for r in self.core.store.all("SELECT * FROM edition_dep WHERE edition_id=?", es[0]["id"])], [("asset", a["id"], 1)])
        self.assertEqual(J(es[0]["qc"])["verdict"], "clean")

    def test_the_best_moment_is_finished_first(self):
        self.ready()
        t = [p["words"][0]["t0"] for p in self.cut.plans if "words" in p]
        self.assertEqual(t, sorted(t), "the moment with the highest score starts first in this recording")

    def test_nothing_gets_in_without_a_yes_about_the_rights(self):
        p = self.file()
        with self.assertRaisesRegex(Invalid, "own recording"):
            clips.take(self.core, self.ws, self.owner, p, "surf.mp4", mine=False)
        self.assertTrue(p.is_file())
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 0)
        f = self.take()
        k = self.core.store.one("SELECT k.* FROM consent k JOIN asset a ON a.consent_id=k.id WHERE a.key=?", f"film.{f}")
        self.assertIn(clips.MINE, k["evidence"])
        self.assertIn("Owner", k["evidence"], "who said so is written down")

    def test_the_same_recording_is_taken_once(self):
        f = self.take("a.mp4", b"same bytes" * 9)
        r = clips.take(self.core, self.ws, self.owner, self.file("b.mp4", b"same bytes" * 9), "b.mp4", mine=True)
        self.assertEqual((r["film"], r["known"]), (f, True))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 1)

    def test_other_kinds_of_files_are_refused_in_plain_words(self):
        for n in ("a.exe", "notes.txt", "film", "x.mp4.html"):
            with self.assertRaisesRegex(Invalid, r"\.mp4", msg=n):
                clips.take(self.core, self.ws, self.owner, self.file(n), n, mine=True)


class Listening(ClipCase):
    def test_a_file_nobody_can_read_says_why(self):
        self.cut.unreadable = "This file holds neither a picture nor a sound."
        f = self.take()
        p = self.path(f)
        self.assertEqual(self.jobs(), ["done"])
        self.assertEqual((self.film(f)["state"], self.film(f)["why"]), ("failed", self.cut.unreadable))
        self.assertFalse(p.exists(), "a useless file does not stay")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE state<>'resolved'"), 0, "the app is not at fault")

    def test_a_fault_of_the_app_is_an_incident_and_can_be_tried_again(self):
        self.cut.fail = Permanent("The media engine stopped: boom", "media:engine")
        f = self.take()
        self.jobs()
        self.assertEqual(self.film(f)["state"], "failed")
        i = self.core.store.one("SELECT * FROM incident WHERE cause_key='media:engine' AND state<>'resolved'")
        self.assertIsNotNone(i)
        self.cut.fail = None
        with self.core.store.tx() as c:
            self.core.incidents.retry(c, self.ws, i["id"], self.owner)
        self.jobs()
        self.assertEqual((self.film(f)["state"], len(self.made(f))), ("ready", 2))

    def test_one_odd_moment_does_not_spoil_the_others(self):
        h = heard()
        h["moments"].insert(0, {**h["moments"][0], "t0": 50.0, "t1": 50.5, "score": 0.99})
        self.cut.heard = h
        self.assertEqual(len(self.ready()[1]), 2)

    def test_a_mistake_in_our_own_code_does_not_leave_the_page_waiting(self):
        self.cut.heard = {"lang": "en"}
        f = self.take()
        with mock.patch("sys.stderr"), mock.patch("traceback.print_exc"):
            self.assertEqual(self.jobs(), ["failed"])
        self.assertEqual(self.film(f)["state"], "failed")

    def test_the_page_is_told_how_far_it_is(self):
        self.cut.steps = [(0.06, "Looking for voices"), (0.5, "Listening"), (0.501, "Listening")]
        was = self.core.store.val("SELECT max(seq) FROM event")
        f = self.take()
        self.jobs("clip.find")
        got = [J(r["body"]).get("done") for r in self.core.store.all("SELECT body FROM event WHERE seq>? AND topic='films' AND ref=? ORDER BY seq", was, f)]
        self.assertEqual([x for x in got if x and x < 1], [0.06, 0.5], "a step too small to see is not sent")

    def test_a_language_without_captions_still_gives_clips(self):
        self.cut.heard = heard("es")
        f, es = self.ready()
        self.assertEqual((self.film(f)["state"], self.film(f)["lang"], len(es)), ("ready", "es", 1))
        self.assertIn("no words", self.film(f)["why"])
        self.assertEqual(J(es[0]["meta"])["language"], "es")
        self.assertEqual(J(es[0]["meta"])["title"], "surf")

    def test_words_that_belong_to_nobody_stay_out_of_the_story_machine(self):
        f, es = self.ready()
        with self.core.store.tx() as c:
            self.assertEqual(stories.pending(self.core, c, self.ws, __import__("attn.flow", fromlist=["x"]).read(c, self.ws)), [])
        stories.produce(self.core, self.ws)
        self.assertEqual(len(self.made(f)), 2)
        self.assertEqual({e["revision"] for e in self.made(f)}, {1})


class Changing(ClipCase):
    def test_a_new_title_takes_no_new_cutting(self):
        _, es = self.ready()
        n = len(self.cut.runs)
        e = self.change(es[0], title="The day I lost it all")
        self.assertEqual((e["revision"], e["state"], J(e["meta"])["title"]), (2, "review", "The day I lost it all"))
        self.assertEqual(J(e["files"])["video"], J(es[0]["files"])["video"])
        self.assertEqual(len(self.cut.runs), n, "the same film is used again")

    def test_corrected_words_keep_their_time(self):
        _, es = self.ready()
        old = self.cut.plans[-2]["words"]
        text = " ".join(w["text"] for w in old).replace("forty thousand", "fourteen thousand").replace("I knew better", "I really knew better")
        self.change(es[0], said=text)
        new = self.cut.plans[-1]["words"]
        at = {w["text"]: (w["t0"], w["t1"]) for w in old}
        self.assertEqual(" ".join(w["text"] for w in new), text)
        self.assertEqual([(w["t0"], w["t1"]) for w in new if w["text"] in ("Why", "lost", "dollars", "afternoon.")], [at[k] for k in ("Why", "lost", "dollars", "afternoon.")])
        f = next(w for w in new if w["text"] == "fourteen")
        self.assertEqual((f["t0"], f["t1"]), at["forty"])
        t = [x for w in new for x in (w["t0"], w["t1"])]
        self.assertEqual(t, sorted(t), "no word begins before the one in front of it ends")
        self.assertTrue(all(w["t1"] - w["t0"] > 0.03 for w in new))
        s = self.cut.plans[-1]["sentences"]
        self.assertEqual((s[0][0], s[-1][1], [a[1] for a in s[:-1]]), (0, len(new), [a[0] for a in s[1:]]))

    def test_words_can_be_corrected_where_nothing_stands_between_them(self):
        self.cut.heard = heard("ja")
        self.cut.heard["sentences"][1]["words"] = [{"text": x, "t0": 12.05 + 0.6 * i, "t1": 12.6 + 0.6 * i} for i, x in enumerate(("一日で", "四百万円を", "失いました。"))]
        _, es = self.ready()
        self.change(es[0], said="どうして誰もこの話をしないのでしょうか？\n一日で五百万円を失いました。\nだからルールを一つ決めました。")
        new = self.cut.plans[-1]["words"]
        self.assertEqual("".join(w["text"] for w in new), "どうして誰もこの話をしないのでしょうか？一日で五百万円を失いました。だからルールを一つ決めました。")
        self.assertIn(("一日で", 12.05), [(w["text"], w["t0"]) for w in new])
        self.assertIn(("五百万円を", 12.65), [(w["text"], w["t0"]) for w in new])
        self.assertEqual(len(self.cut.plans[-1]["sentences"]), 3)

    def test_another_beginning_and_end(self):
        _, es = self.ready()
        s = heard()["sentences"]
        self.change(es[0], t0=s[1]["t0"], t1=s[4]["t1"])
        p = self.cut.plans[-1]
        self.assertEqual((p["t0"], p["t1"], p["words"][0]["text"], p["words"][-1]["text"]), (s[1]["t0"], s[4]["t1"], "I", "morning."))
        self.assertEqual(len(p["sentences"]), 4)

    def test_corrected_words_survive_another_beginning_and_end(self):
        """Somebody corrects a name, and later lets the clip start earlier or end later. Nobody types the correction twice."""
        _, es = self.ready()
        s = heard()["sentences"]
        e = self.change(es[0], said=" ".join(q["text"] for q in s[:3]).replace("forty", "fourteen"))
        e = self.change(e, t1=s[4]["t1"])
        text = " ".join(w["text"] for w in self.cut.plans[-1]["words"])
        self.assertIn("fourteen thousand", text)
        self.assertTrue(text.endswith("ten in the morning."), text)
        e = self.change(e, t0=s[1]["t0"], t1=s[2]["t1"] + 0.1)
        self.assertEqual(" ".join(w["text"] for w in self.cut.plans[-1]["words"]), "I lost fourteen thousand dollars in one afternoon. And the worst part is that I knew better.")
        self.assertEqual(J(e["script"])["said"], "I lost fourteen thousand dollars in one afternoon.\nAnd the worst part is that I knew better.")
        self.assertEqual(self.cut.plans[-1]["sentences"], [[0, 8], [8, 17]])

    def test_what_cannot_be_is_refused(self):
        _, es = self.ready()
        for bad, word in (({"t0": 30.0, "t1": 20.0}, "end"), ({"t0": 0.0, "t1": 250.0}, "three minutes"), ({"t0": 290.0, "t1": 320.0}, "end"), ({"title": "x" * 101}, "100"), ({"title": " "}, "title"), ({"frame": "round"}, "picture"), ({"tags": ["a b"]}, "hashtag"),
                          ({"title": "a <b> c"}, "<"), ({"colour": "red"}, "changed")):
            with self.assertRaisesRegex(Invalid, word, msg=bad):
                self.change(es[0], **bad)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM edition WHERE story_id=?", es[0]["story_id"]), 1)

    def test_two_people_do_not_overwrite_each_other(self):
        _, es = self.ready()
        self.change(es[0], title="First")
        with self.assertRaises(Conflict):
            self.change(es[0], title="Second")

    def test_a_voice_cannot_be_exchanged(self):
        _, es = self.ready()
        with self.assertRaisesRegex(Invalid, "own voice"), self.core.store.tx() as c:
            studio.create(self.core, c, self.ws, es[0]["story_id"], "en", self.owner, voice="voice:house")


class Words(unittest.TestCase):
    """Corrected words on their own: every change a person can type keeps a time that makes sense."""

    def fix(self, said: str, text: str, lang: str = "en") -> list:
        ws = spoken([said])[0]["words"]
        new, sent = S.retext(ws, text, lang)
        t = [x for w in new for x in (w["t0"], w["t1"])]
        self.assertEqual(t, sorted(t), new)
        self.assertTrue(all(w["t1"] > w["t0"] for w in new), new)
        self.assertGreaterEqual(t[0], ws[0]["t0"])
        self.assertLessEqual(t[-1], ws[-1]["t1"] + 0.01)
        self.assertEqual((sent[0][0], sent[-1][1]), (0, len(new)))
        return [w["text"] for w in new]

    def test_words_added_removed_and_replaced(self):
        for said, text in (("one two three four", "zero one two three four"), ("one two three four", "one two three four five"), ("one two three four", "one two and a half three four"), ("one two three four", "three four"), ("one two three four", "one four"),
                           ("one two three four", "something else"), ("one", "one two three"), ("one two three", "One, two; three!")):
            self.assertEqual(self.fix(said, text), text.split(), text)

    def test_corrected_words_keep_their_time_in_every_script(self):
        self.fix("Vì sao không ai nói về chuyện này", "Vì sao chẳng ai nói về chuyện đó", "vi")
        self.fix("आज हम बात करेंगे", "आज हम सच की बात करेंगे।", "hi")
        self.fix("왜 아무도 말하지 않을까요", "왜 아무도 이걸 말하지 않을까요", "ko")
        for new in ("今日はすごく暑いですね。", "今日はとても暑いですねえ", "ええ、今日はとても暑いですね", "暑いですね", "全部ちがう話です。"):
            self.assertEqual("".join(self.fix("今日は とても 暑い ですね", new, "ja")), new)

    def test_a_line_break_ends_a_sentence(self):
        ws = spoken(["one two three four"])[0]["words"]
        self.assertEqual(S.retext(ws, "one two\nthree four", "en")[1], [[0, 2], [2, 4]])
        self.assertEqual(S.retext(ws, "One two. Three four", "en")[1], [[0, 2], [2, 4]])


class Finding(ClipCase):
    """A person knows what was said, not at which second."""

    def new(self, f, words, seconds=15.0, start=None):
        with self.core.store.tx() as c:
            sid = clips.another(self.core, c, self.ws, f, self.owner, words, seconds, start)
        self.jobs()
        return self.core.store.one("SELECT * FROM edition WHERE story_id=?", sid)

    def test_a_clip_from_words_somebody_remembers(self):
        f, _ = self.ready()
        e = self.new(f, "never trade before 10 in the morning")
        s, p = heard()["sentences"], self.cut.plans[-1]
        self.assertEqual(p["words"][0]["text"], "I")
        self.assertAlmostEqual(p["t0"], s[4]["t0"], delta=0.3)
        self.assertEqual(p["words"][-1]["text"], "year.", "it goes on to the end of the last sentence that fits")
        self.assertEqual(e["state"], "review")

    def test_words_nobody_said_give_no_clip(self):
        f, _ = self.ready()
        for w in ("bananas on the moon", "", "a"):
            with self.assertRaisesRegex(Invalid, "said", msg=w):
                self.new(f, w)

    def test_a_place_in_a_recording_without_words(self):
        self.cut.heard = heard("es")
        f, _ = self.ready()
        self.new(f, "", 15.0, 90.0)
        self.assertEqual((self.cut.plans[-1]["t0"], self.cut.plans[-1]["t1"]), (90.0, 105.0))
        with self.assertRaisesRegex(Invalid, "inside"):
            self.new(f, "", 15.0, 299.0)

    def test_the_same_place_twice_is_one_clip(self):
        f, es = self.ready()
        self.new(f, "never trade before")
        self.new(f, "never trade before")
        self.assertEqual(len(self.made(f)), 3)


class Wordless(ClipCase):
    """Scenes chosen by picture and sound. Nobody says anything that could serve as a title."""
    SCENES = [{"t0": a, "t1": a + 20.0, "score": s, "why": ["the sound rises here"], "hook": "", "text": "", "from": 0, "to": 0, "seconds": 20.0, "tight": False} for a, s in ((200.0, 0.9), (40.0, 0.8), (120.0, 0.7))]

    def film_of(self, name: str, scenes: int = 3, tall: int = 1080, lines=(), **k):
        h = heard("en") if lines else {**heard("en"), "lang": "", "sentences": [], "speech": []}
        self.cut.heard = {**h, "moments": self.SCENES[:scenes], "source": {**h["source"], "h": tall}}
        f, es = self.ready("in.mp4", title=name, **({"mine": False, "terms": {**FREE, "creator": "Blender"}} | k))
        return es, [p for p in self.cut.plans if "hook" in p]

    def test_scenes_are_named_after_the_film_and_counted(self):
        es, plans = self.film_of("Spring - Blender Open Movie")
        self.assertEqual([J(e["meta"])["title"] for e in es], ["Spring (scene 3)", "Spring (scene 1)", "Spring (scene 2)"])
        self.assertEqual({(p["hook"], p["cover"], p["frame"], p["tight"]) for p in plans}, {("Spring", "Spring", "fill", False)}, "the picture fills the phone, and nothing is cut out of a scene")

    def test_the_credit_says_what_was_done_to_it(self):
        self.assertIn("Shortened and framed.", J(self.film_of("Spring")[0][0]["meta"])["description"])

    def test_the_credit_of_a_scene_with_words_speaks_of_captions(self):
        with mock.patch.dict(self.SCENES[0], {"t0": 10.0, "t1": 14.0}):
            self.assertIn("Shortened, framed and captioned.", J(self.film_of("Spring", 1, lines=True)[0][0]["meta"])["description"])

    def test_one_scene_needs_no_number(self):
        es, _ = self.film_of("Big Buck Bunny 60fps 4K - Official Blender Foundation Short Film", 1)
        self.assertEqual(J(es[0]["meta"])["title"], "Big Buck Bunny")

    def test_a_small_picture_is_not_blown_up(self):
        self.assertEqual(self.film_of("Spring", 1, tall=480)[1][0]["frame"], "square")

    def test_a_chance_word_is_no_title(self):
        """The scene was not chosen for what is said in it."""
        with mock.patch.dict(self.SCENES[0], {"t0": 10.0, "t1": 14.0}):
            es, plans = self.film_of("Spring", 1, lines=True)
        self.assertEqual((J(es[0]["meta"])["title"], plans[0]["hook"]), ("Spring", "Spring"))
        self.assertTrue(plans[0]["words"], "what is said is still written into the picture")

    def test_letters_our_typeface_lacks_stay_off_the_picture(self):
        es, plans = self.film_of("مرحبا بالعالم", 1)
        self.assertEqual((plans[0]["hook"], plans[0]["cover"], J(es[0]["meta"])["title"]), ("", "", "مرحبا بالعالم"))

    def test_the_name_a_camera_gave_is_not_shown_until_a_person_finds_a_better_one(self):
        es, plans = self.film_of("VID 20261224 101112", 1, mine=True, terms=None)
        self.assertEqual((plans[0]["hook"], plans[0]["cover"]), ("", ""))
        e = self.change(es[0], title="Our dog meets the sea")
        p = self.cut.plans[-1]
        self.assertEqual((J(e["meta"])["title"], p["hook"], p["cover"]), ("Our dog meets the sea",) * 3)

    def test_what_a_film_is_called(self):
        for title, maker, want in (("HERO – Blender Grease Pencil Showcase", "Blender", "HERO"), ("SINGULARITY - Painterly Space Adventure", "Blender", "SINGULARITY - Painterly Space Adventure"),
                                   ("Cosmos Laundromat - First Cycle. Official Blender Foundation release.", "Blender Foundation", "Cosmos Laundromat"), ("NASA: Best of 2026", "NASA", "NASA: Best of 2026"),
                                   ("Emigrants (i.e. immigrants) landing at Ellis Island -", "Alfred C. Abadie", "Emigrants (i.e. immigrants) landing at Ellis Island"), ("The Daily Dweebs", "Blender", "The Daily Dweebs"),
                                   ("IMG 1234", "", ""), ("Screen Recording 2026-12-24 at 10.11.12", "", ""), ("WhatsApp Video 2026-12-24 at 10.11.12", "", ""), ("DJI 0042", "", ""), ("1917", "", "1917"), ("MOVE", "", "MOVE")):
            self.assertEqual(clips.name_of(title, maker), want, title)


class Credit(ClipCase):
    def test_a_free_recording_carries_its_maker_everywhere(self):
        f, es = self.ready("tears.mp4", mine=False, terms=FREE, url="https://mango.blender.org")
        self.assertEqual(self.cut.plans[-1]["credit"], FREE["attribution"])
        m = J(es[0]["meta"])
        self.assertIn(FREE["attribution"], m["description"])
        self.assertIn(FREE["licence_url"], m["description"])
        self.assertEqual(m["sources"][0]["url"], "https://mango.blender.org")
        e = self.change(es[0], about="My own words about it.")
        self.assertIn(FREE["attribution"], J(e["meta"])["description"], "a changed text cannot lose the credit")

    def test_a_licence_without_its_address_or_maker_is_refused(self):
        for k in ("creator", "licence", "licence_url"):
            with self.assertRaises(Invalid, msg=k):
                self.take("x.mp4", mine=False, terms={**FREE, k: ""})
        self.assertEqual(self.core.store.val("SELECT count(*) FROM film"), 0)

    def test_someone_who_gave_permission_is_named(self):
        _, es = self.ready("guest.mp4", credit="Filmed by @mai.surf")
        self.assertIn("Filmed by @mai.surf", J(es[0]["meta"])["description"])
        self.assertEqual(self.cut.plans[-1]["credit"], "Filmed by @mai.surf")


class Leaving(ClipCase):
    def test_own_clips_pass_the_same_gate_without_the_marks_of_a_computer_voice(self):
        _, es = self.ready()
        c = self.core.store.c
        a = next(x for x in accounts.listing(c, self.ws) if x["adapter"] == "export")
        g = gate.check(self.core, c, ws=self.ws, e=es[0], account=a, visibility="private", phase="preview")
        self.assertEqual([h["code"] for h in g["hold"]], ["language.review"], g["hold"])

    def test_a_lost_credit_is_held(self):
        _, es = self.ready("tears.mp4", mine=False, terms=FREE)
        m = J(es[0]["meta"])
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET meta=? WHERE id=?", (json.dumps({**m, "description": "Mine!"}), es[0]["id"]))
        c = self.core.store.c
        a = next(x for x in accounts.listing(c, self.ws) if x["adapter"] == "export")
        g = gate.check(self.core, c, ws=self.ws, e=self.made(self.core.store.val("SELECT id FROM film"))[0], account=a, visibility="private", phase="preview", files=False)
        self.assertIn("credit", [h["code"] for h in g["hold"]])

    def test_one_line_for_all_clips_of_a_recording(self):
        f, es = self.ready("My surf trip.mp4")
        box = [x for x in desk.inbox(self.core.store.c, self.ws, self.clock.now()) if x["kind"] == "review"]
        self.assertEqual(len(box), 1)
        self.assertEqual((box[0]["id"], len(box[0]["editions"])), (f"review:{f}", 2))
        self.assertIn("2 clips", box[0]["title"])
        self.assertIn("My surf trip", box[0]["title"])
        a = box[0]["next_action"]
        self.assertEqual((a["view"], a["ref"] in {e["id"] for e in es}), ("post", True))

    def test_a_person_decides_about_every_clip(self):
        """No standing permission covers a recording nobody has looked at."""
        self.ready()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM approval"), 0)


class Ending(ClipCase):
    def test_taking_the_yes_back_ends_every_use(self):
        f, es = self.ready()
        p, h = self.path(f), self.film(f)["heard"]
        with self.core.store.tx() as c:
            r = assets.withdraw_consent(self.core, c, self.ws, self.owner, f"film.{f}", "My guest changed their mind.")
        self.assertEqual({i["edition"] for i in r["items"]}, {e["id"] for e in es})
        clips.tend(self.core)
        copies.tend(self.core)
        self.assertEqual({e["state"] for e in self.made(f)}, {"held"})
        self.assertEqual({e["files"] for e in self.made(f)}, {"{}"})
        self.assertEqual(self.film(f)["state"], "gone")
        self.assertFalse(p.exists())
        for sha in (h, J(es[0]["files"])["video"]["sha256"]):
            with self.assertRaises(NotFound):
                studio.blob(self.core, sha)
        with self.assertRaisesRegex(Conflict, "agree"):  # the same file does not come back by itself
            self.take("again.mp4", self_body := b"film " + b"surf.mp4" * 50)

    def test_the_recording_goes_after_thirty_days_and_the_clips_stay(self):
        f, es = self.ready()
        p = self.path(f)
        self.clock.advance(29 * DAY)
        clips.tend(self.core)
        self.assertTrue(p.exists())
        self.clock.advance(2 * DAY)
        clips.tend(self.core)
        self.assertFalse(p.exists())
        self.assertEqual(self.film(f)["state"], "gone")
        self.assertTrue(studio.blob(self.core, J(es[0]["files"])["video"]["sha256"]).is_file())
        e = self.change(es[0], title="Only the title")  # nothing has to be cut
        self.assertEqual(e["state"], "review")
        e = self.change(e, frame="whole")
        self.assertEqual(e["state"], "held")
        self.assertIn("Drop it in again", e["hold_reason"])
        n = len(self.cut.runs)
        self.assertEqual(self.take(), f)
        self.jobs()
        self.assertEqual((self.film(f)["state"], len(self.cut.runs) - n), ("ready", 0), "what was heard is still known")

    def test_a_recording_in_use_stays_longer(self):
        f, es = self.ready()
        self.clock.advance(20 * DAY)
        self.change(es[0], frame="whole")
        self.clock.advance(20 * DAY)
        clips.tend(self.core)
        self.assertEqual(self.film(f)["state"], "ready")

    def test_a_person_can_remove_the_recording_at_once(self):
        f, es = self.ready()
        p = self.path(f)
        with self.core.store.tx() as c:
            clips.drop(self.core, c, self.ws, f, self.owner)
        clips.tend(self.core)
        self.assertFalse(p.exists())
        self.assertEqual({e["state"] for e in self.made(f)}, {"review"}, "finished clips stay")

    def test_what_nobody_knows_does_not_fill_the_disk(self):
        d = clips.folder(self.core)
        (d / ("a" * 64 + ".mp4")).write_bytes(b"left over")
        clips.tend(self.core)
        self.assertEqual(len(list(d.iterdir())), 1, "it may still be on its way in")
        import os
        os.utime(d / ("a" * 64 + ".mp4"), (1, 1))
        clips.tend(self.core)
        self.assertEqual(list(d.iterdir()), [])

    def test_throwing_a_clip_away_closes_it(self):
        f, es = self.ready()
        with self.core.store.tx() as c:
            stories.withdraw(self.core, c, self.ws, es[0]["story_id"], self.owner, "Thrown away")
        self.assertEqual([e["state"] for e in self.made(f)], ["held", "review"])
        box = [x for x in desk.inbox(self.core.store.c, self.ws, self.clock.now()) if x["kind"] == "review"]
        self.assertEqual(box[0]["editions"], [es[1]["id"]])

    def test_a_clip_thrown_away_by_mistake_comes_back(self):
        f, es = self.ready()
        with self.core.store.tx() as c:
            clips.away(self.core, c, self.ws, es[0]["id"], self.owner)
        self.assertEqual([x["state"] for x in clips.listing(self.core, self.core.store.c, self.ws)["films"][0]["clips"]], ["withdrawn", "review"])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE resolved_at IS NULL AND kind='recall'"), 0, "nothing was out, so nothing has to be decided")
        n = len(self.cut.runs)
        with self.core.store.tx() as c:
            clips.back(self.core, c, self.ws, es[0]["id"], self.owner)
        self.jobs()
        self.assertEqual([e["state"] for e in self.made(f)], ["review", "review"])
        self.assertEqual(len(self.cut.runs), n, "the film was still there")

    def test_a_free_recording_can_be_blocked_as_well(self):
        """Its maker writes: please stop. There was never a yes that could be taken back."""
        f, es = self.ready("tears.mp4", mine=False, terms=FREE)
        with self.core.store.tx() as c:
            r = assets.block(self.core, c, self.ws, self.owner, f"film.{f}", "The maker asked us to stop.")
        self.assertEqual({i["edition"] for i in r["items"]}, {e["id"] for e in es})
        clips.tend(self.core)
        copies.tend(self.core)
        self.assertEqual((self.film(f)["state"], {e["files"] for e in self.made(f)}), ("gone", {"{}"}))
        with self.assertRaisesRegex(Conflict, "asked us to stop"):
            self.take("tears.mp4", mine=False, terms=FREE)
        with self.assertRaises(Conflict), self.core.store.tx() as c:
            clips.back(self.core, c, self.ws, es[0]["id"], self.owner)

    def test_on_another_computer_the_recording_is_missing_and_said_so(self):
        f, _ = self.ready()
        self.path(f).unlink()
        clips.tend(self.core)
        self.assertEqual(self.film(f)["state"], "gone")


class Together(ClipCase):
    """Clips live beside the stories that the app writes itself. What rules those does not touch them."""
    TERMS = {"origin": "licensed", "creator": "Blender Foundation", "licence": "CC BY 4.0", "licence_url": "https://creativecommons.org/licenses/by/4.0/", "attribution": "Blender Foundation, CC BY 4.0"}

    def test_a_changed_workflow_leaves_clips_alone(self):
        """The rules of the workflow say which stories are written in which language. A clip was asked for on its own."""
        clips.take(self.core, self.ws, "system", self.file("free.mp4"), "free.mp4", terms=self.TERMS)
        self.jobs("clip.find")
        self.assertEqual({e["state"] for e in self.core.store.all("SELECT state FROM edition")}, {"queued"})
        f = flow.Flow(self.core)
        with self.core.store.tx() as c:
            r = flow.read(c, self.ws)
            r["stories_per_day"] = r["stories_per_day"] + 1
            f._force(c, self.ws, r, self.owner, "one more a day")
        self.assertEqual({e["state"] for e in self.core.store.all("SELECT state FROM edition")}, {"queued"})
        self.jobs("edition.render")
        self.assertEqual({e["state"] for e in self.core.store.all("SELECT state FROM edition")}, {"review"})

    def test_what_two_workspaces_share_stays_with_the_other(self):
        """The same recording in two workspaces. One of them has to stop using it; the other one keeps everything."""
        a = self.take()
        self.jobs()
        self.step_up()
        ws2 = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second", "UTC")
        ws2 = ws2[0] if isinstance(ws2, tuple) else ws2
        install.workspace(self.core, ws2)
        b = clips.take(self.core, ws2, self.owner, self.file(), "surf.mp4", mine=True)["film"]
        self.jobs()
        self.assertEqual(self.film(a)["heard"], self.film(b)["heard"])
        with self.core.store.tx() as c:
            assets.withdraw_consent(self.core, c, self.ws, self.owner, f"film.{a}", "They changed their mind")
        copies.tend(self.core)
        clips.tend(self.core)
        self.assertEqual((self.film(a)["state"], self.film(b)["state"]), ("gone", "ready"))
        self.assertTrue(self.path(b).is_file())
        self.assertTrue(clips.heard(self.core, self.film(b))["sentences"], "what was heard is still needed here")
        e = self.made(b)[0]
        self.assertTrue(studio.blob(self.core, json.loads(e["files"])["video"]["sha256"]).is_file())

    def test_a_suggestion_of_a_feature_for_a_clip(self):
        from attn.change.host import Live
        _, (e, *_) = self.ready()
        with self.assertRaises(Exception) as x:
            Live(self.core, self.ws, "x", ["editions.read", "edition.propose"])("edition.propose", {"edition": e["id"], "lines": {"title": "Better"}, "reason": "shorter"})
        self.assertIn("page Clips", str(x.exception))


class Listing(ClipCase):
    def test_the_page_shows_recordings_and_their_clips(self):
        f, es = self.ready("My surf trip.mp4")
        self.clock.advance(HOUR)
        g = self.take("second.mov", b"other")
        r = clips.listing(self.core, self.core.store.c, self.ws)
        self.assertEqual([x["id"] for x in r["films"]], [g, f])
        x = r["films"][1]
        self.assertEqual((x["state"], x["title"], x["seconds"], len(x["clips"])), ("ready", "My surf trip", 300.0, 2))
        q = x["clips"][0]
        self.assertEqual((q["edition"], q["state"], q["title"], q["lang"]), (es[0]["id"], "review", "Why does nobody talk about this?", "en"))
        self.assertEqual(q["why"], ["opens with a question"])
        self.assertEqual(r["bytes"], sum(p.stat().st_size for p in clips.folder(self.core).iterdir()))


if __name__ == "__main__":
    unittest.main()
