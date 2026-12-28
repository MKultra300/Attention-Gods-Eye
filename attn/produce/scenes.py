"""Animated scenes. Each one draws a single idea from values in the plan; none of them holds a fact of its own."""
from __future__ import annotations

import math

import numpy as np
import skia

from .draw import C, H, W, alpha, back, clamp, col, glow, hashf, mixc, out, paint, ramp, wrap_path
from .plates import ortho

CUBIC = skia.SamplingOptions(skia.CubicResampler.Mitchell())
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
MIP = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)
AW, AH = 180, 320  # the aurora is soft, so it is drawn small and scaled up

AURORA = """
uniform float2 r; uniform float t; uniform float k; uniform float base;
float h(float2 p){ return fract(sin(dot(p, float2(127.1, 311.7))) * 43758.5453); }
float n(float2 p){ float2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
  return mix(mix(h(i), h(i+float2(1,0)), f.x), mix(h(i+float2(0,1)), h(i+float2(1,1)), f.x), f.y); }
half4 main(float2 p){
  float2 u = p / r; float3 c = float3(0);
  for (int i = 0; i < 3; i++) {
    float fi = float(i);
    float y0 = base - fi*0.085 + 0.055*sin(u.x*4.2 + t*0.32 + fi*1.7) + 0.05*(n(float2(u.x*3.0 + fi*7.0, t*0.16)) - 0.5);
    float d = y0 - u.y;
    float ray = 0.42 + 0.58*n(float2(u.x*34.0 + fi*13.0 + sin(t*0.2)*2.0, t*0.55 + fi));
    float up = d > 0.0 ? exp(-d*(6.0 + 2.5*fi)) : exp(d*70.0);
    float3 g = mix(float3(0.22, 1.0, 0.60), float3(0.55, 0.30, 1.0), clamp(d*2.9, 0.0, 1.0));
    c += g*up*ray*(0.80 - 0.18*fi);
  }
  c *= k; return half4(half3(c), 1.0);
}"""


def drift_light(c, x, y, r, color, a):
    k, p = col(color), skia.Paint()
    p.setShader(skia.GradientShader.MakeRadial(skia.Point(x, y), r, [alpha(k, a), alpha(k, a * 0.45), alpha(k, 0)], [0, 0.45, 1]))
    p.setBlendMode(skia.BlendMode.kPlus)
    p.setDither(True)
    c.drawRect(skia.Rect.MakeWH(W, H), p)


class Stage:
    """Everything a scene may use: pen, plates, plan values and the running time of the whole video."""

    def __init__(self, pen, images, meta, lang, style):
        self.pen, self.img, self.meta, self.lang, self.style, self.now = pen, images, meta, lang, style, 0.0
        eff = skia.RuntimeEffect.MakeForShader(AURORA)
        self._aur, self._small, self._sky, self._glow = eff, skia.Surface(AW, AH), (None, None), (None, None)
        self._scaled = {}
        rng = np.random.default_rng(11)
        self.stars = [(float(rng.uniform(0, W)), float(rng.uniform(0, H)), float(rng.uniform(0.7, 2.3)), float(rng.uniform(0.25, 0.95))) for _ in range(210)]

    @property
    def c(self):
        return self.pen.c

    def sky(self, top=0xFF05070F, low=0xFF101A3A, stars=1.0, drift=0.0, live=False):
        """Gradient and stars, redrawn ten times a second: enough for a twinkle, cheap enough to render."""
        key = (top, low, round(stars, 2), round(drift), int(self.now * 10))
        if self._sky[0] != key:
            s = self._sky[2] if len(self._sky) > 2 else skia.Surface(W, H)
            c = s.getCanvas()
            p = skia.Paint()
            p.setShader(skia.GradientShader.MakeLinear([skia.Point(0, 0), skia.Point(0, H)], [top, mixc(top, low, 0.5), low], [0, 0.55, 1]))
            c.drawRect(skia.Rect.MakeWH(W, H), p)
            if stars > 0:
                for i, (x, y, r, a) in enumerate(self.stars):
                    tw = 0.72 + 0.28 * math.sin(self.now * (0.8 + r) + i)
                    c.drawCircle((x + drift * r) % W, y, r, paint("moon", a * tw * stars))
            self._sky = (key, s.makeImageSnapshot(), s)
        self.c.drawImage(self._sky[1], 0, 0)
        if live:  # behind charts and tables: two slow lights, so a picture that waits for the voice still breathes
            for k, cc, a in ((0.0, "ice", 0.20), (math.pi, self.style.get("accent", "sun"), 0.15)):
                w = self.now * 0.62 + k
                drift_light(self.c, 540 + 470 * math.sin(w), 860 + 430 * math.cos(w * 0.8), 820, cc, a)

    def aurora(self, k: float, base: float = 0.62):
        if k <= 0.01:
            return
        key = (round(k, 2), base, int(self.now * 15))
        if self._glow[0] != key:
            b = skia.RuntimeShaderBuilder(self._aur)
            b.setUniform("r", [float(AW), float(AH)])
            b.setUniform("t", float(int(self.now * 15) / 15 * 1.6 + 3))
            b.setUniform("k", float(k))
            b.setUniform("base", float(base))
            p = skia.Paint()
            p.setShader(b.makeShader())
            self._small.getCanvas().drawRect(skia.Rect.MakeWH(AW, AH), p)
            self._glow = (key, self._small.makeImageSnapshot())
        q = skia.Paint()
        q.setBlendMode(skia.BlendMode.kPlus)
        self.c.drawImageRect(self._glow[1], skia.Rect.MakeWH(W, H), LINEAR, q)

    def sun(self, name, cx, cy, r, a=1.0, spin=0.0):
        im, m = self.img[name], self.meta[name]
        s = r / (m["r"] * im.width())
        self.c.save()
        self.c.translate(cx, cy)
        if spin:
            self.c.rotate(spin)
        self.c.scale(s, s)
        self.c.translate(-m["cx"] * im.width(), -m["cy"] * im.height())
        p = skia.Paint(AntiAlias=True)
        p.setAlphaf(clamp(a))
        self.c.drawImage(im, 0, 0, CUBIC if s > 1.15 else MIP, p)
        self.c.restore()

    def moon(self, cx, cy, r, a=1.0, halo=0.55, tilt=0.0, tint=None):
        if r < 1 or a <= 0:  # it may be growing from nothing
            return
        if halo:
            k, h = C["moon"], halo * a
            p = skia.Paint(AntiAlias=True)
            p.setShader(skia.GradientShader.MakeRadial(skia.Point(cx, cy), r * 2.5, [alpha(k, .62 * h), alpha(k, .40 * h), alpha(k, .17 * h), alpha(k, .05 * h), alpha(k, 0)], [0, .42, .56, .75, 1]))
            p.setBlendMode(skia.BlendMode.kPlus)
            self.c.drawCircle(cx, cy, r * 2.5, p)
        size = int(math.ceil(2 * r / 48) * 48)
        im = self._scaled.get(("moon", size))
        if im is None:  # shrink once with care, then draw cheaply
            im = self._scaled[("moon", size)] = self.img["moon"].resize(size, size, MIP)
        s = 2 * r / size
        self.c.save()
        self.c.translate(cx, cy)
        self.c.rotate(tilt)
        self.c.scale(s, s)
        p = skia.Paint(AntiAlias=True)
        p.setAlphaf(clamp(a))
        if tint:
            p.setColorFilter(skia.ColorFilters.Blend(tint, skia.BlendMode.kModulate))
        self.c.drawImage(im, -size / 2, -size / 2, LINEAR, p)
        self.c.restore()

    def earth(self, cx, cy, r, a=1.0):
        c = self.c
        glow(c, cx, cy, r * 1.9, "ice", 0.5 * a)
        p = skia.Paint(AntiAlias=True)
        p.setShader(skia.GradientShader.MakeRadial(skia.Point(cx - r * .35, cy - r * .35), r * 1.5, [0xFF8FD2FF, 0xFF2D74D6, 0xFF0B2559], [0, .5, 1]))
        p.setAlphaf(clamp(a))
        c.drawCircle(cx, cy, r, p)

    def headline(self, t, runs=None, y=262, size=None, a=1.0, lines=3):
        runs = runs if runs is not None else self.style.get("headline")
        if not runs:
            return
        size = size or {"en": 104, "vi": 92, "ko": 104, "ja": 98, "hi": 90}[self.lang]
        self.pen.rise([(s, c, "display") for s, c in runs], 72, y, 936, size, t / 0.42 if t >= 0 else 0, role="headline", lines=lines, ls=-1.5 if self.lang in ("en", "vi") else 0)

    def note(self, t, text, y=196):
        if text:
            self.pen.chip(text, 92, y, "mute", ramp(t, 0.05, 0.4), 27, role="note")

    def label(self, text, x, y, size=44, c="moon", a=1.0, align="left", width=700, role="label", lines=1, k="bold", plate=None, anchor="top"):
        return self.pen.text([(text, c, k)], x, y, width, size, role, align, lines, a, plate=plate, anchor=anchor)


def _ring(c, x, y, rx, ry, k, color, w=6):
    if k <= 0:
        return
    p = skia.Path()
    p.addArc(skia.Rect.MakeLTRB(x - rx, y - ry, x + rx, y + ry), -100, 359.9 * out(k))
    c.drawPath(p, paint(color, 0.95, w))


def _hole(st, name, cx, cy, r):
    h = st.meta[name]["hole"]
    return cx + h["x"] * r, cy - h["y"] * r, h["half_w"] * r, h["half_h"] * r


# scenes: fn(stage, t, dur, p) ------------------------------------------------------------------
def sun(st, t, dur, p):
    st.sky(stars=0.5)
    k = ramp(t, 0, max(dur, 0.1))
    r = 430 + 175 * k + 26 * math.exp(-t * 5)
    h = st.meta[p["plate"]]["hole"]
    cx, cy = 540 - h["x"] * r * k, 930 + h["y"] * r * k * 0.6
    glow(st.c, cx, cy, r * 1.75, "sun", 0.34)
    st.sun(p["plate"], cx, cy, r)
    hx, hy, rx, ry = _hole(st, p["plate"], cx, cy, r)
    _ring(st.c, hx, hy, rx * 1.18, ry * 1.12, (t - p.get("ring_at", 0.35)) / 0.7, "moon", 5)
    n, at = p.get("earths", 0), p.get("earths_at", 2.0)
    if n and t > at:
        d = r * 2 * p["earth_ratio"]
        x0 = hx - n * d / 2
        shown = int(clamp((t - at) / 0.9) * n + 0.5)
        for i in range(shown):
            kk = clamp((t - at) / 0.9 * n - i, 0, 1)
            st.c.drawCircle(x0 + (i + .5) * d, hy, d / 2 * 0.94 * back(kk), paint("ice"))
        a = ramp(t, at + 0.15, at + 0.5) if p.get("earths_label") else 0
        st.label(p.get("earths_label", "").replace("#", str(max(shown, 1))), 540 - 400, hy + ry * 1.12 + 26 if hy + ry * 1.12 < 1150 else hy - ry * 1.12 - 104, 50, "ice", a, "center", 800, "label", plate={"a": 0.66, "px": 24, "py": 10})
    st.headline(t if t > 0.02 else 0.42)
    st.note(t + 1, p.get("note"))


def sun_turn(st, t, dur, p):
    st.sky(stars=0.5)
    names, dates = p["plates"], p["dates"]
    n = len(names)
    at = [dur * f for f in p["steps"]] if p.get("steps") else [dur * i / n for i in range(n)]
    r, cx, cy = 392, 540, 880
    glow(st.c, cx, cy, r * 1.7, "sun", 0.30)
    pos = 0.0
    for i, nm in enumerate(names):
        a = 1.0 if i == 0 else ramp(t, at[i] - 0.16, at[i] + 0.16)
        st.sun(nm, cx, cy, r, a)
        pos = pos if i == 0 else pos + (i - pos) * ramp(t, at[i] - 0.2, at[i] + 0.25)
    i = min(int(pos + 0.5), n - 1)
    a, b, f = names[int(pos)], names[min(int(pos) + 1, n - 1)], pos - int(pos)
    A, B = _hole(st, a, cx, cy, r), _hole(st, b, cx, cy, r)
    hx, hy, rx, ry = (u * (1 - f) + v * f for u, v in zip(A, B))
    face = p.get("facing")
    hot = face is not None and i == face
    st.c.drawOval(skia.Rect.MakeLTRB(hx - rx * 1.2, hy - ry * 1.12, hx + rx * 1.2, hy + ry * 1.12), paint("aurora" if hot else "moon", 0.95, 6))
    y, x0, x1 = 1204 - 6, 190, 890
    st.c.drawLine(x0, y, x1, y, paint("line", 1, 6))
    st.c.drawLine(x0, y, x0 + (x1 - x0) * pos / (n - 1), y, paint("sun", 1, 6))
    for j, d in enumerate(dates):
        x = x0 + (x1 - x0) * j / (n - 1)
        on = j == i
        st.c.drawCircle(x, y, 15 if on else 10, paint("sun" if j <= pos + .1 else "line"))
        st.label(d, x - 150, y - 80, 40 if on else 33, "moon" if on else "mute", 1, "center", 300, plate={"a": 0.72, "px": 14, "py": 7, "r": 14})
    st.headline(t)
    st.note(t, p.get("note"))


def wind(st, t, dur, p):
    st.sky(stars=0.9, drift=t * 5)
    c = st.c
    sx, sy, sr = 150, 700, 330
    ex, ey, er = 838, 1130, 56
    glow(c, sx, sy, sr * 1.8, "sun", 0.4)
    st.sun(p["plate"], sx, sy, sr)
    reach = ramp(t, 0.15, min(dur * 0.62, 3.2)) * 1.06
    for i in range(150):  # fast wind along a curved front
        v = 0.55 + 0.45 * hashf(i, 1)
        s = (hashf(i, 2) + t * 0.26 * v) % 1.0
        if s > reach:
            continue
        off = (hashf(i, 3) - 0.5) * (150 + 210 * s)
        x = sx + sr * 0.35 + (ex - sx - sr * 0.35) * s
        y = sy + 40 + (ey - sy - 40) * s ** 1.55 + off
        a = math.sin(math.pi * min(1, s * 1.05 + 0.03)) * 0.9
        d = math.hypot(x - ex, y - ey)
        if d < er * 1.7:
            continue
        dx, dy = 1.0, 1.55 * (ey - sy) / (ex - sx) * max(s, 0.02) ** 0.55
        m = math.hypot(dx, dy)
        ln = 20 + 26 * v
        c.drawLine(x, y, x - dx / m * ln, y - dy / m * ln, paint(mixc(col("sun"), col("core"), hashf(i, 4)), a, 3.2 + 2 * v))
    st.earth(ex, ey, er)
    hit = ramp(t, min(dur * 0.62, 3.2), min(dur * 0.62, 3.2) + 0.6)
    if hit > 0:
        for j in range(3):
            pth = skia.Path()
            pth.addArc(skia.Rect.MakeLTRB(ex - er * (1.5 + .35 * j), ey - er * (1.5 + .35 * j), ex + er * (1.5 + .35 * j), ey + er * (1.5 + .35 * j)), 130, 110)
            c.drawPath(pth, paint("aurora", hit * (0.9 - .25 * j), 6 - j))
    st.label(p["to"], ex - 150, ey + er + 22, 40, "ice", 1, "center", 300)
    if p.get("big"):
        st.label(p["big"], 570, 610, 84, "sun", ramp(t, 0.5, 0.9), "left", 440, "figure", 2, "display")
    st.headline(t)
    st.note(t, p.get("note"))


def scale(st, t, dur, p):
    st.sky(stars=0.6, live=True)
    st.aurora(0.42 * ramp(t, 0.2, 1.2), 0.98)
    n, v = p["levels"], p["value"]
    x, w, h0, gap, y1 = 150, 690, 112, 20, 1210
    for i in range(1, n + 1):
        k = out((t - 0.10 - 0.07 * i) / 0.5)
        if k <= 0:
            continue
        y = y1 - i * (h0 + gap)
        on = i == v
        ww = w * (0.46 + 0.54 * i / n)
        c1 = [C["aurora"], C["ice"], C["sun"], C["coral"], C["coral"]][min(i - 1, 4)]
        st.c.drawRoundRect(skia.Rect.MakeXYWH(x, y, ww * k, h0), 24, 24, paint(c1 if on else "ink", 1.0 if on else 0.92))
        st.c.drawRoundRect(skia.Rect.MakeXYWH(x, y, ww * k, h0), 24, 24, paint(c1, 1.0 if on else 0.35, 3))
        st.label(p["letters"][i - 1] if p.get("letters") else f"{p['prefix']}{i}", x + 30, y + h0 / 2, 58, "night" if on else "mute", k, "left", 130, "label", 1, "display", anchor="middle")
        st.label(p["names"][i - 1], x + 150, y + h0 / 2, 44, "night" if on else "mute", k, "left", ww - 170, "label", 1, anchor="middle")
    if t > 0.7:
        y = y1 - v * (h0 + gap) + h0 / 2
        ww = w * (0.46 + 0.54 * v / n)
        q = out((t - 0.7) / 0.4)
        px = x + ww + 40 + (1 - q) * 60
        c = st.c
        c.drawPath(wrap_path([(px, y), (px + 34, y - 24), (px + 34, y + 24)], True), paint("aurora", q))
        if p.get("tag"):
            st.label(p["tag"], px + 52, y, 42, "aurora", q, "left", 1000 - px - 52, "label", 2, anchor="middle")
    st.headline(t)
    st.note(t, p.get("note"))


def bars(st, t, dur, p):
    st.sky(stars=0.45, live=True)
    b, mx = p["bars"], p["max"]
    n, x0, x1, y0, y1 = len(b), 110, 970, 660, 1130
    bw = (x1 - x0) / n
    c = st.c
    th = p.get("threshold")
    fy = lambda v: y1 - (y1 - y0) * v / mx
    c.drawLine(x0, y1, x1, y1, paint("line", 1, 4))
    for i, q in enumerate(b):
        k = back((t - 0.12 - 0.05 * i) / 0.55) if t > 0.12 + 0.05 * i else 0
        hot = bool(q.get("hot"))
        x, y = x0 + bw * i + 9, y1 - (y1 - fy(q["v"])) * k
        cc = p.get("hot_color", "aurora") if hot else q.get("color", "line")
        pulse = 0.5 + 0.5 * math.sin(t * 5) if hot and t > 1 else 0
        if hot:
            glow(c, x + bw / 2 - 9, y + 30, 170, cc, 0.24 + 0.14 * pulse)
        c.drawRoundRect(skia.Rect.MakeLTRB(x, y, x + bw - 18, y1), 12, 12, paint(cc, 1))
        if hot and k > 0.5:  # light moves through the bar that matters, so the chart never stands still
            _curtain(c, x, y, x + bw - 18, y1, t)
        a = ramp(t, 0.35 + 0.05 * i, 0.6 + 0.05 * i)
        if q.get("label"):
            st.label(q["label"], x - 30, y1 + 14, 34 if hot else 27, "moon" if hot else "mute", a, "center", bw + 42, "axis", 2)
        if q.get("value"):
            st.label(q["value"], x - 40, y - 16, 44 if hot else 32, "moon" if hot else "mute", a, "center", bw + 62, "figure", 1, anchor="bottom")
    if th:
        y, a = fy(th["v"]), ramp(t, 0.5, 0.9)
        dash = paint("sun", 0.9 * a, 4)
        dash.setPathEffect(skia.DashPathEffect.Make([16, 14], 0))
        c.drawLine(x0, y, x0 + (x1 - x0) * a, y, dash)
        st.label(th["label"], x0, y - 12, 32, "sun", a, "left", 420, "label", 1, anchor="bottom")
    st.headline(t)
    st.note(t, p.get("note"))


def _curtain(c, x0, y0, x1, y1, t):
    """Slow vertical rays inside a box, like the folds of an aurora."""
    c.save()
    c.clipRRect(skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(x0, y0, x1, y1), 12, 12), True)
    w = x1 - x0
    for i in range(5):
        x = x0 + w * ((i * 0.27 + t * (0.10 + 0.035 * (i % 3))) % 1.3 - 0.15)
        ww, a = w * (0.16 + 0.05 * (i % 2)), 0.26 + 0.12 * math.sin(t * 1.7 + i * 2.1)
        q = skia.Paint(AntiAlias=True)
        q.setShader(skia.GradientShader.MakeLinear([skia.Point(x - ww, 0), skia.Point(x + ww, 0)], [alpha(C["white"], 0), alpha(C["white"], a), alpha(C["white"], 0)], [0, .5, 1]))
        c.drawRect(skia.Rect.MakeLTRB(x - ww, y0, x + ww, y1), q)
    c.restore()


def line(st, t, dur, p):
    st.sky(stars=0.45, live=True)
    v, mx, mn = p["values"], p["max"], p.get("min", 0)
    x0, x1, y0, y1 = 120, 950, 640, 1130
    c, n = st.c, len(v)
    pt = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * (q - mn) / (mx - mn)) for i, q in enumerate(v)]
    k = ramp(t, 0.15, min(2.2, dur * 0.6)) * (n - 1)
    c.drawLine(x0, y1, x1, y1, paint("line", 1, 4))
    done = int(k)
    shown = pt[: done + 1]
    if done < n - 1:
        f = k - done
        shown = shown + [(pt[done][0] + (pt[done + 1][0] - pt[done][0]) * f, pt[done][1] + (pt[done + 1][1] - pt[done][1]) * f)]
    if len(shown) > 1:
        fill = wrap_path(shown + [(shown[-1][0], y1), (x0, y1)], True)
        q = skia.Paint(AntiAlias=True)
        q.setShader(skia.GradientShader.MakeLinear([skia.Point(0, y0), skia.Point(0, y1)], [alpha(C["sun"], .45), alpha(C["sun"], 0.02)]))
        c.drawPath(fill, q)
        c.drawPath(wrap_path(shown), paint("sun", 1, 9))
    glow(c, *shown[-1], 90, "sun", 0.6)
    c.drawCircle(*shown[-1], 14, paint("core"))
    for i, lb in enumerate(p.get("labels", [])):
        if lb:
            st.label(lb, pt[i][0] - 120, y1 + 16, 32, "mute", ramp(t, 0.2, 0.6), "center", 240, "axis")
    for i, text in p.get("marks", []):
        a = ramp(k, i - 0.4, i)
        if a > 0:
            st.label(text, clamp(pt[i][0] - 170, 60, 640), pt[i][1] - 34, 50, "moon", a, "center", 340, "figure", 1, "display", anchor="bottom")
    st.headline(t)
    st.note(t, p.get("note"))


def globe(st, t, dur, p):
    st.sky(stars=0.5)
    m, im, c = st.meta[p["plate"]], st.img[p["plate"]], st.c
    z = 1.0 + 0.07 * ramp(t, 0, dur)
    oy = p.get("dy", 0)
    fx, fy = p.get("focus", [540, 1000])
    c.save()
    c.translate(fx, fy)
    c.scale(z, z)
    c.translate(-fx, -fy)
    c.save()
    c.translate(0, oy)
    c.drawImage(im, 0, 0, LINEAR)
    c.restore()

    def pos(la, lo):
        x, y, cs = ortho(np.array([la]), np.array([lo]), m["lat0"], m["lon0"])
        return m["cx"] + float(x[0]) * m["radius"], oy + m["cy"] + float(y[0]) * m["radius"], float(cs[0])
    if p.get("line"):
        pts = [pos(*q) for q in p["line"]]
        pts = [(x, y) for x, y, cs in pts if cs > 0.05]
        k = ramp(t, 0.15, 1.15)
        pts = pts[: max(2, int(len(pts) * k))]
        path = wrap_path(pts)
        for wd, a in ((130, 0.10), (84, 0.14), (40, 0.22)):
            q = paint("aurora", a * (0.85 + 0.15 * math.sin(t * 2.2 + wd)), wd, add=True, blur=wd / 5)
            c.save()
            c.translate(0, -wd * 0.42)
            c.drawPath(path, q)
            c.restore()
        c.drawPath(path, paint("aurora", 0.95, 5))
    for i, q in enumerate(p.get("pins", [])):
        at = q.get("at", 0.8 + 0.35 * i)
        if t < at:
            continue
        x, y, _ = pos(q["lat"], q["lon"])
        k = back((t - at) / 0.4)
        ring = ((t - at) * 0.8) % 1
        c.drawCircle(x, y, 14 + 40 * ring, paint("sun", 0.6 * (1 - ring), 4))
        c.drawCircle(x, y, 13 * k, paint("sun"))
        c.drawCircle(x, y, 5 * k, paint("night"))
        st.label(q["label"], x + q.get("dx", 26), y + q.get("dy", -24), 38, "moon", ramp(t, at, at + 0.25), "left", q.get("w", 420), "label", 1, plate={"a": 0.72, "px": 16, "py": 8, "r": 14})
    c.restore()
    top = skia.Paint()
    top.setShader(skia.GradientShader.MakeLinear([skia.Point(0, 150), skia.Point(0, 640)], [0xF205070F, 0x0005070F]))
    c.drawRect(skia.Rect.MakeWH(W, 640), top)
    if p.get("line_label"):
        st.label(p["line_label"], 92, p.get("line_label_y", 1200), 34, "aurora", ramp(t, 0.9, 1.3), "left", 760, "label", 1, plate={"a": 0.7, "px": 18, "py": 9, "r": 16})
    st.headline(t)
    st.note(t, p.get("note"))


def _hills(st, y=1500, seed=3, c1=0xFF070A16):
    pts = [(0, H)]
    for i in range(0, 25):
        x = W * i / 24
        pts.append((x, y - 46 * math.sin(i * 0.55 + seed) - 30 * math.sin(i * 1.31 + seed * 2) + 24 * hashf(i, seed)))
    pts.append((W, H))
    st.c.drawPath(wrap_path(pts, True), paint(c1))
    for i in range(34):  # a line of firs
        x, hh = W * hashf(i, seed + 5), 54 + 78 * hashf(i, seed + 6)
        yy = y - 46 * math.sin(x / W * 24 * 0.55 + seed) - 30 * math.sin(x / W * 24 * 1.31 + seed * 2) + 20
        st.c.drawPath(wrap_path([(x, yy - hh), (x - hh * .22, yy), (x + hh * .22, yy)], True), paint(c1))


def moon(st, t, dur, p):
    k = ramp(t, 0, dur)
    drown = ramp(t, p.get("drown_at", 0.5), p.get("drown_at", 0.5) + 1.6) if p.get("aurora") else 0
    st.sky(0xFF060A18, mixc(0xFF12204A, 0xFF33447A, drown), stars=0.9 - 0.6 * drown)
    if p.get("aurora"):
        st.aurora(1.05 * (1 - 0.86 * drown), 0.72)
    r = p.get("r", 262) * (1 + 0.06 * k)
    y = p.get("y0", 1330) + (p.get("y1", 800) - p.get("y0", 1330)) * out(clamp((t + 0.35) / min(dur, 2.2)))
    if p.get("new"):  # a new Moon: a dark disc with a thin rim of light
        glow(st.c, p.get("x", 540), y, r * 1.7, "ice", 0.34)
        st.moon(p.get("x", 540), y, r, 1, 0, -8 + 4 * k, tint=0xFF262C44)
        st.c.drawCircle(p.get("x", 540), y, r, paint("moon", 0.5 + 0.12 * math.sin(t * 2), 3))
    else:
        st.moon(p.get("x", 540), y, r, 1, 0.9, -8 + 4 * k)
    _hills(st, p.get("ground", 1560))
    if p.get("figure"):
        fy, at = p.get("fig_y", 1100), p.get("fig_at", 0.7)
        st.label(p["figure"], 90, fy, 88, "moon", ramp(t, at, at + 0.4), "center", 900, "figure", 1, "display", plate={"a": 0.5, "px": 30, "py": 6})
        st.label(p.get("figure_sub", ""), 90, fy + 112, 38, "moon", ramp(t, at + 0.15, at + 0.55), "center", 900, "label", 1, plate={"a": 0.5, "px": 20, "py": 6, "r": 16})
    st.headline(t)
    st.note(t, p.get("note"))


def compare(st, t, dur, p):
    """Two Moons at true relative size."""
    st.sky(stars=0.7, live=True)
    big, ratio = p.get("r", 222), p["ratio"]
    k = out((t - 0.1) / 0.6)
    y = p.get("y", 826)
    st.moon(300, y, big * ratio * k, 1, 0.35, -8)
    st.moon(748, y, big * out((t - 0.45) / 0.6), 1, 0.8, -8)
    for x, lb, sub, c, a in ((300, p["left"], p["left_sub"], "mute", ramp(t, 0.3, 0.7)), (748, p["right"], p["right_sub"], "sun", ramp(t, 0.8, 1.2))):
        if not lb:
            continue
        st.label(lb, x - 215, y + big + 40, 44, c, a, "center", 430, "label", 2)
        st.label(sub, x - 215, y + big + 98, 40, "moon", a, "center", 430, "figure", 1)
    if p.get("figure"):
        st.label(p["figure"], 90, y + big + 156, 64, "sun", ramp(t, 1.2, 1.6), "center", 900, "figure", 1, "display")
    st.headline(t)
    st.note(t, p.get("note"))


def _icon(c, kind, x, y, s, color):
    p, f = paint(color, 1, 6), paint(color)
    if kind == "roof":
        c.drawPath(wrap_path([(x - s, y + s * .1), (x, y - s * .75), (x + s, y + s * .1)]), p)
        c.drawPath(wrap_path([(x - s * .66, y), (x - s * .66, y + s * .75), (x + s * .66, y + s * .75), (x + s * .66, y)]), p)
    elif kind == "north":
        c.drawCircle(x, y, s * .92, p)
        c.drawPath(wrap_path([(x, y - s * .68), (x + s * .26, y + s * .1), (x - s * .26, y + s * .1)], True), f)
        c.drawPath(wrap_path([(x, y + s * .68), (x + s * .26, y + s * .1), (x - s * .26, y + s * .1)], True), paint(color, 0.35))
    elif kind == "phone":
        c.drawRoundRect(skia.Rect.MakeLTRB(x - s * .5, y - s * .9, x + s * .5, y + s * .9), 13, 13, p)
        c.drawCircle(x, y - s * .15, s * .26, f)
    elif kind == "clock":
        c.drawCircle(x, y, s * .9, p)
        c.drawPath(wrap_path([(x, y - s * .55), (x, y), (x + s * .38, y + s * .22)]), p)
    elif kind == "moon":
        c.drawCircle(x, y, s * .85, f)
    elif kind == "check":
        c.drawPath(wrap_path([(x - s * .7, y), (x - s * .15, y + s * .55), (x + s * .75, y - s * .55)]), paint(color, 1, 9))


def tips(st, t, dur, p):
    st.sky(0xFF060A18, 0xFF15305A, stars=0.8)
    st.aurora(0.95 * ramp(t, 0.1, 1.0), 0.86)
    if p.get("moon", True):
        st.moon(842, 640, 78, 1, 1.0, -8)
        if p.get("roof", True):  # the roof slides over the Moon
            k = out((t - p.get("roof_at", 0.9)) / 0.9)
            x = 1330 - 530 * k
            st.c.drawPath(wrap_path([(x - 210, 760), (x + 60, 520), (x + 330, 760), (x + 330, 900), (x - 210, 900)], True), paint(0xFF070A16))
    _hills(st, 1330, 5)
    st.c.drawRect(skia.Rect.MakeLTRB(0, 1330, W, H), paint(0xFF070A16))
    for i, q in enumerate(p["items"]):
        at = q.get("at", 0.2 + i * max(0.6, (dur - 1.0) / len(p["items"])))
        k = out((t - at) / 0.45)
        if k <= 0:
            continue
        y = 700 + i * 152 if not p.get("low") else 860 + i * 140
        x = 84 - (1 - k) * 120
        st.c.drawRoundRect(skia.Rect.MakeLTRB(x, y, x + 760, y + 124), 30, 30, paint(0xFF0B1226, 0.86 * k))
        st.c.drawRoundRect(skia.Rect.MakeLTRB(x, y, x + 760, y + 124), 30, 30, paint("aurora", 0.55 * k, 3))
        _icon(st.c, q["icon"], x + 70, y + 62, 34, alpha(C["aurora"], k))
        st.label(q["text"], x + 134, y + 62, 46, "moon", k, "left", 600, "label", 2, anchor="middle")
    st.headline(t)
    st.note(t, p.get("note"))


def dots(st, t, dur, p):
    st.sky(stars=0.6, live=True)
    st.aurora(0.5 * ramp(t, 0.3, 1.4), 1.0)
    n, k = p["n"], p["k"]
    cols = 5
    for i in range(n):
        x, y = 190 + (i % cols) * 175, 760 + (i // cols) * 190
        a = out((t - 0.05 * i) / 0.35)
        on = i < k and t > 0.6 + 0.16 * i
        r = 62 * a
        if on:
            q = clamp((t - 0.6 - 0.16 * i) / 0.3)
            glow(st.c, x, y, 130, "aurora", 0.5 * (1 - q * 0.4))
            st.c.drawCircle(x, y, r * (1 + 0.16 * math.sin(math.pi * q)), paint("aurora"))
        else:
            st.c.drawCircle(x, y, r, paint("ink"))
            st.c.drawCircle(x, y, r, paint("line", 1, 4))
    st.label(p["figure"], 90, 1064, 96, "aurora", ramp(t, 0.9, 1.3), "center", 900, "figure", 1, "display")
    if p.get("sub"):
        st.label(p["sub"], 90, 1188, 40, "mute", ramp(t, 1.0, 1.4), "center", 900, "label", 1)
    st.headline(t)
    st.note(t, p.get("note"))


def rows(st, t, dur, p):
    """A short table: places and times, or dates."""
    st.sky(0xFF060A18, 0xFF1B2A57, stars=0.8, live=True)
    if p.get("moon"):
        st.moon(880, 1240, 210, 0.55, 0.7, -8)
    y0, hh = p.get("y", 640), p.get("h", 118)
    for i, q in enumerate(p["rows"]):
        k = out((t - 0.15 - 0.16 * i) / 0.45)
        if k <= 0:
            continue
        y, hot = y0 + i * (hh + 16), bool(q.get("hot"))
        st.c.drawRoundRect(skia.Rect.MakeLTRB(84, y, 84 + 868 * k, y + hh), 26, 26, paint("sun" if hot else "ink", 0.96))
        st.label(q["left"], 120, y + hh / 2, 46, "night" if hot else "moon", k, "left", 500, "label", 1, anchor="middle")
        st.label(q["right"], 560, y + hh / 2, 54, "night" if hot else "sun", k, "right", 356, "figure", 1, "display", anchor="middle")
    st.headline(t)
    st.note(t, p.get("note"))


def outro(st, t, dur, p):
    st.sky(0xFF05070F, 0xFF16244E, stars=0.9)
    if p.get("plate"):
        glow(st.c, 540, 820, 250 * 1.75, "sun", 0.36 + 0.05 * math.sin(t * 2))
        st.sun(p["plate"], 540, 820, 250 * (1 + 0.03 * ramp(t, 0, max(dur, 0.1))))
    elif p.get("new"):
        glow(st.c, 540, 820, 250 * 1.7, "ice", 0.36 + 0.05 * math.sin(t * 2))
        st.moon(540, 820, 250, 1, 0, -8 + t, tint=0xFF262C44)
        st.c.drawCircle(540, 820, 250, paint("moon", 0.5 + 0.12 * math.sin(t * 2), 3))
    else:
        st.aurora(0.55, 0.98)
        st.moon(540, 820, 250, 1, 1.0, -8 + t)
    st.headline(t)
    st.label(p["brand"], 90, 1120, 58, "sun", ramp(t, 0.2, 0.6), "center", 900, "label", 1, "display")
    if p.get("sub"):
        st.label(p["sub"], 90, 1196, 34, "mute", ramp(t, 0.35, 0.8), "center", 900, "label", 2)
    st.note(t, p.get("note"))


def figure(st, t, dur, p):
    """One big number and what it means."""
    st.sky(0xFF05070F, 0xFF1A2450, stars=0.7, live=True)
    if p.get("back") == "moon":
        st.moon(540, 860, 330 * (1 + 0.05 * ramp(t, 0, dur)), 0.42, 0.9, -8)
    else:
        glow(st.c, 540, 880, 420 + 24 * math.sin(t * 2), "sun", 0.42)
    st.label(p["figure"], 60, 760, 250, "sun", ramp(t, 0.15, 0.5), "center", 960, "figure", 1, "display")
    st.label(p["sub"], 100, 1080, 50, "moon", ramp(t, 0.45, 0.85), "center", 880, "label", 2)
    st.headline(t)
    st.note(t, p.get("note"))


def midnight(st, t, dur, p):
    """The same instant on three clocks, left and right of midnight."""
    st.sky(0xFF060A18, 0xFF1B2A57, stars=0.8, live=True)
    c, x0, x1, mid = st.c, 110, 970, 540
    c.drawRoundRect(skia.Rect.MakeLTRB(x0 - 30, 590, mid, 1190), 26, 26, paint("ink", 0.9))
    c.drawRoundRect(skia.Rect.MakeLTRB(mid, 590, x1 + 30, 1190), 26, 26, paint(0xFF3A2A14, 0.9))
    st.label(p["left"], x0, 612, 46, "mute", 1, "left", 400, "axis", 1)
    st.label(p["right"], mid + 20, 612, 46, "sun", 1, "right", 410, "axis", 1)
    dash = paint("sun", 0.9, 5)
    dash.setPathEffect(skia.DashPathEffect.Make([18, 14], 0))
    c.drawLine(mid, 590, mid, 1190, dash)
    for i, m in enumerate(p["marks"]):
        k = out((t - 0.3 - 0.35 * i) / 0.6)
        if k <= 0:
            continue
        x, y, hot = mid + (x1 - mid) * clamp(m["minutes"] / 90, -1, 1) * k, 740 + i * 160, m.get("hot") or m["minutes"] >= 0
        cc = "sun" if hot else "ice"
        c.drawLine(mid, y, x, y, paint(cc, 0.8, 6))
        glow(c, x, y, 70, cc, 0.5)
        c.drawCircle(x, y, 17, paint(cc))
        right = m["minutes"] < 0
        st.label(m["name"], mid + 24 if right else x0 - 10, y - 44, 40, "moon", ramp(t, 0.4 + 0.35 * i, 0.8 + 0.35 * i), "left" if right else "right", 400, "label", 1)
        st.label(m["time"], mid + 24 if right else x0 - 10, y + 4, 40, cc, ramp(t, 0.5 + 0.35 * i, 0.9 + 0.35 * i), "left" if right else "right", 400, "figure", 1)
    st.headline(t)
    st.note(t, p.get("note"))


def dawn(st, t, dur, p):
    """A late sunrise behind hills."""
    k = ramp(t, 0, max(dur, 1)) * (1.0 if p.get("late") else 0.55)
    st.sky(0xFF060A1C, mixc(0xFF2A1E3C, 0xFFB4552A, k), stars=0.8 * (1 - k))
    y = 1240 - 270 * k
    glow(st.c, 540, y, 620, "sun", 0.35 + 0.45 * k)
    st.c.drawCircle(540, y, 120, paint("core", 0.55 + 0.45 * k))
    _hills(st, 1240, 5, 0xFF05070F)
    if p.get("brand"):
        st.label(p["brand"], 90, 700, 58, "sun", ramp(t, 0.2, 0.6), "center", 900, "label", 1, "display")
        st.label(p["sub"], 90, 776, 34, "moon", ramp(t, 0.35, 0.8), "center", 900, "label", 2)
    st.headline(t)
    st.note(t, p.get("note"))


SCENES = {f.__name__: f for f in (sun, sun_turn, wind, scale, bars, line, globe, moon, compare, tips, dots, rows, outro, figure, midnight, dawn)}


def captions(st, t, caps):
    """The spoken words, with the current one lit."""
    for cap in caps:
        if cap["t0"] <= t < cap["t1"]:
            break
    else:
        return
    w, glue = cap["words"], "\u200b" if st.lang == "ja" else " "
    to = {"hi": "से", "vi": "đến", "en": "to"}.get(st.lang)  # a span of two times may break after its “to”

    def keep(s: str) -> str:  # a line may break between words, never inside a date, a time or a phrase
        if st.lang == "ja":
            return "\u2060".join(s)
        s = s.replace(" ", "\u00a0")
        return s.replace(f"\u00a0{to}\u00a0", f"\u00a0{to} ") if to else s
    now = max((i for i, q in enumerate(w) if q["t0"] <= t), default=0)
    accent = st.style.get("accent", "sun")
    size = {"en": 74, "vi": 68, "ko": 74, "ja": 70, "hi": 70}[st.lang]
    runs, prev = [], None
    for i, q in enumerate(w):
        cc = accent if i == now else "white"
        runs.append((keep(q["text"]) + (glue if i < len(w) - 1 else ""), cc, "display"))
    full = [("".join(r[0] for r in runs), "white", "display")]
    _, size = st.pen.fit(full, size, 836, 2, "center", None, 44)
    room = st.pen.balanced(full, size, 836)
    para = st.pen.type.para(full, size, room, "center")
    hh = para.Height
    y = 1392 - hh / 2
    pop = 0.94 + 0.06 * out((t - cap["t0"]) / 0.14)
    c = st.c
    c.save()
    c.translate(504, 1392)
    c.scale(pop, pop)
    c.translate(-504, -1392)
    wd = min(para.LongestLine, 836)
    c.drawRoundRect(skia.Rect.MakeLTRB(504 - wd / 2 - 30, y - 16, 504 + wd / 2 + 30, y + hh + 16), 26, 26, paint(0xFF05070F, 0.66))
    st.pen.type.para(runs, size, room, "center").paint(c, 504 - room / 2, y)
    c.restore()
    if st.pen.probe:
        st.pen.boxes.append({"beat": st.pen.beat, "role": "caption", "text": full[0][0].replace("\u2060", "").replace("\u200b", "").replace("\u00a0", " "), "size": size, "asked_lines": 2,
                             "box": [504 - wd / 2, y, wd, hh], "overflow": hh > 2 * size * 1.5 or para.MinIntrinsicWidth > 838, "t": round(t, 2)})
