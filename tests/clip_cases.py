"""Checks of the clip maker that need the media environment. tests/test_clip_media.py starts them with that Python."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from attn.produce import clip, faces, listen

HZ = clip.HZ


def even(seconds: float) -> np.ndarray:
    """The loudness of a recording in which nothing stands out."""
    return np.full(int(seconds * 10) + 2, -24.0)


def tone(seconds: float, f: float = 220, a: float = 0.2) -> np.ndarray:
    return (a * np.sin(2 * np.pi * f * np.arange(int(seconds * HZ)) / HZ)).astype(np.float32)


def talk(*lines, lang="en", start=0.0, gap=0.3, pace=2.6) -> list[dict]:
    """Sentences as the listener gives them back, spoken at an even pace."""
    out, t = [], start
    for x in lines:
        d = max(0.8, len(x.split()) / pace)
        out.append({"t0": t, "t1": t + d, "text": x})
        t += d + gap
    return out


class Sentences(unittest.TestCase):
    def test_the_listener_counts_exactly_where_the_fast_way_runs_over(self):
        """On a processor of Intel or AMD without VNNI it lost a third of the words: 54 of 82 in a talk of 23 seconds. Counting exactly it hears all of them there as well."""
        import sherpa_onnx as so
        old, new, newest = "flags : fpu avx2 avx512f avx512bw\n", "flags : fpu avx512f avx512_vnni\n", "flags : fpu avx2 avx_vnni\n"
        for machine, says, exact in (("x86_64", old, True), ("AMD64", None, True), ("x86_64", new, False), ("x86_64", newest, False), ("arm64", None, False), ("aarch64", "Features : fp asimd\n", False)):
            with mock.patch.object(so.OfflineRecognizer, "from_whisper") as made, mock.patch("platform.machine", lambda machine=machine: machine), tempfile.TemporaryDirectory() as d:
                about = Path(d) / "cpuinfo"
                if says:
                    about.write_text(says)
                with mock.patch.object(listen, "PROCESSOR", about):
                    listen.ear(Path("models"))
            name, _, file = made.call_args.kwargs.get("provider", "cpu").partition(":")
            self.assertEqual((name, bool(file)), ("cpu", exact), (machine, says))
            if exact:
                self.assertEqual([x for x in Path(file).read_text().splitlines() if not x.startswith("#")], ["SessionConfig.session.x64quantprecision=1"])

    def test_a_sentence_that_was_heard_in_two_parts_is_one_again(self):
        x = np.concatenate([tone(4), np.zeros(HZ // 4, np.float32), tone(6)])
        s = clip.sentences([{"t0": 0.0, "t1": 4.0, "text": " This is the Moon. But will it really look any"}, {"t0": 4.25, "t1": 10.0, "text": " different? In May it was far away."}], x, "en")
        self.assertEqual([q["text"] for q in s], ["This is the Moon.", "But will it really look any different?", "In May it was far away."])
        words = [w for q in s for w in q["words"]]
        self.assertEqual(" ".join(w["text"] for w in words), "This is the Moon. But will it really look any different? In May it was far away.")
        self.assertTrue(all(a["t0"] < a["t1"] <= b["t0"] + 1e-6 for a, b in zip(words, words[1:])))
        self.assertAlmostEqual(words[0]["t0"], 0, delta=0.1)
        self.assertLessEqual(words[-1]["t1"], 10.01)

    def test_japanese_breaks_between_phrases(self):
        s = clip.sentences([{"t0": 0.0, "t1": 4.0, "text": "今日は天気がいいですね。散歩に行きましょう。"}], tone(4), "ja")
        self.assertEqual([q["text"] for q in s], ["今日は天気がいいですね。", "散歩に行きましょう。"])
        self.assertIn("散歩に", [w["text"] for w in s[1]["words"]])

    def test_noise_marks_and_empty_parts_are_left_out(self):
        s = clip.sentences([{"t0": 0, "t1": 2, "text": " [Music]"}, {"t0": 2, "t1": 3, "text": " (applause)"}, {"t0": 3, "t1": 5, "text": " Thank you for coming."}], tone(5), "en")
        self.assertEqual([q["text"] for q in s], ["Thank you for coming."])


class Pick(unittest.TestCase):
    DULL = ["Then we went to the office and the printer was still there on the table.", "It was a normal day with normal things to do for everybody.", "Somebody had left the window open a little bit.", "We talked about the plan for the week and wrote it down.",
            "The coffee was fine and the chairs were fine as well."]
    GOOD = ["Why do nine out of ten new restaurants fail in the first year?", "It is not the food.", "It is the rent, and nobody tells you that before you sign.", "I lost 40,000 dollars learning this.", "So before you sign anything, ask one question: what happens in month seven?"]

    def day(self):
        a = talk(*self.DULL * 2)
        b = talk(*self.GOOD, start=a[-1]["t1"] + 1.2)
        c = talk(*self.DULL * 2, start=b[-1]["t1"] + 1.2)
        s = a + b + c
        return [{**q, "words": []} for q in s], b

    def test_the_strong_moment_is_found_with_its_reasons(self):
        s, b = self.day()
        m = clip.pick(s, even(s[-1]["t1"]), "en", 3)
        self.assertAlmostEqual(m[0]["t0"], b[0]["t0"], delta=0.35)
        self.assertGreaterEqual(m[0]["t1"], b[2]["t1"])
        self.assertTrue(any("question" in w for w in m[0]["why"]), m[0]["why"])
        self.assertTrue(all(12 <= q["t1"] - q["t0"] <= 58 for q in m))
        for i, p in enumerate(m):
            for q in m[i + 1:]:
                self.assertLessEqual(min(p["t1"], q["t1"]) - max(p["t0"], q["t0"]), 0.5, "two clips show the same thing")

    def test_a_clip_never_starts_with_a_word_that_points_back(self):
        s = [{**q, "words": []} for q in talk("And that is why he left.", "What would you do with one free day a week?", "Most people sleep.", "I built a boat in my garden with forty old pallets.", "It took two winters and it floats.", "And then it rained.")]
        m = clip.pick(s, even(s[-1]["t1"]), "en", 1)
        self.assertEqual(m[0]["hook"], "What would you do with one free day a week?")

    def test_what_is_rising_lifts_a_moment_and_is_named(self):
        s = [{**q, "words": []} for q in talk(*self.DULL, "Tonight the aurora may be seen from the coast.", "Look north after ten and give your eyes some time.", "It is a quiet green light at first.", *self.DULL)]
        plain, up = clip.pick(s, even(s[-1]["t1"]), "en", 1)[0], clip.pick(s, even(s[-1]["t1"]), "en", 1, topics=[("aurora", 1.0)])[0]
        a = next(q for q in s if "aurora" in q["text"])
        self.assertTrue(up["t0"] <= a["t0"] < up["t1"])
        self.assertTrue(any("aurora" in w for w in up["why"]), up["why"])
        self.assertGreater(up["score"], plain["score"] - 1e-6)

    def test_a_loud_moment_beats_the_same_words_said_quietly(self):
        s = [{**q, "words": []} for q in talk(*self.DULL * 3)]
        loud = even(s[-1]["t1"])
        a, b = s[5]["t0"], s[9]["t1"]
        loud[int(a * 10):int(b * 10)] += 7
        m = clip.pick(s, loud, "en", 1)[0]
        self.assertGreater(min(m["t1"], b) - max(m["t0"], a), 0.6 * (m["t1"] - m["t0"]))
        self.assertTrue(any("voice" in w for w in m["why"]), m["why"])

    def test_a_clip_has_no_long_hole_and_stays_short_enough(self):
        a = talk("Why do people climb mountains?", "Nobody can really explain it.", "My father never came back from one.")
        b = talk("So I started to walk.", "First one hour, then one day, then nine weeks.", "At the end I understood him.", "It is quiet up there.", start=a[-1]["t1"] + 40)
        s = [{**q, "words": []} for q in a + b]
        for level in (-24.0, -70.0):  # music in between, then silence in between
            loud = even(s[-1]["t1"])
            loud[int(a[-1]["t1"] * 10) + 1:int(b[0]["t0"] * 10)] = level
            for m in clip.pick(s, loud, "en", 5):
                self.assertTrue(m["t1"] < b[0]["t0"] or m["t0"] > a[-1]["t1"] or level < -60, (level, m))
                self.assertLessEqual(sum(y - x for x, y in clip.keep(m["t0"], m["t1"], [(q["t0"], q["t1"]) for q in s], loud, 30)), 59)

    def test_a_line_that_is_said_twice_gives_one_clip(self):
        one = ["Why does nobody talk about the first year?", "It costs more than you think.", "I paid 900 dollars for a door.", "It was the wrong door and it did not fit."]
        s = [{**q, "words": []} for q in talk(*one, *self.DULL * 2, *one, *self.DULL)]
        hooks = [m["hook"] for m in clip.pick(s, even(s[-1]["t1"]), "en", 6)]
        self.assertEqual(len(hooks), len(set(hooks)), hooks)

    def test_without_speech_sound_and_movement_decide(self):
        loud = even(120.0)
        loud[600:760] += 12
        m = clip.action(loud, 120.0, 2)
        self.assertTrue(m and m[0]["t0"] < 62 and m[0]["t1"] > 70, m)
        self.assertEqual(m[0]["hook"], "")
        self.assertEqual([(q["t0"], q["t1"]) for q in clip.action(even(6.0), 6.0, 2)], [(0.0, 6.0)], "a very short film is one clip")
        self.assertEqual(clip.action(even(4.0), 4.0, 2), [], "too short for a clip")


class Scenes(unittest.TestCase):
    """A film in which nobody says much: picture and sound decide, and a clip is made of whole scenes."""
    SEEN = [(0.0, 2, 0), (6.0, 60, 58), *((t, 60, 40) for t in (14.0, 22.5, 31.0, 40.2, 48.0, 55.5, 61.0, 64.5, 68.0, 71.5, 75.0, 79.0, 88.0, 97.0, 104.0)), (110.0, 3, 57), (112.0, 30, 27), (116.0, 28, 9)]

    def test_a_moment_begins_and_ends_with_a_scene(self):
        loud, cuts = even(120.0), [t for t, _, _ in self.SEEN]
        loud[610:790] += 12
        m = clip.action(loud, 120.0, 3, self.SEEN)
        self.assertEqual(len(m), 3)
        for q in m:
            for t in (q["t0"], q["t1"]):
                self.assertIn(t, cuts, q)
        self.assertTrue(m[0]["t0"] <= 64.5 and m[0]["t1"] >= 75, m[0])
        self.assertIn("it is made of whole scenes", m[0]["why"])

    def test_the_black_beginning_and_the_names_at_the_end_are_left_out(self):
        loud = even(120.0)
        loud[:60] += 20
        loud[1100:] += 20
        m = clip.action(loud, 120.0, 5, self.SEEN)
        self.assertTrue(m)
        self.assertFalse([q for q in m if q["t0"] < 6.0 or q["t1"] > 110.0], m)

    def test_without_sound_the_picture_decides(self):
        m = clip.action(np.full(1202, -60.0), 120.0, 2, [(2.0 * i, 80, 45 if 40 <= 2 * i <= 62 else 3) for i in range(60)])
        self.assertTrue(36 <= m[0]["t0"] and m[0]["t1"] <= 68, m)
        self.assertIn("much happens in the picture", m[0]["why"])

    def test_nobody_is_cut_off_in_the_middle_of_a_sentence(self):
        said = [(3.0, 12.0), (13.0, 24.5), (26.0, 39.0), (40.5, 52.0), (53.0, 61.0), (62.5, 75.0)]
        loud = even(90.0)
        loud[270:480] += 10
        for q in clip.action(loud, 90.0, 3, (), said):
            for t in (q["t0"], q["t1"]):
                self.assertFalse([s for s in said if s[0] + 0.1 < t < s[1] - 0.1], (t, q))

    def test_when_nothing_stands_out_it_gives_the_beginning(self):
        m = clip.action(even(120.0), 120.0, 3, [(5.0 * i, 90, 2) for i in range(24)])
        self.assertEqual((len(m), m[0]["t0"]), (1, 0.0))
        self.assertGreaterEqual(m[0]["t1"], 12)

    def film(self, d: Path, *keys: str) -> Path:
        """Five pictures without anything in common, nine seconds each, with a quiet hum."""
        src = ["testsrc2=s=640x360:r=25:d=9", "smptebars=s=640x360:r=25:d=9", "mandelbrot=s=640x360:r=25:end_scale=0.1,trim=duration=9", "testsrc=s=640x360:r=25:d=9", "color=c=0x336699:s=640x360:r=25:d=9"]
        chain = ";".join(f"{s},setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{i}]" for i, s in enumerate(src)) + ";" + "".join(f"[v{i}]" for i in range(5)) + "concat=n=5:v=1:a=0[v];sine=f=180:d=45,volume=0.05[a]"
        p = d / "scenes.mp4"
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-filter_complex", chain, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", *keys, "-c:a", "aac", str(p)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        return p

    def test_a_handful_of_odd_words_is_no_speech(self):
        """Growls and music sound like a voice to the first listener, and the second one hears words that nobody said."""
        class Odd:
            def __init__(self, *a):
                pass

            def hear(self, x, t0, lang):
                return "en", [{"t0": t0 + 0.2, "t1": t0 + 0.9, "text": "Ugh."}]
        with tempfile.TemporaryDirectory(prefix="attn-scenes-") as d, mock.patch.object(clip, "voices", lambda x, models: [(2.0, 8.0), (20.0, 26.5)]), mock.patch.object(clip, "Listener", Odd), \
                mock.patch("attn.parts.lacks", lambda *n, at=None: []):
            r = clip.find({"file": str(self.film(Path(d)))}, Path(d) / "out", Path(d))
            self.assertEqual((r["sentences"], r["spoken_s"], r["lang"]), ([], 0.0, ""))
            self.assertTrue(r["moments"])
            for q in r["moments"]:
                self.assertFalse(q["tight"], "nothing is cut out of a film without words")
                for t in (q["t0"], q["t1"]):
                    self.assertLess(min(abs(t - 9.0 * k) for k in range(6)), 0.05, q)

    def test_no_passage_is_listened_to_twice(self):
        """The longest one also tells the language. What was heard there counts, instead of being thrown away and heard again."""
        asked = []

        class Ear:
            def __init__(self, *a):
                pass

            def hear(self, x, t0, lang):
                asked.append((round(t0), lang))
                return "en", [{"t0": t0 + 0.2, "t1": t0 + len(x) / clip.HZ - 0.4, "text": f"This is what was said at second {round(t0)} of the recording, and it is long enough to count."}]
        with tempfile.TemporaryDirectory(prefix="attn-scenes-") as d, mock.patch.object(clip, "voices", lambda x, models: [(1.0, 9.0), (12.0, 39.0)]), \
                mock.patch.object(clip, "Listener", Ear), mock.patch("attn.parts.lacks", lambda *n, at=None: []):
            f = self.film(Path(d))
            r = clip.find({"file": str(f)}, Path(d) / "out", Path(d))
            self.assertEqual(asked, [(12, ""), (1, "en")])
            self.assertEqual([q["text"].split(" of ")[0][-2:].strip() for q in r["sentences"]], ["1", "12"], "in the order of the recording")
            asked.clear()
            clip.find({"file": str(f), "lang": "en"}, Path(d) / "out", Path(d))
            self.assertEqual(asked, [(1, "en"), (12, "en")], "a language that a person named is not questioned")

    def test_the_model_that_listens_is_in_memory_once(self):
        """It takes about two gigabytes. One for finding the language and one for every language would not fit beside anything else."""
        made, options = [], []

        class Stream:
            def set_option(self, k, v):
                options.append((k, v))

            def accept_waveform(self, *a):
                pass

        class Model:
            create_stream = lambda self: Stream()
            decode_stream = lambda self, s: setattr(s, "result", mock.Mock(lang="ko", segment_timestamps=[0.1], segment_durations=[1.0], segment_texts=["네"], text="네"))
        with mock.patch("sherpa_onnx.OfflineRecognizer.from_whisper", lambda **k: made.append(k) or Model()):
            ear, x = clip.Listener(Path("/nowhere")), np.zeros(clip.HZ * 2, np.int16)
            for la in ("", "ko", "en", "ko"):
                self.assertEqual(ear.hear(x, 5.0, la), ("ko", [{"t0": 5.1, "t1": 6.1, "text": "네"}]))
            other = listen.Ear(Path("/nowhere"))
            for la in ("ko", "vi"):
                self.assertEqual(other.hear(np.zeros(clip.HZ, np.float32), la), "네")
        self.assertEqual(len(made), 2, "one for each of the two listeners")
        self.assertEqual([v for k, v in options if k == "language"], ["", "ko", "en", "ko", "ko", "vi"])

    def test_the_edge_is_the_cut_itself_even_between_two_key_pictures(self):
        with tempfile.TemporaryDirectory(prefix="attn-scenes-") as d, mock.patch.object(clip, "voices", lambda x, models: []):
            r = clip.find({"file": str(self.film(Path(d), "-g", "50", "-keyint_min", "50", "-sc_threshold", "0"))}, Path(d) / "out", Path(d))
            self.assertTrue(r["moments"])
            for q in r["moments"]:
                a, b = (min((9.0 * k for k in range(6)), key=lambda c: abs(c - t)) for t in (q["t0"], q["t1"]))
                self.assertTrue(0 <= q["t0"] - a < 0.05 and 0 <= b - q["t1"] < 0.09, q)


class Look(unittest.TestCase):
    """What is written into the picture."""

    def plan(self, lines, lang="en"):
        words, sent = [], []
        for text, t0, t1 in lines:
            w = text.split()
            sent.append([len(words), len(words) + len(w)])
            words += [{"text": x, "t0": t0 + (t1 - t0) * i / len(w), "t1": t0 + (t1 - t0) * (i + 1) / len(w)} for i, x in enumerate(w)]
        return {"lang": lang, "fps": 30, "pieces": [[0, lines[-1][2] + 1]], "words": words, "sentences": sent}

    def test_a_very_short_line_joins_its_neighbour_but_not_across_a_pause(self):
        caps, _ = clip.captions(self.plan([("Go.", 1.0, 1.2), ("Now it starts.", 1.25, 2.4), ("Yes.", 6.0, 6.25), ("We wait here.", 9.0, 10.0)]))
        said = [" ".join(w["text"] for w in c["words"]) for c in caps]
        self.assertEqual(said, ["Go. Now it starts.", "Yes.", "We wait here."])
        self.assertTrue(all(c["t1"] - c["t0"] >= 0.45 for c in caps), caps)

    def test_strong_language_is_not_written_out(self):
        for lang, raw, shown in (("en", "Fuck! What the fucking door", "F***! What the f*** door"), ("en", "Scunthorpe has a classic assembly", "Scunthorpe has a classic assembly"), ("ko", "야 씨발 뭐야", "야 씨* 뭐야")):
            self.assertEqual(clip.clean(raw, lang), shown)
        s = [{**q, "words": []} for q in talk("Fuck this door.", "What would you do with one free day a week?", "Most people sleep.", "I built a boat in my garden with forty old pallets.", "It took two winters and it floats.")]
        m = clip.pick(s, even(s[-1]["t1"]), "en", 1)[0]
        self.assertEqual(m["hook"], "What would you do with one free day a week?")

    def test_the_cover_line_is_short(self):
        self.assertEqual(clip.short("Why don't you just admit that you're freaked out by my robot hand?", "en"), "Why don't you just admit that you're…")
        self.assertEqual(clip.short("You ready?", "en"), "You ready?")


class Cut(unittest.TestCase):
    def test_only_real_silence_is_cut_out(self):
        loud = np.full(200, -20.0)
        loud[50:80] = -60  # three silent seconds
        loud[120:140] = -24  # two seconds of laughter without words
        speech = [(0.0, 5.0), (8.0, 12.0), (14.0, 20.0)]
        k = clip.keep(0.0, 20.0, speech, loud, 30)
        self.assertEqual(len(k), 2)
        self.assertLess(k[0][1], 5.4)
        self.assertGreater(k[1][0], 7.6)
        self.assertAlmostEqual(k[1][1], 20.0, places=3)
        for a, b in k:  # on the frame grid, so that sound and picture have the same length to the sample
            self.assertAlmostEqual(a * 30, round(a * 30), places=6)
            self.assertAlmostEqual(b * 30, round(b * 30), places=6)
        self.assertEqual(clip.keep(0.0, 20.0, speech, loud, 30, tight=False), [(0.0, 20.0)])

    def test_words_move_with_the_cut(self):
        w = [{"text": "one", "t0": 1.0, "t1": 1.5}, {"text": "two", "t0": 8.0, "t1": 8.4}, {"text": "lost", "t0": 5.0, "t1": 5.2}]
        k = [(0.5, 2.0), (7.5, 9.0)]
        got = clip.retime(w, k)
        self.assertEqual([x["text"] for x in got], ["one", "two"])
        self.assertAlmostEqual(got[0]["t0"], 0.5)
        self.assertAlmostEqual(got[1]["t0"], 2.0)


class Aim(unittest.TestCase):
    def frames(self, *shots):
        """Grey pictures with a moving patch; each shot has its own place and its own background."""
        out, rng = [], np.random.default_rng(3)
        for n, x, base in shots:
            back = np.full((54, 96), base, np.uint8)
            for i in range(n):
                f = back.copy()
                f[18 + i % 3:40 + i % 3, x + i % 4:x + 10 + i % 4] = rng.integers(0, 255, (22, 10))
                out.append(f)
        return np.stack(out)

    def test_each_shot_looks_at_what_moves(self):
        a = clip.aim(self.frames((40, 8, 30), (50, 74, 200)), 0.56)
        self.assertEqual([q["n"] for q in a], [40, 50])
        self.assertLess(a[0]["x"], 0.3)
        self.assertGreater(a[1]["x"], 0.7)

    def test_a_still_picture_stays_in_the_middle(self):
        a = clip.aim(np.full((30, 54, 96), 90, np.uint8), 0.56)
        self.assertEqual(len(a), 1)
        self.assertAlmostEqual(a[0]["x"], 0.5, delta=0.02)


def picture(name: str) -> np.ndarray:
    """A still of the free film Spring, 320 pictures points wide, blue green red."""
    import skia
    im = skia.Image.open(str(Path(__file__).with_name("data") / name))
    return np.asarray(im.toarray(colorType=skia.kBGRA_8888_ColorType))[::2, ::2, :3]


class Faces(unittest.TestCase):
    """Whoever is in the picture stays whole."""

    def one(self, x, h=0.2, y=0.3, sure=0.9):
        """A face whose middle is at x, as the finder reports it."""
        return (sure, x - h * 0.2, y, h * 0.4, h)

    def shots(self, *kw):
        return [{"n": n, "x": x, "sure": 0.5} for n, x in kw]

    def whole(self, path, k, face, share=0.316):
        """Is this face inside the picture at frame k?"""
        at = 0
        for q in path:
            if k < at + q["n"]:
                p = (k - at) / q["n"]
                x = q["x"] + (q.get("to", q["x"]) - q["x"]) * p * p * (3 - 2 * p)
                return x - share / 2 <= face[1] and face[1] + face[3] <= x + share / 2
            at += q["n"]

    def test_a_face_is_found_where_it_is_and_none_where_there_is_none(self):
        got = faces.Faces().find(np.stack([picture("spring-face.jpg"), picture("spring-forest.jpg")]))
        self.assertEqual([len(x) for x in got], [1, 0])
        sure, x, y, w, h = got[0][0]
        self.assertGreater(sure, 0.85)
        self.assertAlmostEqual(x + w / 2, 0.48, delta=0.03)
        self.assertAlmostEqual(y + h / 2, 0.46, delta=0.06)
        self.assertTrue(0.12 < w < 0.24 and 0.35 < h < 0.7, got)

    def test_every_picture_shape_is_read(self):
        p = picture("spring-face.jpg")
        for q in (p[:, 60:240], np.pad(p, ((40, 41), (0, 7), (0, 0)))):
            self.assertEqual(len(faces.Faces().find(q[None])[0]), 1, q.shape)
        self.assertEqual(faces.Faces().find(np.zeros((0, 90, 160, 3), np.uint8)), [])

    def test_a_face_beats_what_moves(self):
        f = self.one(0.15)
        a = clip.follow(self.shots((60, 0.8), (60, 0.7)), [15, 45, 75, 105], [[f], [f], [], []], 0.316, 30)
        self.assertTrue(self.whole(a, 30, f), a)
        self.assertEqual(a[-1]["x"], 0.7)  # nobody there: what moves decides
        self.assertEqual(sum(q["n"] for q in a), 120)

    def test_two_people_who_fit_are_both_shown_and_otherwise_the_larger_one(self):
        a, b, c = self.one(0.42), self.one(0.58), self.one(0.9, h=0.3)
        for k in (a, b):
            self.assertTrue(self.whole(clip.follow(self.shots((60, 0.2)), [15, 45], [[a, b], [a, b]], 0.316, 30), 30, k))
        p = clip.follow(self.shots((60, 0.2)), [15, 45], [[a, c], [a, c]], 0.316, 30)
        self.assertTrue(self.whole(p, 30, c))

    def test_somebody_who_walks_is_followed_without_a_jump(self):
        walk = [self.one(0.2 + 0.06 * i) for i in range(11)]
        seen = [15 + 30 * i for i in range(11)]
        p = clip.follow(self.shots((330, 0.5)), seen, [[f] for f in walk], 0.316, 30)
        for k, f in zip(seen, walk):
            self.assertTrue(self.whole(p, k, f), (k, f, p))
        for q, r in zip(p, p[1:]):
            self.assertAlmostEqual(q.get("to", q["x"]), r["x"], places=6)
        self.assertEqual(sum(q["n"] for q in p), 330)

    def test_somebody_who_stands_still_is_not_followed(self):
        r = np.random.default_rng(5)
        f = [[self.one(0.4 + 0.02 * r.standard_normal())] for _ in range(20)]
        p = clip.follow(self.shots((600, 0.5)), [15 + 30 * i for i in range(20)], f, 0.316, 30)
        self.assertEqual(len(p), 1)
        self.assertNotIn("to", p[0])
        self.assertAlmostEqual(p[0]["x"], 0.4, delta=0.03)

    def test_the_other_side_of_a_wide_talk_is_a_cut_and_not_a_race(self):
        a, b = self.one(0.12, h=0.4), self.one(0.88, h=0.4)
        seen = [15 + 30 * i for i in range(12)]
        p = clip.follow(self.shots((360, 0.5)), seen, [[a]] * 6 + [[b]] * 6, 0.316, 30)
        self.assertFalse([q for q in p if "to" in q], p)
        self.assertTrue(self.whole(p, 100, a) and self.whole(p, 300, b), p)

    def test_the_picture_for_the_cover_has_a_face_before_sharp_ground(self):
        face, rough = picture("spring-face.jpg"), np.random.default_rng(2).integers(40, 200, (134, 320, 3)).astype(np.uint8)
        pics = np.stack([rough, picture("spring-forest.jpg"), face, rough])
        self.assertEqual(clip.striking(pics, faces.Faces().find(pics), [0.5] * 4, 0.24), 2)
        self.assertEqual(clip.striking(np.stack([np.zeros_like(rough), rough, np.zeros_like(rough)]), [[], [], []], [0.5] * 3, 0.24), 1)

    def test_a_sharp_face_beats_a_blurred_one(self):
        import skia
        sharp = picture("spring-face.jpg")
        soft = skia.Surface(320, 134)
        soft.getCanvas().drawImage(skia.Image.fromarray(np.dstack([sharp, np.full(sharp.shape[:2], 255, np.uint8)]).copy(), skia.kBGRA_8888_ColorType), 0, 0, skia.SamplingOptions(), skia.Paint(ImageFilter=skia.ImageFilters.Blur(5, 0)))
        soft = np.asarray(soft.makeImageSnapshot().toarray(colorType=skia.kBGRA_8888_ColorType))[..., :3].copy()
        ground = np.random.default_rng(4).integers(60, 160, (134, 70, 3))
        soft[:, 60:115] = soft[:, 190:245] = ground[:, :55]  # rough ground beside it must not make up for the blur
        pics = np.stack([soft, sharp])
        found = faces.Faces().find(pics)
        self.assertEqual([len(f) for f in found], [1, 1])
        self.assertEqual(clip.striking(pics, found, [0.48] * 2, 0.6), 1)

    def test_many_cuts_are_no_trouble_for_the_renderer(self):
        path = [{"n": 3, "x": 0.3 + 0.4 * (i % 2), **({"to": 0.5} if i % 5 == 0 else {})} for i in range(240)]
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "gradients=s=320x180:r=30:d=24:c0=black:c1=white:x0=0:y0=0:x1=319:y1=0:speed=0.00001", "-vf",
                            f"crop=100:180:'{clip.where(path, lambda x: round(x * 320 - 50))}':0,scale=1:1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        g = np.frombuffer(r.stdout, np.uint8).astype(int)
        self.assertEqual(len(g), 720)
        self.assertGreater(g[16] - g[13], 40)  # the fifth cut looks to the left, the sixth to the right

    def test_many_pieces_and_many_stills_are_no_trouble_either(self):
        with tempfile.TemporaryDirectory(prefix="attn-many-") as t:
            f = Path(t) / "many.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=26", "-c:v", "libx264", "-preset", "ultrafast", str(f)], check=True)
            plan = {"file": str(f), "fps": 30, "pieces": [[i * 0.2, i * 0.2 + 0.1] for i in range(125)]}
            self.assertEqual(len(clip._pictures(plan, (32, 18))), 375)
            some = clip._pictures(plan, (32, 18), list(range(0, 375, 2)))
            self.assertEqual(some.shape, (188, 18, 32, 3))


class Film(unittest.TestCase):
    """A made recording: a flash and a beep at the same moment every two seconds, silence between."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(prefix="attn-clip-")
        cls.d = Path(cls.dir.name)
        cls.src = cls.d / "in.mp4"
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=24,drawbox=t=fill:c=black:enable='gte(mod(t,2),0.2)',drawbox=t=fill:c=white:enable='lt(mod(t,2),0.2)'",
                            "-f", "lavfi", "-i", "aevalsrc='0.5*sin(2*PI*880*t)*lt(mod(t,2),0.2)+0.02*sin(2*PI*200*t)*lt(mod(t,2),0.9)':s=48000:d=24", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(cls.src)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-500:]

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def plan(self, **kw):
        words = [{"text": w, "t0": 2 * i + 0.05, "t1": 2 * i + 0.85} for i, w in enumerate("Every flash and beep must stay together after the cut.".split())]
        return {"schema": "attn.clip.v1", "lang": "en", "file": str(self.src), "fps": 30, "pieces": [[2 * i / 1, 2 * i + 1.0] for i in range(12)], "frame": "square", "words": words, "sentences": [[0, 10]],
                "hook": "Flash and beep", "cover": "Flash and beep", **kw}

    def test_picture_and_sound_stay_together_and_the_file_is_fit_to_post(self):
        out = self.d / "square"
        rec = clip.render(self.plan(), out, workers=4)
        self.assertAlmostEqual(rec["duration"], 12.0, delta=0.05)
        g = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(out / "video.mp4"), "-vf", "crop=200:200:440:700,scale=1:1,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        light = np.frombuffer(g, np.uint8).astype(float)
        s = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(out / "video.mp4"), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True).stdout, np.float32)
        beep = np.array([np.sqrt((s[i:i + 480] ** 2).mean()) for i in range(0, len(s) - 480, 480)])
        flash = [i / 30 for i in range(1, len(light)) if light[i] > 200 >= light[i - 1]]
        sound = [i / 100 for i in range(1, len(beep)) if beep[i] > 0.12 >= beep[i - 1]]
        self.assertGreaterEqual(len(flash), 10)
        for a in flash:
            self.assertLess(min(abs(a - b) for b in sound), 0.045, f"flash at {a:.2f}, beeps {sound}")
        q = clip.inspect(out)
        self.assertEqual([x for x in q["findings"] if x["level"] == "critical"], [])
        self.assertEqual((q["container"]["video"], q["container"]["audio"]), ("h264", "aac"))
        self.assertIn("Every flash", (out / "subtitles.srt").read_text("utf-8"))
        self.assertTrue((out / "cover.jpg").stat().st_size > 5000)

    def test_speech_without_the_part_that_listens_is_said_and_everything_else_goes_on(self):
        models = Path(os.environ.get("ATTN_MODELS") or Path(__file__).resolve().parents[1] / "models")
        few = self.d / "few"
        few.mkdir()
        (few / "silero").symlink_to(models / "silero")
        with mock.patch.object(clip, "voices", return_value=[(1.0, 6.0), (7.0, 15.0)]):
            self.assertEqual(clip.find({"file": str(self.src)}, self.d / "deaf", few), {"needs": "listen"})
        self.assertFalse((self.d / "deaf" / "heard.json").exists())
        self.assertFalse((self.d / "deaf" / "sound.s16").exists())
        r = clip.find({"file": str(self.src)}, self.d / "mute", few)
        self.assertEqual((r["spoken_s"], bool(r["moments"])), (0.0, True))

    def test_every_frame_shape_and_every_script(self):
        text = {"ko": "이 순간 을 놓치지 마세요.", "vi": "Đừng bỏ lỡ khoảnh khắc này nhé.", "ja": "この 瞬間を 見逃さないで ください。", "hi": "यह पल बिल्कुल मत चूकिए।"}
        for (lang, say), frame in zip(text.items(), ("fill", "whole", "square", "fill")):
            w = [{"text": x, "t0": 0.1 + 0.8 * i, "t1": 0.8 + 0.8 * i} for i, x in enumerate(say.split())]
            out = self.d / lang
            rec = clip.render(self.plan(lang=lang, frame=frame, pieces=[[0.0, 9.0]], words=w, sentences=[[0, len(w)]], hook=" ".join(say.split()[:4]), cover=" ".join(say.split()[:2])), out, workers=4)
            self.assertEqual([x for x in clip.inspect(out)["findings"] if x["level"] == "critical"], [], (lang, frame))
            self.assertEqual(rec["size"], [1080, 1920])

    def test_the_title_is_there_as_long_as_it_should_be(self):
        """It is read once and laid over every picture. Above a square picture it stays to the end, on a full one it leaves after three seconds."""
        def white(out: Path, t: float, b: list) -> float:
            """How much of the title's place is as white as its letters."""
            x, y, w, h = (round(v) for v in b)
            r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(out / "video.mp4"), "-frames:v", "1", "-vf", f"crop={w}:{h}:{x}:{y},format=gray", "-f", "rawvideo", "-"], capture_output=True)
            g = np.frombuffer(r.stdout, np.uint8)
            self.assertEqual(g.size, w * h, r.stderr[-300:])
            return float((g > 225).mean())
        for frame, late in (("square", True), ("fill", False)):
            out = self.d / f"title {frame}"
            rec = clip.render(self.plan(frame=frame, pieces=[[0.3, 1.9], [2.3, 3.9], [4.3, 5.9]], words=[], sentences=[]), out, workers=4)
            b = next(q["box"] for q in rec["boxes"] if q["role"] == "headline")
            first, last = white(out, 0.5, b), white(out, rec["duration"] - 0.15, b)
            self.assertGreater(first, 0.08, frame)
            self.assertEqual(abs(last - first) < 0.03, late, (frame, first, last))

    def test_a_scene_without_any_words_is_fit_to_post(self):
        out = self.d / "mute"
        clip.render(self.plan(words=[], sentences=[], hook="", cover="", frame="fill", pieces=[[0.0, 9.0]]), out, workers=4)
        self.assertEqual([x for x in clip.inspect(out)["findings"] if x["level"] == "critical" or x["code"].split(".")[0] in ("cover", "text", "sound")], [])

    def test_the_cover_shows_the_face_and_its_title_leaves_it_free(self):
        here, film = Path(__file__).with_name("data"), self.d / "girl.mp4"
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-t", "4", "-i", str(here / "spring-forest.jpg"), "-loop", "1", "-t", "4", "-i", str(here / "spring-face.jpg"), "-filter_complex",
                            "[0:v]scale=1600:670,setsar=1,fps=30[a];[1:v]scale=1600:670,setsar=1,fps=30,pad=1600:670[b];[a][b]concat=n=2:v=1[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", str(film)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        for name, line in (("short", "Spring"), ("tall", "She hears it before she sees it and then runs away")):
            out = self.d / name
            rec = clip.render(self.plan(file=str(film), frame="fill", pieces=[[0.0, 8.0]], words=[], sentences=[], hook="", cover=line), out, workers=4)
            import skia
            a = np.asarray(skia.Image.open(str(out / "cover.jpg")).toarray(colorType=skia.kBGRA_8888_ColorType))[::4, ::4, :3]
            got = faces.Faces().find(a[None])[0]
            self.assertEqual(len(got), 1, name)
            self.assertAlmostEqual(got[0][1] + got[0][3] / 2, 0.5, delta=0.08)
            _, _, y, _, h = faces.Faces().find(picture("spring-face.jpg")[None])[0][0]  # the cover shows the film from top to bottom
            for b in rec["cover_layout"]["boxes"]:
                _, by, _, bh = b["box"]
                self.assertTrue(by + bh <= (y + 0.3 * h) * 1920 or by >= (y + 0.9 * h) * 1920, (name, b["box"], y, h))  # eyes and mouth stay visible
            film_ = picture("spring-face.jpg")[int((y + 0.4 * h) * 134):int((y + 0.9 * h) * 134), 134:174]
            self.assertGreater(a[int((y + 0.4 * h) * 480):int((y + 0.9 * h) * 480), 70:200].mean(), 1.05 * film_.mean(), name)  # a night scene is lifted a little; the shadow behind the words ends before the face
            self.assertTrue(all(q["x"] < 0.6 for q in rec["shots"][-1:]), rec["shots"])

    def test_a_long_hook_is_still_large_enough(self):
        out = self.d / "long"
        clip.render(self.plan(hook="Why don't you just admit that you're freaked out by my robot…", pieces=[[0.0, 9.0]]), out, workers=4)
        self.assertEqual([x for x in clip.inspect(out)["findings"] if x["code"].startswith("text.") and x["code"] != "text.fast"], [])

    def test_a_phone_film_that_lies_on_its_side_is_turned(self):
        side = self.d / "side.mp4"
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-display_rotation", "90", "-i", str(self.src), "-t", "10", "-c", "copy", str(side)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        p = clip.probe(side)
        self.assertEqual((p["w"], p["h"]), (720, 1280))

    def test_what_is_no_film_is_refused_in_plain_words(self):
        for name, data in (("a.mp4", b"not a film at all" * 100), ("b.txt", b"hello")):
            (self.d / name).write_bytes(data)
            with self.assertRaises(clip.Unreadable) as e:
                clip.probe(self.d / name)
            self.assertIn("cannot be read", str(e.exception))
        mute = self.d / "mute.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(self.src), "-t", "10", "-an", "-c", "copy", str(mute)], check=True)
        self.assertFalse(clip.probe(mute)["sound"])
        rec = clip.render(self.plan(file=str(mute), pieces=[[0.0, 9.0]], words=[], sentences=[]), self.d / "mute", workers=2)
        self.assertEqual([x for x in clip.inspect(self.d / "mute")["findings"] if x["level"] == "critical"], [])
        self.assertAlmostEqual(rec["duration"], 9.0, delta=0.05)


if __name__ == "__main__":
    unittest.main()
