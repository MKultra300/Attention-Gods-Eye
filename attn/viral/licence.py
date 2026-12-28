"""May this clip be cut, and what has to be said about its maker? Anything that is not clearly allowed is not allowed."""
from __future__ import annotations

import re

from ..kernel.words import cut

CC = re.compile(r"cc-(by|by-sa)-(1\.0|2\.0|2\.1|2\.5|3\.0|4\.0)(?:-([a-z]{2}))?(?=,|$)")
OPEN = {"pd": ("Public domain", "https://creativecommons.org/publicdomain/mark/1.0/"), "cc0": ("CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/")}
KIND = {"by": "CC BY", "by-sa": "CC BY-SA"}


def read(code: str = "", name: str = "") -> dict | None:
    """The licence in one shape, or None when a clip may not be cut from it: not for sale, no changes, unknown."""
    k = re.sub(r"[\s_]+", "-", (code or name).strip().lower())
    k = {"public-domain": "pd", "cc0-1.0": "cc0", "cc-zero": "cc0"}.get(k, k)
    if k in OPEN:
        return {"code": k, "name": OPEN[k][0], "url": OPEN[k][1], "same": False, "must": False}
    m = CC.match(k)
    if not m:
        return None
    what, version, land = m.groups()
    return {"code": m[0], "name": f"{KIND[what]} {version}" + (f" {land.upper()}" if land else ""), "url": f"https://creativecommons.org/licenses/{what}/{version}/" + (f"{land}/" if land else ""), "same": what == "by-sa", "must": True}


def said(kind: str, page: str) -> dict:
    """A licence that is named without its version. The page that names it is the proof."""
    return {"code": f"cc-{kind}", "name": KIND[kind], "url": page, "same": kind == "by-sa", "must": True}


def credit(maker: str, lic: dict) -> str:
    """The line in the picture and in the text. The licence is never cut off."""
    end = f", {lic['name']}" if lic["must"] else ""
    return cut(maker.strip() or "Unknown maker", 80 - len(end)) + end


# Free libraries hold everything, also what a channel would be closed for. Too strict costs nothing here: there are thousands of others.
UNFIT = re.compile(r"\b(?:masturbat\w*|ejaculat\w*|orgasm\w*|penis\w*|vulva\w*|vagin\w*|clitor\w*|scrot\w*|testic\w*|genital\w*|erections?|semen|porn\w*|erotic\w*|nude\w*|nudity|naked|topless|striptease|blowjob|fellatio|cunnilingus|anal sex|handjob|"
                   r"sex(?:ual)? (?:position|intercourse|act|toy|video|tape)s?|human sexuality|coitus|bdsm|fetish\w*|hentai|xxx|onlyfans|circumcision|defecat\w*|urinat\w*|beheading\w*|executions?|lynching\w*|suicides?|corpses?|autops\w*|gore)\b"
                   r"|khiêu dâm|khoả thân|khỏa thân|성인물|야동|음란|자위|ポルノ|エロ|アダルト|ヌード|अश्लील|पोर्न|नग्न|порн\w*|эротик\w*|мастурбац\w*", re.I)


def decent(title: str, groups: list[str] | tuple = ()) -> bool:
    return not any(UNFIT.search(t.replace("_", " ")) for t in (title, *groups))
