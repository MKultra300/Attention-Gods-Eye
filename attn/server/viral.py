"""The viral board: its address, its small pictures and its buttons."""
from __future__ import annotations

from urllib.parse import quote

from .. import clips, tasks
from ..data import sources
from ..kernel import audit
from ..kernel.clock import MINUTE
from ..kernel.db import row
from ..kernel.errors import Invalid
from ..viral import board, lists
from .actions import F, O, act, tx
from .door import Ask, Door

A_DAY = O((("0", "None, I choose myself"), ("1", "One film a day"), ("2", "Two films a day"), ("3", "Three films a day")))
KEY_STEPS = ["The key is free and takes about three minutes. It only lets the app read public numbers. It cannot post anything.",
             "1. Open the page below and sign in with any Google account.", "2. Make a project (any name), press “Enable”, then “Create credentials” and choose “API key”.",
             "3. Copy the key and paste it here.", "With it you accept YouTube's terms. What this app does with the numbers: it shows them, with the time they were read, and deletes them after three days."]


def _look_text(q: Ask) -> str:
    return q.want("text", most=2000)


@act("viral.look", "Paste a link, or type a subject", "story.write", lambda q: [F("text", "A link to a clip, or what it should show", max=2000, hint="For example a TikTok link, or: volcano")], view="viral", words="search find add link url tiktok instagram facebook youtube free footage")
def _(q):
    t = _look_text(q)
    try:
        if lists.address(t):
            r = board.add(q.core, tasks.NET, q.ws, t, q.actor)
            free = r["reuse"] in ("free", "check")  # such a film can also become a video on the person's own channel
            return {"added": r["id"], "reuse": r["reuse"], "go": "#/viral" if free else f"#/home?clip={r['id']}", "said": "This film is free: its video may stand on your own channel." if free else "Ready to share."}
        r = board.find(q.core, tasks.NET, q.ws, t, q.actor)
    except Invalid as e:
        raise Invalid(e.message, e.code, field="text") from None
    said = f"{r['found']} free film{'s' if r['found'] != 1 else ''} about “{r['words']}”." if r["found"] else f"No free film about “{r['words']}” was found. Try one plain English word."
    return {"found": r["found"], "words": r["words"], "go": f"#/viral?find={quote(r['words'])}", "said": f"{said} {r['note']}".strip()}


def _clip_fields(q: Ask) -> list[dict]:
    r = row(q.core.store.c, "hot", q.ws, q.query.get("id", ""))
    if r["reuse"] != "check" or r["film_id"]:
        return []
    return [F("why", "Why look first?", "note", value=[r["note"]]), F("page", "Its page", "link", value=r["url"]), F("sure", "I opened the page and nothing there speaks against using it", "bool")]


@act("viral.clip", "Post the video itself", "story.write", _clip_fields, view="viral", ref=True, words="re-clip cut remake reuse download highlight", text="The app fetches the film, finds the best moments and finishes them for the phone. The maker is named in the description.")
def _(q):
    r = board.reclip(q.core, q.ws, q.actor, q.want("id"), sure=q.want("sure", bool, default=False))
    return {**r, "see": {"href": f"#/clips/{r['film']}", "label": "Open it"}, "said": "The film is already here." if r["known"] else "The app fetches the film and cuts it. The best moment is finished first."}


@act("viral.hide", "Do not show this again", "story.write", view="viral", ref=True, words="remove dismiss skip")
def _(q):
    i = q.want("id")
    tx(q, lambda c: board.hide(q.core, c, q.ws, i, q.actor))
    return {"said": "Hidden.", "undo": {"do": "viral.show", "args": {"id": i}}}


@act("viral.show", "Show this again", "story.write", view="viral", ref=True, words="undo unhide")
def _(q):
    tx(q, lambda c: board.hide(q.core, c, q.ws, q.want("id"), q.actor, hidden=False))
    return {"said": "It is back on the list."}


@act("viral.now", "Read the lists again now", "source.run", view="viral", words="refresh update viral trending")
def _(q):
    now = q.core.clock.now()

    def go(c):
        a = q.core.jobs.enqueue(c, q.ws, "viral.hour", f"viral:now:{now // MINUTE}:{q.ws}", {"slot_at": now, "by": q.actor, "force": True}, priority=6)
        return {"job": a, "said": "The lists are being read. This takes about half a minute."}
    return tx(q, go)


@act("viral.auto", "Films the app takes by itself", "workflow.write", lambda q: [F("per_day", "How many?", "choice", options=A_DAY, value=str(q.core.store.setting(q.ws, "viral", {})[0].get("per_day", 0)))], view="viral",
     words="automatic daily autopilot free", text="The app takes only films that are free without conditions, and only subjects it knows. The clips wait for your look. Nothing is posted by itself.")
def _(q):
    n = q.want("per_day")
    if n not in [o["value"] for o in A_DAY]:
        raise Invalid("Choose a number from the list.", field="per_day")
    have, version = q.core.store.setting(q.ws, "viral", {})

    def go(c):
        q.core.store.put_setting(c, q.ws, "viral", {**have, "per_day": int(n)}, version, q.actor)
        audit.append(c, q.core.clock.now(), q.ws, q.actor, "viral.auto", "", {"per_day": int(n)})
        return {"said": "Done."}
    return tx(q, go)


@act("source.key", "Connect YouTube's list", "secret.write", lambda q: [F("steps", "How to get the key", "note", value=KEY_STEPS), F("page", "Google's page for the key", "link", value="https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
     F("terms", "YouTube's terms", "link", value="https://www.youtube.com/t/terms"), F("privacy", "Google's privacy policy", "link", value="https://policies.google.com/privacy"), F("value", "Your key", "secret", max=200)], view="viral", ref=True, words="youtube api key connect trending")
def _(q):
    try:
        tx(q, lambda c: sources.connect_key(q.core, c, q.ws, q.actor, q.want("key"), q.want("value", most=200)))
    except Invalid as e:
        raise Invalid(e.message, e.code, field="value") from None
    now = q.core.clock.now()
    tx(q, lambda c: q.core.jobs.enqueue(c, q.ws, "viral.hour", f"viral:key:{now}:{q.ws}", {"slot_at": now, "by": q.actor}, priority=6))
    return {"said": "Connected. The first list comes in about half a minute."}


@act("source.forget", "Remove this key", "secret.write", view="viral", ref=True, danger=True, words="youtube disconnect delete key", text="The key and everything the list gave are deleted from this computer.")
def _(q):
    tx(q, lambda c: sources.forget_key(q.core, c, q.ws, q.actor, q.want("key")))
    return {"said": "The key is gone, and what it gave as well."}


def listing(q: Ask) -> dict:
    g = q.query.get
    return board.listing(q.core, q.ws, g("window") or "day", g("platform", ""), g("lang", ""), g("find", "")[:80], calm=g("calm") != "0")


def picture(q: Ask):
    from .http import File
    p = board.picture(q.core, q.ws, q.args["id"])
    return File(p, kind=board.kind(p))


def register(d: Door) -> None:
    W = "/api/w/{ws}"
    d.add("GET", f"{W}/viral", "view", listing)
    d.add("GET", f"{W}/viral/picture/{{id}}", "view", picture)
    d.add("GET", f"{W}/viral/ask/{{id}}", "view", lambda q: board.request(q.core, q.ws, q.args["id"]))
