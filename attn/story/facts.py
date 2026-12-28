"""A fact is a claim's value plus the way it is written and spoken. Scripts can only show numbers through these."""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from . import lang as L
from .numbers import digits, ko_native, words

MARK = re.compile(r"\{([a-z0-9_.]+)(?::([a-z]+))?\}")


class Fact:
    def __init__(self, claim: str, kind: str, value, zone: str | None = None) -> None:
        self.claim, self.kind, self.value, self.zone = claim, kind, value, zone

    def _d(self, ms: int, lang: str) -> datetime:
        return datetime.fromtimestamp(ms / 1000, ZoneInfo(self.zone or L.TZ[lang]))

    def render(self, lang: str, how: str = "") -> tuple[str, str, list[list[str]]]:
        """(shown, said, numbers) where numbers lists, for each number, every form a listener may write it in."""
        k, v = self.kind, self.value
        n = lambda x, native=False: [digits(x, lang), str(x), words(x, lang)] + ([ko_native(int(x)), words(x, lang)] if lang == "ko" and float(x).is_integer() and x < 100 else [])
        if k == "num":
            s = L.number(v, lang, native=how == "native")
            return s[0], s[1], [n(v)]
        if k == "percent":
            s = L.percent(v, lang)
            return s[0], s[1], [n(v)]
        if k == "km":
            s = L.distance(v, lang)
            x = round(v / 1.609344 / 100) * 100 if lang == "en" else round(v / 1000) * 1000
            return s[0], s[1], [[s[0].split(" ")[0] if lang in ("en", "vi", "hi") else re.sub(r"\s|km", "", s[0]), str(x), words(x, lang)]]
        if k == "weekday":
            s = L.weekday(self._d(v, lang), lang)
            return s[0], s[1], []
        if k == "day":
            d = self._d(v, lang)
            s = L.day(d, lang)
            if how == "short" and lang in ("ko", "ja"):
                u = "일" if lang == "ko" else "日"
                return f"{d.day}{u}", f"{words(d.day, lang)}{u}", [n(d.day)]
            if how == "short" and lang == "vi":
                return f"ngày {d.day}", f"ngày {'mùng ' if d.day <= 10 else ''}{words(d.day, lang)}", [n(d.day)]
            nums = [n(d.day) + ([L._ordinal(d.day), f"{d.day}th", f"{d.day}st", f"{d.day}nd", f"{d.day}rd"] if lang == "en" else [])]
            return s[0], s[1], nums
        if k == "month":
            d = self._d(v, lang)
            if how == "short":
                s = {"en": L.MONTHS["en"][d.month - 1], "hi": L.MONTHS["hi"][d.month - 1], "ko": f"{d.month}월", "ja": f"{d.month}月", "vi": f"tháng {d.month}"}[lang]
                t = {"ko": {6: "유월", 10: "시월"}.get(d.month, words(d.month, "ko") + "월"), "ja": words(d.month, "ja") + "月", "vi": "tháng " + ("tư" if d.month == 4 else words(d.month, "vi"))}.get(lang, s)
                return s, t, [] if lang in ("en", "hi") else [n(d.month)]
            s = L.month(d, lang)
            return s[0], s[1], [[str(d.year), words(d.year, lang), L.year(d.year, lang)[1]]]
        if k == "year":
            s = L.year(v, lang)
            return s[0], s[1], [[s[0], s[1], words(v, lang)]]
        if k == "clock":
            d = self._d(v, lang)
            s = L.clock(d, lang)
            return s[0], s[1], self._clock_numbers(d, lang)
        if k == "span":
            a, b = self._d(v[0], lang), self._d(v[1], lang)
            x, y = L.clock(a, lang), L.clock(b, lang)
            j = {"en": (" to ", " to "), "ko": ("부터 ", "부터 "), "vi": (" đến ", " đến "), "ja": ("から", "から"), "hi": (" से ", " से ")}[lang]
            tail = {"ko": "까지", "ja": "", "hi": "", "en": "", "vi": ""}[lang]
            return x[0] + j[0] + y[0] + tail, x[1] + j[1] + y[1] + tail, self._clock_numbers(a, lang) + self._clock_numbers(b, lang)
        if k == "night":  # English only: "Wednesday night"
            s = L.weekday(self._d(v, lang), lang)
            return f"{s[0]} night", f"{s[1]} night", []
        if k == "stamp":  # when a bulletin was issued, for small print
            from datetime import timezone
            d = datetime.fromtimestamp(v / 1000, timezone.utc)
            m = {"en": f"{L.MONTHS['en'][d.month - 1][:3]} {d.day}", "ko": f"{d.month}월 {d.day}일", "vi": f"{d.day}/{d.month}", "ja": f"{d.month}月{d.day}日", "hi": f"{d.day} {L.MONTHS['hi'][d.month - 1]}"}[lang]
            return f"{m}, {d:%H:%M} UTC" if lang == "en" else f"{m} {d:%H:%M} UTC", "", []
        if k == "word":
            return v[lang], v[lang], []
        raise ValueError(f"Unknown fact kind {k}")

    @staticmethod
    def _clock_numbers(d: datetime, lang: str) -> list[list[str]]:
        h = d.hour % 12 or 12
        if d.hour == 0 and lang in ("ko", "vi"):
            h = 0
        if lang == "ja":
            if (d.hour, d.minute) == (12, 0):
                return [["正午", "12時", "十二時"]]
            h = d.hour if d.hour < 12 else d.hour - 12
        out = [[f"{h}:{d.minute:02d}", str(h), words(h, lang)] + ([ko_native(h)] if lang == "ko" else [])]
        if d.minute and not (lang == "hi" and d.minute == 30):
            out.append([str(d.minute), words(d.minute, lang)] + ([f"0{d.minute}", f"oh {words(d.minute, 'en')}"] if d.minute < 10 else []))
        return out


def tidy(x: str) -> str:
    return re.sub(r"(\.m\.)\.", r"\1", x.replace("_", " "))


def compose(text: str, facts: dict[str, Fact], lang: str) -> list[dict]:
    """Template text to sentences of tokens. `a|b` shows a and says b, `_` is a space inside a token, ` / ` ends a sentence."""
    out = []
    for sent in re.split(r"\s+/\s+", text.strip()):
        toks, refs, nums = [], [], []
        for w in sent.split():
            show, _, say = w.partition("|")
            say, ref = say or show, ""
            for m in MARK.finditer(show):
                f = facts[m[1]]
                a, b, n = f.render(lang, m[2] or "")
                show, say, ref = show.replace(m[0], a), say.replace(m[0], b), m[1]
                nums += [{"fact": m[1], "forms": x} for x in n]
            toks.append([tidy(show), tidy(say)])
            refs.append(ref + (f":{m2[2]}" if ref and (m2 := MARK.search(w)) and m2[2] else ""))
        out.append({"tokens": toks, "refs": refs, "numbers": nums})
    return out


def plain(text: str, facts: dict[str, Fact], lang: str) -> str:
    """Titles, headlines and descriptions."""
    return re.sub(r"(\.m\.)\.", r"\1", MARK.sub(lambda m: facts[m[1]].render(lang, m[2] or "")[0], text))


def used(text: str) -> list[str]:
    return [m[1] for m in MARK.finditer(text)]


def runs(text: str, facts: dict[str, Fact], lang: str, accent: str) -> list[list[str]]:
    """`There's a *hole*` -> coloured runs."""
    s = plain(text, facts, lang)
    i = next((k for k, ch in enumerate(s) if ch.isalnum()), 0)
    parts = (s[:i] + s[i:i + 1].upper() + s[i + 1:]).split("*")  # a headline may start with a fact such as a Vietnamese weekday
    return [[p, accent if i % 2 else "white"] for i, p in enumerate(parts) if p]
