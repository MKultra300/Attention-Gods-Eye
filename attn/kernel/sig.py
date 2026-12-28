"""Check an Ed25519 signature with nothing but the standard library (RFC 8032, section 5.1).

The recovery service must be able to check a release when no package is installed or the app's own packages are broken.
It can only check: there is no signing code here. `public` turns the owner's passphrase key into its public half, only to see
whether the person at the recovery page is the owner; the result is compared and the key is dropped. The app signs and checks with
the `cryptography` package; tests hold the two to the same answers.
"""
from __future__ import annotations

from hashlib import sha512

FIELD = (1 << 255) - 19
ORDER = (1 << 252) + 0x14DEF9DEA2F79CD65812631A5CF5D3ED
D = -121665 * pow(121666, -1, FIELD) % FIELD
ROOT = pow(2, FIELD >> 2, FIELD)  # a square root of -1
NEUTRAL = (0, 1, 1)


def plus(a: tuple, b: tuple) -> tuple:
    """Add two curve points given as X:Y:Z. The formula is complete, so doubling needs no second one."""
    (x, y, z), (u, v, w) = a, b
    zw = z * w % FIELD
    sq, xu, yv = zw * zw % FIELD, x * u % FIELD, y * v % FIELD
    e = D * xu * yv % FIELD
    f, g = sq - e, sq + e
    return zw * f * ((x + y) * (u + v) - xu - yv) % FIELD, zw * g * (yv + xu) % FIELD, f * g % FIELD


def read_point(b: bytes) -> tuple | None:
    """32 bytes to a point, or None when they are not the one correct way to write a point of the curve."""
    n = int.from_bytes(b, "little")
    y, odd = n & ((1 << 255) - 1), n >> 255
    if y >= FIELD:
        return None
    top, low = (y * y - 1) % FIELD, (D * y * y + 1) % FIELD
    x = top * pow(low, 3, FIELD) * pow(top * pow(low, 7, FIELD), (FIELD - 5) >> 3, FIELD) % FIELD
    if low * x * x % FIELD != top:
        x = x * ROOT % FIELD
        if low * x * x % FIELD != top:
            return None
    if x == 0 and odd:
        return None
    return (FIELD - x if x & 1 != odd else x), y, 1


def write_point(a: tuple) -> bytes:
    x, y, z = a
    i = pow(z, -1, FIELD)
    return (y * i % FIELD | (x * i % FIELD & 1) << 255).to_bytes(32, "little")


BASE = read_point((4 * pow(5, -1, FIELD) % FIELD).to_bytes(32, "little"))


def public(seed: bytes) -> bytes:
    """The public key that belongs to a 32-byte private key."""
    a = int.from_bytes(sha512(seed).digest()[:32], "little") & (1 << 254) - 8 | 1 << 254
    r = NEUTRAL
    for bit in range(254, -1, -1):
        r = plus(r, r)
        s = plus(r, BASE)  # always computed, so the time does not depend on the key
        r = s if a >> bit & 1 else r
    return write_point(r)


def verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if not (isinstance(public, bytes) and isinstance(signature, bytes) and len(public) == 32 and len(signature) == 64):
        return False
    key, s = read_point(public), int.from_bytes(signature[32:], "little")
    if key is None or s >= ORDER:
        return False
    eight = key
    for _ in range(3):
        eight = plus(eight, eight)
    if eight[0] == 0:  # a key of tiny order would accept signatures nobody made
        return False
    k = int.from_bytes(sha512(signature[:32] + public + message).digest(), "little") % ORDER
    minus = (FIELD - key[0], key[1], 1)
    table = (NEUTRAL, BASE, minus, plus(BASE, minus))
    r = NEUTRAL
    for bit in range(max(s.bit_length(), k.bit_length()) - 1, -1, -1):  # s·B − k·A in one pass
        r = plus(r, r)
        pick = (s >> bit & 1) | (k >> bit & 1) << 1
        if pick:
            r = plus(r, table[pick])
    return write_point(r) == signature[:32]
