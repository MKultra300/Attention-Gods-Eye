"""Read single values from the text header of a FITS image, with the standard library only. The pixels are read by the media worker."""
from __future__ import annotations

CARD, BLOCK, MOST = 80, 2880, 60  # sizes from the FITS standard; no real header of this source is longer than a few blocks


def cards(body: bytes) -> dict[str, str]:
    """The first header as text. Damaged or foreign files give an empty result, never an error."""
    out: dict[str, str] = {}
    if body[:9] != b"SIMPLE  =":
        return out
    for i in range(0, min(len(body), MOST * BLOCK), CARD):
        c = body[i:i + CARD]
        key = c[:8].decode("ascii", "replace").strip()
        if key == "END":
            break
        if c[8:10] != b"= ":
            continue
        v = c[10:].decode("ascii", "replace")
        if v.lstrip().startswith("'"):  # text in quotes; a doubled quote stands for one
            t, k = v.lstrip()[1:], 0
            while k < len(t):
                if t[k] == "'":
                    if t[k + 1:k + 2] != "'":
                        break
                    k += 1
                k += 1
            v = t[:k].replace("''", "'").rstrip()
        else:
            v = v.split("/")[0].strip()
        out.setdefault(key, v)
    return out


def exposure(body: bytes) -> str:
    """What the instrument recorded, such as “Fe_XII_195.1A_long_exposure”."""
    return cards(body).get("SCI_OBJ", "")
