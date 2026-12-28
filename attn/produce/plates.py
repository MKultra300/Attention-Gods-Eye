"""Still plates the scenes move over: the Sun from real GOES-19 data, an illustrated Moon, and maps from Natural Earth."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import skia

from .draw import C, ROOT, paint, wrap_path


def save_png(a: np.ndarray, path: Path) -> None:
    """(h, w, 4) uint8 RGBA, straight alpha."""
    skia.Image.fromarray(a, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.AlphaType.kUnpremul_AlphaType).save(str(path), skia.kPNG)


# the Sun ------------------------------------------------------------------------------------------
def read_fits(path: Path) -> tuple[dict, np.ndarray]:
    b = Path(path).read_bytes()
    h, o, done = {}, 0, False
    while not done:
        blk = b[o:o + 2880]
        if len(blk) < 2880 or o > 2880 * 60:
            raise ValueError("Not a complete FITS file.")
        o += 2880
        for i in range(0, 2880, 80):
            card = blk[i:i + 80].decode("ascii", "replace")
            if card[:8].strip() == "END":
                done = True
                break
            if card[8:10] == "= ":
                h[card[:8].strip()] = card[10:].split("/")[0].strip().strip("'").strip()
    n1, n2, bp = int(h["NAXIS1"]), int(h["NAXIS2"]), int(h["BITPIX"])
    kinds = {16: ">i2", -32: ">f4"}
    if (n1, n2) != (1280, 1280) or bp not in kinds:
        raise ValueError(f"Unexpected image shape {n1}x{n2}, BITPIX {bp}.")
    size = n1 * n2 * abs(bp) // 8
    if len(b) < o + size:
        raise ValueError("The FITS image is cut short.")
    a = np.frombuffer(b[o:o + size], kinds[bp]).reshape(n2, n1).astype(np.float32)
    return h, a * float(h.get("BSCALE", 1)) + float(h.get("BZERO", 0))


def _blur(a: np.ndarray, r: int) -> np.ndarray:
    k = np.ones(2 * r + 1) / (2 * r + 1)
    a = np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, "edge"), k, "valid"), 0, a)
    return np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, "edge"), k, "valid"), 1, a)


def dark_region(a: np.ndarray, cx: float, cy: float, rad: float, level: float = 0.42) -> dict:
    """Largest dark patch within 0.72 of the disc radius and near the equator. Position in disc radii, right and up positive."""
    s = 4
    g = _blur(a[: 1280 // s * s, : 1280 // s * s].reshape(1280 // s, s, 1280 // s, s).mean((1, 3)), 1)
    yy, xx = np.mgrid[0:g.shape[0], 0:g.shape[1]]
    X, Y = (xx * s + s / 2 - cx) / rad, (yy * s + s / 2 - cy) / rad
    disc = X ** 2 + Y ** 2 < 0.94 ** 2
    look = (X ** 2 + Y ** 2 < 0.80 ** 2) & (np.abs(Y) < 0.55)
    dark = look & (g < np.median(g[disc]) * level)
    seen, best = np.zeros_like(dark), []
    for sy, sx in zip(*np.nonzero(dark)):
        if seen[sy, sx]:
            continue
        stack, comp = [(sy, sx)], []
        seen[sy, sx] = True
        while stack:
            y, x = stack.pop()
            comp.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                q, w = y + dy, x + dx
                if 0 <= q < dark.shape[0] and 0 <= w < dark.shape[1] and dark[q, w] and not seen[q, w]:
                    seen[q, w] = True
                    stack.append((q, w))
        if len(comp) > len(best):
            best = comp
    if len(best) < 40:
        return {"found": False}
    ys, xs = np.array(best).T
    return {"found": True, "x": round(float(X[ys, xs].mean()), 3), "y": round(float(Y[ys, xs].mean()), 3),
            "half_w": round(float((X[ys, xs].max() - X[ys, xs].min()) / 2), 3), "half_h": round(float((Y[ys, xs].max() - Y[ys, xs].min()) / 2), 3),
            "disc_share": round(len(best) / int(disc.sum()), 4)}


SUN_IN_EARTHS = 109.1  # solar radius / Earth radius


def measure(fits: Path) -> dict:
    """Width of the hole in Earths at five brightness limits, so the claim carries its own uncertainty."""
    h, a = read_fits(fits)
    cx, cy, rad = float(h["CRPIX1"]) - 1, float(h["CRPIX2"]) - 1, float(h["DIAM_SUN"]) / 2
    a = np.clip(a, 0, None)
    got = [(lv, dark_region(a, cx, cy, rad, lv)) for lv in (0.36, 0.39, 0.42, 0.45, 0.48)]
    w = [round(d["half_w"] * SUN_IN_EARTHS, 1) for _, d in got if d["found"]]
    mid = got[2][1]
    return {"observed": h["DATE-OBS"][:19] + "Z", "exposure": h.get("SCI_OBJ", ""), "found": mid["found"], "earths": w, "low": min(w) if w else None, "high": max(w) if w else None,
            "x": mid.get("x"), "y": mid.get("y"), "disc_share": mid.get("disc_share"), "limits": [lv for lv, _ in got], "instrument": "GOES-19 SUVI, 195 angstrom"}


LUT = np.array([[0, (4, 3, 8)], [0.10, (26, 9, 14)], [0.25, (86, 26, 18)], [0.45, (176, 70, 24)], [0.65, (236, 134, 44)], [0.82, (255, 196, 104)],
                [1.0, (255, 244, 214)]], dtype=object)


def sun_plate(fits: Path, png: Path) -> dict:
    h, a = read_fits(fits)
    if "long_exposure" not in h.get("SCI_OBJ", ""):
        raise ValueError("Use the long exposure; the short one is for flares.")
    cx, cy, rad = float(h["CRPIX1"]) - 1, float(h["CRPIX2"]) - 1, float(h["DIAM_SUN"]) / 2
    hole = dark_region(np.clip(a, 0, None), cx, cy, rad)
    x = np.clip(a / 9.0, 0, 1) ** 0.42
    yy, xx = np.mgrid[0:1280, 0:1280]
    r = np.hypot(xx - cx, yy - cy) / rad
    x *= np.clip((1.62 - r) / 0.35, 0, 1)  # fade the empty corners
    stops, cols = LUT[:, 0].astype(float), np.array([c for c in LUT[:, 1]], float)
    rgb = np.stack([np.interp(x, stops, cols[:, i]) for i in range(3)], -1)
    al = np.clip(x * 5, 0, 1) * 255
    img = np.dstack([rgb, al]).astype(np.uint8)[::-1]  # FITS rows run bottom to top
    save_png(np.ascontiguousarray(img), png)
    return {"file": str(png), "observed": h["DATE-OBS"][:19] + "Z", "cx": cx / 1280, "cy": 1 - cy / 1280, "r": rad / 1280, "hole": hole,
            "instrument": "GOES-19 SUVI, 195 angstrom", "changes": "brightness stretched, colour added, corners faded"}


# the Moon ------------------------------------------------------------------------------------------
MARIA = [(33, -16, 17, 17), (27, 18, 10.5, 9.5), (8.5, 30, 12.5, 11), (17, 59, 7, 5.5), (-6, 51, 8.5, 12), (-15, 35, 4.8, 4.8), (20, -56, 14, 21), (-24, -39, 5.5, 5.5),
         (-20, -16, 9.5, 8.5), (56, -4, 22, 3.6), (13, 4, 3.5, 3.5), (-10, -23, 6, 5), (6, -31, 9, 7), (43, -52, 10, 8), (17, 24, 5, 7), (0, 38, 7, 7), (-4, -46, 10, 9)]
RAYS = [(-43, -11, 1.55, 26), (10, -20, 1.6, 13), (8, -38, 0.75, 9), (24, -47, 0.85, 9), (-9, 61, 1.6, 7), (16, 47, 0.6, 7), (-9, -61, 1.2, 5)]


def _noise(shape, cells, rng):
    g = rng.random((cells + 2, cells + 2))
    y, x = np.linspace(0, cells, shape[0]), np.linspace(0, cells, shape[1])
    yi, xi = y.astype(int), x.astype(int)
    fy, fx = (y - yi)[:, None], (x - xi)[None]
    fy, fx = fy * fy * (3 - 2 * fy), fx * fx * (3 - 2 * fx)
    a = g[yi][:, xi] * (1 - fx) + g[yi][:, xi + 1] * fx
    b = g[yi + 1][:, xi] * (1 - fx) + g[yi + 1][:, xi + 1] * fx
    return a * (1 - fy) + b * fy


def moon_plate(png: Path, n: int = 1100) -> dict:
    """An illustration of the near side: dark plains and bright rays at their mapped positions, invented small craters."""
    rng = np.random.default_rng(28)
    y, x = np.mgrid[1:-1:n * 1j, -1:1:n * 1j]
    rr = x * x + y * y
    z = np.sqrt(np.clip(1 - rr, 0, 1))
    warp = sum(_noise((n, n), 2 ** k * 6, rng) / 1.65 ** k for k in range(6)) / 1.22 - 1
    warp2 = sum(_noise((n, n), 2 ** k * 6, rng) / 1.65 ** k for k in range(6)) / 1.22 - 1
    fine = sum(_noise((n, n), 2 ** k * 24, rng) / 2 ** k for k in range(4)) / 1.9 - 0.5
    alb = 0.80 + fine * 0.13 + warp * 0.05

    def vec(lat, lon):
        la, lo = math.radians(lat), math.radians(lon)
        return math.cos(la) * math.sin(lo), math.sin(la), math.cos(la) * math.cos(lo)
    X, Y = x + warp * 0.13, y + warp2 * 0.13
    Z = np.sqrt(np.clip(1 - X * X - Y * Y, 0, 1))
    sea = np.zeros((n, n))
    for lat, lon, rx, ry in MARIA:
        vx, vy, vz = vec(lat, lon)
        ex, ey = (math.cos(math.radians(lon)), 0.0, -math.sin(math.radians(lon))), None
        ey = (-math.sin(math.radians(lat)) * math.sin(math.radians(lon)), math.cos(math.radians(lat)), -math.sin(math.radians(lat)) * math.cos(math.radians(lon)))
        u = (X * ex[0] + Z * ex[2]) / math.sin(math.radians(rx))
        v = (X * ey[0] + Y * ey[1] + Z * ey[2]) / math.sin(math.radians(ry))
        d = np.where(X * vx + Y * vy + Z * vz > 0, np.hypot(u, v), 9)
        sea = np.maximum(sea, np.clip((1.20 - d) / 0.42, 0, 1) ** 1.3)
    alb -= sea * (0.27 + warp * 0.16 + fine * 0.16)
    relief = np.zeros((n, n))
    for i in range(1500):  # small craters, more of the small ones
        r = 0.0045 * (1 - rng.random()) ** -0.62
        if r > 0.05:
            continue
        lo, la = rng.uniform(-85, 85), math.degrees(math.asin(rng.uniform(-0.99, 0.99)))
        vx, vy, vz = vec(la, lo)
        if vz < 0.1:
            continue
        i0, i1 = int((1 - vy - 2 * r) / 2 * n), int((1 - vy + 2 * r) / 2 * n) + 1
        j0, j1 = int((vx + 1 - 2 * r) / 2 * n), int((vx + 1 + 2 * r) / 2 * n) + 1
        s = np.s_[max(i0, 0):i1, max(j0, 0):j1]
        if x[s].size == 0:
            continue
        d = np.sqrt((x[s] - vx) ** 2 + (y[s] - vy) ** 2 + (z[s] - vz) ** 2) / r
        relief[s] += np.where(d < 1, -0.045 * (1 - d ** 2), 0) + 0.05 * np.exp(-((d - 1.05) / 0.22) ** 2)
    for lat, lon, r, reach in RAYS:
        vx, vy, vz = vec(lat, lon)
        dx, dy = x - vx, y - vy
        d = np.degrees(np.arccos(np.clip(x * vx + y * vy + z * vz, -1, 1)))
        ang = np.arctan2(dy, dx)
        ph = rng.uniform(0, 6.28, 5)
        streak = sum(np.clip(np.cos(ang * k + p) - 0.55, 0, 1) for k, p in zip((5, 7, 9, 13, 17), ph)) / 1.6
        alb += np.clip(streak, 0, 1) * 0.20 * np.exp(-d / reach) * (d > r)
        alb += 0.24 * np.exp(-(d / (r * 1.9)) ** 2)
        relief += np.where(d < r, -0.08, 0) + 0.10 * np.exp(-((d - r) / (r * 0.18)) ** 2)
    v = np.clip((alb + relief * 0.8) * (0.90 + 0.10 * z ** 0.5), 0, 1)
    edge = np.clip((1 - np.sqrt(rr)) * n / 2, 0, 1)
    tint = np.array([255, 249, 234])
    img = np.dstack([np.clip(v[..., None] ** 0.92 * tint, 0, 255), edge * 255]).astype(np.uint8)
    save_png(np.ascontiguousarray(img), png)
    return {"file": str(png), "kind": "illustration"}


# maps -----------------------------------------------------------------------------------------------
def ortho(lat, lon, lat0, lon0):
    """Orthographic projection. Returns x, y in globe radii (y down) and the cosine of the angle from the centre."""
    la, lo, a0 = np.radians(lat), np.radians(np.asarray(lon) - lon0), math.radians(lat0)
    x = np.cos(la) * np.sin(lo)
    y = math.cos(a0) * np.sin(la) - math.sin(a0) * np.cos(la) * np.cos(lo)
    c = math.sin(a0) * np.sin(la) + math.cos(a0) * np.cos(la) * np.cos(lo)
    return x, -y, c


def _dense(ring, step=1.5):
    """Add points along long edges. A step across the date line goes the short way round."""
    out, off = [], 0.0
    pts = [tuple(ring[0])]
    for (x0, _), (x1, y1) in zip(ring, ring[1:]):
        off += -360 if x1 - x0 > 180 else 360 if x1 - x0 < -180 else 0
        pts.append((x1 + off, y1))
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        k = max(1, int(max(abs(x1 - x0), abs(y1 - y0)) / step))
        out += [(x0 + (x1 - x0) * i / k, y0 + (y1 - y0) * i / k) for i in range(k)]
    return out + [pts[-1]]


def map_plate(png: Path, lat0: float, lon0: float, radius: float, size=(1080, 1500), centre=(540, 760), highlight=(), detail="50m") -> dict:
    src = ROOT / ("assets/geo/countries-50m.json" if detail == "50m" else "web/vendor/countries-110m.json")
    geo = json.loads(src.read_text("utf-8"))
    s = skia.Surface(*size)
    c = s.getCanvas()
    c.clear(0)
    cx, cy = centre
    sea = skia.Paint(AntiAlias=True)
    sea.setShader(skia.GradientShader.MakeRadial(skia.Point(cx - radius * .25, cy - radius * .35), radius * 1.3, [0xFF1B2A57, 0xFF0E1734, 0xFF080D20], [0, .6, 1]))
    c.drawCircle(cx, cy, radius, sea)
    clip = skia.Path()
    clip.addCircle(cx, cy, radius)
    c.save()
    c.clipPath(clip, True)
    grid = paint("line", 0.55, 1.4)
    for la in range(-60, 90, 15):
        _curve(c, [(la, lo) for lo in range(-180, 181, 3)], lat0, lon0, cx, cy, radius, grid)
    for lo in range(-180, 180, 15):
        _curve(c, [(la, lo) for la in range(-84, 85, 3)], lat0, lon0, cx, cy, radius, grid)
    land, hot, edge = paint(0xFF2C3A66), paint(0xFF4A5E9C), paint(0xFF6F82BE, 0.75, 1.6)
    for k in geo["countries"]:
        for ring in k["rings"]:
            pts = np.array(_dense(ring))
            x, y, cs = ortho(pts[:, 1], pts[:, 0], lat0, lon0)
            if (cs > 0).sum() < 3:
                continue
            m = np.hypot(x, y)
            f = np.where(cs < 0, 1.02 / np.maximum(m, 1e-6), 1.0)  # push hidden points to the rim
            path = wrap_path(list(zip((cx + x * f * radius).tolist(), (cy + y * f * radius).tolist())), True)
            c.drawPath(path, hot if k["name"] in highlight else land)
            c.drawPath(path, edge)
    c.restore()
    rim = paint("ice", 0.35, 3)
    c.drawCircle(cx, cy, radius, rim)
    s.makeImageSnapshot().save(str(png), skia.kPNG)
    return {"file": str(png), "lat0": lat0, "lon0": lon0, "radius": radius, "cx": cx, "cy": cy, "w": size[0], "h": size[1], "attribution": geo["attribution"]}


def _curve(c, pts, lat0, lon0, cx, cy, radius, p):
    a = np.array(pts, float)
    x, y, cs = ortho(a[:, 0], a[:, 1], lat0, lon0)
    path, pen = skia.Path(), False
    for xi, yi, ci in zip(x, y, cs):
        if ci <= 0:
            pen = False
            continue
        X, Y = float(cx + xi * radius), float(cy + yi * radius)
        path.lineTo(X, Y) if pen else path.moveTo(X, Y)
        pen = True
    c.drawPath(path, p)
