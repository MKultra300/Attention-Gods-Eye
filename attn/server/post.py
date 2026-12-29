"""The page Post and its buttons: one yes per film, then one press per network."""
from __future__ import annotations

import json
from urllib.parse import urlsplit

from .. import clips
from ..viral import lines, share
from ..deliver import accounts, hand, ops
from ..kernel import audit, events
from ..kernel.clock import DAY
from ..kernel.db import J, row
from ..kernel.errors import Conflict, Invalid
from .actions import F, act, tx
from .door import Ask, Door
from .http import File
from .share import kinds

SITES = {"tiktok": ("tiktok.com",), "instagram": ("instagram.com",), "youtube": ("youtube.com", "youtu.be"), "facebook": ("facebook.com", "fb.watch")}


def _and(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


@act("post.give", "Post", "edition.approve", view="post", ref=True, words="upload publish share send tiktok instagram youtube facebook reels shorts", text="You say yes to exactly this film. The text is copied, the film is saved, and the page of the network opens.")
def _(q):
    if done := q.want("done", default="", most=60):
        tx(q, lambda c: hand.up(q.core, c, q.ws, done, q.actor))  # a fact: it stays, whatever becomes of the next one
    e, to = q.want("id"), q.want("to")
    o = tx(q, lambda c: hand.give(q.core, c, q.ws, e, q.want("digest"), to, q.want("every", list), q.actor, q.want("watched", int, default=None)))
    a, ed = accounts.get(q.core.store.c, q.ws, to), row(q.core.store.c, "edition", q.ws, e)
    if a["adapter"] != "hand":
        return {"op": o["id"], "said": f"The app posts it to {a['label']} by itself now."}
    return {"op": o["id"], "file": f"/api/w/{q.ws}/post/{o['id']}/video", "name": hand.filename(json.loads(ed["meta"])["title"]), "text": hand.words(ed)[a["platform"]]}


@act("post.up", "Yes, it is up", "edition.approve", view="post", ref=True, words="posted done confirm online", text="The app writes down what you say. It cannot see your account.")
def _(q):
    o = tx(q, lambda c: hand.up(q.core, c, q.ws, q.want("id"), q.actor))
    if o["kind"] == "withdraw":
        return {"op": o["id"], "said": "Written down: it is gone."}
    out = [r[0] for r in q.core.store.all("SELECT a.label FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id=? AND o.kind='publish' AND o.state='told' ORDER BY o.rowid", o["edition_id"])]
    return {"op": o["id"], "said": f"Done. It is up on {_and(out)}."}


@act("post.back", "It is not up", "edition.approve", view="post", ref=True, words="undo mistake not posted")
def _(q):
    return tx(q, lambda c: {"op": hand.back(q.core, c, q.ws, q.want("id"), q.actor)["id"], "said": "Written down: it is not up."})


@act("post.leave", "Not there", "op.cancel", view="post", ref=True, words="leave out skip network not posted")
def _(q):
    return tx(q, lambda c: {"op": hand.leave(q.core, c, q.ws, q.want("id"), q.actor)["id"], "said": "Left out."})


@act("post.to", "Where I post", "edition.approve", view="post", ref=True, words="networks tiktok instagram youtube facebook on off")
def _(q):
    tx(q, lambda c: hand.choose(q.core, c, q.ws, q.want("to"), q.want("on", bool), q.actor, q.want("id", default="", most=60)))
    return {}


@act("post.skip", "Skip", "story.write", view="post", ref=True, words="next throw away enough not this one")
def _(q):
    i = q.want("id")
    kind = q.core.store.val("SELECT s.kind FROM story s JOIN edition e ON e.story_id=s.id WHERE e.id=? AND e.workspace_id=?", i, q.ws)

    def go(c):
        if hand.enough(q.core, c, q.ws, i, q.actor) and kind == "clip":
            clips.away(q.core, c, q.ws, i, q.actor)
            return {"said": "Thrown away.", "undo": {"do": "clip.back", "args": {"id": i}}}
        return {"said": "Good. It stays where it is, and the rest is left out."}
    return tx(q, go)


@act("post.reads", "I understand this language", "review.write", view="post", ref=True, words="language reader")
def _(q):
    return tx(q, lambda c: hand.reads(q.core, c, q.ws, q.actor, q.want("lang", most=5)) or {"said": "Good to know. You can judge and post films in this language now."})


@act("post.link", "Keep the link", "edition.approve", lambda q: [F("link", "Address of the post", "address", max=400, hint="Open your post there, press Share and copy the link.")], view="post", ref=True, words="address url copy")
def _(q):
    o, u = ops.get(q.core.store.c, q.want("id"), q.ws), q.want("link", most=400).strip()
    p, site = accounts.get(q.core.store.c, q.ws, o["account_id"])["platform"], urlsplit(u)
    if o["state"] not in ops.OUT:
        raise Conflict("Say first that it is up.", "not_up")
    if site.scheme != "https" or not any((site.hostname or "") == s or (site.hostname or "").endswith("." + s) for s in SITES.get(p, ())):
        raise Invalid(f"This is not an address of {hand.NETWORKS[p]['name']}." if p in SITES else "This is not an address of that network.", "form", field="link")

    def keep(c):
        c.execute("UPDATE op SET observed=? WHERE id=?", (J({**o["observed"], "link": u}), o["id"]))
        audit.append(c, q.core.clock.now(), q.ws, q.actor, "op.link", o["id"], {"link": u})
        events.emit(c, q.core.clock.now(), q.ws, "ops", o["id"], {"link": True})
        return {"op": o["id"], "said": "Kept."}
    return tx(q, keep)


def page(q: Ask) -> dict:
    return {**hand.listing(q.core, q.core.store.c, q.ws, q.actor), "shared": share.recent(q.core, q.ws, q.core.clock.now() - 30 * DAY), "learned": share.learned(q.core, q.ws), "lines": lines.view(q.core, q.ws), "kinds": kinds(q), "channel": share.channel(q.core, q.ws)}


def video(q: Ask) -> File:
    path, name = hand.film(q.core, q.ws, q.args["id"])
    return File(path, name, download=True)


def register(d: Door) -> None:
    W = "/api/w/{ws}"
    d.add("GET", f"{W}/post", "view", page)
    d.add("GET", f"{W}/post/{{id}}/video", "edition.approve", video)
