"""Drawing core: palette, type, motion helpers. Every text block reports its box so quality checks can read the layout."""
from __future__ import annotations

import math
from pathlib import Path

import skia
from skia import textlayout as tl

W, H = 1080, 1920
SAFE = (64, 180, 1016, 1560)          # text stays inside
BUTTONS = (936, 980, 1080, 1700)      # the player's own controls
ROOT = Path(__file__).resolve().parents[2]
FONTS = ROOT / "assets" / "fonts"

C = {"night": 0xFF05070F, "deep": 0xFF0B1226, "ink": 0xFF141C36, "moon": 0xFFF6F0E1, "sun": 0xFFFFB454, "core": 0xFFFFE2A8, "aurora": 0xFF4DF0A8,
     "violet": 0xFF8A6BFF, "coral": 0xFFFF6B57, "mute": 0xFFAAB4CF, "line": 0xFF33406B, "white": 0xFFFFFFFF, "ice": 0xFF9AD8FF}

FACE = {"en": ("BeVietnamPro-ExtraBold", "BeVietnamPro-SemiBold", "BeVietnamPro-Medium"),
        "vi": ("BeVietnamPro-ExtraBold", "BeVietnamPro-SemiBold", "BeVietnamPro-Medium"),
        "ko": ("GothicA1-Black", "GothicA1-Bold", "GothicA1-Bold"),
        "ja": ("ZenKakuGothicNew-Black", "ZenKakuGothicNew-Bold", "ZenKakuGothicNew-Bold"),
        "hi": ("Poppins-ExtraBold", "Poppins-SemiBold", "Poppins-Medium")}
ROLE = {"display": 0, "bold": 1, "text": 2}
LINE = {"en": 1.02, "vi": 1.14, "ko": 1.14, "ja": 1.16, "hi": 1.22}
LOCALE = {"en": "en-US", "vi": "vi-VN", "ko": "ko-KR", "ja": "ja-JP", "hi": "hi-IN"}


def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return a if x < a else b if x > b else x


def ramp(t: float, a: float, b: float) -> float:
    """0 before a, 1 after b, smooth between."""
    x = clamp((t - a) / (b - a)) if b > a else float(t >= b)
    return x * x * (3 - 2 * x)


def out(x: float) -> float:
    x = clamp(x)
    return 1 - (1 - x) ** 4


def back(x: float) -> float:
    x = clamp(x) - 1
    return 1 + 2.2 * x ** 3 + 1.2 * x ** 2


def mixc(a: int, b: int, k: float) -> int:
    k = clamp(k)
    return sum(int(((a >> s) & 255) * (1 - k) + ((b >> s) & 255) * k) << s for s in (24, 16, 8, 0))


def alpha(c: int, a: float) -> int:
    return (int(((c >> 24) & 255) * clamp(a)) << 24) | (c & 0xFFFFFF)


def col(name) -> int:
    return C[name] if isinstance(name, str) else name


def paint(c, a: float = 1.0, stroke: float = 0, cap=True, blur: float = 0, add=False) -> skia.Paint:
    p = skia.Paint(AntiAlias=True)
    p.setColor(alpha(col(c), a))
    if stroke:
        p.setStyle(skia.Paint.kStroke_Style)
        p.setStrokeWidth(stroke)
        if cap:
            p.setStrokeCap(skia.Paint.kRound_Cap)
            p.setStrokeJoin(skia.Paint.kRound_Join)
    if blur:
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    if add:
        p.setBlendMode(skia.BlendMode.kPlus)
    return p


class Type:
    """Fonts come from files in the repository, never from the machine, so a render looks the same everywhere."""

    def __init__(self, lang: str) -> None:
        self.lang, self._cache = lang, {}
        self._prov, self._fc = tl.TypefaceFontProvider(), tl.FontCollection()
        self.fallback = []
        for name in dict.fromkeys(FACE[lang] + sum((v for k, v in FACE.items() if k != lang), ())):
            tf = skia.Typeface.MakeFromFile(str(FONTS / f"{name}.ttf"))
            if tf is None:
                raise FileNotFoundError(f"Font {name} is missing.")
            self._prov.registerTypeface(tf, name)
            self.fallback.append(name)
        self._fc.setDefaultFontManager(self._prov)
        self._uni = skia.Unicodes.ICU.Make()

    def para(self, runs, size: float, width: float, align: str = "left", lh: float | None = None, ls: float = 0.0):
        """runs: [(text, color, role)]"""
        key = (tuple((t, col(c), r) for t, c, r in runs), round(size, 1), round(width), align, lh, ls)
        p = self._cache.get(key)
        if p is None:
            st = tl.ParagraphStyle()
            st.setTextAlign({"left": tl.TextAlign.kLeft, "center": tl.TextAlign.kCenter, "right": tl.TextAlign.kRight}[align])
            b = tl.ParagraphBuilder(st, self._fc, self._uni)
            for (_, c, role), text in zip(runs, whole_words([r[0] for r in runs]) if self.lang == "ko" else [r[0] for r in runs]):
                ts = tl.TextStyle()
                ts.setFontFamilies([FACE[self.lang][ROLE[role]]] + self.fallback)
                ts.setFontSize(size)
                ts.setColor(col(c))
                ts.setLocale(LOCALE[self.lang])
                ts.setHeight(lh or LINE[self.lang])
                ts.setHeightOverride(True)
                if ls:
                    ts.setLetterSpacing(ls)
                b.pushStyle(ts)
                b.addText(text)
                b.pop()
            p = b.Build()
            p.layout(width)
            if len(self._cache) > 900:
                self._cache.clear()
            self._cache[key] = p
        return p


def whole_words(parts: list[str]) -> list[str]:
    """Korean may only break at spaces. The text engine breaks between any two syllables unless they are joined."""
    out, prev = [], " "
    for t in parts:
        r = ""
        for ch in t:
            if prev > "\u1100" and ch > "\u1100" or (prev not in " \n" and ch not in " \n" and max(prev, ch) > "\u1100"):
                r += "\u2060"
            r, prev = r + ch, ch
        out.append(r)
    return out


def p_line(p, size: float, lh: float) -> float:
    """Height of one line of this paragraph."""
    return size * lh


class Pen:
    def __init__(self, canvas: skia.Canvas, type_: Type, lang: str) -> None:
        self.c, self.type, self.lang, self.boxes, self.probe, self.beat = canvas, type_, lang, [], False, ""

    def fit(self, runs, size, width, lines, align="left", lh=None, min_size=34, ls=0.0):
        """Largest size that keeps the text within its lines and never splits a word."""
        lh_ = lh or LINE[self.lang]
        chosen = "".join(t for t, _, _ in runs).count("\n") + 1
        lines = chosen if chosen > 1 else lines  # a chosen break is kept: shrink, never re-wrap
        words = [w for t, _, _ in runs for w in (t.split() if self.lang != "ja" or "\u2060" in t else [])]
        while size > min_size:
            p = self.type.para(runs, size, width, align, lh, ls)
            tall = p.Height > (lines + 0.4) * p_line(p, size, lh_)
            wide = bool(words) and p.MinIntrinsicWidth > width + 1
            if not tall and not wide:
                break
            size -= 2
        return self.type.para(runs, size, width, align, lh, ls), size

    def balanced(self, runs, size, width, align="center"):
        """The narrowest width that keeps the same number of lines, so two lines end up about equal."""
        p = self.type.para(runs, size, width, align)
        if p.Height < 1.5 * size * LINE[self.lang]:
            return width
        lo, hi = max(width * 0.45, p.MinIntrinsicWidth), width
        while hi - lo > 6:
            mid = (lo + hi) / 2
            if self.type.para(runs, size, mid, align).Height > p.Height + 2:
                lo = mid
            else:
                hi = mid
        return hi

    def text(self, runs, x, y, width, size, role="label", align="left", lines=2, a=1.0, lh=None, ls=0.0, min_size=30, plate=None, anchor="top"):
        """Draw and record. Returns the box (x, y, w, h)."""
        if isinstance(runs, str):
            runs = [(runs, "moon", "bold")]
        p, size = self.fit(runs, size, width, lines, align, lh, min_size, ls)
        w, h = min(p.LongestLine, width), p.Height
        if anchor == "bottom":
            y -= h
        elif anchor == "middle":
            y -= h / 2
        bx = x if align == "left" else x + (width - w) / 2 if align == "center" else x + width - w
        if a > 0.004:
            if plate:
                px, py, r = plate.get("px", 26), plate.get("py", 14), plate.get("r", 22)
                self.c.drawRoundRect(skia.Rect.MakeLTRB(bx - px, y - py, bx + w + px, y + h + py), r, r, paint(plate.get("c", "night"), a * plate.get("a", 0.72)))
            if a < 0.996:
                self.c.saveLayerAlpha(None, int(255 * a))
            p.paint(self.c, x, y)
            if a < 0.996:
                self.c.restore()
        if self.probe and a > 0.5:
            self.boxes.append({"beat": self.beat, "role": role, "text": "".join(t for t, _, _ in runs), "size": size, "asked_lines": lines,
                               "box": [round(bx, 1), round(y, 1), round(w, 1), round(h, 1)], "overflow": p.Height > (max(lines, "".join(t for t, _, _ in runs).count("\n") + 1) + 0.4) * p_line(p, size, lh or LINE[self.lang]) or
                               (self.lang != "ja" and p.MinIntrinsicWidth > width + 1)})
        return bx, y, w, h

    def chip(self, s: str, x: float, y: float, c="mute", a: float = 1.0, size: float = 30, align="left", role="chip", width=900):
        return self.text([(s, c, "bold")], x, y, width, size, role, align, 1, a, plate={"px": 20, "py": 11, "r": 26, "c": "night", "a": 0.62}, ls=0.6, min_size=22)

    def rise(self, runs, x, y, width, size, k: float, **kw):
        """Text that rises into place behind a soft edge."""
        if k <= 0:
            return None
        self.c.save()
        self.c.translate(0, (1 - out(k)) * 46)
        r = self.text(runs, x, y, width, size, a=ramp(k, 0, 0.55), **kw)
        self.c.restore()
        return r


def wrap_path(points, closed=False) -> skia.Path:
    p = skia.Path()
    for i, (x, y) in enumerate(points):
        p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
    if closed:
        p.close()
    return p


def glow(c: skia.Canvas, x: float, y: float, r: float, color, a: float) -> None:
    k = col(color)
    sh = skia.GradientShader.MakeRadial(skia.Point(x, y), r, [alpha(k, a), alpha(k, a * 0.35), alpha(k, 0)], [0, 0.35, 1])
    p = skia.Paint(AntiAlias=True)
    p.setShader(sh)
    p.setBlendMode(skia.BlendMode.kPlus)
    c.drawCircle(x, y, r, p)


def hashf(n: int, seed: int = 0) -> float:
    x = math.sin(n * 127.1 + seed * 311.7) * 43758.5453
    return x - math.floor(x)
