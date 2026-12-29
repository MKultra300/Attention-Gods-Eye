"""The buttons of the share loop: out, skip, my channel, my networks, those that the app serves by itself, and what the app learned."""
from __future__ import annotations

from .. import browse
from ..deliver import accounts, open as nets
from ..kernel.db import row
from ..kernel.errors import Conflict, Invalid
from ..viral import board, lines, share
from .actions import F, O, act, tx
from .door import Ask, Door


def _names(q: Ask, i: str, to: list[str]) -> list[str]:
    own = board.NAME.get(q.core.store.val("SELECT platform FROM hot WHERE id=?", i), "its own network")
    return [share.PLACES[k][0] if k in share.PLACES else own for k in to]


def _and(n: list[str]) -> str:
    return " and ".join([", ".join(n[:-1]), n[-1]] if len(n) > 1 else n)


@act("share.out", "Share", "edition.approve", view="home", ref=True, words="repost link send spread viral x facebook threads youtube whatsapp telegram reddit bluesky linkedin tiktok instagram",
     text="The app opens each network with the finished text and the link of the clip, and you press the last button there. Networks that you have connected get it at once. Nothing is downloaded or copied.")
def _(q):
    i, to = q.want("id"), list(dict.fromkeys(q.want("to", list)))
    own = {a["id"]: a["label"] for a in accounts.lines(q.core.store.c, q.ws)}
    pages, sent = [k for k in to if k not in own], [own[k] for k in to if k in own]
    go = bool(pages) and q.want("open", bool, default=False) and _opens(q)
    new = tx(q, lambda c: share.out(q.core, c, q.ws, i, to, q.actor))
    if go:
        at = {k["key"]: k["address"] for k in share.ready(q.core, q.ws, i)["links"]}
        try:
            browse.pages([at[k] for k in pages])
        except (OSError, ValueError) as e:
            if new:
                tx(q, lambda c: share.undo(q.core, c, q.ws, i, new, q.actor))
            raise Conflict("Your browser could not be opened from here. Press again, and the pages open from this window.", "browser") from e
    said = " ".join([f"On its way to {_and(sent)}."] * bool(sent) + [f"Open now: {_and(_names(q, i, pages))}."] * bool(pages))
    return {"shared": new, "opened": go, "said": said, **({"undo": {"do": "share.undo", "args": {"id": i, "to": new}}} if new else {})}


@act("share.undo", "It did not go out", "edition.approve", view="home", ref=True, words="undo share mistake not posted")
def _(q):
    stays = tx(q, lambda c: share.undo(q.core, c, q.ws, q.want("id"), q.want("to", list), q.actor))
    return {"stays": stays, "said": f"Taken back here. It stands on {_and(stays)} already: delete it there." if stays else "Taken back. The clip waits again."}


@act("share.skip", "Skip this clip", "story.write", view="home", ref=True, words="next not this one dismiss")
def _(q):
    i = q.want("id")
    tx(q, lambda c: share.skip(q.core, c, q.ws, i, q.actor))
    return {"said": "Skipped.", "undo": {"do": "share.back", "args": {"id": i}}}


@act("share.back", "Bring this clip back", "story.write", view="home", ref=True, words="undo skip")
def _(q):
    tx(q, lambda c: share.back(q.core, c, q.ws, q.want("id"), q.actor))
    return {"said": "It is back."}


@act("share.channel", "My channel", "settings.write", lambda q: [F("url", "Address of your channel", "address", max=200, required=False, value=share.channel(q.core, q.ws), hint="Open your channel, copy its address and paste it here. For example youtube.com/@yourname")], view="home",
     words="link back profile address youtube tiktok instagram follow", text="This address stands under everything you share, so that people find the way to you.")
def _(q):
    u = tx(q, lambda c: share.my_channel(q.core, c, q.ws, q.want("url", default="", most=300), q.actor))
    return {"channel": u, "said": "Good. It stands under every share from now on." if u else "Your shares go out without a way back to you."}


@act("share.to", "Networks I share on", "edition.approve", view="home", ref=True, words="networks x facebook threads youtube whatsapp telegram reddit bluesky linkedin on off")
def _(q):
    tx(q, lambda c: share.choose(q.core, c, q.ws, q.want("to"), q.want("on", bool), q.actor))
    return {}


# networks that the app serves by itself ---------------------------------------------------------------------------------------
def kinds(q: Ask) -> list[dict]:
    """What can be connected here. A practice workspace reaches nothing real."""
    return [] if q.core.store.val("SELECT practice FROM workspace WHERE id=?", q.ws) else [{"key": k, "name": n.name, "what": n.what} for k, n in nets.KINDS.items()]


def _line_form(q: Ask) -> list[dict]:
    k = q.query.get("kind") or "telegram"
    if k not in nets.KINDS:
        raise Invalid("Choose a network from the list.", field="kind")
    n = nets.KINDS[k]
    return [F("kind", "", "hidden", value=k), F("steps", "First, there", "note", value=list(n.steps), required=False), *(F(name, label, type, max=600, hint=hint) for name, label, type, hint in n.asks),
            F("alone", "Also post the best clip of every hour by itself, day and night", "bool", value=False, required=False), F("phrase", "Your password", "passphrase", hint=SIGNS)]


SIGNS = f"You sign for this one place: links of clips, at most {lines.A_DAY} a day, for {lines.DAYS} days. You can take it back at any time."


@act("line.connect", "Connect a network", "account.write", _line_form, step_up=False, view="post", ref=True, words="telegram discord bluesky mastodon zapier make ifttt webhook automatic by itself bot key",
     text="The app posts there itself: the link of the clip, its maker’s name and the way to your channel.")
def _(q):
    k = q.want("kind")
    form = {n: q.want(n, default="", most=600) for n, *_ in nets.KINDS[k].asks} if k in nets.KINDS else {}
    alone = q.want("alone", bool, default=False)
    r = lines.connect(q.core, q.token, q.want("phrase"), q.ws, k, form, "hour" if alone else "press")
    what = f"The first clip is on its way: “{r['first'][0]}”." if r["first"] else "The first clip goes out after the next reading of the lists." if alone else "The next press on Share goes there too."
    return {"id": r["id"], "said": f"{r['label']} is connected. {what}"}


def _line(q: Ask, i: str) -> dict:
    return accounts.get(q.core.store.c, q.ws, i, line=True)


def _when_form(q: Ask) -> list[dict]:
    a = _line(q, q.query.get("id", ""))
    return [F("when", "When does a clip go there?", "choice", value=lines.when(a), options=O((k, w[2]) for k, w in lines.WHEN.items())), F("langs", "Only clips in", "choices", options=O(share.LANG.items()), value=a["langs"], required=False, hint="Nothing chosen means every language."),
            F("phrase", "Your password", "passphrase", hint=SIGNS)]


@act("line.change", "When clips go there", "account.write", _when_form, step_up=False, view="post", ref=True, words="hourly daily weekly automatic by itself renew permission language",
     text="What goes out by itself is the first clip of the list that is not there yet. Nobody has looked at it before. Clips about harm and politics are left out.")
def _(q):
    a, w = _line(q, q.want("id")), q.want("when")
    lines.allow(q.core, q.token, q.want("phrase"), q.ws, a["id"], w, q.want("langs", list, default=[]))
    return {"said": f"{a['label']}: {lines.WHEN[w][2]}. The permission holds for {lines.DAYS} days."}


@act("line.end", "Disconnect", "account.write", step_up=False, view="post", ref=True, danger=True, words="remove network key telegram discord bluesky mastodon", text="The key is deleted here and the permission ends. What is there stays there.")
def _(q):
    a = _line(q, q.want("id"))
    lines.end(q.core, q.token, q.ws, a["id"])
    return {"said": f"{a['label']} is disconnected. What is there stays there."}


@act("share.there", "I looked: it is there", "edition.approve", view="post", ref=True, words="unclear answer lost settle")
def _(q):
    tx(q, lambda c: lines.there(q.core, c, q.ws, q.want("id"), q.want("to"), q.actor))
    return {"said": "Good. It is settled."}


@act("share.learn", "Learn from what I share", "workflow.write", lambda q: [F("on", "Clips like those I share come first", "bool", value=share.learned(q.core, q.ws)["on"])], view="post", words="improve learning order taste personal",
     text="The app counts what you share and what you skip, by language, subject, length and maker. It moves a clip by a few places at most. The counts stay on this computer.")
def _(q):
    on = q.want("on", bool, default=False)
    tx(q, lambda c: share.learning(q.core, c, q.ws, on, q.actor))
    return {"said": "On. Clips like those you share come first." if on else "Off. The lists keep their own order."}


@act("share.forget", "Forget what was learned", "workflow.write", view="post", danger=True, words="reset learning taste clear", text="All counts of what you shared and skipped are deleted. The lists start again in their own order.")
def _(q):
    tx(q, lambda c: share.forget(q.core, c, q.ws, q.actor))
    return {"said": "Forgotten."}


def _practice(q: Ask) -> bool:
    return bool(q.core.store.val("SELECT practice FROM workspace WHERE id=?", q.ws))


def _opens(q: Ask) -> bool:
    """Whether this computer opens the pages itself. In practice nothing opens."""
    return bool(browse.way()) and not _practice(q)


def page(q: Ask) -> dict:
    w = q.query.get("window") or "day"
    la = q.query.get("lang") or ""
    if la and la not in share.LANG:
        raise Invalid("This language is not on the list.", field="lang")
    return {**share.listing(q.core, q.ws, w, la, q.query.get("clip") or ""), "opens": _opens(q), "practice": _practice(q), "kinds": kinds(q)}


def register(d: Door) -> None:
    d.add("GET", "/api/w/{ws}/share", "view", page)
