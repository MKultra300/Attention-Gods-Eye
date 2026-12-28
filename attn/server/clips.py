"""Recordings and clips: their addresses and buttons."""
from __future__ import annotations

import json
import re

from .. import clips
from ..data import assets
from ..kernel.db import row
from ..kernel.errors import Conflict, Invalid
from ..viral import board
from .actions import F, O, act, tx
from .changes import Taken, upload
from .door import Ask, Door

LENGTHS = O((("15", "About 15 seconds"), ("30", "About 30 seconds"), ("60", "About a minute")))
ACCEPT = "video/*,audio/*," + ",".join(clips.PICTURE + clips.SOUND)
CLOCK = re.compile(r"(?:(\d{1,2}):)?(?:(\d{1,3}):)?(\d{1,5}(?:[.,]\d{1,3})?)")
LOOK = (("auto", "Follow the people"), ("0", "The left side"), ("0.5", "The middle"), ("1", "The right side"))


def seconds(t: str, field: str) -> float:
    """1:30 or 95 or 1:02:03.5, as people write a place in a film."""
    m = CLOCK.fullmatch(str(t).strip())
    if m is None:
        raise Invalid("Write the time like 1:30.", "form", field=field)
    a, b, s = m[1], m[2], float(m[3].replace(",", "."))
    return (int(a) * 3600 + int(b) * 60 if a and b else int(a) * 60 if a else 0) + s


def clock(t: float) -> str:
    h, r = divmod(round(t, 2), 3600)
    m, s = divmod(r, 60)
    s = f"{s:05.2f}".rstrip("0").rstrip(".")
    s = s if len(s.split(".")[0]) == 2 else f"0{s}"
    return f"{int(h)}:{int(m):02d}:{s}" if h else f"{int(m)}:{s}"


# recordings --------------------------------------------------------------------------------------------------------------------
@act("film.add", "Make clips from a recording", "story.write", lambda q: [F("upload", "Video or sound file", "file", accept=ACCEPT), F("mine", clips.MINE, "bool", value=False), F("credit", "Who made it, if it was not you?", required=False, max=120)],
     view="clips", ref=True, words="upload video film podcast cut highlights reel short tiktok", text="The app listens to it, finds the best moments and finishes them for the phone.")
def _(q):
    up = Taken(q, keep=True)
    with up as p:
        hot = q.want("hot", default="", most=60)
        line = row(q.core.store.c, "hot", q.ws, hot) if hot else None  # the clip on the viral board this file belongs to
        r = clips.take(q.core, q.ws, q.actor, p, q.want("name", most=240), url=line["url"] if line else "", title=q.want("title", default="", most=200), mine=q.want("mine", bool, default=False), credit=q.want("credit", default="", most=120), sha=up.about["sha256"])
    if line:
        tx(q, lambda c: board.belongs(q.core, c, q.ws, hot, r["film"], q.actor))
    return {**r, "said": "This recording is already here." if r["known"] else "The app is listening. The best moment is finished first."}


@act("film.again", "Try this recording again", "story.write", view="clips", ref=True, words="retry listen failed")
def _(q):
    return tx(q, lambda c: clips.again(q.core, c, q.ws, q.want("id"), q.actor) or {"ok": True})


@act("film.drop", "Remove the recording", "story.write", view="clips", ref=True, danger=True, words="delete space disk", text="The large file leaves this computer. Finished clips stay and can still be posted.")
def _(q):
    tx(q, lambda c: clips.drop(q.core, c, q.ws, q.want("id"), q.actor))
    clips.tend(q.core)
    return {"said": "The recording is gone. The finished clips stay."}


@act("film.forbid", "Stop using this recording", "recall.write", lambda q: [F("why", "Why?", "longtext", max=300)], view="clips", ref=True, danger=True, words="permission rights consent withdraw takedown copyright recall",
     text="Its clips are frozen and deleted, in the backup as well. Posts that are already out are listed, so that you can take them down.")
def _(q):
    f = row(q.core.store.c, "film", q.ws, q.want("id"))
    a, why = q.core.store.one("SELECT * FROM asset WHERE id=?", f["asset_id"]), q.want("why", most=300)
    r = tx(q, lambda c: (assets.withdraw_consent if a["consent_id"] else assets.block)(q.core, c, q.ws, q.actor, a["key"], why))
    clips.tend(q.core)
    return {"recall": r["id"], "go": f"#/recall/{r['id']}" if not r["closed_at"] else None, "said": "Nothing uses this recording any more." if r["closed_at"] else "Its clips are frozen. Some posts are already out and need your decision."}


# clips ----------------------------------------------------------------------------------------------------------------------------
def _clip(q: Ask):
    e = row(q.core.store.c, "edition", q.ws, q.query.get("id") or q.body.get("id") or "")
    s = json.loads(e["script"])
    if s.get("kind") != "clip":
        raise Conflict("This is not a clip.")
    if "t0" not in s:
        raise Conflict("This clip is still being made.")
    return e, s


def _fields(q: Ask) -> list[dict]:
    e, s = _clip(q)
    h = clips.heard(q.core, q.core.store.one("SELECT * FROM film WHERE id=?", s["film"]))
    words, ss = e["lang"] == h["lang"] and h["sentences"], h["sentences"]
    out = [F("title", "Title", value=s["title"], max=100)]
    if words:
        near = lambda k, t: min(range(len(ss)), key=lambda i: abs(ss[i][k] - t))
        a, b = near("t0", s["t0"]), near("t1", s["t1"])
        opt = lambda k, i, t: {"value": f"{t if i == (a if k == 't0' else b) else ss[i][k]:g}", "label": f"{clock(int(ss[i][k]))}  {ss[i]['text'][:70]}"}
        out += [F("t0", "Begins with", "choice", options=[opt("t0", i, s["t0"]) for i in range(max(0, a - 15), min(len(ss), b + 1))], value=f"{s['t0']:g}"), F("t1", "Ends with", "choice", options=[opt("t1", i, s["t1"]) for i in range(a, min(len(ss), b + 16))], value=f"{s['t1']:g}"),
                F("said", "What is said", "longtext", value=s["said"], max=6000, required=False, hint="Correct words the app heard wrong. The captions follow.")]
    else:
        out += [F("t0", "Begins at", value=clock(s["t0"]), max=12), F("t1", "Ends at", value=clock(s["t1"]), max=12)]
    x = s["edits"].get("x")
    return out + [{**f, "more": True} for f in (
        F("hook", "Big words above the picture", value=s["hook"], max=80, required=False), F("cover", "Words on the cover", value=s["cover"], max=60, required=False),
        F("frame", "Picture", "choice", options=O(clips.FRAMES.items()), value=s["frame"]), F("x", "Which part of a wide picture?", "choice", options=O(LOOK), value="auto" if x is None else f"{x:g}"),
        F("tight", "Cut out long pauses", "bool", value=s["tight"], required=False),
        F("about", "Description", "longtext", value=s["about"], max=2000, required=False), F("tags", "Hashtags", value=" ".join(f"#{t}" for t in s["tags"]), max=400, required=False))]


@act("clip.edit", "Change this clip", "edition.write", _fields, view="clips", ref=True, words="trim cut caption words title hashtag crop", text="A change makes a new version within about a minute. The version before it stays in the history.")
def _(q):
    e, s = _clip(q)
    ed, b = {}, q.body
    for k in ("title", "hook", "said", "about", "cover", "frame"):
        if k in b:
            ed[k] = q.want(k, default="", most=6000).strip()
    for k in ("t0", "t1"):
        if k in b:
            ed[k] = round(seconds(q.want(k), k), 3)
    if "tight" in b:
        ed["tight"] = q.want("tight", bool, default=False)
    if "tags" in b:
        ed["tags"] = list(dict.fromkeys(re.findall(r"\w+", q.want("tags", default="", most=400))))
    if "x" in b:
        ed["x"] = None if (v := q.want("x")) == "auto" else float(v) if v in ("0", "0.5", "1") else -1.0
    now = {**s, "x": s["edits"].get("x")}
    ed = {k: v for k, v in ed.items() if (abs(v - now[k]) > 0.011 if k in ("t0", "t1") else v != now[k])}
    if not ed:
        raise Invalid("Nothing was changed.")
    if ed.get("cover") == "":
        ed["cover"] = None
    return tx(q, lambda c: {"edition": clips.change(q.core, c, q.ws, e["id"], q.actor, ed, q.want("version", int)), "said": "The new version is being made."})


def _new(q: Ask) -> list[dict]:
    f = row(q.core.store.c, "film", q.ws, q.query.get("id", ""))
    says = f["lang"] in clips.S.LANGS
    return [F("words", "Type a few words that are said in it", max=200, hint="The clip begins with the sentence that holds them.") if says else F("start", "Where does it begin?", max=12, hint="For example 1:30"), F("seconds", "How long?", "choice", options=LENGTHS, value="30")]


@act("clip.new", "Cut another moment", "story.write", _new, view="clips", ref=True, words="add moment highlight find quote")
def _(q):
    n = q.want("seconds", default="30")
    if n not in [o["value"] for o in LENGTHS]:
        raise Invalid("Choose how long the clip should be.", field="seconds")
    at = q.want("start", default="", most=12)
    return tx(q, lambda c: {"story": clips.another(q.core, c, q.ws, q.want("id"), q.actor, q.want("words", default="", most=200), float(n), seconds(at, "start") if at else None), "said": "The clip is being made."})


@act("clip.drop", "Throw this clip away", "story.write", view="clips", ref=True, words="delete remove reject")
def _(q):
    i = q.want("id")
    r = tx(q, lambda c: clips.away(q.core, c, q.ws, i, q.actor))
    return {"recall": None if r["closed_at"] else r["id"], "said": "Thrown away." if r["closed_at"] else "Thrown away. A post of it is already out and needs your decision.", "undo": {"do": "clip.back", "args": {"id": i}}}


@act("clip.back", "Bring this clip back", "story.write", view="clips", ref=True, words="undo restore")
def _(q):
    return tx(q, lambda c: {"edition": clips.back(q.core, c, q.ws, q.want("id"), q.actor), "said": "The clip is back."})


def listing(q: Ask) -> dict:
    return clips.listing(q.core, q.core.store.c, q.ws, q.query.get("film") or None)


def register(d: Door) -> None:
    W = "/api/w/{ws}"
    d.add("GET", f"{W}/clips", "view", listing)
    d.add("POST", f"{W}/film", "story.write", upload)
