"""Free, paid, or both: one switch with three positions, and what each of them costs.

Free: nothing may cost money. What has a free door goes out by itself, and for the rest a page opens with the finished text. Paid: everything goes out by itself and
no page opens; what the app has no paid door to is left out. Both: what has a door goes by itself, and for the rest a page opens. The lock sits deeper, in the ledger,
where every amount has to be promised before anything leaves: in Free the ledger promises nothing to anybody."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from decimal import Decimal
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

from ..kernel import audit, events
from ..kernel.clock import DAY, new_id
from ..kernel.errors import Invalid

MODES = {"free": ("Free", "Nothing can cost money. What has a free door goes out by itself. For the rest a page opens with the finished text, and you press the last button."),
         "paid": ("Paid", "Everything goes out by itself, and no page opens. Networks to which the app has no door are left out."),
         "both": ("Both", "Free where it is free, paid where that saves you a press. For the rest a page opens with the finished text.")}
PASSED = ("x", "facebook", "threads", "linkedin")  # networks that take a link through Buffer and have no free door of their own
OPEN = ("telegram", "discord", "bluesky", "mastodon")  # networks that take a post from an app for nothing
PACE, MOST, MONTH = 3, 50, 30  # clips a day until the app has seen how many it really are, the most that can be reckoned with, and the days of a month
SLEEPS = "It costs money, and the app is set to Free."


@cache
def prices() -> dict:
    return json.loads((Path(__file__).parents[1] / "data" / "prices.json").read_text("utf-8"))


def usd(micro: int) -> str:
    return f"${micro / 1e6:,.2f}"


def micro(v, field: str = "amount", digits: int = 6) -> int:
    """An amount someone typed, as millionths. Exact: never through a binary fraction. What can be read in two ways is asked again: “12,50” is twelve and a half for some people, and would be more than a thousand here."""
    m = re.fullmatch(r"(-?(?:\d{1,3}(?:,\d{3})+|\d+))(?:\.(\d+))?", str(v).replace("$", "").strip())
    if m is None:
        raise Invalid("Write an amount like 25 or 12.50, with a point before the cents.", field=field)
    if len(m[2] or "") > digits:
        raise Invalid(f"Write at most {'two' if digits == 2 else digits} digits after the point.", field=field)
    x = Decimal(f"{m[1].replace(',', '')}.{m[2] or 0}")
    if abs(x) > 10_000_000:
        raise Invalid("This amount is out of range.", field=field)
    return int(x * 1_000_000)


# the switch -------------------------------------------------------------------------------------------------------------------
def how(core, ws: str) -> str:
    """Free, until somebody has chosen something else."""
    return core.store.setting(ws, "costs", {})[0].get("mode", "free")


def those(names: list[str]) -> str:
    """Several names in one sentence."""
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def asleep(a: dict, to: str) -> bool:
    """A line that costs money rests while the app is set to Free. Its key and its permission stay."""
    return to == "free" and bool(a["per_post"] or a["per_month"])


def choose(core, token: str, phrase: str, ws: str, to: str, limit: int | None = None, version: int | None = None) -> str:
    """Free is one press. Whatever may cost money needs the owner's password, and the limit of the month is signed with it. `version`: the limit as the person saw it; one that was changed elsewhere since then is not written over."""
    if to not in MODES:
        raise Invalid("Choose Free, Paid or Both.", field="to")
    who = core.auth.require(token, ws, "budget.write", step_up=False)["principal_id"]
    if to != "free":
        core.auth.step_up(token, phrase)
    with core.store.tx() as c:
        if to != "free" and limit is not None:
            b = purse(core, c, ws)
            core.budget.set_limit(c, ws, b["id"], limit, b["version"] if version is None else version, who, unfreeze=True)
        _write(core, c, ws, to, who)
        audit.append(c, core.clock.now(), ws, who, "costs.chosen", "costs", {"mode": to, "limit_micro": limit})
        events.emit(c, core.clock.now(), ws, "settings", "costs", {})
    return to


def _write(core, c, ws: str, to: str, who: str) -> None:
    core.store.put_setting(c, ws, "costs", {"mode": to}, core.store.setting(ws, "costs", {})[1], who)


def begin(core, c, ws: str) -> None:
    """The ledger looks at the switch itself, so it is written down from the first day on, and in an older installation with the first start of this version."""
    if c.execute("SELECT 1 FROM setting WHERE workspace_id=? AND k='costs'", (ws,)).fetchone() is None:
        _write(core, c, ws, "free", "system")
    purse(core, c, ws)


# the money of a month ------------------------------------------------------------------------------------------------------------
def month(core, c, ws: str) -> dict:
    """What may be spent this month. A month in which nothing was spent yet has no budget of its own so far: it takes over the limit of the last one."""
    now = core.clock.now()
    r = c.execute("SELECT id FROM budget WHERE workspace_id=? AND starts_at<=? ORDER BY ends_at DESC,starts_at DESC,rowid DESC LIMIT 1", (ws, now)).fetchone()
    b = core.budget.summary(c, r["id"]) if r else {"currency": "USD", "limit": 0, "frozen_reason": None, "ends_at": 0}
    if b["ends_at"] > now:
        return b
    z = ZoneInfo(c.execute("SELECT tz FROM workspace WHERE id=?", (ws,)).fetchone()[0])
    d = datetime.fromtimestamp(now / 1000, z)
    first, last = (int(datetime(y, m, 1, tzinfo=z).timestamp() * 1000) for y, m in ((d.year, d.month), (d.year + d.month // 12, d.month % 12 + 1)))
    return {"id": "", "name": f"{d:%B %Y}", "currency": b["currency"], "limit": b["limit"], "reserved": 0, "spent": 0, "available": b["limit"], "held_count": 0, "frozen_reason": b["frozen_reason"], "starts_at": max(first, b["ends_at"]), "ends_at": last, "version": 1}


def purse(core, c, ws: str) -> dict:
    """The budget of this month. Every month has its own, with the limit that the owner has signed and nothing spent. Money that an unexpected bill froze stays frozen."""
    b = month(core, c, ws)
    if b["id"]:
        return b
    name, n = b["name"], 1
    while c.execute("SELECT 1 FROM budget WHERE workspace_id=? AND name=?", (ws, name)).fetchone():  # somebody moved to another time zone on the last day of a month
        name, n = f"{b['name']} ({n + 1})", n + 1
    i = core.budget.create(c, ws, name, b["currency"], b["limit"], b["starts_at"], b["ends_at"])
    c.execute("UPDATE budget SET frozen_reason=? WHERE id=?", (b["frozen_reason"], i))
    return core.budget.summary(c, i)


def bar(core, c, ws: str, a: dict, sid: str = "") -> str:
    """Why money keeps this place from taking anything right now, or nothing. `sid`: the post that is asked about. What is put aside for it already is not counted against it."""
    if asleep(a, how(core, ws)):
        return SLEEPS
    if not a["per_post"]:
        return ""
    b = month(core, c, ws)
    if b["frozen_reason"]:
        return "Spending is on hold until you have looked at the last bill. Choose Paid or Both again on the page Costs."
    if not b["limit"]:
        return "It costs money, and no limit is set for this month. Set one on the page Costs."
    return "" if b["available"] >= a["per_post"] or sid and _held(c, sid) else f"The limit of {usd(b['limit'])} for this month is reached."


def _held(c, sid: str) -> list:
    """What is put aside for one post at the moment."""
    return c.execute("SELECT op_key,max_micro FROM reservation WHERE op_key>? AND op_key<? AND state='reserved'", (f"share:{sid}:", f"share:{sid};")).fetchall()


def promise(core, c, ws: str, a: dict, sid: str, job: str) -> str:
    """The price of one post is put aside before anything leaves. It says why not, or nothing."""
    if not a["per_post"] or _held(c, sid):
        return ""
    key = f"share:{sid}:{job}"
    if core.budget.reserve(c, purse(core, c, ws)["id"], key, f"A post on {a['label']}", a["per_post"])["state"] == "reserved":
        return ""
    core.budget.release(c, key, "Nothing was sent.")
    return bar(core, c, ws, a) or "It would cost more than the app may spend."


def settle(core, c, sid: str) -> None:
    """The post is there, so what was put aside for it is spent."""
    for r in _held(c, sid):
        core.budget.settle(c, r["op_key"], r["max_micro"], note="By the price list. The bill of the network is what counts.")


def release(core, c, sid: str, why: str) -> None:
    for r in _held(c, sid):
        core.budget.release(c, r["op_key"], why)


def look(core, ws: str, kind: str, fn):
    """X takes a cent at most for looking at one's own account as well. That is put aside like everything else, before anybody asks."""
    if kind != "x":
        return fn()
    key = f"look:{new_id('t')}"
    with core.store.tx() as c:
        ok = core.budget.reserve(c, purse(core, c, ws)["id"], key, "Looking at your account on X", prices()["x_look"])["state"] == "reserved"
        if not ok:
            core.budget.release(c, key, "Nobody was asked.")
    if not ok:
        raise Invalid("X charges for every post, and there is no money left for this month. Raise the limit on the page Costs first.", "costs")
    done = False
    try:
        out = fn()
        done = True
        return out
    finally:
        with core.store.tx() as c:
            core.budget.settle(c, key, prices()["x_look"], note="By the price list. The bill of the network is what counts.") if done else core.budget.release(c, key, "X gave no account.")


def typed(kind: str, form: dict) -> tuple[int, int]:
    """What a post and what a month cost through this door, as the person has written it down."""
    x = micro(form.get("price") or prices()["x_post"] / 1e6, "price") if kind == "x" else 0
    m = micro(form.get("month") or 0, "month", 2) if kind == "service" else 0
    if kind == "x" and x <= 0:
        raise Invalid("X takes money for every post. Write what its price list says, for example 0.20.", field="price")
    if m < 0:
        raise Invalid("Write the amount without a minus sign.", field="month")
    return x, m


def may(core, ws: str, kind: str, a_month: int = 0) -> None:
    """Whether a door that costs money may be opened at all."""
    if how(core, ws) == "free" and (kind == "x" or a_month):
        name = {"x": "X charges for every post", "buffer": "Buffer’s paid plan costs money"}.get(kind, "This service costs money")
        raise Invalid(f"{name}, and the app is set to Free. Choose Paid or Both on the page Costs first.", "costs")


def tend(core) -> None:
    """Every hour: the budget of this month exists, and what was put aside for a post that will never leave is free again."""
    from . import pen
    s = core.store
    for w in s.all("SELECT id FROM workspace"):
        with s.tx() as c:
            begin(core, c, w["id"])
            for r in c.execute("SELECT r.op_key FROM reservation r JOIN budget b ON b.id=r.budget_id WHERE b.workspace_id=? AND r.state='reserved' AND r.op_key LIKE 'share:%'", (w["id"],)).fetchall():
                sid = r["op_key"].split(":")[1]
                x = c.execute("SELECT state FROM share WHERE id=?", (sid,)).fetchone()
                if x is None or x["state"] == "refused":
                    release(core, c, sid, "The post never left.")
            pen.tend(core, c, w["id"])


def takes(paid: bool) -> int:
    """So many posts a day one channel at Buffer takes from a program. Buffer counts questions, and a post takes two: send it, and look whether it is out."""
    return prices()["buffer_asks"][paid] // 2 // MONTH


# what each position costs ------------------------------------------------------------------------------------------------------------
def sums(nets: list[str], a_day: int) -> dict:
    """For these networks and so many clips a day: what a month costs in each position, what goes out by itself, and how many last presses are left. The way is always the cheapest that the position allows."""
    p, own = prices(), [n for n in nets if n in OPEN]
    passed, rest = [n for n in nets if n in PASSED], [n for n in nets if n not in OPEN and n not in PASSED]
    small = bool(passed) and a_day > takes(False)  # so many a day are more than the free plan carries
    plan, row = lambda k: 0 if k <= p["buffer_free"] and not (k and small) else k * p["buffer_month"], lambda money, way, alone, hand, out=(): {"month": money, "way": way, "passed": sum(n in PASSED for n in alone), "alone": alone, "hand": hand, "presses": len(hand) * a_day, "out": list(out)}
    ways = [(plan(len(passed)), "buffer"), *([(plan(len(passed) - 1) + p["x_post"] * a_day * MONTH, "x")] if "x" in passed else [])]
    money, way = min(ways)
    n = 0 if small else p["buffer_free"]
    out = {"free": {**row(0, "", passed[:n] + own, passed[n:] + rest), "small": small}, "paid": row(len(passed) * p["buffer_month"], "buffer" if passed else "", passed + own, [], rest), "both": row(money, way if money else "", passed + own, rest)}
    return {**out, "best": "both" if out["both"]["presses"] < out["free"]["presses"] else "free"}


def view(core, ws: str, pace: int | None = None) -> dict:
    """The page about costs: the position, this month, what every connected line costs, who writes the first line, and the three positions reckoned with the person's own networks and pace."""
    from ..deliver import accounts
    from . import lines, pen, share
    s, now, to = core.store, core.clock.now(), how(core, ws)
    if pace is not None and not 1 <= pace <= MOST:
        raise Invalid(f"Choose from 1 to {MOST} clips a day.", field="pace")
    r = s.one("SELECT count(DISTINCT url) n,min(at) first FROM share WHERE workspace_id=? AND by<>? AND at>? AND state<>'refused'", ws, core.auth.service(ws), now - MONTH * DAY)
    real = min(MOST, math.ceil(r["n"] / max(1.0, (now - r["first"]) / DAY))) if r["n"] else 0
    n, v, own = pace or real or PACE, s.setting(ws, "share_to", {})[0].get("on"), accounts.lines(s.c, ws)
    picked, rows = share.FIRST if v is None else v, []
    for a in own:
        every = lines.WHEN[lines.when(a)][0]
        a_day = min(a["daily_cap"], (n if a["id"] in picked else 0) + (DAY / every if every else 0))
        rows.append({"id": a["id"], "kind": a["adapter"], "label": a["label"], "post": a["per_post"], "month": a["per_month"] + round(a["per_post"] * a_day * MONTH), "asleep": asleep(a, to)})
    ai = pen.brief(core, ws)
    nets = list(dict.fromkeys([*(k for k in (*share.PLACES, "repost") if k in picked), *(a["platform"] for a in own if a["id"] in picked and a["platform"] != "service")]))
    plans = sums(nets, n)
    for k in MODES:
        plans[k]["ai"] = 0 if k == "free" else ai["each"] * n * MONTH
    return {"how": to, "pace": n, "measured": pace is None and real > 0, "nets": nets, "names": {k: share.PLACES[k][0] if k in share.PLACES else {"repost": "Repost on TikTok and Instagram", "discord": "Discord", "mastodon": "Mastodon"}[k] for k in nets}, "lines": rows, "plans": plans,
            "modes": {k: {"name": a, "text": b} for k, (a, b) in MODES.items()}, "budget": month(core, s.c, ws), "ai": ai, "buffer_day": takes(False), **{k: prices()[k] for k in ("checked", "x_post", "buffer_month", "buffer_free", "stack", "sources")}}
