"""Numbers as people write them and as people say them, in five languages. Every spoken number in a script comes from here."""
from __future__ import annotations

LANGS = ("en", "ko", "vi", "ja", "hi")
NAMES = {"en": "English", "ko": "Korean", "vi": "Vietnamese", "ja": "Japanese", "hi": "Hindi"}

_EN = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_EN10 = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_KO = "영 일 이 삼 사 오 육 칠 팔 구".split()
_KON = "_ 한 두 세 네 다섯 여섯 일곱 여덟 아홉".split()
_KON10 = "_ 열 스물 서른 마흔 쉰 예순 일흔 여든 아흔".split()
_VI = "không một hai ba bốn năm sáu bảy tám chín".split()
_JA = "零 一 二 三 四 五 六 七 八 九".split()
_HI = ("शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस "
       "अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस "
       "अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर "
       "इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे "
       "इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे").split()


def _en(n: int) -> str:
    if n < 20:
        return _EN[n]
    if n < 100:
        return _EN10[n // 10] + (f"-{_EN[n % 10]}" if n % 10 else "")
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            return f"{_en(n // size)} {name}" + (f" {_en(n % size)}" if n % size else "")
    raise ValueError(n)


def _group4(n: int, digit, units: list[str], big: list[str], sep: str, drop_one_big: bool) -> str:
    """Korean and Japanese count in steps of ten thousand."""
    if n == 0:
        return digit(0)
    parts, k = [], 0
    while n:
        n, g = divmod(n, 10000)
        if g:
            s, q = "", g
            for i in range(3, -1, -1):
                d, q = divmod(q, 10 ** i)
                if d:
                    s += ("" if d == 1 and i else digit(d)) + units[i]
            if drop_one_big and k == 1 and g == 1:
                s = ""
            parts.append(s + big[k])
        k += 1
    return sep.join(reversed(parts))


def ko_sino(n: int) -> str:
    return _group4(n, _KO.__getitem__, ["", "십", "백", "천"], ["", "만", "억", "조"], " ", True)


def ko_native(n: int) -> str:
    """Before a counter: 한 개, 스무 개, 서른두 개."""
    if not 1 <= n <= 99:
        return ko_sino(n)
    if n == 20:
        return "스무"
    return ("" if n < 10 else _KON10[n // 10]) + ("" if n % 10 == 0 else _KON[n % 10])


def _ja(n: int) -> str:
    return _group4(n, _JA.__getitem__, ["", "十", "百", "千"], ["", "万", "億", "兆"], "", False)


def _vi3(n: int, full: bool) -> str:
    h, r = divmod(n, 100)
    t, u = divmod(r, 10)
    out = [_VI[h], "trăm"] if h or full else []
    if t == 0:
        if u:
            out += (["lẻ"] if h or full else []) + [_VI[u]]
    elif t == 1:
        out += ["mười"] + ([("lăm" if u == 5 else _VI[u])] if u else [])
    else:
        out += [_VI[t], "mươi"] + ([{1: "mốt", 5: "lăm"}.get(u, _VI[u])] if u else [])
    return " ".join(out)


def _vi(n: int) -> str:
    if n == 0:
        return _VI[0]
    parts, names, k = [], ["", "nghìn", "triệu", "tỷ"], 0
    while n:
        n, g = divmod(n, 1000)
        if g:
            parts.append((_vi3(g, n > 0) + " " + names[k]).strip())
        k += 1
    return " ".join(reversed(parts))


def _hi(n: int) -> str:
    if n < 100:
        return _HI[n]
    for size, name in ((10 ** 7, "करोड़"), (10 ** 5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= size:
            return f"{_hi(n // size)} {name}" + (f" {_hi(n % size)}" if n % size else "")
    raise ValueError(n)


POINT = {"en": "point", "ko": "점", "vi": "phẩy", "ja": "点", "hi": "दशमलव"}


def words(x: float | int, lang: str, native: bool = False) -> str:
    """Spoken form. Pass native=True for Korean counters such as 개 and 시."""
    f = {"en": _en, "ko": ko_native if native else ko_sino, "vi": _vi, "ja": _ja, "hi": _hi}[lang]
    if isinstance(x, float) and not x.is_integer():
        whole, frac = f"{x:.10f}".rstrip("0").split(".")
        dig = {"en": _EN, "ko": _KO, "vi": _VI, "ja": _JA, "hi": _HI}[lang]
        glue = "" if lang in ("ko", "ja") else " "
        return f"{f(int(whole))}{glue}{POINT[lang]}{glue}" + glue.join(dig[int(d)] for d in frac)
    if x < 0:
        raise ValueError("Negative numbers are not used in scripts.")
    return f(int(x))


def digits(x: float | int, lang: str) -> str:
    """Written form with the grouping readers expect."""
    if isinstance(x, float) and not x.is_integer():
        s = f"{x:,.4f}".rstrip("0")
        return s.translate(str.maketrans(",.", ".,")) if lang == "vi" else s
    n = int(x)
    if lang == "hi" and n >= 10 ** 5:
        s, tail = str(n), str(n)[-3:]
        head = s[:-3]
        parts = []
        while head:
            parts.append(head[-2:])
            head = head[:-2]
        return ",".join(reversed(parts)) + "," + tail
    s = f"{n:,}"
    return s.replace(",", ".") if lang == "vi" else s


def myriads(n: int, lang: str) -> str:
    """357000 -> 35만 7천 / 35万7千: how Korean and Japanese readers meet large round numbers."""
    man, rest = divmod(n, 10000)
    if lang not in ("ko", "ja") or man == 0 or rest % 1000:
        return digits(n, lang)
    a, b = ("만", "천") if lang == "ko" else ("万", "千")
    return f"{man}{a}" + ((" " if lang == "ko" else "") + f"{rest // 1000}{b}" if rest else "")
