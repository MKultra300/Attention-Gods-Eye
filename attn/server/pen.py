"""Who writes the first line of a post: the app itself or a model that the owner picks. And what a person does with such a line."""
from __future__ import annotations

from ..deliver import accounts, ai
from ..kernel.authority import ROLES
from ..kernel.errors import Invalid
from ..viral import costs, pen
from .actions import F, act, tx
from .door import Ask, Door

usd = costs.usd
START = 5_000_000  # what the form proposes for a month


def _form(q: Ask) -> list[dict]:
    """Only what is missing: the key of this company, and a limit. With both here it is one press."""
    to = q.query.get("to") or "app"
    out = [F("to", "", "hidden", value=to)]
    if to == "app":
        return out
    m = ai.model(to)
    k, free, b = ai.book()["makers"][m["maker"]], costs.how(q.core, q.ws) == "free", costs.month(q.core, q.core.store.c, q.ws)
    if pen.asks(q.core, q.ws, m):
        out += [F("steps", "First, there", "note", value=k["steps"], required=False), F("page", "The page for keys", "link", value=k["page"], required=False), F("key", f"The key from {k['company']}", "secret", max=400, hint=f"It begins with {k['key']} and goes to {k['company']} only.")]
    if pen.wants_limit(q.core, q.ws):
        wakes = [a["label"] for a in accounts.lines(q.core.store.c, q.ws) if costs.asleep(a, "free")] if free else []
        also = f" {costs.those(wakes)} {'wakes' if len(wakes) == 1 else 'wake'} up with it." if wakes else ""
        out += [F("version", "", "hidden", value=b["version"]), F("limit", "The most that the app itself may spend in a month, in dollars", "money", value=f"{(b['limit'] or START) / 1e6:.2f}",
                  hint=f"About {usd(pen.hundred(m))} for 100 clips." + (f" The app goes from Free to Both.{also}" if free else ""))]
    return out if len(out) == 1 else [*out, F("phrase", "Your password", "passphrase", hint="You can go back to the app itself at any time, with one press.")]


@act("ai.choose", "Who writes the first line", "budget.write", _form, step_up=False, view="money", ref=True, words="ai model claude gpt openai anthropic opus sonnet haiku fable astra sol luna headline hook caption write text",
     text="The link, the maker’s name and the way to your channel stay as they are.")
def _(q):
    to = q.want("to")
    limit = costs.micro(q.body["limit"], "limit", 2) if q.body.get("limit") not in (None, "") else None
    if (limit or 0) < 0:
        raise Invalid("Write the amount without a minus sign.", field="limit")
    w = pen.choose(q.core, q.token, q.want("phrase", default=""), q.ws, to, q.want("key", default="", most=600), limit, q.want("version", int, default=None))
    return {"said": "The app writes the first line itself." if to == "app" else f"{w['name']} writes the first line from now on." + (f" The app itself may spend at most {usd(limit)} a month." if limit else "")}


@act("ai.forget", "Delete the key", "budget.write", step_up=False, view="money", ref=True, danger=True, words="ai key claude gpt openai anthropic remove", text="The key is destroyed on this computer. At the company it goes on until you delete it there as well.")
def _(q):
    k = q.want("maker")
    pen.forget(q.core, q.token, q.ws, k)
    return {"said": f"The key from {ai.book()['makers'][k]['company']} is deleted here." + ("" if pen.now(q.core, q.ws)["id"] else " The app writes the first line itself.")}


@act("share.words", "Let the AI write the first line", "edition.approve", view="home", ref=True, words="ai line hook headline")
def _(q):
    ids = [str(i) for i in q.want("ids", list)]
    return {"asked": tx(q, lambda c: pen.wish(q.core, c, q.ws, ids))}


@act("share.plain", "Use the title instead", "edition.approve", view="home", ref=True, words="ai line hook headline title")
def _(q):
    tx(q, lambda c: pen.plain(q.core, c, q.ws, q.want("id"), q.actor))
    return {"said": "The title stands there again."}


def seen(q: Ask) -> dict:
    """Who writes, and whether this person may change it."""
    return {**pen.now(q.core, q.ws), "can": "budget.write" in ROLES[q.who["role"]]}


def register(d: Door) -> None:
    d.add("GET", "/api/w/{ws}/ai", "view", lambda q: {**pen.view(q.core, q.ws), "can": seen(q)["can"]})
