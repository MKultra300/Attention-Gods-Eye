"""The workflow page: what is in force, the draft and what it would change, last week under other rules, and the versions."""
from __future__ import annotations

import json

from .. import flow
from ..data import assets
from ..deliver import accounts
from ..kernel.errors import Conflict, Invalid, NotFound
from ..story.numbers import NAMES
from ..story.text import T
from .actions import F, act, text_fields, typed
from .door import Ask, Door
from .views import names


def whole(q: Ask) -> dict:
    f, c, who = flow.Flow(q.core), q.core.store.c, names(q.core, q.ws)
    v, now = f.view(q.ws), q.core.clock.now()
    for x in (v["now"], *([v["draft"]] if v["draft"] else []), *v["versions"]):
        x["by"] = who.get(x["by"], "Someone who left")
    say = lambda la: [{"value": a["key"], "label": a["title"], "why": (assets.problem(c, now, q.ws, a) or ("", ""))[1]} for a in assets.voices(c, q.ws, la)]
    return {**v, "kinds": flow.KINDS, "langs": NAMES, "need": flow.READERS, "readers": {la: flow.readers(c, q.ws, la) for la in NAMES}, "voices": {la: say(la) for la in NAMES}, "usual_gap_h": flow.GAP_H,
            "dests": [{**{k: a[k] for k in ("id", "label", "environment", "adapter", "platform", "status", "tz", "version")}, "visibility": accounts.ADAPTERS[a["adapter"]]["visibility"]} for a in accounts.listing(c, q.ws)]}


def version(q: Ask) -> dict:
    """One version: its drawing, what it changed, and what has changed since."""
    n, f = q.args["id"], flow.Flow(q.core)
    if not n.isdigit():
        raise NotFound("There is no such version.")
    n, v = int(n), f.view(q.ws)
    r = q.core.store.one("SELECT * FROM workflow WHERE workspace_id=? AND version=? AND state<>'draft'", q.ws, n)
    here = f.compare(q.ws, n, v["now"]["version"])  # says so when there is no such version
    return {"version": n, "graph": json.loads(r["graph"]), "note": r["note"], "at": r["activated_at"], "by": names(q.core, q.ws).get(r["created_by"], "Someone who left"),
            "changed": f.compare(q.ws, n - 1, n) if n > 1 else [], "since": here}


def again(q: Ask) -> dict:
    """The last days as they would have gone, under the rules in force and under the draft."""
    d = q.query.get("days", "7")
    if not d.isdigit() or not 1 <= int(d) <= 90:
        raise Invalid("Choose 1 to 90 days.")
    f, c = flow.Flow(q.core), q.core.store.c
    v = f.view(q.ws)["draft"]
    r = flow.parse(v["graph"])[0] if v and not v["problems"] else None
    return {"days": int(d), "now": f.replay(q.ws, flow.read(c, q.ws), int(d)), "draft": f.replay(q.ws, r, int(d)) if r else None}


def save(q: Ask) -> dict:
    g = q.body.get("graph")
    flow.Flow(q.core).save(q.ws, q.actor, g if isinstance(g, dict) else {}, q.want("expect", default="", most=64))
    return whole(q)


def _step(q: Ask) -> tuple[dict, dict, str, str]:
    v = flow.Flow(q.core).view(q.ws)
    kind, la = (q.query.get(k) or q.body.get(k) or "" for k in ("kind", "lang"))
    g = (v["draft"] or v["now"])["graph"]
    s = next((s for s in g["steps"] if s["kind"] == "story" and s["of"] == kind), None)
    if s is None or la not in T.get(kind, {}):
        raise Invalid("Choose a kind of story and a language from the drawing.", field="kind")
    return g, s, kind, la


def _text(q: Ask) -> list[dict]:
    g, s, kind, la = _step(q)
    v = flow.Flow(q.core).view(q.ws)["draft"]
    base = T[kind][la]
    return [F("kind", "", "hidden", value=kind), F("lang", "", "hidden", value=la), F("expect", "", "hidden", value=v["sha"] if v else "", required=False), *text_fields(base, s["texts"].get(la, {}), [b for b, x in base.items() if isinstance(x, dict)])]


@act("workflow.text", "Change the standard words", "workflow.write", _text, view="workflows", ref=True, words="template title cover script wording",
     text="These words are used for every new film of this kind in this language. Words in {braces} are verified facts and are filled in for each story. Films that exist stay as they are.")
def _(q):
    g, s, kind, la = _step(q)
    ed = typed(T[kind][la], s["texts"].get(la, {}), q.body)
    if ed and (why := flow.Flow(q.core).try_text(kind, la, ed)):
        raise Invalid(why, "text")
    s["texts"] = {**{k: v for k, v in s["texts"].items() if k != la}, **({la: ed} if ed else {})}
    flow.Flow(q.core).save(q.ws, q.actor, g, q.want("expect", default="", most=64))
    return {"said": "The words are in the draft. They count once you put it in force."}


@act("workflow.discard", "Throw the draft away", "workflow.write", view="workflows", ref=True, danger=True, words="draft delete cancel", text="What is in force stays as it is. The changes in the draft are lost.")
def _(q):
    flow.Flow(q.core).discard(q.ws, q.actor, q.want("expect", most=64))
    return {"said": "The draft is gone. Nothing in force has changed."}


@act("workflow.renew", "Bring the draft up to date", "workflow.write", view="workflows", ref=True, words="draft rebase merge", text="Something else came into force since the draft was started. Your changes are put on top of it, and you see the differences again.")
def _(q):
    flow.Flow(q.core).renew(q.ws, q.actor, q.want("expect", most=64))
    return {"said": "The draft now starts from what is in force. Look at the changes again."}


@act("workflow.take", "Use this version as a draft", "workflow.write", view="workflows", ref=True, words="restore earlier version draft")
def _(q):
    flow.Flow(q.core).take(q.ws, q.actor, q.want("version", int))
    return {"said": "It is a draft now. Nothing in force has changed yet."}


@act("workflow.activate", "Put it in force", "workflow.activate", lambda q: [F("note", "What is this change for?", required=False, max=200, hint="It stands in the history of versions.")], view="workflows", ref=True, words="activate publish workflow draft apply",
     text="New stories follow the new rules from now on. Films that wait and are no longer wanted are put aside. Nothing that was made or sent is done again, and no permission to post is given.")
def _(q):
    only = q.want("only", list, default=None)
    r = flow.Flow(q.core).activate(q.token, q.ws, q.want("expect", most=64), only=only, note=q.want("note", default="", most=200))
    return {**r, "said": f"In force as version {r['version']}."}


@act("workflow.undo", "Undo the last change of the workflow", "workflow.activate", view="workflows", danger=True, words="undo revert workflow back previous rules",
     text="The rules before the last change come back. Films and posts that were put aside return to where they were. Nothing is made or sent a second time.")
def _(q):
    if flow.Flow(q.core).view(q.ws)["draft"]:
        raise Conflict("There is a draft. Put it in force or throw it away first, so that nothing gets mixed up.", "draft")
    r = flow.Flow(q.core).undo(q.token, q.ws)
    return {**r, "said": f"The earlier rules are back, as version {r['version']}."}


def register(d: Door) -> None:
    w = "/api/w/{ws}"
    d.add("GET", f"{w}/workflow", "view", whole)
    d.add("GET", f"{w}/workflow/{{id}}", "view", version)
    d.add("GET", f"{w}/replay", "view", again)
    d.add("POST", f"{w}/workflow", "workflow.write", save)


__all__ = ["register"]
