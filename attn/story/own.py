"""A film from somebody's own words. One form for everybody: typed without any marks, or the answer of an assistant that was given our request.

    A title on the first line            == English ==
                                        Title: …   Cover: …   About: …   Tags: …
    A headline
    What is said, in a few sentences.   # A headline
    https://page.example "its words"    What is said, in a few sentences.
                                        Number: 150 litres = what one cow drinks a day
    The next picture …                  Source: https://page.example "its words"

`read` turns either into the same thing, `write` turns it back into text, so that it can be changed at any time."""
from __future__ import annotations

import re
import unicodedata

from ..data.quarantine import HIDDEN

NAMES = {"en": ("English", "en"), "ko": ("Korean", "한국어", "ko"), "vi": ("Vietnamese", "tiếng việt", "vi"), "ja": ("Japanese", "日本語", "ja"), "hi": ("Hindi", "हिन्दी", "हिंदी", "hi")}
CALLED = {unicodedata.normalize("NFC", n).lower(): la for la, ns in NAMES.items() for n in ns}
ME = "me"  # “Source: me”: the maker of the film saw, did or measured it
FIELD = re.compile(r"^[\s*_>•-]*(title|cover|about|tags|number|list|bars|sources?)[\s*_]*:[\s*_]*(.*)$", re.I)
LINK = re.compile(r"https?://(?:[^\s<>\"“”„«»()\[\]]|\([^\s<>\"“”()]*\))+")
QUOTE = re.compile(r"[\"“”„«»]([^\"“”„«»]{3,})[\"“”„«»]")
MOST = {"title": 100, "cover": 60, "about": 400, "h": 80, "s": 900, "says": 300, "parts": 9, "tags": 8, "rows": {"number": 1, "list": 4, "bars": 6}}


def tidy(text: str) -> str:
    """One line, without marks for bold or slanted letters, hidden characters and pointed brackets."""
    t = unicodedata.normalize("NFC", HIDDEN.sub("", text))
    t = "".join(ch if ch in "\u200c\u200d" or unicodedata.category(ch)[0] != "C" else " " for ch in t)
    return re.sub(r"\s+", " ", re.sub(r"[<>`]", "", t)).strip()


def said(text: str) -> str:
    return tidy(re.sub(r"\*+|(?<!\w)_+|_+(?!\w)", "", text))


def line(text: str) -> str:
    """A headline: one *word* in it may be coloured."""
    t = tidy(text.replace("**", "*"))
    return t if t.count("*") == 2 and not re.search(r"\*\s*\*", t) else t.replace("*", "")


def language(text: str) -> str:
    """Which of our five languages this is, from its letters."""
    n = {"ko": len(re.findall(r"[가-힣]", text)), "ja": 2 * len(re.findall(r"[\u3040-\u30ff]", text)), "hi": len(re.findall(r"[\u0900-\u097f]", text)),
         "vi": 6 * len(re.findall(r"[ăđơưĂĐƠƯ\u1ea0-\u1ef9]", unicodedata.normalize("NFC", text)))}
    la = max(n, key=n.get)
    return la if n[la] > 0.1 * max(1, sum(ch.isalpha() for ch in text)) else "en"


def _named(row: str) -> str:
    """“== Korean ==”, “## Korean (한국어)” or “**Korean:**”: a language begins here."""
    if not re.match(r"^\s*(?:==+|#{1,4}\s|\*\*)", row):
        return ""
    return CALLED.get(re.sub(r"\(.*?\)", "", unicodedata.normalize("NFC", row)).strip(" =#*:\t").lower(), "")


def _ends(row: str) -> bool:
    return bool(re.match(r"^\s*==+\s*end\s*==+\s*$", row, re.I))


def _source(text: str) -> tuple[list[dict], str]:
    """The links of a line, each with the words that stand behind it in quotation marks, and what is left of the line."""
    links = list(LINK.finditer(text))
    out, rest = [], text
    for k, m in enumerate(links):
        url = m[0].rstrip(".,;:!?*_")
        q = QUOTE.search(text[m.end():links[k + 1].start() if k + 1 < len(links) else len(text)])
        out.append({"url": url, "says": tidy(q[1])[:MOST["says"]] if q else ""})
        rest = rest.replace(m[0], " ", 1).replace(q[0], " ", 1) if q else rest.replace(m[0], " ", 1)
    return out, tidy(re.sub(r"\[([^\]]*)\]\s*\(\s*\)|\(\s*\)", r"\1", rest))


def _rows(kind: str, text: str) -> dict | None:
    rows = [[said(x) for x in re.split(r"\s*[=＝]\s*", q, maxsplit=1)] for q in re.split(r"\s*[;；]\s*", text) if said(q)]
    rows = [(r + [""])[:2] for r in rows if r[0]][:MOST["rows"][kind]]
    return {"kind": kind, "rows": rows} if rows else None


class _Part:
    def __init__(self, h: str = "") -> None:
        self.h, self.lines, self.show, self.sources = line(h)[:MOST["h"]], [], None, []

    def add(self, row: str) -> None:
        f = FIELD.match(row)
        k = f[1].lower().rstrip("s") if f else ""
        if k in ("number", "list", "bar"):
            self.show = _rows(f[1].lower(), f[2]) or self.show
            return
        got, rest = _source(f[2] if k == "source" else row)
        self.sources += got
        if k == "source":
            if not got and re.fullmatch(r"(?i)(me|myself|i|my own .*)\.?", rest):
                self.sources.append({"url": ME, "says": ""})
            return
        rest = said(re.sub(r"^\s*(?:[-•*]|\d+[.)])\s+", "", rest)) if got or re.match(r"^\s*[-•*]\s", row) else said(row)
        if re.search(r"\w", rest):
            self.lines.append(rest)

    def data(self, glue: str) -> dict:
        return {"h": self.h, "s": glue.join(self.lines)[:MOST["s"]], **({"show": self.show} if self.show else {})}


def _marked(rows: list[str]) -> tuple[dict, list[_Part]]:
    head, parts = {}, []
    for row in rows:
        if m := re.match(r"^\s*#{1,4}(?:\s+(.*))?$", row):
            parts.append(_Part(m[1] or ""))
        elif not parts and (f := FIELD.match(row)) and f[1].lower() in ("title", "cover", "about", "tags"):
            head[f[1].lower()] = f[2]
        elif parts and row.strip():
            parts[-1].add(row)
    return head, parts


def _typed(rows: list[str], la: str) -> tuple[dict, list[_Part]]:
    """Without marks: the title is the first line, an empty line begins the next picture, and a short first line is its headline."""
    head, parts, blocks = {}, [], [[]]
    for row in rows:
        f = FIELD.match(row)
        if f and f[1].lower() in ("title", "cover", "about", "tags"):
            head[f[1].lower()] = f[2]
        elif row.strip():
            blocks[-1].append(row)
        elif blocks[-1]:
            blocks.append([])
    blocks = [b for b in blocks if b]
    end = re.compile(r"[.!?。！？…।:：][\"'”’」』)]*\s*$")
    if blocks and "title" not in head and not LINK.search(blocks[0][0]) and len(tidy(blocks[0][0])) <= MOST["title"] and (len(blocks[0]) == 1 and len(blocks) > 1 or len(blocks[0]) > 1 and not end.search(blocks[0][0])):
        head["title"] = blocks[0].pop(0)
    for b in blocks:
        if not b:
            continue
        p, words = _Part(), [r for r in b if re.search(r"\w", _source(r)[1]) and not FIELD.match(r)]
        if not words and parts and not any(FIELD.match(r) and not FIELD.match(r)[1].lower().startswith("source") for r in b):  # nothing but links: they belong to the picture before
            p = parts[-1]
        elif len(words) > 1 and b[0] == words[0] and not LINK.search(b[0]) and len(tidy(b[0])) <= (30 if la in ("ja", "ko") else 60) and not end.search(b[0]) and not words[1].strip()[:1].islower():
            p = _Part(b.pop(0))
        for r in b:
            p.add(r)
        if p not in parts:
            parts.append(p)
    return head, parts


def read(text: str) -> dict:
    """`{"langs": {language: {title, cover, about, tags, parts: [{h, s, show?}]}}, "sources": [[{url, says}] for each picture]}`. What cannot be read is simply missing: the preview shows it."""
    fence = [f for f in re.findall(r"```[^\n]*\n(.*?)(?:\n\s*```|\Z)", text, re.S) if any(_named(r) for r in f.splitlines())]
    rows, parts_of, langs = ("\n".join(fence) if fence else text).splitlines(), {}, {}
    if any(_named(r) for r in rows):
        la = ""
        for r in rows:
            if _ends(r):
                break
            if n := _named(r):
                la = n
                parts_of.setdefault(la, [])
            elif la:
                parts_of[la].append(r)
    else:
        parts_of[language(text)] = rows
    sources = []
    for la, rs in parts_of.items():
        head, parts = _marked(rs) if any(re.match(r"^\s*#{1,4}(\s|$)", r) for r in rs) else _typed(rs, la)
        parts = [p for p in parts if p.h or p.lines or p.show or p.sources][:MOST["parts"]]
        if not parts and not head:
            continue
        glue = "" if la == "ja" else " "
        ps = [p.data(glue) for p in parts]
        title = line(head.get("title", "")).replace("*", "") or next((re.split(r"(?<=[.!?。！？।])\s*", p["s"])[0] for p in ps if p["s"]), "")
        langs[la] = {"title": title[:MOST["title"]], "cover": line(head.get("cover", ""))[:MOST["cover"]], "about": said(head.get("about", ""))[:MOST["about"]],
                     "tags": list(dict.fromkeys(t for t in (re.sub(r"[^\w]", "", tidy(x)) for x in re.split(r"[,，、;#]", head.get("tags", ""))) if t))[:MOST["tags"]], "parts": ps}
        for k, p in enumerate(parts):
            if k == len(sources):
                sources.append([])
            sources[k] += [s for s in p.sources if s["url"] not in [q["url"] for q in sources[k]]]
    return {"langs": langs, "sources": sources}


def write(r: dict) -> str:
    """The same as text in our form. The pages stand once, in the first language."""
    out = []
    for n, (la, t) in enumerate(r["langs"].items()):
        out += [f"== {NAMES[la][0]} ==", f"Title: {t['title']}"] + [f"{k.capitalize()}: {t[k]}" for k in ("cover", "about") if t[k]] + ([f"Tags: {', '.join(t['tags'])}"] if t["tags"] else [])
        for k, p in enumerate(t["parts"]):
            out += ["", f"# {p['h']}".rstrip()] + ([p["s"]] if p["s"] else [])
            if s := p.get("show"):
                out.append(f"{s['kind'].capitalize()}: " + "; ".join(" = ".join(x for x in row if x) for row in s["rows"]))
            if n == 0 and k < len(r["sources"]):
                out += [f"Source: {s['url']}" + (f" “{s['says']}”" if s["says"] else "") for s in r["sources"][k]]
        out.append("")
    return "\n".join(out)
