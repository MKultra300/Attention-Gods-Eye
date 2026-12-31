"""The switch between free, paid and both, and the page that says what each of them costs."""
from __future__ import annotations

import math

from ..deliver import accounts
from ..kernel.errors import Invalid
from ..viral import costs, pen
from .actions import F, act
from .door import Ask, Door

usd = costs.usd


def _form(q: Ask) -> list[dict]:
    to = q.query.get("to") or "free"
    if to not in costs.MODES:
        raise Invalid("Choose Free, Paid or Both.", field="to")
    if to == "free":
        return [F("to", "", "hidden", value=to)]
    x, pace = costs.prices()["x_post"], costs.view(q.core, q.ws)["pace"]
    usual = math.ceil(pace * costs.MONTH * x / 1e6)
    b = costs.month(q.core, q.core.store.c, q.ws)
    return [F("to", "", "hidden", value=to), F("version", "", "hidden", value=b["version"]), F("limit", "The most that the app itself may spend in a month, in dollars", "money", value=f"{(b['limit'] or usual * 1_000_000) / 1e6:.2f}",
              hint=f"It holds for posts through X’s own door and for first lines by an AI. A post there costs {usd(x)}, so {usd(usual * 1_000_000)} pays for {pace} a day. Buffer and other services bill you themselves, and this limit does not hold them."),
            F("phrase", "Your password", "passphrase", hint="You sign for this limit. You can go back to Free at any time, with one press.")]


@act("costs.choose", "Free, paid, or both", "budget.write", _form, step_up=False, view="money", ref=True, words="costs price budget money spend free paid both switch cheap limit", text="Before anything that costs money leaves, its price is put aside. The app never passes the limit.")
def _(q):
    to = q.want("to")
    limit = None
    if to in costs.MODES and to != "free":
        limit = costs.micro(q.body.get("limit"), "limit", 2)
        if limit < 0:
            raise Invalid("Write the amount without a minus sign.", field="limit")
    costs.choose(q.core, q.token, q.want("phrase", default=""), q.ws, to, limit, q.want("version", int, default=None))
    own = accounts.lines(q.core.store.c, q.ws)
    if to == "free":
        rest = [n for n in (*(a["label"] for a in own if costs.asleep(a, to)), pen.now(q.core, q.ws)["name"]) if n]
        return {"said": "Set to Free. Nothing can cost money now." + (f" {costs.those(rest)} rest{'' if len(rest) > 1 else 's'} until you choose Paid or Both." if rest else "")}
    said = f"Set to {costs.MODES[to][0]}. The app itself may spend at most {usd(limit)} a month."
    return {"said": said + (" No network is connected yet, so nothing goes out." if to == "paid" and not own else "")}


def page(q: Ask) -> dict:
    from .share import kinds
    n = q.query.get("pace") or ""
    if n and not n.isdigit():
        raise Invalid("Write how many clips a day as a number.", field="pace")
    return {**costs.view(q.core, q.ws, int(n) if n else None), "kinds": kinds(q)}


def register(d: Door) -> None:
    d.add("GET", "/api/w/{ws}/costs", "view", page)
