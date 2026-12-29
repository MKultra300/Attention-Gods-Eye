"""What is going viral, what may be used of it, and how fast it becomes a clip."""
from __future__ import annotations

import email.message
import io
import json
import re
import shutil
import tempfile
import unittest
import urllib.error
import urllib.parse as up
from pathlib import Path

from attn.data.fetch import Fetcher
from attn.kernel.clock import DAY, HOUR
from attn.kernel.errors import NotFound, Permanent, StaleLease, Transient
from attn.viral import licence, lists

DATA = Path(__file__).parent / "data" / "viral"
NOW = 1798250400000  # 26 December 2026, 02:00 UTC
file = lambda n: (DATA / f"{n}.json").read_bytes()


class Web:
    """Recorded answers by a word in the address. What was asked is written down."""

    def __init__(self, *rules) -> None:
        self.rules, self.asked = rules, []

    def __call__(self, url: str, headers: dict | None = None, cap: int = 0) -> bytes | None:
        self.asked.append(url)
        for word, answer in self.rules:
            if re.search(word, url):
                if isinstance(answer, Exception):
                    raise answer
                return answer(url) if callable(answer) else answer
        return None


class Licences(unittest.TestCase):
    def test_what_may_be_cut(self):
        for code, name, want, same in (("pd", "Public domain", "Public domain", False), ("cc0", "CC0", "CC0 1.0", False), ("cc-by-4.0", "CC BY 4.0", "CC BY 4.0", False), ("cc-by-3.0-de", "", "CC BY 3.0 DE", False),
                                       ("cc-by-sa-3.0", "CC BY-SA 3.0", "CC BY-SA 3.0", True), ("cc-by-sa-4.0,3.0,2.5,2.0,1.0", "", "CC BY-SA 4.0", True), ("", "CC BY 2.0", "CC BY 2.0", False), ("", "CC BY-SA 4.0", "CC BY-SA 4.0", True)):
            r = licence.read(code, name)
            self.assertEqual((r["name"], r["same"]), (want, same), code or name)
        self.assertEqual(licence.read("cc-by-3.0-de")["url"], "https://creativecommons.org/licenses/by/3.0/de/")
        self.assertEqual(licence.read("cc-by-sa-4.0")["url"], "https://creativecommons.org/licenses/by-sa/4.0/")
        self.assertEqual(licence.read("cc0")["url"], "https://creativecommons.org/publicdomain/zero/1.0/")
        self.assertEqual(licence.read("pd")["url"], "https://creativecommons.org/publicdomain/mark/1.0/")

    def test_licences_that_forbid_it_are_refused(self):
        for code, name in (("cc-by-nc-4.0", ""), ("cc-by-nd-4.0", ""), ("cc-by-nc-sa-3.0", "CC BY-NC-SA 3.0"), ("", "CC BY-NC-ND 2.0"), ("gfdl", "GFDL"), ("", ""), ("", "Fair use"), ("cc-by", "CC BY"), ("fal", "Free Art License"), ("cc-by-sa-9.9", "")):
            self.assertIsNone(licence.read(code, name), code or name)

    def test_the_maker_is_named_the_way_the_licence_wants(self):
        by = licence.read("cc-by-4.0")
        self.assertEqual(licence.credit("Andrei Savitsky", by), "Andrei Savitsky, CC BY 4.0")
        self.assertEqual(licence.credit("NASA", licence.read("pd")), "NASA")
        self.assertEqual(licence.credit("", by), "Unknown maker, CC BY 4.0")
        self.assertLessEqual(len(licence.credit("A very long name " * 20, by)), 80)
        self.assertTrue(licence.credit("A very long name " * 20, by).endswith("…, CC BY 4.0"), "the licence is never cut off")

    def test_what_is_not_fit_to_show(self):
        for t in ("Male masturbation.webm", "Ejaculation demonstration", "Human vulva 02", "Free porn", "Sex position video", "Nude beach walk", "성인물 모음", "Phim khiêu dâm", "ポルノ", "अश्लील वीडियो"):
            self.assertFalse(licence.decent(t), t)
        self.assertFalse(licence.decent("Clip 12", ["Videos of penises"]), "the categories count as well")
        for t in ("Cockpit view of a landing in Sussex", "Analog clock", "Same-sex marriage debate in parliament", "Plasma globe 23s", "Titanic leaves the harbour"):
            self.assertTrue(licence.decent(t), t)


class Lists(unittest.TestCase):
    def test_dailymotion_counts_by_itself(self):
        web = Web(("languages=ko", file("dailymotion_ko")), ("languages=ja", file("dailymotion_ja")), ("sort=trending", file("dailymotion_all")))
        out = lists.dailymotion(web, NOW, ["ko", "ja"], full=False)
        a = next(x for x in out["clips"] if x["id"] == "xc8baai")
        self.assertEqual((a["platform"], a["creator"], a["lang"], a["seconds"], a["published_at"]), ("dailymotion", "YTN news", "ko", 21, 1798244448000))
        self.assertEqual(a["numbers"], {"hour": 1142, "day": 2586, "week": 2586, "month": 2586, "total": a["numbers"]["total"]})
        self.assertEqual((a["reuse"], a["url"]), ("theirs", "https://www.dailymotion.com/video/xc8baai"))
        self.assertEqual(len({x["id"] for x in out["clips"]}), len(out["clips"]), "one clip is one line, however many lists name it")
        self.assertEqual((out["expected"], out["got"]), (3, 3))
        q = [up.parse_qs(up.urlsplit(u).query) for u in web.asked]
        self.assertEqual({x["created_after"][0] for x in q if "languages" in x}, {str((NOW - 2 * DAY) // 1000)})
        self.assertTrue(all("explicit" in x["fields"][0] and int(x["limit"][0]) <= 100 for x in q))

    def test_the_month_is_asked_for_only_now_and_then(self):
        web = Web(("", file("dailymotion_ko")))
        self.assertEqual(lists.dailymotion(web, NOW, ["ko", "ja"], full=True)["expected"], 5)

    def test_one_language_that_fails_does_not_lose_the_others(self):
        web = Web(("languages=ko", file("dailymotion_ko")), ("languages=ja", Transient("api.dailymotion.com answered 503.")), ("sort=trending", b'{"error": {"message": "no"}}'))
        out = lists.dailymotion(web, NOW, ["ko", "ja"], full=False)
        self.assertEqual((out["expected"], out["got"], len(out["clips"])), (3, 1, 7))
        self.assertIn("503", out["note"])
        self.assertIn("refused", out["note"], "two reasons are two reasons: neither hides the other")
        with self.assertRaises(Transient):
            lists.dailymotion(Web(("", Transient("api.dailymotion.com did not answer."))), NOW, ["ko"], full=False)

    def test_commons_names_licence_maker_and_the_best_file(self):
        web = Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", file("commons_info")))
        out = lists.commons(web, NOW, {})
        by = {x["title"]: x for x in out["clips"]}
        a = by["Деления инфузорий Colpidium"]
        self.assertEqual((a["licence"]["name"], a["creator"], a["reuse"], a["seconds"] > 149), ("CC BY-SA 4.0", "Andrei Savitsky", "free", True))
        self.assertTrue(a["licence"]["same"])
        self.assertEqual(a["url"], "https://commons.wikimedia.org/wiki/File:" + up.quote("Деления_инфузорий_Colpidium.webm"))
        self.assertTrue(a["file"]["at"].startswith("https://upload.wikimedia.org/"), a["file"])
        self.assertEqual((a["file"]["ext"], a["file"]["sha1"] != ""), (".webm", True))
        self.assertGreater(a["numbers"]["day"], 0)
        self.assertEqual(a["of"], NOW // DAY * DAY - 2 * DAY, "the day the numbers belong to")
        self.assertNotIn("Cory Booker's 25-hour speech", by, "nobody cuts a recording of 25 hours on the way")
        self.assertFalse([x for x in out["clips"] if "Michael_Jackson" in x["id"]], "files outside Commons are not free")
        self.assertFalse(any("Michael_Jackson" in u for u in web.asked))
        self.assertTrue(all(len(u) < 7500 for u in web.asked))
        self.assertIn(NOW // DAY * DAY - 2 * DAY, out["days"])

    def test_commons_shows_what_is_wanted_more_than_usual(self):
        names = ["Fireworks_in_summer.webm", "ISS_Assembly.webm"]
        day = NOW // DAY * DAY - 2 * DAY
        have = {day - k * DAY: {n: v for n, v in zip(names, (4000, 300))} for k in range(1, 8)}
        web = Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", file("commons_info")))
        out = {x["id"]: x for x in lists.commons(web, NOW, have)["clips"]}
        self.assertEqual(out["Fireworks_in_summer.webm"]["numbers"]["usual"], 4000)
        self.assertEqual(out["ISS_Assembly.webm"]["numbers"]["usual"], 300)
        self.assertEqual(sum("mediarequests" in u for u in web.asked), 2, "days that are known are not asked for again, a day that is not out yet is")

    def test_what_was_not_counted_is_not_zero(self):
        """Wikimedia names the thousand most opened files of a day. A film that is missing there was opened less often than the last one, and that is all we know."""
        day = NOW // DAY * DAY - 2 * DAY
        web = lambda: Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", file("commons_info")))
        have = {day - k * DAY: {"Something_else.webm": 90_000, "The_last_one.webm": 2000 + k} for k in range(1, 8)}
        n = next(x for x in lists.commons(web(), NOW, have)["clips"] if x["id"] == "Fireworks_in_summer.webm")["numbers"]
        self.assertEqual((n["usual"], n["least"]), (2004, True))
        have = {d: {**v, "Fireworks_in_summer.webm": 5000} for d, v in have.items()}
        n = next(x for x in lists.commons(web(), NOW, have)["clips"] if x["id"] == "Fireworks_in_summer.webm")["numbers"]
        self.assertEqual((n["usual"], n["least"]), (5000, False))

    def test_commons_names_what_a_person_has_to_look_at(self):
        d = json.loads(file("commons_info"))
        for word, tag in (("Plasma", "Videos featuring unidentified music"), ("Fireworks", "License review needed (video)")):
            m = next(x for x in d["query"]["pages"] if word in x["title"])["videoinfo"][0]["extmetadata"]
            m["Categories"]["value"] += "|" + tag
        web = Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", json.dumps(d).encode()))
        by = {x["title"]: x for x in lists.commons(web, NOW, {})["clips"]}
        for title, says in (("Plasma globe 23s", "music"), ("Fireworks in summer", "confirmed"), ("Putting Pants on Philip (1927)", "United States"), ("It's A Wonderful Life trailer (1946)", "United States")):
            self.assertEqual(by[title]["reuse"], "check", title)
            self.assertIn(says, by[title]["note"])
        for title in ("ISS Assembly", "Double pendulum simultaneous realisations", "Деления инфузорий Colpidium"):
            self.assertEqual((by[title]["reuse"], by[title]["note"]), ("free", ""), title)

    def test_commons_says_in_english_what_a_film_is_about(self):
        by = {x["title"]: x for x in lists.commons(Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", file("commons_info"))), NOW, {})["clips"]}
        self.assertEqual(by["ISS Assembly"]["category"], "space")
        self.assertEqual(next(x for t, x in by.items() if t.startswith("President Obama"))["category"], "harm")
        for groups in (["Videos of 2022 from Moscow", "Russo-Ukrainian War on 2022-02-24"], ["Videos of Raduga Kh-101", "Videos of air-to-ground missile launches"], ["2020 Nashville bombing"], ["Remembrance events for Jacky"], ["Videos of terrorist attacks"]):
            self.assertEqual(lists.about_what("Видео", groups), "harm", groups)
        self.assertEqual(lists.about_what("Metronome", ["Metronomes", "Videos of 2012"]), "other")

    def test_small_pictures_of_commons_come_from_one_place(self):
        d = json.loads(file("commons_info"))
        d["query"]["pages"][0]["videoinfo"][0]["thumburl"] = "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ad/A.ogv/330px-A.ogv.jpg?utm_source=x"
        out = lists.commons(Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", json.dumps(d).encode())), NOW, {})["clips"]
        self.assertEqual({up.urlsplit(x["thumb"]).hostname for x in out}, {"upload.wikimedia.org"})
        self.assertIn("https://upload.wikimedia.org/wikipedia/commons/thumb/a/ad/A.ogv/330px-A.ogv.jpg", [x["thumb"] for x in out])

    def test_a_wrong_language_label_is_noticed(self):
        """Many people leave the language of their channel on English. These are real titles."""
        for title, said, true in (("Ce que David Lisnard envisage pour le calendrier scolaire", "en", "fr"), ("Paiement en espèces : le montant maximum en France et en Europe en 2027", "en", "fr"), ("Taxe foncière : David Lisnard veut l'augmenter «de manière considérable»", "en", "fr"),
                                  ("Así fue el gol de la victoria en el último minuto", "en", "es"), ("Das sind die schönsten Momente aus dem Stadion", "en", "de"), ("제설차 300대 투입해도 역부족...미국서 벌어진 악몽", "en", "ko"), ("Обращение к народу", "en", "ru"),
                                  ("Arrêt maladie longue durée : finalement, vos indemnités journalières seront imposées", "en", "fr"), ("Alucinação Trailer Legendado", "en", "pt"), ("Harry Potter: A Série 1ª temporada Trailer Final Dublado", "en", "pt"), ("Elite Temporada 8 Tráiler Oficial", "en", "es"), ("Le Bureau Saison 3 Bande-annonce", "en", "fr"), ("Radomir Saičić claims decisive election victory", "en", "en"), ("Beyoncé – Déjà Vu", "en", "en"),
                                  ("Arsenal v Real Madrid | Match Highlights | UEFA Champions League", "en", "en"), ("Cats Turning Christmas Into Complete Chaos", "en", "en"), ("Prince William waves to well-wishers on Christmas Day", "en", "en"), ("La La Land in one minute", "en", "en"),
                                  ("Darren Star", "en", "en"), ("Salaar Part 1 Full Movie Scene", "hi", "hi"), ("NewJeans 'Ditto' MV", "ko", "ko")):
            self.assertEqual(lists.tongue(title, said), true, title)

    def test_a_restriction_needs_a_look(self):
        d = json.loads(file("commons_info"))
        p = next(x for x in d["query"]["pages"] if "Fireworks" in x["title"])
        p["videoinfo"][0]["extmetadata"]["Restrictions"] = {"value": "personality|trademarked"}
        q = next(x for x in d["query"]["pages"] if "Plasma" in x["title"])
        q["videoinfo"][0]["extmetadata"].update(License={"value": "cc-by-nc-4.0"}, LicenseShortName={"value": "CC BY-NC 4.0"})
        web = Web(("mediarequests", lambda u: file("commons_top") if "/12/24" in u else None), ("api.php", json.dumps(d).encode()))
        by = {x["title"]: x for x in lists.commons(web, NOW, {})["clips"]}
        self.assertEqual(by["Fireworks in summer"]["reuse"], "check")
        self.assertIn("recognised", by["Fireworks in summer"]["note"])
        self.assertNotIn("Plasma globe 23s", by)

    def test_a_busy_service_is_not_an_empty_one(self):
        with self.assertRaises(Transient) as e:
            lists.find_commons(Web(("api.php", file("commons_busy"))), "volcano")
        self.assertIn("busy", e.exception.message)

    def test_nasa_new_and_popular(self):
        web = Web(("recent.json", file("nasa_recent")), ("popular.json", file("nasa_popular")))
        out = lists.nasa(web, NOW)
        by = {x["title"]: x for x in out["clips"]}
        a = by["Space Station Astronauts Record Christmas Message – Wednesday, December 23, 2026"] if "Space Station Astronauts Record Christmas Message – Wednesday, December 23, 2026" in by else next(x for t, x in by.items() if t.startswith("Space Station Astronauts Record"))
        self.assertEqual((a["creator"], a["reuse"], a["licence"]["name"], a["published_at"]), ("NASA Johnson Space Center", "free", "Public domain", 1797984000000))
        self.assertIn("Apollo 11 moonwalk montage", by, "a file name is turned into words")
        self.assertIn("Why is Venus so Hot?", by)
        self.assertFalse(any("Lifted Out Of" in t for t in by), "pictures are left out")
        self.assertEqual(a["place"], {"new": 1})
        self.assertEqual(by["Reentry video as Orion returns from Artemis I"]["place"], {"top": 1})
        dragon = next(x for t, x in by.items() if "Dragon" in t)
        self.assertEqual(dragon["reuse"], "check", "NASA's library also holds films of others")
        self.assertIn("SpaceX", dragon["note"])

    def test_the_words_that_mean_somebody_else(self):
        for t in ("Music: “Sky” by Universal Production Music", "Credit: ESA/Webb", "Courtesy of JAXA", "© 2026 Somebody", "Footage from Shutterstock", "Credit: NASA/SpaceX", "Animation by Studio Nine"):
            self.assertTrue(lists.others(t), t)
        for t in ("A two-minute montage of the Apollo 11 moonwalk.", "Credit: NASA/Goddard", "Courtesy of NASA", "Astronauts play musical chairs", "Video features NASA astronauts Loral O’Hara and Christina Koch.", "Images from the mission show Mars."):
            self.assertFalse(lists.others(t), t)

    def test_blender_only_with_a_licence(self):
        out = lists.tube(Web(("video.blender.org", file("blender"))), NOW, "video.blender.org", "blender")
        by = {x["title"]: x for x in out["clips"]}
        self.assertEqual(len(by), 4)
        a = by["Spring - Blender Open Movie"]
        self.assertEqual((a["licence"]["name"], a["licence"]["same"], a["reuse"], a["creator"], a["numbers"]["total"]), ("CC BY", False, "free", "Blender", 8115))
        self.assertEqual(a["licence"]["url"], a["url"], "the page itself says which licence it is")
        self.assertTrue(by["SINGULARITY - Painterly Space Adventure"]["licence"]["same"])

    def test_youtube_in_its_own_order_and_words(self):
        web = Web(("/search", file("youtube_search")), ("/videos", file("youtube_videos")))
        out = lists.youtube(web, NOW, [("hour", "en"), ("day", "ko")])
        a, b = out["clips"][0], out["clips"][1]
        self.assertEqual((a["id"], a["numbers"], a["place"], a["seconds"]), ("aaaaaaaaa01", {"total": 2410332}, {"hour:en": 1, "day:ko": 1}, 19))
        self.assertEqual(b["title"], "This pass should not be possible & yet")
        self.assertEqual(len(out["clips"]), 2, "a live camera is not a clip")
        self.assertEqual((a["reuse"], b["reuse"]), ("theirs", "theirs"), "YouTube lets nobody but the maker download")
        self.assertIn("Creative Commons", b["note"])
        self.assertEqual(a["delete_by"], NOW + 29 * DAY)
        s = [dict(up.parse_qsl(up.urlsplit(u).query)) for u in web.asked if "/search" in u]
        self.assertEqual((s[0]["order"], s[0]["publishedAfter"], s[0]["regionCode"], s[0]["relevanceLanguage"], s[0]["type"], s[0]["videoDuration"]), ("viewCount", "2026-12-26T01:00:00Z", "US", "en", "video", "short"))
        self.assertEqual((s[1]["publishedAfter"], s[1]["regionCode"]), ("2026-12-25T02:00:00Z", "KR"))
        self.assertFalse(any("key=" in u for u in web.asked), "the key travels in a header, never in an address")

    def test_youtube_searches_are_shared_out_over_the_day(self):
        read, n, day, wait = {}, [0] * 7, {}, {}
        for h in range(7 * 24):
            for w in lists.turn(read, NOW + h * HOUR, ["ko", "en", "vi", "ja", "hi"]):
                k = ":".join(w)
                if k in read:
                    wait[k] = max(wait.get(k, 0), NOW + h * HOUR - read[k])
                read[k] = NOW + h * HOUR
                day[w] = day.get(w, 0) + 1
                n[h // 24] += 1
        self.assertLessEqual(max(n), 80, "the day has 100 searches, and some belong to the person")
        self.assertEqual(len(wait), 20, "every window in every language had its turn, and again")
        self.assertLessEqual(wait["hour:ko"], HOUR, "the first language of the person is read every hour")
        self.assertLessEqual(max(wait.values()), 2 * DAY, "no list is older than its lines stay")
        self.assertGreater(day[("hour", "ko")], day[("hour", "en")])

    def test_files_of_nasa_and_blender_are_looked_up_when_they_are_needed(self):
        web = Web(("collection.json", file("nasa_files")))
        f = lists.files(web, {"platform": "nasa", "id": "How Can I See the Northern Lights"})
        self.assertEqual(f[0]["at"], "https://images-assets.nasa.gov/video/How%20Can%20I%20See%20the%20Northern%20Lights/How%20Can%20I%20See%20the%20Northern%20Lights~large.mp4")
        self.assertEqual([x["at"].rsplit("~")[-1] for x in f], ["large.mp4", "medium.mp4", "orig.mp4"], "full HD first: the original can be ten times larger and shows nothing more on a phone")
        d = json.dumps({"downloadEnabled": True, "files": [{"resolution": {"id": 480}, "size": 5, "fileDownloadUrl": "https://video.blender.org/download/web-videos/x-480.mp4"}, {"resolution": {"id": 2160}, "size": 9, "fileDownloadUrl": "https://video.blender.org/download/web-videos/x-2160.mp4"},
                                                          {"resolution": {"id": 1080}, "size": 7, "fileDownloadUrl": "https://video.blender.org/download/web-videos/x-1080.mp4"}]}).encode()
        f = lists.files(Web(("api/v1/videos/x", d)), {"platform": "blender", "id": "x"})
        self.assertEqual([x["at"].rsplit("-")[-1] for x in f], ["1080.mp4", "480.mp4", "2160.mp4"], "a phone shows 1080 lines; more only when there is nothing else")
        with self.assertRaises(Exception) as e:
            lists.files(Web(("api/v1/videos/x", json.dumps({"downloadEnabled": False, "files": []}).encode())), {"platform": "blender", "id": "x"})
        self.assertIn("does not offer", e.exception.message)

    def test_a_share_button_that_adds_words(self):
        a = lists.address("Look at this! https://www.tiktok.com/@scout2015/video/6718335390845095173?_r=1 #fyp")
        self.assertEqual((a["platform"], a["id"]), ("tiktok", "6718335390845095173"))
        self.assertIsNone(lists.address("northern lights over norway"))
        self.assertIsNone(lists.address("https://a.example/1 https://b.example/2"), "two addresses are no one address")

    def test_addresses_that_people_paste_are_understood(self):
        for u, want in (("https://www.tiktok.com/@scout2015/video/6718335390845095173?is_from_webapp=1", ("tiktok", "6718335390845095173", "https://www.tiktok.com/@scout2015/video/6718335390845095173", "@scout2015")),
                        ("https://vm.tiktok.com/ZMabc123/", ("tiktok", "ZMabc123", "https://vm.tiktok.com/ZMabc123/", "")), ("https://www.instagram.com/reel/DAbc_12-x/?igsh=1", ("instagram", "DAbc_12-x", "https://www.instagram.com/reel/DAbc_12-x/", "")),
                        ("https://www.instagram.com/someone/reel/DAbc_12-x/", ("instagram", "DAbc_12-x", "https://www.instagram.com/reel/DAbc_12-x/", "@someone")), ("https://www.facebook.com/reel/1234567890", ("facebook", "1234567890", "https://www.facebook.com/reel/1234567890", "")),
                        ("https://fb.watch/abCD12/", ("facebook", "abCD12", "https://fb.watch/abCD12/", "")), ("https://www.facebook.com/watch/?v=987654321&ref=x", ("facebook", "987654321", "https://www.facebook.com/watch/?v=987654321", "")),
                        ("https://youtube.com/shorts/aqz-KE-bpKQ?feature=share", ("youtube", "aqz-KE-bpKQ", "https://www.youtube.com/shorts/aqz-KE-bpKQ", "")), ("https://youtu.be/aqz-KE-bpKQ?t=3", ("youtube", "aqz-KE-bpKQ", "https://www.youtube.com/watch?v=aqz-KE-bpKQ", "")),
                        ("m.youtube.com/watch?v=aqz-KE-bpKQ&list=1", ("youtube", "aqz-KE-bpKQ", "https://www.youtube.com/watch?v=aqz-KE-bpKQ", "")), ("https://www.dailymotion.com/video/xc8baai", ("dailymotion", "xc8baai", "https://www.dailymotion.com/video/xc8baai", ""))):
            r = lists.address(u)
            self.assertEqual((r["platform"], r["id"], r["url"], r["creator"]), want, u)
        r = lists.address("https://example.org/some/clip?id=5")
        self.assertEqual((r["platform"], r["url"]), ("web", "https://example.org/some/clip?id=5"))
        for bad in ("volcano", "javascript:alert(1)", "https://user:pw@tiktok.com/x", "ftp://example.org/x", "https://", "how to cook rice. quickly"):
            self.assertIsNone(lists.address(bad), bad)


class Answer(io.BytesIO):
    def __init__(self, data: bytes = b"", code: int = 200, **headers) -> None:
        super().__init__(data)
        self.status, self.headers = code, email.message.Message()
        for k, v in headers.items():
            self.headers[k.replace("_", "-")] = str(v)


class Reading(unittest.TestCase):
    """The door to the internet: it waits as long as it is told to, and brings large films home in pieces."""

    def setUp(self) -> None:
        self.asked, self.slept, self.answers = [], [], []
        self.net = Fetcher(sleep=self.slept.append)
        self.net._open = self.open
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def open(self, req, timeout=0):
        self.asked.append((req.full_url, dict(req.header_items())))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        if a.status >= 400 or a.status in (301, 302, 303, 307, 308):
            raise urllib.error.HTTPError(req.full_url, a.status, "", a.headers, None)
        return a

    def test_it_waits_as_long_as_the_server_says(self):
        self.answers = [Answer(code=429, Retry_After=9), Answer(code=503, Retry_After=2), Answer(b"yes")]
        self.assertEqual(self.net.get("https://a.example/x", ("a.example",), "s", patience=20), b"yes")
        self.assertEqual(self.slept, [9, 2])

    def test_it_does_not_wait_longer_than_it_may(self):
        for patience, wait in ((0, 5), (20, 60)):
            self.answers = [Answer(code=429, Retry_After=wait)]
            with self.assertRaises(Transient) as e:
                self.net.get("https://a.example/x", ("a.example",), "s", patience=patience)
            self.assertEqual((e.exception.message, self.slept), ("a.example answered 429.", []))
        self.answers = [Answer(code=429, Retry_After="Wed, 21 Oct 2026 07:28:00 GMT")]
        with self.assertRaises(Transient):
            self.net.get("https://a.example/x", ("a.example",), "s", patience=20)

    def test_a_film_comes_in_pieces_and_goes_on_where_it_stopped(self):
        film, seen = bytes(range(256)) * 9000, []
        self.answers = [Answer(film[:1_000_000], Content_Length=len(film)), Answer(film[1_000_000:], 206, Content_Range=f"bytes 1000000-{len(film) - 1}/{len(film)}", Content_Length=len(film) - 1_000_000)]
        n = self.net.save("https://a.example/f.mp4", ("a.example",), "s", self.dir / "f", cap=10 << 20, on=lambda got, of: seen.append((got, of)) or True)
        self.assertEqual((n, (self.dir / "f").read_bytes() == film), (len(film), True))
        self.assertEqual(self.asked[1][1].get("Range"), "bytes=1000000-")
        self.assertEqual(seen[-1], (len(film), len(film)))

    def test_a_server_that_cannot_go_on_begins_again(self):
        film = b"film" * 100_000
        self.answers = [Answer(film[:5000], Content_Length=len(film)), Answer(film, 200, Content_Length=len(film))]
        self.net.save("https://a.example/f.mp4", ("a.example",), "s", self.dir / "f", cap=10 << 20)
        self.assertEqual((self.dir / "f").read_bytes(), film)

    def test_a_piece_from_an_earlier_try_is_used(self):
        film = b"0123456789" * 1000
        (self.dir / "f").write_bytes(film[:4000])
        self.answers = [Answer(film[4000:], 206, Content_Range=f"bytes 4000-9999/10000", Content_Length=6000)]
        self.net.save("https://a.example/f.mp4", ("a.example",), "s", self.dir / "f", cap=1 << 20)
        self.assertEqual((self.dir / "f").read_bytes(), film)

    def test_a_film_that_never_ends_is_refused(self):
        self.answers = [Answer(b"x" * 5000, Content_Length=9_000_000)]
        with self.assertRaises(Permanent) as e:
            self.net.save("https://a.example/f.mp4", ("a.example",), "s", self.dir / "f", cap=1 << 20)
        self.assertIn("larger", e.exception.message)
        self.assertEqual(self.net_reads(), 0)
        self.answers = [Answer(b"x" * (2 << 20))]
        with self.assertRaises(Permanent):
            self.net.save("https://a.example/f.mp4", ("a.example",), "s", self.dir / "f", cap=1 << 20)
        self.assertFalse((self.dir / "f").exists(), "nothing of it stays")

    def net_reads(self) -> int:
        return (self.dir / "f").stat().st_size if (self.dir / "f").exists() else 0

    def test_it_stops_when_nobody_wants_it_any_more(self):
        self.answers = [Answer(b"x" * 3_000_000, Content_Length=3_000_000)]
        with self.assertRaises(StaleLease):
            self.net.save("https://a.example/f.mp4", ("a.example",), "s", self.dir / "f", cap=10 << 20, on=lambda got, of: False)

    def test_only_listed_hosts_and_only_https(self):
        for u in ("http://a.example/f", "https://b.example/f", "https://a.example:8443/f", "https://me@a.example/f"):
            with self.assertRaises(Permanent):
                self.net.save(u, ("a.example",), "s", self.dir / "f", cap=10)
        self.answers = [Answer(code=302, Location="https://evil.example/f")]
        with self.assertRaises(Permanent):
            self.net.save("https://a.example/f", ("a.example",), "s", self.dir / "f", cap=10)
        self.answers = [Answer(code=302, Location="/g"), Answer(b"ok", Content_Length=2)]
        self.assertEqual(self.net.save("https://a.example/f", ("a.example",), "s", self.dir / "f", cap=10), 2)
        self.answers = [Answer(code=404)]
        with self.assertRaises(NotFound):
            self.net.save("https://a.example/f", ("a.example",), "s", self.dir / "f2", cap=10)


if __name__ == "__main__":
    unittest.main()
