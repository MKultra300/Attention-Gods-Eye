"""Times, dates, units and places in each language. Each formatter returns (shown, said)."""
from __future__ import annotations

import re

from datetime import datetime

from .numbers import digits, ko_native, myriads, words

DAYS = {"en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(), "ko": "월요일 화요일 수요일 목요일 금요일 토요일 일요일".split(),
        "vi": ["thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật"], "ja": "月曜日 火曜日 水曜日 木曜日 金曜日 土曜日 日曜日".split(),
        "hi": "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार".split()}
DAYS_SHORT = {"en": "Mon Tue Wed Thu Fri Sat Sun".split(), "ko": "월 화 수 목 금 토 일".split(), "vi": "T2 T3 T4 T5 T6 T7 CN".split(),
              "ja": "月 火 水 木 金 土 日".split(), "hi": "सोम मंगल बुध गुरु शुक्र शनि रवि".split()}
MONTHS = {"en": "January February March April May June July August September October November December".split(),
          "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()}
_ORD = {1: "first", 2: "second", 3: "third", 5: "fifth", 8: "eighth", 9: "ninth", 12: "twelfth"}


def _ordinal(n: int) -> str:
    if n in _ORD:
        return _ORD[n]
    if n < 20:
        return words(n, "en") + "th"
    t, u = divmod(n, 10)
    return words(n, "en")[:-1] + "ieth" if u == 0 else words(t * 10, "en") + "-" + _ordinal(u)


def number(x, lang: str, native: bool = False) -> tuple[str, str]:
    return digits(x, lang), words(x, lang, native)


def percent(x, lang: str) -> tuple[str, str]:
    unit = {"en": " percent", "ko": " 퍼센트", "vi": " phần trăm", "ja": "パーセント", "hi": " प्रतिशत"}[lang]
    return f"{digits(x, lang)}%", words(x, lang) + unit


def weekday(d: datetime, lang: str) -> tuple[str, str]:
    s = DAYS[lang][d.weekday()]
    return s, s


def day(d: datetime, lang: str, year: bool = False) -> tuple[str, str]:
    """Month and day."""
    y, m, n = d.year, d.month, d.day
    if lang == "en":
        mon = MONTHS["en"][m - 1]
        return (f"{mon} {n}" + (f", {y}" if year else ""), f"{mon} {_ordinal(n)}" + (f", {year_words(y)}" if year else ""))
    if lang == "ko":
        mm = {6: "유월", 10: "시월"}.get(m, words(m, "ko") + "월")
        return ((f"{y}년 " if year else "") + f"{m}월 {n}일", (f"{words(y, 'ko')}년 " if year else "") + f"{mm} {words(n, 'ko')}일")
    if lang == "vi":
        nn = ("mùng " if n <= 10 else "") + words(n, "vi")
        return (f"ngày {n} tháng {m}" + (f" năm {y}" if year else ""), f"ngày {nn} tháng {'tư' if m == 4 else words(m, 'vi')}" + (f" năm {words(y, 'vi')}" if year else ""))
    if lang == "ja":
        return ((f"{y}年" if year else "") + f"{m}月{n}日", (f"{words(y, 'ja')}年" if year else "") + f"{words(m, 'ja')}月{words(n, 'ja')}日")
    return (f"{n} {MONTHS['hi'][m - 1]}" + (f" {y}" if year else ""), f"{words(n, 'hi')} {MONTHS['hi'][m - 1]}" + (f" {words(y, 'hi')}" if year else ""))


def month(d: datetime, lang: str) -> tuple[str, str]:
    """Month and year."""
    y, m = d.year, d.month
    if lang == "en":
        return f"{MONTHS['en'][m - 1]} {y}", f"{MONTHS['en'][m - 1]} {year_words(y)}"
    if lang == "ko":
        return f"{y}년 {m}월", f"{words(y, 'ko')}년 " + ({6: "유월", 10: "시월"}.get(m, words(m, "ko") + "월"))
    if lang == "vi":
        return f"tháng {m} năm {y}", f"tháng {'tư' if m == 4 else words(m, 'vi')} năm {words(y, 'vi')}"
    if lang == "ja":
        return f"{y}年{m}月", f"{words(y, 'ja')}年{words(m, 'ja')}月"
    return f"{MONTHS['hi'][m - 1]} {y}", f"{MONTHS['hi'][m - 1]} {words(y, 'hi')}"


def year_words(y: int) -> str:
    return words(y, "en") if y % 1000 < 10 else f"{words(y // 100, 'en')} {words(y % 100, 'en')}"


def year(y: int, lang: str) -> tuple[str, str]:
    return str(y), year_words(y) if lang == "en" else words(y, lang)


def clock(d: datetime, lang: str) -> tuple[str, str]:
    """Local time of day."""
    h, m = d.hour, d.minute
    h12 = h % 12 or 12
    if lang == "en":
        ap = "p.m." if h >= 12 else "a.m."
        mm = "" if m == 0 else f" oh {words(m, 'en')}" if m < 10 else f" {words(m, 'en')}"
        return f"{h12}{'' if m == 0 else f':{m:02d}'} {ap}", f"{words(h12, 'en')}{mm} {ap}"
    if h == 0 and lang in ("ko", "vi"):  # "12 at night" is ambiguous in both; the 24-hour form is not
        return (f"0시 {m}분", f"영 시 {words(m, 'ko')} 분") if lang == "ko" else (f"0 giờ {m:02d}", f"không giờ {words(m, 'vi')} phút")
    if lang == "ko":
        part = "새벽" if h < 6 else "오전" if h < 12 else "낮" if h == 12 else "오후" if h < 18 else "저녁" if h < 21 else "밤"
        return f"{part} {h12}시" + (f" {m}분" if m else ""), f"{part} {ko_native(h12)} 시" + (f" {words(m, 'ko')} 분" if m else "")
    if lang == "vi":
        part = "sáng" if h < 11 else "trưa" if h < 13 else "chiều" if h < 18 else "tối"
        return f"{h12} giờ" + (f" {m:02d}" if m else "") + f" {part}", f"{words(h12, 'vi')} giờ" + (f" {words(m, 'vi')} phút" if m else "") + f" {part}"
    if lang == "ja":
        if h == 12 and m == 0:
            return "正午", "正午"
        part = "午前" if h < 12 else "午後"
        hh = h if h < 12 else h - 12
        return f"{part}{hh}時" + (f"{m}分" if m else ""), f"{part}{words(hh, 'ja')}時" + (f"{words(m, 'ja')}分" if m else "")
    part = "सुबह" if 4 <= h < 12 else "दोपहर" if h < 16 and h >= 12 else "शाम" if 16 <= h < 20 else "रात"
    if m == 0:
        return f"{part} {h12} बजे", f"{part} {words(h12, 'hi')} बजे"
    if m == 30 and h12 not in (1, 2):
        return f"{part} {h12}:30 बजे", f"{part} साढ़े {words(h12, 'hi')} बजे"
    return f"{part} {h12}:{m:02d}", f"{part} {words(h12, 'hi')} बजकर {words(m, 'hi')} मिनट"


def hour_axis(d: datetime, lang: str) -> str:
    """Short label for a chart."""
    h12 = d.hour % 12 or 12
    if lang == "en":
        return f"{h12} {'PM' if d.hour >= 12 else 'AM'}"
    return {"ko": f"{d.hour}시", "vi": f"{d.hour}h", "ja": f"{d.hour}時", "hi": f"{h12}{f':{d.minute:02d}' if d.minute else ''}"}[lang]


def distance(km: float, lang: str) -> tuple[str, str]:
    """Rounded the way people say it: miles for US viewers, otherwise kilometres."""
    if lang == "en":
        mi = round(km / 1.609344 / 100) * 100
        return f"{digits(mi, 'en')} miles", f"{words(mi, 'en')} miles"
    k = round(km / 1000) * 1000
    unit = {"ko": (" km", " 킬로미터"), "vi": (" km", " ki lô mét"), "ja": ("km", "キロメートル"), "hi": (" किमी", " किलोमीटर")}[lang]
    return f"{myriads(k, lang) if lang in ('ko', 'ja') else digits(k, lang)}{unit[0]}", f"{words(k, lang)}{unit[1]}"


# Words that show a sentence is a forecast, an attribution or an estimate. A forecast without one is a false certainty.
# Words that mark a statement as uncertain, and words that say no. A star matches any ending; without one the whole word must match.
# Words for "roughly" are left out on purpose: "about ten o'clock" is still a promise.
HEDGE = {
    "en": ("expect*", "forecast*", "likel*", "may", "might", "could", "chance*", "odds", "watch", "can", "probably", "if"),
    "ko": ("예상*", "예보*", "전망*", "가능성*", "확률*", "수 있*", "어렵*", "주의보*"),
    "vi": ("dự báo", "khả năng", "có thể", "khó thấy", "cảnh báo", "dự kiến"),
    "ja": ("予想*", "注意報*", "予報*", "可能性*", "確率*", "かもしれ*", "見込み*", "難しそう*"),
    "hi": ("अनुमान*", "संभावना*", "सकती", "सकता", "सकते", "चेतावनी*", "मुश्किल*", "पूर्वानुमान*")}
NOT = {"en": ("not", "no", "nothing", "never", "cannot", "won’t", "isn’t", "don’t", "doesn’t", "can’t", "hard"), "ko": ("않*", "없*", "못*", "아니*", "아닙*", "어렵*"), "vi": ("không", "chưa", "khó"),
       "ja": ("ない*", "ません*", "なくて*", "難し*"), "hi": ("नहीं", "न", "मुश्किल*")}


def says(words: tuple, text: str, la: str) -> bool:
    """Does the text contain one of these words? Korean and Japanese attach endings and particles, so they match inside a word."""
    t = " " + re.sub(r"[^\w\s’\u0900-\u097f]", " ", text.lower().replace("'", "’")) + " "
    t = re.sub(r"\s+", " ", t)
    for w in words:
        k, star = w.rstrip("*"), w.endswith("*")
        if (k in t) if la in ("ko", "ja") else (f" {k}" + ("" if star else " ")) in t:
            return True
    return False


MARKET = {"en": "US", "ko": "KR", "vi": "VN", "ja": "JP", "hi": "IN"}
TZ = {"en": "America/New_York", "ko": "Asia/Seoul", "vi": "Asia/Ho_Chi_Minh", "ja": "Asia/Tokyo", "hi": "Asia/Kolkata"}
CITY = {  # key: latitude, longitude, zone
    "new_york": (40.7128, -74.0060, "America/New_York"), "chicago": (41.8781, -87.6298, "America/Chicago"), "los_angeles": (34.0522, -118.2437, "America/Los_Angeles"),
    "seoul": (37.5665, 126.9780, "Asia/Seoul"), "busan": (35.1796, 129.0756, "Asia/Seoul"), "jeju": (33.4996, 126.5312, "Asia/Seoul"),
    "hanoi": (21.0285, 105.8542, "Asia/Ho_Chi_Minh"), "danang": (16.0544, 108.2022, "Asia/Ho_Chi_Minh"), "hcmc": (10.8231, 106.6297, "Asia/Ho_Chi_Minh"),
    "tokyo": (35.6762, 139.6503, "Asia/Tokyo"), "osaka": (34.6937, 135.5023, "Asia/Tokyo"), "sapporo": (43.0618, 141.3545, "Asia/Tokyo"),
    "delhi": (28.6139, 77.2090, "Asia/Kolkata"), "mumbai": (19.0760, 72.8777, "Asia/Kolkata"), "kolkata": (22.5726, 88.3639, "Asia/Kolkata")}
CITY_EN = {"hcmc": "Ho Chi Minh City", "danang": "Da Nang"}  # in English, where the key itself is not the name


def city_en(key: str) -> str:
    return CITY_EN.get(key, key.replace("_", " ").title())


CITIES = {"en": ("new_york", "chicago", "los_angeles"), "ko": ("seoul", "busan", "jeju"), "vi": ("hanoi", "danang", "hcmc"), "ja": ("tokyo", "osaka", "sapporo"),
          "hi": ("delhi", "mumbai", "kolkata")}
CITY_NAME = {"en": {"new_york": "New York", "chicago": "Chicago", "los_angeles": "Los Angeles"}, "ko": {"seoul": "서울", "busan": "부산", "jeju": "제주"},
             "vi": {"hanoi": "Hà Nội", "danang": "Đà Nẵng", "hcmc": "TP.HCM"}, "ja": {"tokyo": "東京", "osaka": "大阪", "sapporo": "札幌"},
             "hi": {"delhi": "दिल्ली", "mumbai": "मुंबई", "kolkata": "कोलकाता"}}
