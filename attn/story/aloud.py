"""Text that a person typed, as it is said aloud. The voice reads words, not digits: “$4 billion in 1969” becomes “four billion dollars in nineteen sixty-nine”.

`tokens` cuts a sentence into words, each as it is shown and as it is said. `sentence` also gives, for every number, the ways a listener may write it down,
so that the finished film can be checked: what was meant is what is heard."""
from __future__ import annotations

import re
from datetime import datetime

from . import lang as L
from .numbers import digits, ko_native, words

CORE = r"\d[\d.,]*\d|\d"
NUM = re.compile(CORE)
SIGN = re.compile(r"(?:^|(?<=[\s(“\"'‘:]))[-−]$")
RANGE = re.compile(rf"\s?[–—~〜～-]\s?({CORE})(?![\d:/-])")
CURRENCY = {"$": ("dollars", "달러", "đô la", "ドル", "डॉलर"), "€": ("euros", "유로", "ơ rô", "ユーロ", "यूरो"), "£": ("pounds", "파운드", "bảng Anh", "ポンド", "पाउंड"), "¥": ("yen", "엔", "yên", "円", "येन"),
            "₩": ("won", "원", "won", "ウォン", "वॉन"), "₹": ("rupees", "루피", "ru pi", "ルピー", "रुपये"), "₫": ("dong", "동", "đồng", "ドン", "डोंग")}
UNIT = {  # symbols only. A unit that is written out is a word like any other
    "km/h": ("kilometres per hour", "킬로미터", "ki lô mét một giờ", "キロメートル", "किलोमीटर प्रति घंटा"), "m/s": ("metres per second", "미터", "mét một giây", "メートル", "मीटर प्रति सेकंड"),
    "km²": ("square kilometres", "제곱킬로미터", "ki lô mét vuông", "平方キロメートル", "वर्ग किलोमीटर"), "m²": ("square metres", "제곱미터", "mét vuông", "平方メートル", "वर्ग मीटर"), "m³": ("cubic metres", "세제곱미터", "mét khối", "立方メートル", "घन मीटर"),
    "km": ("kilometres", "킬로미터", "ki lô mét", "キロメートル", "किलोमीटर"), "cm": ("centimetres", "센티미터", "xen ti mét", "センチメートル", "सेंटीमीटर"), "mm": ("millimetres", "밀리미터", "mi li mét", "ミリメートル", "मिलीमीटर"), "m": ("metres", "미터", "mét", "メートル", "मीटर"),
    "kg": ("kilograms", "킬로그램", "ki lô gam", "キログラム", "किलोग्राम"), "mg": ("milligrams", "밀리그램", "mi li gam", "ミリグラム", "मिलीग्राम"), "g": ("grams", "그램", "gam", "グラム", "ग्राम"), "t": ("tonnes", "톤", "tấn", "トン", "टन"),
    "mL": ("millilitres", "밀리리터", "mi li lít", "ミリリットル", "मिलीलीटर"), "ml": ("millilitres", "밀리리터", "mi li lít", "ミリリットル", "मिलीलीटर"), "L": ("litres", "리터", "lít", "リットル", "लीटर"), "l": ("litres", "리터", "lít", "リットル", "लीटर"),
    "°C": ("degrees Celsius", "도", "độ C", "度", "डिग्री सेल्सियस"), "°F": ("degrees Fahrenheit", "도", "độ F", "度", "डिग्री फ़ारेनहाइट"), "°": ("degrees", "도", "độ", "度", "डिग्री"),
    "GB": ("gigabytes", "기가바이트", "gi ga bai", "ギガバイト", "गीगाबाइट"), "MB": ("megabytes", "메가바이트", "mê ga bai", "メガバイト", "मेगाबाइट"), "TB": ("terabytes", "테라바이트", "tê ra bai", "テラバイト", "टेराबाइट"),
    "kWh": ("kilowatt hours", "킬로와트시", "ki lô oát giờ", "キロワット時", "किलोवाट घंटे"), "TWh": ("terawatt hours", "테라와트시", "tê ra oát giờ", "テラワット時", "टेरावाट घंटे"),
    "kW": ("kilowatts", "킬로와트", "ki lô oát", "キロワット", "किलोवाट"), "MW": ("megawatts", "메가와트", "mê ga oát", "メガワット", "मेगावाट"), "GW": ("gigawatts", "기가와트", "gi ga oát", "ギガワット", "गीगावाट"),
    "GHz": ("gigahertz", "기가헤르츠", "gi ga héc", "ギガヘルツ", "गीगाहर्ट्ज़"), "Hz": ("hertz", "헤르츠", "héc", "ヘルツ", "हर्ट्ज़"), "ha": ("hectares", "헥타르", "héc ta", "ヘクタール", "हेक्टेयर"), "mph": ("miles per hour", "마일", "dặm một giờ", "マイル", "मील प्रति घंटा")}
UNITS = re.compile(r"\s?(" + "|".join(re.escape(u) for u in sorted(UNIT, key=len, reverse=True)) + r")(?![^\W_]|[²³/])")
BEFORE = {"km/h": ("", "시속 ", "", "時速", ""), "m/s": ("", "초속 ", "", "秒速", ""), "mph": ("", "시속 ", "", "時速", ""), "°F": ("", "화씨 ", "", "華氏", "")}
PERCENT = (" percent", " 퍼센트", " phần trăm", "パーセント", " प्रतिशत")
MINUS = ("minus ", "마이너스 ", "âm ", "マイナス", "माइनस ")
TO = (" to ", "에서 ", " đến ", "から", " से ")
BIG = {"en": {"thousand": 10 ** 3, "million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12}, "ko": {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12, "천": 10 ** 3, "백만": 10 ** 6, "천만": 10 ** 7}, "vi": {"nghìn": 10 ** 3, "ngàn": 10 ** 3, "triệu": 10 ** 6, "tỷ": 10 ** 9, "tỉ": 10 ** 9},
       "ja": {"万": 10 ** 4, "億": 10 ** 8, "兆": 10 ** 12, "千": 10 ** 3}, "hi": {"हज़ार": 10 ** 3, "लाख": 10 ** 5, "करोड़": 10 ** 7, "अरब": 10 ** 9}}
SHORT = {"K": "thousand", "M": "million", "B": "billion", "bn": "billion", "T": "trillion"}
# Korean counts these in its own numbers, up to 99: 세 마리, 스무 살
COUNT = re.compile(r"\s?(시간|시(?!즌|리즈)|개(?!월|국|년)|명|살|번|마리|가지|잔|병|권|대(?!학)|달(?!러)|곳|장|켤레|그루|송이|사람|배(?!럴)|통|벌|채|척|쌍|군데|끼|판|줄|모금|방울|걸음|바퀴)")
YEARS = set("in since by from until till before after of to around year early late mid and the spring summer autumn fall winter january february march april may june july august september october november december between during".split())
HALVES = {(1, 2): "one half", (1, 3): "one third", (2, 3): "two thirds", (1, 4): "one quarter", (3, 4): "three quarters", (24, 7): "twenty-four seven"}
LANGS = ("en", "ko", "vi", "ja", "hi")


def value(core: str, lang: str) -> float | int | None:
    """“1,500.5” or, in Vietnamese, “1.500,5”. None for something that is not one number, such as 1.2.3."""
    big, small = (".", ",") if lang == "vi" else (",", ".")
    if re.fullmatch(rf"\d{{1,3}}(?:{re.escape(big)}\d{{2,3}})*(?:{re.escape(big)}\d{{3}})(?:{re.escape(small)}\d+)?", core):
        core = core.replace(big, "")
    x = core.replace(small, ".") if core.count(small) == 1 else core
    if not re.fullmatch(r"\d+(?:\.\d+)?", x):
        return None
    return float(x) if "." in x else int(x)


def _year(n: int) -> str:
    if n % 1000 < 10:
        return words(n, "en")
    a, b = divmod(n, 100)
    return f"{words(a, 'en')} " + ("hundred" if b == 0 else f"oh {words(b, 'en')}" if b < 10 else words(b, "en"))


def _forms(core: str, x, lang: str, *said: str) -> list[str]:
    """Every way a listener may write this number down."""
    out = [core, digits(x, lang), str(x), words(x, lang), *said]
    if lang == "ko" and isinstance(x, int) and 0 < x < 100:
        out.append(ko_native(x))
    return list(dict.fromkeys(q for q in out if q))


def _one(text: str, m: re.Match, lang: str) -> tuple[int, int, str, list[list[str]]]:
    """One number with everything that belongs to it: (start, end, how it is said, the forms of each number in it)."""
    a, b, core, k = m.start(), m.end(), m[0], LANGS.index(lang)
    rest = text[a:]
    sp = "" if lang == "ja" else " "
    if q := re.match(r"(\d{4})-(\d{2})-(\d{2})(?![\d-])", rest):
        try:
            d = datetime(int(q[1]), int(q[2]), int(q[3]))
            return a, a + q.end(), L.day(d, lang, year=True)[1], [_forms(q[1], d.year, lang, L.year(d.year, lang)[1]), _forms(q[3], d.day, lang)]
        except ValueError:
            pass
    if q := re.match(r"(\d{1,2}):(\d{2})(?![\d:])", rest):
        h, n = int(q[1]), int(q[2])
        w = words
        if lang == "en":
            said = words(h, "en") + (("" if re.match(r"\s?[ap]\.?m", rest[q.end():], re.I) else " o’clock") if n == 0 else f" oh {words(n, 'en')}" if n < 10 else f" {words(n, 'en')}")
        elif lang == "ko":
            said = (ko_native(h) if 1 <= h <= 12 else w(h, "ko")) + " 시" + (f" {w(n, 'ko')} 분" if n else "")
        else:
            said = {"vi": f"{w(h, lang)} giờ" + (f" {w(n, lang)}" if n else ""), "ja": f"{w(h, lang)}時" + (f"{w(n, lang)}分" if n else ""), "hi": f"{w(h, lang)} बजकर {w(n, lang)} मिनट" if n else f"{w(h, lang)} बजे"}[lang]
        return a, a + q.end(), said, [_forms(q[0], h, lang)] + ([_forms(q[2], n, lang)] if n else [])
    if q := re.match(r"(\d{1,3})/(\d{1,3})(?![\d/])", rest):
        x, y = int(q[1]), int(q[2])
        p, r = words(x, lang), words(y, lang)
        if lang == "vi" and text[:a].rstrip().lower().endswith("ngày") and x <= 31 and y <= 12:
            said = f"{'mùng ' if x <= 10 else ''}{p} tháng {'tư' if y == 4 else r}"
        else:
            said = {"en": HALVES.get((x, y), f"{p} over {r}"), "ko": f"{r} 분의 {p}", "vi": f"{p} phần {r}", "ja": f"{r}分の{p}", "hi": f"{p} बटा {r}"}[lang]
        return a, a + q.end(), said, [_forms(q[0], x, lang, said), _forms(q[2], y, lang, said)]
    x = value(core, lang)
    if x is None or len(core) > 15 or re.match(r"0\d", core):  # a telephone number, a version: digit by digit
        said = " ".join(words(int(ch), lang) if ch.isdigit() else "" for ch in core).replace("  ", " ")
        return a, b, said, [[core, re.sub(r"\D", "", core), said]]
    money = CURRENCY.get(text[a - 1:a]) if a else None
    if money:
        a -= 1
    minus = bool(SIGN.search(text[:a]))
    if minus:
        a -= 1
    glued = a > 0 and text[a - 1].isalpha() and lang in ("en", "vi", "hi") and not money  # CO2, B52
    y = None
    if q := RANGE.match(text, b):
        y = value(q[1], lang)
        if y is not None:
            b, second = q.end(), q[1]
    nums = [x] if y is None else [x, y]
    say = lambda n, native=False: words(n, lang, native) if native else words(n, lang)
    join = lambda native=False: TO[k].join(say(n, native) for n in nums)
    forms = lambda *s: [_forms(core, x, lang, *s)] + ([_forms(second, y, lang)] if y is not None else [])
    after = text[b:]
    pre, big = (MINUS[k] if minus else ""), None
    if not money and (q := re.match(r"\s?([$€£¥₩₹₫])", after)):
        money, b, after = CURRENCY[q[1]], b + q.end(), after[q.end():]
    if lang == "en" and y is None and (q := re.match(r"(st|nd|rd|th)(?![a-z])", after)) and isinstance(x, int):
        s = L._ordinal(x) if x < 100 else words(x, "en") + "th"
        return a, b + q.end(), s, [_forms(core + q[1], x, lang, s)]
    if q := re.match(r"\s?(" + "|".join(sorted(BIG[lang], key=len, reverse=True)) + r")" + (r"(?![a-z])" if lang == "en" else ""), after):
        big, size = q[1], BIG[lang][q[1]]
    elif lang == "en" and (q := re.match(r"(K|M|B|T|bn)(?!\w)", after)):
        big, size = SHORT[q[1]], BIG["en"][SHORT[q[1]]]
    if big:
        b, after = b + q.end(), after[q.end():]
        glue = sp if lang != "ko" else ""
        s = f"{pre}{join()}{glue}{big}" + (f" {money[k]}" if money and k != 3 else money[k] if money else "")
        full = x * size
        return a, b, s, forms(str(int(full)) if float(full).is_integer() else "", digits(int(full), lang) if float(full).is_integer() else "")
    if money:
        s = f"{pre}{join()}{sp}{money[k]}"
        if lang == "en":
            one = {"dollars": "dollar", "euros": "euro", "pounds": "pound", "rupees": "rupee"}
            c = re.fullmatch(r"[\d,]*\d\.(\d\d)", core)
            if c and y is None and money[0] in one:
                s = f"{pre}{words(int(x), 'en')} {one[money[0]] if int(x) == 1 else money[0]}" + (f" and {words(int(c[1]), 'en')} cents" if int(c[1]) else "")
            elif nums == [1]:
                s = f"{pre}one {one.get(money[0], money[0])}"
        return a, b, s, forms()
    if q := re.match(r"\s?[%％]", after):
        return a, b + q.end(), f"{pre}{join()}{PERCENT[k]}", forms()
    if q := UNITS.match(after):
        u = UNIT[q[1]][k]
        if lang == "en" and nums == [1]:
            u = re.sub(r"^(degree|hour|\w+?)s\b", r"\1", u) if not u.endswith("hertz") else u
        if lang == "ko" and minus and q[1] == "°C":
            pre = "영하 "
        return a, b + q.end(), f"{BEFORE.get(q[1], [''] * 5)[k]}{pre}{join()}{sp}{u}", forms()
    if q := re.match(r"\s?[x×](?!\w)", after):
        s = {"en": " times", "ko": " 배", "vi": " lần", "ja": "倍", "hi": " गुना"}[lang]
        return a, b + q.end(), f"{pre}{join(lang == 'ko' and max(nums) < 100 and all(isinstance(n, int) for n in nums))}{s}", forms()
    if lang == "ko":
        if q := re.match(r"\s?번째", after):
            if nums == [1]:
                return a, b + q.end(), "첫 번째", forms("첫")
        if (q := COUNT.match(after)) and all(isinstance(n, int) and 0 < n < 100 for n in nums):
            return a, b + q.end(), f"{pre}{join(True)} {q[1]}", forms()
        if q := re.match(r"(월)", after):
            return a, b + 1, {6: "유월", 10: "시월"}.get(x, f"{join()}월"), forms({6: "유월", 10: "시월"}.get(x, ""))
        return a, b, pre + join() + ("" if not re.match(r"[가-힣]", after) or re.match(r"[년일]", after) else " "), forms()
    if lang == "en" and y is None and isinstance(x, int) and len(core) == 4 and 1100 <= x <= 2099:
        was = re.findall(r"[a-z]+", text[:a].lower())[-1:]
        if q := re.match(r"['’]?s(?![a-z])", after):
            s = _year(x)
            s = s[:-1] + "ies" if s.endswith("y") else s + "s"
            return a, b + q.end(), s, [_forms(core + "s", x, lang, s)]
        if was and was[0] in YEARS or re.match(r"\s*(?:$|[^\w\s])", after):
            return a, b, _year(x), [_forms(core, x, lang, _year(x))]
    return a, b, (" " if glued else "") + pre + join() + (" " if lang in ("en", "vi", "hi") and re.match(r"[^\W\d_]", after) else ""), forms()


def spans(text: str, lang: str) -> list[tuple[int, int, str, list[list[str]]]]:
    out, at = [], 0
    for m in NUM.finditer(text):
        if m.start() >= at:
            out.append(_one(text, m, lang))
            at = out[-1][1]
    return out


def tokens(text: str, lang: str) -> list[tuple[str, str]]:
    """The words of a sentence, each as it is shown and as it is said. A number stays in one piece with its unit. Japanese is cut at its numbers only."""
    text = re.sub(r"\s+", " ", text.strip())
    out, at, cuts = [], 0, []
    for a, b, said, _ in spans(text, lang):
        x, y = a, b
        if lang != "ja":  # the signs and endings that hang on the number belong to the same word
            x = text.rfind(" ", 0, a) + 1
            y = text.find(" ", b) if text.find(" ", b) >= 0 else len(text)
        if cuts and x < cuts[-1][1]:
            cuts[-1][1] = y
            cuts[-1][2].append((a, b, said))
        else:
            cuts.append([x, y, [(a, b, said)]])
    plain = lambda s: [(w, w) for w in s.split()] if lang != "ja" else [(s, s)] if s else []
    for x, y, qs in cuts:
        out += plain(text[at:x])
        said, p = "", x
        for a, b, s in qs:
            said, p = said + text[p:a] + s, b
        out.append((text[x:y], re.sub(r"\s+", " ", said + text[p:y]).strip()))
        at = y
    return out + plain(text[at:])


def sentence(text: str, lang: str) -> tuple[str, list[list[str]]]:
    return ("" if lang == "ja" else " ").join(b for _, b in tokens(text, lang)), [f for *_, fs in spans(re.sub(r"\s+", " ", text.strip()), lang) for f in fs]


def numbers(text: str, lang: str) -> set[float]:
    """The values written in a text, with thousand, million and so on already counted in."""
    out, text = set(), re.sub(r"\s+", " ", text)
    for m in NUM.finditer(text):
        x = value(m[0], lang)
        if x is None:
            continue
        q = re.match(r"\s?(" + "|".join(sorted(BIG[lang], key=len, reverse=True)) + ")", text[m.end():])
        s = re.match(r"(K|M|B|T|bn)(?!\w)", text[m.end():]) if lang == "en" else None
        out.add(round(float(x) * (BIG[lang][q[1]] if q else BIG["en"][SHORT[s[1]]] if s else 1), 6))
    return out
