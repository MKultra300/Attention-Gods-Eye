"""Where are the faces in a picture? The free YuNet model (Shiqi Yu, MIT licence), run with numpy alone: nothing to install, and every computer gives the same answer.

`assets/faces/yunet.npz` holds its 53 layers in the order in which they are used; tools/make_faces.py took them out of the published file. Nobody is recognised here: the answer is a place, never a name."""
from __future__ import annotations

from pathlib import Path

import numpy as np

FILE = Path(__file__).resolve().parents[2] / "assets" / "faces" / "yunet.npz"
SURE = 0.7


def _around(x: np.ndarray) -> np.ndarray:
    n, c, h, w = x.shape
    p = np.zeros((n, c, h + 2, w + 2), np.float32)
    p[:, :, 1:-1, 1:-1] = x
    return p


def _spread(x: np.ndarray, w: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Every layer of the picture through its own window of three by three."""
    p, out, (h, d) = _around(x), np.zeros_like(x), x.shape[2:]
    for i in range(3):
        for j in range(3):
            out += p[:, :, i:i + h, j:j + d] * w[None, :, 0, i, j, None, None]
    return out + b[None, :, None, None]


def _mix(x: np.ndarray, w: np.ndarray, b: np.ndarray) -> np.ndarray:
    n, c, h, d = x.shape
    return (x.transpose(0, 2, 3, 1).reshape(-1, c) @ w[:, :, 0, 0].T + b).reshape(n, h, d, -1).transpose(0, 3, 1, 2)


def _half(x: np.ndarray) -> np.ndarray:
    n, c, h, d = x.shape
    return x.reshape(n, c, h // 2, 2, d // 2, 2).max((3, 5))


def _twice(x: np.ndarray) -> np.ndarray:
    return x.repeat(2, 2).repeat(2, 3)


class Faces:
    def __init__(self, path: Path = FILE) -> None:
        with np.load(path) as z:
            self.w = [(z[f"w{k:02d}"], z[f"b{k:02d}"]) for k in range(len(z.files) // 2)]

    def _run(self, x: np.ndarray) -> dict:
        left = iter(self.w)

        def step(x, bend=True):
            y = _spread(_mix(x, *next(left)), *next(left))
            return np.maximum(y, 0) if bend else y

        w, b = next(left)
        p, (n, _, h, d) = _around(x), x.shape
        y = np.zeros((n, len(b), h // 2, d // 2), np.float32)
        for i in range(3):
            for j in range(3):
                y += np.tensordot(w[:, :, i, j], p[:, :, i:i + h:2, j:j + d:2], (1, 1)).transpose(1, 0, 2, 3)
        x = _half(step(np.maximum(y + b[None, :, None, None], 0)))
        fine = step(step(_half(step(step(step(step(x)))))))
        middle = step(step(_half(fine)))
        coarse = step(step(step(_half(middle))))
        middle = step(middle + _twice(coarse))
        fine = step(fine + _twice(middle))
        return {(k, s): step(q, False) for k in ("kind", "box", "there", "points") for s, q in ((8, fine), (16, middle), (32, coarse))}

    def find(self, pics: np.ndarray, sure: float = SURE) -> list[list[tuple[float, float, float, float, float]]]:
        """For each picture (blue green red, about 320 points wide) its faces, the surest first: how sure, then left, top, width and height as shares of the picture."""
        out = []
        for i in range(0, len(pics), 16):
            out += self._some(pics[i:i + 16], sure)
        return out

    def _some(self, pics: np.ndarray, sure: float) -> list:
        n, h, d, _ = pics.shape
        x = np.zeros((n, 3, -(-h // 32) * 32, -(-d // 32) * 32), np.float32)
        x[:, :, :h, :d] = pics.transpose(0, 3, 1, 2)
        got, yes, out = self._run(x), lambda v: 1 / (1 + np.exp(-v)), [[] for _ in range(n)]
        for s in (8, 16, 32):
            p, box = np.sqrt(yes(got["kind", s][:, 0]) * yes(got["there", s][:, 0])), got["box", s]
            for i, r, c in zip(*np.nonzero(p >= sure)):
                a, b, w, t = (float(v) for v in box[i, :, r, c])
                w, t = float(np.exp(min(w, 6.0))) * s, float(np.exp(min(t, 6.0))) * s
                out[i].append((float(p[i, r, c]), float((c + a) * s - w / 2) / d, float((r + b) * s - t / 2) / h, w / d, t / h))
        return [_once(sorted(f, reverse=True)) for f in out]


def _once(f: list) -> list:
    """The same face is found several times. The surest find stays."""
    keep = []
    for a in f:
        for b in keep:
            w, h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]), min(a[2] + a[4], b[2] + b[4]) - max(a[2], b[2])
            if w > 0 and h > 0 and w * h > 0.3 * (a[3] * a[4] + b[3] * b[4] - w * h):
                break
        else:
            keep.append(a)
    return keep
