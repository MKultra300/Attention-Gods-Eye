"""Draws the icon of the app in every size: .venv-media/bin/python tools/icon.py [folder]. Needed only when the drawing changes.

An eye in a midnight tile, and its iris is the living Earth. The coasts and the cities are the real ones, and so is the light: the longest day of
the year at 14:00 UTC, when it is evening in India, Vietnam, Korea and Japan. A small size is a drawing of its own: fewer things, thicker lids, more day."""
from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

import numpy as np
import skia

ROOT = Path(__file__).resolve().parent.parent
W, H = 8192, 4096  # the map of the world the globe is painted with
VIEW = (84, 17)  # who looks, stands above the south of India
PEOPLE = {1: 130, 2: 500, 3: 2400, 4: 14000}  # thousands, for the four sizes of city the globe knows
KINDS = {"ic11": 32, "ic12": 64, "ic07": 128, "ic13": 256, "ic08": 256, "ic14": 512, "ic09": 512, "ic10": 1024}  # what a Mac wants in one file
DAWN = [("#ffffff", 0), ("#fff1cb", .15), ("#ffce72", .33), ("#ff9c48", .47), ("#e9786a", .57), ("#9a74cf", .67), ("#5283dc", .79), ("#2c62ad", .90), ("#214d8c", 1)]
AIR = dict(deep="#0a3c8c", sea="#1f8fe0", air="#b4ebff", shore="#c4862f", land="#ffeab8", nsea="#040c20", nland="#142c58", lamp="#ffa526", core="#ffdf96")
# Measures on a sheet of 1024 whose tile fills 824: half the eye's width, its two arches, the iris, how far it looks up, how much thicker the lids are at the corner, above, below.
LARGE = dict(hour=14, a=328, up=212, lo=204, r=210, look=-7, lids=(18, 22, 11), star=.25, lamps=1.2, spread=1.5, shade=.75, ground=("#1c4678", "#0b2142", "#040a17"))
MIDDLE = {**LARGE, "hour": 13.4, "a": 340, "up": 230, "lo": 222, "r": 226, "lids": (24, 32, 20), "star": .32, "lamps": 1.4, "spread": 2.6, "shade": .6, "ground": ("#24599a", "#0f2d58", "#06122a")}
SMALL = {**MIDDLE, "hour": 12.6, "a": 346, "up": 252, "lo": 244, "r": 240, "lids": (36, 50, 38), "star": .40, "lamps": 1.5, "spread": 4.5, "shade": .4, "ground": ("#2a67ab", "#123668", "#081a3a")}


def look_of(px: int) -> dict:
    return SMALL if px <= 32 else MIDDLE if px <= 64 else LARGE


def rgb(s: str) -> np.ndarray:
    return np.array([int(s[i:i + 2], 16) / 255 for i in (1, 3, 5)], np.float32)


def ink(s: str, a: float = 1.0) -> int:
    return skia.Color4f(*rgb(s), a).toColor()


def step(a: float, b: float, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def mix(a, b, t):
    return a + (b - a) * t[..., None]


def light(hour: float) -> tuple[float, float, float]:
    """Where the Sun stands at this hour of the longest day, seen by who looks: to the right, up, towards the eye."""
    d, dl, b = math.radians(23.4), math.radians((12 - hour) * 15 - VIEW[0]), math.radians(VIEW[1])
    return (math.cos(d) * math.sin(dl), math.sin(d) * math.cos(b) - math.cos(d) * math.cos(dl) * math.sin(b), math.sin(d) * math.sin(b) + math.cos(d) * math.cos(dl) * math.cos(b))


# the world ------------------------------------------------------------------------------------------------------------------------------
def countries() -> list[list[list[tuple[float, float]]]]:
    """The outlines. A coast that crosses the date line goes on beyond the edge of the map instead of running back over it."""
    out = []
    for c in json.loads((ROOT / "assets/geo/countries-50m.json").read_text("utf-8"))["countries"]:
        rings = []
        for r in c["rings"]:
            ring, off = [], 0
            for i, (lon, lat) in enumerate(r):
                if i and abs(lon - r[i - 1][0]) > 180:
                    off += 360 if lon < r[i - 1][0] else -360
                ring.append((lon + off, lat))
            rings.append(ring)
        out.append(rings)
    return out


def cities() -> list[tuple[float, float, int]]:
    """The cities that shine on the app's own globe, the largest first: where they lie, and roughly how many thousand people live there."""
    c = json.loads((ROOT / "web/vendor/cities.json").read_text("utf-8"))["cities"]
    return sorted(zip(c[::3], c[1::3], (PEOPLE[n] for n in c[2::3])), key=lambda q: -q[2])


def sheet(draw) -> np.ndarray:
    s = skia.Surface(W, H)
    s.getCanvas().clear(skia.ColorBLACK)
    draw(s.getCanvas())
    return s.makeImageSnapshot().toarray()[:, :, 0].astype(np.float32) / 255


def world() -> dict[str, np.ndarray]:
    """Four maps in shades of grey: land, land without sharp edges, the lights of the cities, their shine."""
    def land(c):
        for rings in countries():
            p = skia.Path()
            p.setFillType(skia.PathFillType.kEvenOdd)
            for r in rings:
                for s in ((0, -360, 360) if any(abs(x) > 180 for x, _ in r) else (0,)):
                    p.addPoly([skia.Point((x + s + 180) / 360 * W, (90 - y) / 180 * H) for x, y in r], True)
            c.drawPath(p, skia.Paint(AntiAlias=True, Color=skia.ColorWHITE))
            c.drawPath(p, skia.Paint(AntiAlias=True, Color=skia.ColorWHITE, Style=skia.Paint.kStroke_Style, StrokeWidth=1.6))

    def lamps(c):
        for lon, lat, n in cities():
            v = min(255, int(120 + 57 * math.log10(n / 60)))
            c.save()
            c.translate((lon + 180) / 360 * W, (90 - lat) / 180 * H)
            c.scale(1 / math.cos(math.radians(lat)), 1)
            c.drawCircle(0, 0, .9 + .0016 * math.sqrt(n * 1000), skia.Paint(AntiAlias=True, Color=skia.Color(v, v, v)))
            c.restore()

    def soft(m, s):
        i = skia.Image.fromarray(np.dstack([(m * 255).astype(np.uint8)] * 3 + [np.full(m.shape, 255, np.uint8)]), colorType=skia.kRGBA_8888_ColorType)
        return sheet(lambda c: c.drawImage(i, 0, 0, skia.SamplingOptions(), skia.Paint(ImageFilter=skia.ImageFilters.Blur(s, s, skia.TileMode.kRepeat))))

    a, b = sheet(land), sheet(lamps)
    return {"land": a, "soft": soft(a, 9), "lamps": b, "glow": soft(b, 5), "shine": soft(b, 18)}


def pick(m: np.ndarray, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    x, y = (lon / (2 * np.pi) + .5) % 1 * W - .5, np.clip((.5 - lat / np.pi) * H - .5, 0, H - 1.001)
    x0, y0 = np.floor(x).astype(int), np.clip(np.floor(y).astype(int), 0, H - 2)
    fx, fy = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
    return (m[y0, x0 % W] * (1 - fx) + m[y0, (x0 + 1) % W] * fx) * (1 - fy) + (m[y0 + 1, x0 % W] * (1 - fx) + m[y0 + 1, (x0 + 1) % W] * fx) * fy


def sunny(nl: np.ndarray) -> np.ndarray:
    """The colour of sunlight that comes in lower and lower: white, gold, red, none."""
    at = [(-.12, "#000000"), (-.03, "#5a1a3c"), (.04, "#d2522c"), (.13, "#ffa64d"), (.28, "#ffe3b0"), (.5, "#ffffff")]
    return np.stack([np.interp(nl, [x for x, _ in at], [rgb(h)[i] for _, h in at]) for i in range(3)], -1).astype(np.float32)


def earth(d: int, maps: dict[str, np.ndarray], look: dict) -> np.ndarray:
    """The globe, d pixels wide: day, evening and night, the lights, and the blue of the air at its edge."""
    g = (np.arange(d) + .5) / d * 2 - 1
    x, y = np.meshgrid(g, -g)
    rr = x * x + y * y
    z, a, b = np.sqrt(np.clip(1 - rr, 0, 1)), math.radians(VIEW[0]), math.radians(VIEW[1])
    lat, lon = np.arcsin(np.clip(y * math.cos(b) + z * math.sin(b), -1, 1)), a + np.arctan2(x, z * math.cos(b) - y * math.sin(b))
    m = {k: pick(v, lon, lat) for k, v in maps.items()}
    sun, c, mu = light(look["hour"]), {k: rgb(v) for k, v in AIR.items()}, z.astype(np.float32)
    nl = (x * sun[0] + y * sun[1] + z * sun[2]).astype(np.float32)
    lit, land = np.clip(nl, 0, 1), m["land"]
    sea = mix(c["deep"], c["sea"], np.clip(lit ** .9 + .3 * m["soft"] * (1 - land), 0, 1)) * (step(-.16, .30, nl) * (.55 + .45 * step(0, .4, nl)))[..., None]
    sea += rgb("#4a2f7e") * (.34 * np.exp(-((nl - .02) / .10) ** 2))[..., None]
    ground = mix(c["shore"], c["land"], np.clip(.35 + .75 * lit, 0, 1) * (.62 + .38 * np.clip(m["soft"] * 1.3, 0, 1))) * (1.1 * (.66 + .34 * mu))[..., None]
    out = mix(sea, ground * sunny(nl), land) + c["air"] * (.75 * (1 - mu) ** 3 * step(-.10, .55, nl))[..., None]
    q = look["spread"]
    lamps = c["lamp"] * (np.clip(m["shine"] * 3.2 * q, 0, 1) * .5 + np.clip(m["glow"] * 3.4 * q, 0, 1) * .8)[..., None] + c["core"] * np.clip(m["lamps"] * 1.7, 0, 1)[..., None]
    night = mix(c["nsea"], c["nland"], land * (.45 + .55 * mu)) + lamps * (look["lamps"] * (.35 + .65 * mu))[..., None]
    out += night * step(.10, -.10, nl)[..., None]
    out += rgb("#4aa8ff") * (.9 * (1 - mu) ** 3 * step(-.55, .20, nl) * (1 - step(.05, .5, nl)))[..., None]
    edge = np.clip((1 - np.sqrt(rr)) * d / 2 + .5, 0, 1)
    return np.dstack([np.clip(out * (1 - .05 * step(.28, 0, mu))[..., None], 0, 1), edge]).astype(np.float32)


def sky(d: int, sun, wide: float) -> np.ndarray:
    """The light around the globe, to be added to what is behind it."""
    g = ((np.arange(d) + .5) / d * 2 - 1) * wide
    x, y = np.meshgrid(g, -g)
    r = np.sqrt(x * x + y * y)
    f = step(-.75, .85, (x * sun[0] + y * sun[1]) / np.maximum(r, 1e-6) / math.hypot(sun[0], sun[1]))
    e = np.maximum(r - 1, 0)
    c = rgb("#8fd6ff") * (np.exp(-e / .045) * f * .95)[..., None] + rgb("#2f86e8") * (np.exp(-e / .16) * (.12 + .6 * f))[..., None]
    return np.dstack([np.clip(c * (step(wide, 1.05, r) * (r > .97))[..., None], 0, 1), np.ones_like(r)]).astype(np.float32)


# the drawing ----------------------------------------------------------------------------------------------------------------------------
def tile(half: float = 412) -> skia.Path:
    """A square whose sides bend into the corner long before a circle would, and nowhere with a kink: a short arc of 36 degrees between two curves that begin straight."""
    r, turn, p = half * .45, math.radians, skia.Path()
    s, k, c = math.sin(turn(18)) * r * math.sqrt(2), 4 / 3 * math.tan(turn(9)) * r, r * math.tan(turn(13.5)) * math.cos(turn(27))
    d = c * math.tan(turn(27))
    b = (1.6 * r - s - c - d) / 3
    x, y, u, v = 3 * b + c, d, math.cos(turn(27)), math.sin(turn(27))
    corner = [(0, 0), (2 * b, 0), (3 * b, 0), (x, y), (x + k * u, y + k * v), (x + s - k * v, y + s - k * u), (x + s, y + s), (x + s + d, y + s + c), (x + s + d, y + s + b + c), (x + s + d, y + s + 3 * b + c)]
    for n, (ex, ey) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):  # along the upper side to the right, then each time a quarter further
        fx, fy = -ey, ex
        ox, oy = 512 + ex * (half - 1.6 * r) - fx * half, 512 + ey * (half - 1.6 * r) - fy * half
        q = [skia.Point(ox + i * ex + j * fx, oy + i * ey + j * fy) for i, j in corner]
        p.moveTo(q[0]) if n == 0 else p.lineTo(q[0])
        for i in (1, 4, 7):
            p.cubicTo(q[i], q[i + 1], q[i + 2])
    p.close()
    return p


def almond(look: dict, more: tuple[float, float, float] = (0, 0, 0)) -> skia.Path:
    a, up, lo, p = look["a"] + more[0], look["up"] + more[1], look["lo"] + more[2], skia.Path()
    p.moveTo(512 - a, 512)
    for s, h in ((1, -up), (-1, lo)):
        p.cubicTo(512 - s * a * .6, 512 + h * .8, 512 - s * a * .3, 512 + h, 512, 512 + h)
        p.cubicTo(512 + s * a * .3, 512 + h, 512 + s * a * .6, 512 + h * .8, 512 + s * a, 512)
    p.close()
    return p


def fade(stops, *at) -> skia.Shader:
    c, t = [ink(*s) if isinstance(s, tuple) else ink(s) for s, _ in stops], [x for _, x in stops]
    return skia.GradientShader.MakeLinear(list(at), c, t) if isinstance(at[1], tuple) else skia.GradientShader.MakeRadial(at[0], at[1], c, t)


def smaller(a: np.ndarray, to: int) -> skia.Image:
    """Brought down to its size by taking the middle of all that falls into one point."""
    f, a = a.shape[0] // to, a.copy()
    a[..., :3] *= a[..., 3:]
    a = a[:to * f, :to * f].reshape(to, f, to, f, 4).mean((1, 3))
    a[..., :3] /= np.maximum(a[..., 3:], 1e-6)
    return skia.Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8).copy(), colorType=skia.kRGBA_8888_ColorType)


def picture(px: int, maps: dict[str, np.ndarray], look: dict | None = None, kind: str = "mac") -> skia.Image:
    """One icon. mac: the tile with its margin and shadow; full: the tile alone; square: without corners, for a system that cuts them itself."""
    look, over = look or look_of(px), 2 if px >= 256 else 4 if px >= 64 else 8
    n, sun, (a, r, up, lo) = px * over, light(look["hour"]), (look[k] for k in ("a", "r", "up", "lo"))
    s, cy, flat = skia.Surface(n, n), 512 + look["look"], math.hypot(sun[0], sun[1])
    c, soft = s.getCanvas(), lambda q, dy=0: skia.ImageFilters.Offset(0, dy, skia.ImageFilters.Blur(q, q))
    paint = lambda **k: skia.Paint(AntiAlias=True, **k)
    c.clear(0)
    c.scale(n / 1024, n / 1024)
    big = 1024 / 824 if kind != "mac" else 2 * round(412 * px / 1024) / (824 * px / 1024)  # on a Mac the tile begins and ends with a whole point
    c.translate(512, 512)
    c.scale(big, big)
    c.translate(-512, -512)
    t, eye, lids = tile(), almond(look), almond(look, look["lids"])
    if kind == "mac":
        c.drawPath(t, paint(Color=ink("#000000", .42), ImageFilter=soft(11, 11)))
    c.save()
    if kind != "square":
        c.clipPath(t, True)
    c.drawPaint(skia.Paint(Shader=fade([(g, x) for g, x in zip(look["ground"], (0, .5, 1))], (512, 100), (512, 924))))
    c.drawPaint(skia.Paint(Shader=fade([(("#3f86c4", .42), 0), (("#1c4b7e", .18), .55), (("#000000", 0), 1)], (512, 440), 520)))
    # the lids: the light of the day runs along them and dies away towards the night
    c.drawPath(lids, paint(Color=ink("#01060f", .65), ImageFilter=soft(15, 12)))
    for q, o in ((26, .50), (9, .55)):
        c.drawPath(lids, paint(Shader=fade([(("#ffe2a6", o), 0), (("#ffab4d", o * .75), .42), (("#ff8a3a", 0), .80), (("#000000", 0), 1)], (512 - a * .95, 512 - up * .8), (512 + a * .55, 512 + lo * .5)),
                               ImageFilter=soft(q), BlendMode=skia.BlendMode.kPlus))
    c.drawPath(lids, paint(Shader=fade(DAWN, (512 - a * .86, 512 - up * .75), (512 + a * .86, 512 + lo * .75))))
    # the eye
    c.save()
    c.clipPath(eye, True)
    c.drawPaint(skia.Paint(Shader=fade([("#0b2850", 0), ("#06152f", .55), ("#020612", 1)], (512, 512), a)))
    c.drawPaint(skia.Paint(Shader=fade([(("#3f8fe0", .55), 0), (("#1c4f93", .20), .5), (("#000000", 0), 1)], (512 - r * 1.05, cy - r * .25), a * .75), BlendMode=skia.BlendMode.kPlus))
    d, wide = max(8, round(r / 512 * n)), 1.5
    around = smaller(sky(int(d * wide), sun, wide), int(d * wide))
    c.drawImageRect(around, skia.Rect.MakeXYWH(512 - r * wide, cy - r * wide, 2 * r * wide, 2 * r * wide), skia.SamplingOptions(skia.FilterMode.kLinear), skia.Paint(BlendMode=skia.BlendMode.kPlus))
    c.drawImageRect(smaller(earth(d * 2, maps, look), d), skia.Rect.MakeXYWH(512 - r, cy - r, 2 * r, 2 * r), skia.SamplingOptions(skia.CubicResampler.Mitchell()))
    all_ = skia.Path()
    all_.addRect(skia.Rect.MakeLTRB(-400, -400, 1424, 1424))
    lid = skia.Op(all_, eye, skia.PathOp.kDifference_PathOp)
    c.drawPath(lid, paint(Color=ink("#03101f", look["shade"]), ImageFilter=soft(17, 20)))
    c.drawPath(lid, paint(Color=ink("#03101f", look["shade"] * .7), ImageFilter=soft(4)))
    c.restore()
    # the Sun comes up where the lid meets the iris: it is the spark in the eye
    x, y, w = 512 + sun[0] / flat * r * .97, cy - sun[1] / flat * r * .97, look["star"] * r
    add = lambda q, stops: c.drawCircle(0, 0, q, paint(BlendMode=skia.BlendMode.kScreen, Shader=fade(stops, (0, 0), q)))
    c.translate(x, y)
    for q, o in ((3.0, .30), (1.3, .62), (.5, .98)):
        add(q * w, [(("#fff3d0", o), 0), (("#ffc86a", o * .5), .30), (("#ff9a3c", 0), 1)])
    for turn, long, thin in ((0, 1.5, .018), (90, 1.15, .018), (45, .7, .013)):
        c.save()
        c.rotate(turn)
        c.scale(1, thin)
        add(long * w, [("#ffffff", 0), (("#ffe9bd", .75), .35), (("#ffc873", 0), 1)])
        c.restore()
    c.drawCircle(0, 0, w * .20, paint(Color=ink("#ffffff"), ImageFilter=soft(1.2)))
    c.translate(-x, -y)
    if kind != "square":
        c.drawPath(t, paint(Style=skia.Paint.kStroke_Style, StrokeWidth=5, Shader=fade([(("#ffffff", .42), 0), (("#ffffff", .06), .25), (("#000000", .30), 1)], (512, 100), (512, 924))))
    c.restore()
    return smaller(s.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType).astype(np.float32) / 255, px)


def png(i: skia.Image) -> bytes:
    return bytes(i.encodeToData(skia.kPNG, 100))


# the same as lines and colours, for the tab of a browser and the app's own pages ----------------------------------------------------------
def seen(lon: float, lat: float) -> tuple[float, float, float]:
    """A place as who looks sees it: to the right, up, towards the eye. Below nought it lies behind the edge."""
    p, l, b = math.radians(lat), math.radians(lon - VIEW[0]), math.radians(VIEW[1])
    return math.cos(p) * math.sin(l), math.sin(p) * math.cos(b) - math.cos(p) * math.cos(l) * math.sin(b), math.sin(p) * math.sin(b) + math.cos(p) * math.cos(l) * math.cos(b)


def coast(x0: float, y0: float, r: float) -> list[list[tuple[float, float]]]:
    """The outline of the land on this side of the Earth, drawn first and then followed point by point, without what is too small to be seen."""
    n, s = 1200, skia.Surface(1200, 1200)
    c, half = s.getCanvas(), n / 2
    c.clear(skia.ColorBLACK)
    for rings in countries():
        p = skia.Path()
        p.setFillType(skia.PathFillType.kEvenOdd)
        for ring in rings:
            q = [seen(*k) for k in ring]
            if any(z > 0 for _, _, z in q):  # what lies behind the edge is drawn on the edge
                p.addPoly([skia.Point(half + half * x / e, half - half * y / e) for x, y, z in q for e in (max(math.hypot(x, y), 1e-9) if z < 0 else 1,)], True)
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=skia.ColorWHITE))
    m, way = np.pad(s.makeImageSnapshot().toarray()[:, :, 0] > 127, 1), {}
    for dy, dx, start, end in ((-1, 0, (0, 0), (1, 0)), (0, 1, (1, 0), (1, 1)), (1, 0, (1, 1), (0, 1)), (0, -1, (0, 1), (0, 0))):  # with the land always on the right
        for y, x in zip(*np.nonzero(m & ~np.roll(m, (-dy, -dx), (0, 1)))):
            way.setdefault((int(x) + start[0], int(y) + start[1]), []).append((int(x) + end[0], int(y) + end[1]))
    out = []
    while way:
        line = [next(iter(way))]
        while (to := way.get(line[-1])):
            line.append(to.pop())
            if not to:
                del way[line[-2]]
        line = [(x0 + r * (x - 1 - half) / half, y0 + r * (y - 1 - half) / half) for x, y in line]
        if abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(line, line[1:]))) / 2 > .07 and len(k := fewer(line, .12)[:-1]) > 2:
            out.append(k)
    return out


def fewer(s: list[tuple[float, float]], near: float) -> list[tuple[float, float]]:
    """The same line with fewer points: what lies nearer to the straight way than this is left out."""
    keep, todo = {0, len(s) - 1}, [(0, len(s) - 1)]
    while todo:
        i, j = todo.pop()
        if j - i < 2:
            continue
        (ax, ay), (bx, by) = s[i], s[j]
        n = math.hypot(bx - ax, by - ay)
        off = [abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / n if n > 1e-6 else math.hypot(x - ax, y - ay) for x, y in s[i + 1:j]]
        k = max(range(len(off)), key=off.__getitem__)
        if off[k] > near:
            keep.add(i + 1 + k)
            todo += [(i, i + 1 + k), (i + 1 + k, j)]
    return [s[i] for i in sorted(keep)]


def vector(look: dict = {**SMALL, "hour": 13.4, "star": .34}) -> str:
    k = 64 / 824
    X, Y, num = lambda x: (x - 100) * k, lambda y: (y - 100) * k, lambda v: f"{v:.2f}".rstrip("0").rstrip(".").replace("-0.", "-.").removeprefix("0") or "0"
    at = lambda *v: " ".join(num(q) for q in v)
    a, up, lo, r = (look[n] * k for n in ("a", "up", "lo", "r"))
    cx, cy, sun = 32, Y(512 + look["look"]), light(look["hour"])
    flat = math.hypot(sun[0], sun[1])
    sx, sy = sun[0] / flat, -sun[1] / flat

    def words(p: skia.Path) -> str:
        out = []
        for verb, q in p:
            w = {skia.Path.kMove_Verb: "M", skia.Path.kLine_Verb: "L", skia.Path.kCubic_Verb: "C", skia.Path.kClose_Verb: "Z"}[verb]
            out.append(w + ("" if w == "Z" else at(*(f(v) for t in q[(w in "LC"):] for f, v in ((X, t.x()), (Y, t.y()))))))
        return "".join(out)

    def stops(rows) -> str:
        return "".join(f'<stop offset="{num(o)}" stop-color="{c}"' + (f' stop-opacity="{num(v)}"' if v < 1 else "") + "/>" for o, c, v in rows)

    def line(name: str, rows, *at_) -> str:
        return f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" ' + " ".join(f'{n}="{num(v)}"' for n, v in zip(("x1", "y1", "x2", "y2"), at_)) + f">{stops(rows)}</linearGradient>"

    def ring(name: str, rows, *at_) -> str:
        return f'<radialGradient id="{name}" gradientUnits="userSpaceOnUse" ' + " ".join(f'{n}="{num(v)}"' for n, v in zip(("cx", "cy", "r"), at_)) + f">{stops(rows)}</radialGradient>"

    # day, evening and night lie across the globe as rings around a point far behind the night: so the edge of the day bends as it does on a ball
    bend = -sun[2]
    far, d = (bend * bend - 1) / (2 * bend), 401

    def across(name: str, land: float) -> str:
        flat_map = lambda v: np.broadcast_to(np.float32(v), (H, W))
        p, rows = earth(d, {"land": flat_map(land), "soft": flat_map(land), "lamps": flat_map(0), "glow": flat_map(0), "shine": flat_map(0)}, look), []
        for u in (-.96, -.2, 0, .06, .12, .18, .26, .38, .6, .96):
            c = p[round((1 + u * sy) * (d - 1) / 2), round((1 + u * sx) * (d - 1) / 2), :3]
            rows.append(((u - far) / (1 - far), "#" + "".join(f"{round(float(v) * 255):02x}" for v in c), 1))
        return ring(name, rows, cx + far * r * sx, cy + far * r * sy, (1 - far) * r)

    lamps = []
    for lon, lat, _ in cities():
        x, y, z = seen(lon, lat)
        p = cx + r * x, cy - r * y
        if z > .15 and x * sun[0] + y * sun[1] + z * sun[2] < -.02 and all(math.dist(p, q) > 1.05 for q in lamps) and len(lamps) < 44:
            lamps.append(p)
    dots = "".join(f"M{at(*p)}h.01" for p in lamps)
    land = ""
    for s in coast(cx, cy, r):  # each point is told from the one before it, which takes half the letters
        s = [(round(x, 2), round(y, 2)) for x, y in s]
        land += "M" + at(*s[0]) + "l" + at(*(v for p, q in zip(s, s[1:]) for v in (q[0] - p[0], q[1] - p[1]))).replace(" -", "-") + "Z"
    star = cx + sx * r * .97, cy + sy * r * .97, look["star"] * r * 1.5
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs>'
            + line("g", [(o, c, 1) for c, o in zip(look["ground"], (0, .5, 1))], 32, 0, 32, 64) + line("k", [(0, "#ffffff", .42), (.25, "#ffffff", .06), (1, "#000000", .3)], 32, 0, 32, 64)
            + line("d", [(o, c, 1) for c, o in DAWN], 32 - a * .86, 32 - up * .75, 32 + a * .86, 32 + lo * .75) + line("h", [(0, "#03101f", .7), (1, "#03101f", 0)], 32, 32 - up, 32, 32 - up * .55)
            + ring("a", [(.6, "#a8e2ff", 1), (.72, "#4aa6f2", .7), (.86, "#1f62b4", .3), (1, "#0b2850", 0)], cx + sx * r * .14, cy + sy * r * .14, r * 1.5)
            + ring("b", [(0, "#ffffff", 1), (.16, "#fff6dc", .95), (.4, "#ffd98f", .4), (1, "#ffb257", 0)], *star) + across("s", 0) + across("l", 1)
            + f'<clipPath id="e"><path d="{words(almond(look))}"/></clipPath></defs>'
            + f'<path d="{words(tile())}" fill="url(#g)" stroke="url(#k)" stroke-width=".5"/><path d="{words(almond(look, look["lids"]))}" fill="url(#d)"/>'
            + f'<g clip-path="url(#e)"><path d="M0 0h64v64H0z" fill="#040c1e"/><circle cx="{num(cx + sx * r * .14)}" cy="{num(cy + sy * r * .14)}" r="{num(r * 1.5)}" fill="url(#a)"/><circle cx="{num(cx)}" cy="{num(cy)}" r="{num(r)}" fill="url(#s)"/>'
            + f'<path d="{land}" fill="url(#l)"/><path d="{dots}" stroke="#ffa526" stroke-opacity=".45" stroke-width="1.15" stroke-linecap="round"/><path d="{dots}" stroke="#ffe6ab" stroke-width=".5" stroke-linecap="round"/>'
            + f'<path d="M0 0h64v64H0z" fill="url(#h)"/></g><circle cx="{num(star[0])}" cy="{num(star[1])}" r="{num(star[2])}" fill="url(#b)"/></svg>\n')


def main(to: Path = ROOT) -> None:
    maps, part = world(), lambda kind, b: kind.encode() + struct.pack(">I", len(b) + 8) + b
    drawn = {px: png(picture(px, maps)) for px in sorted(set(KINDS.values()))}
    for name, b in {"packaging/icon.icns": part("icns", b"".join(part(k, drawn[px]) for k, px in KINDS.items())), "packaging/icon.png": png(picture(512, maps, kind="full")),
                    "web/icon-32.png": png(picture(32, maps, kind="full")), "web/icon-180.png": png(picture(180, maps, kind="square")), "web/icon.svg": vector().encode()}.items():
        (to / name).parent.mkdir(parents=True, exist_ok=True)
        (to / name).write_bytes(b)
        print(name, len(b))


if __name__ == "__main__":
    main(*(Path(a) for a in sys.argv[1:2]))
