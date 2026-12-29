"""A film from somebody's own words: read as it was typed or pasted, spoken with its numbers, and only out with pages behind it."""
from __future__ import annotations

import unittest

from attn.story import aloud, own

TYPED = """Why a cow drinks a bathtub a day

A bathtub a day
A dairy cow drinks up to 150 litres of water a day. That is a full bathtub!
https://example.org/cows "up to 150 litres of water per day"

It goes into the milk
Milk is almost all water. So a cow that gives more milk drinks more.
Source: https://example.org/milk

So the next glass of milk
starts with a very long drink.

https://example.org/more"""

ANSWER = """Here is the film you asked for:

```
== English ==
Title: Why a cow drinks a bathtub a day
Cover: A bathtub *a day*
About: How much a dairy cow drinks, and where it goes.
Tags: cows, #water, dairy farming

# A bathtub a day
A dairy cow drinks up to 150 litres of water a day. That is a full bathtub!
Number: 150 litres = what one cow drinks a day
Source: https://example.org/cows "up to 150 litres of water per day"

# It goes into the milk
Milk is 87% water.
List: Milk = 87%; Cheese = 40%
Source: [the milk page](https://example.org/milk) "about 87 percent water"

# One long drink
So the next glass of milk starts with a very long drink.

== Korean ==
Title: 소가 하루에 욕조만큼 물을 마시는 이유
Cover: 하루에 *욕조 하나*
About: 젖소가 하루에 마시는 물과 그 물이 가는 곳.
Tags: 젖소, 물

# 하루에 욕조 하나
젖소는 하루에 물을 150리터까지 마십니다. 욕조 하나를 가득 채우는 양이에요!
Number: 150리터 = 소 한 마리가 하루에 마시는 물

# 우유로 갑니다
우유의 87%는 물입니다.
List: 우유 = 87%; 치즈 = 40%

# 아주 긴 한 모금
그러니까 우유 한 잔은 아주 긴 한 모금에서 시작됩니다.
```

Tell me if you want changes."""


class Aloud(unittest.TestCase):
    """Numbers are said the way people say them, and the listener knows what to expect."""

    def says(self, lang: str, **want: str) -> None:
        for shown, said in want.items():
            self.assertEqual(aloud.sentence(shown, lang)[0], said, shown)

    def test_english(self):
        for shown, said in {"Up to 150 litres.": "Up to one hundred fifty litres.", "It costs $5.50 a day": "It costs five dollars and fifty cents a day", "In 1969, people": "In nineteen sixty-nine, people", "since 1905": "since nineteen oh five",
                            "in 1900": "in nineteen hundred", "by 2026": "by twenty twenty-six", "about 1,500 people": "about one thousand five hundred people", "87% water": "eighty-seven percent water", "the 21st time": "the twenty-first time",
                            "10–20 km away": "ten to twenty kilometres away", "at -5 °C outside": "at minus five degrees Celsius outside", "3x faster": "three times faster", "Apollo 11 and COVID-19": "Apollo eleven and COVID-nineteen",
                            "2.5 million": "two point five million", "at 3:30 p.m.": "at three thirty p.m.", "$4 billion": "four billion dollars", "120 km/h": "one hundred twenty kilometres per hour"}.items():
            self.assertEqual(aloud.sentence(shown, "en")[0], said, shown)

    def test_korean_counts_things_in_its_own_numbers(self):
        for shown, said in {"소 3마리가": "소 세 마리가", "20살": "스무 살", "150리터까지": "백오십 리터까지", "2026년 12월 28일": "이천이십육년 십이월 이십팔일", "87%는": "팔십칠 퍼센트는", "오후 3시 30분에": "오후 세 시 삼십 분에", "35만 명": "삼십오만 명",
                            "10~20개": "열에서 스무 개", "1,500원": "천오백 원", "6월": "유월"}.items():
            self.assertEqual(aloud.sentence(shown, "ko")[0], said, shown)

    def test_vietnamese_japanese_and_hindi(self):
        for la, q in {"vi": {"Đến 1.500 lít": "Đến một nghìn năm trăm lít", "2,5 triệu": "hai phẩy năm triệu", "87% là nước": "tám mươi bảy phần trăm là nước", "năm 2026": "năm hai nghìn không trăm hai mươi sáu"},
                      "ja": {"水は150リットル": "水は百五十リットル", "2026年12月28日": "二千二十六年十二月二十八日", "87%": "八十七パーセント", "1,500人": "千五百人"},
                      "hi": {"150 लीटर": "एक सौ पचास लीटर", "87% पानी": "सत्तासी प्रतिशत पानी", "2.5 लाख": "दो दशमलव पाँच लाख"}}.items():
            for shown, said in q.items():
                self.assertEqual(aloud.sentence(shown, la)[0], said, shown)

    def test_the_listener_gets_every_way_a_number_may_be_written_down(self):
        _, forms = aloud.sentence("소 3마리가 1,500리터를", "ko")
        self.assertIn("세", forms[0])
        self.assertTrue({"1,500", "1500", "천오백"} <= set(forms[1]))
        self.assertEqual([x[0] for x in aloud.sentence("10–20 people in 1969", "en")[1]], ["10", "20", "1969"])

    def test_words_and_times_stay_together(self):
        """What is shown and what is said are cut into the same words, so that captions follow the voice."""
        for la, t in {"en": "It costs $4 billion in 1969.", "ko": "소 3마리가 2026년에", "ja": "水は1,500リットルです。", "vi": "Có 2,5 triệu người", "hi": "87% पानी है"}.items():
            shown = [a for a, _ in aloud.tokens(t, la)]
            self.assertEqual("".join(shown) if la == "ja" else " ".join(shown), t, la)
            self.assertFalse([b for _, b in aloud.tokens(t, la) if any(ch.isdigit() for ch in b)], la)


class Reading(unittest.TestCase):
    """One form for both ways: typed without any marks, or the answer of an assistant."""

    def test_plain_words_become_pictures(self):
        r = own.read(TYPED)
        self.assertEqual(list(r["langs"]), ["en"])
        t = r["langs"]["en"]
        self.assertEqual(t["title"], "Why a cow drinks a bathtub a day")
        self.assertEqual([(p["h"], p["s"][:24]) for p in t["parts"]], [("A bathtub a day", "A dairy cow drinks up to"), ("It goes into the milk", "Milk is almost all water"), ("", "So the next glass of mil")], "a sentence that goes on in the next line is no headline")
        self.assertEqual(r["sources"], [[{"url": "https://example.org/cows", "says": "up to 150 litres of water per day"}], [{"url": "https://example.org/milk", "says": ""}], [{"url": "https://example.org/more", "says": ""}]], "a link on its own belongs to the picture before it")

    def test_an_answer_of_an_assistant_is_read_with_all_its_languages(self):
        r = own.read(ANSWER)
        self.assertEqual(list(r["langs"]), ["en", "ko"])
        en, ko = r["langs"]["en"], r["langs"]["ko"]
        self.assertEqual((en["cover"], en["tags"]), ("A bathtub *a day*", ["cows", "water", "dairyfarming"]))
        self.assertEqual(en["parts"][0]["show"], {"kind": "number", "rows": [["150 litres", "what one cow drinks a day"]]})
        self.assertEqual(ko["parts"][1]["show"], {"kind": "list", "rows": [["우유", "87%"], ["치즈", "40%"]]})
        self.assertEqual(r["sources"][1], [{"url": "https://example.org/milk", "says": "about 87 percent water"}])
        self.assertEqual(len(en["parts"]), 3, "what an assistant says around the film is not part of it")

    def test_the_language_is_found_from_the_letters(self):
        for la, t in {"ko": "소는 물을 많이 마십니다\n\n하루에 욕조 하나를 마셔요.", "ja": "牛は水をたくさん飲む\n\n一日にお風呂一杯分です。", "hi": "गाय बहुत पानी पीती है\n\nहर दिन एक टब।", "vi": "Vì sao bò uống nhiều nước\n\nMỗi ngày một bồn tắm đầy.", "en": "Cows drink a lot\n\nA bathtub a day."}.items():
            self.assertEqual(list(own.read(t)["langs"]), [la])

    def test_what_was_read_can_be_written_down_again_and_changed(self):
        for t in (TYPED, ANSWER):
            r = own.read(t)
            self.assertEqual(own.read(own.write(r)), r)


if __name__ == "__main__":
    unittest.main()
