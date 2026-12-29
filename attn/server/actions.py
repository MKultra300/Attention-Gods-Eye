"""Every button in the app. An action says what it is called, who may use it, what it asks for and what it does.

The page draws the form from this description, so a control can never offer something the server would not check, and search finds
every action by its plain words."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import alerts, flow, install, recover
from ..change.features import Features
from ..data import assets, records, rights, sources
from ..deliver import accounts, connect, desk, dispatch, ops, recall
from ..kernel import audit, events
from ..kernel.authority import MAX_GRANT_DAYS, ROLES, STEP_UP
from ..kernel.clock import DAY, HOUR, MINUTE, new_id
from ..kernel.db import ins, row
from ..kernel.errors import AttnError, Conflict, Denied, Invalid, NotFound
from ..produce import studio
from ..story import claims as C, stories
from ..story.write import T as TEXTS
from ..viral import lines
from .door import OPEN, SIGNED_IN, Ask, Door
from .views import ROLE_NAMES, STAFFING, VERSION, names

DOCS = Path(__file__).resolve().parents[2] / "docs"
CALLBACK = "http://127.0.0.1:8728/connect/youtube/callback"
VIS = {"private": "Private: only you", "unlisted": "Unlisted: anyone with the link", "public": "Public: everyone"}


@dataclass
class Act:
    name: str
    label: str
    perm: str
    run: Callable
    fields: Callable | None = None
    view: str = "home"
    words: str = ""
    text: str = ""
    danger: bool = False
    step_up: bool = False
    recovery: bool = False
    ref: bool = False  # needs something selected first, so search sends the person to the page instead


ACTS: dict[str, Act] = {}


def act(name: str, label: str, perm: str, fields: Callable | None = None, *, step_up: bool | None = None, **kw):
    def add(fn):
        if name in ACTS:
            raise RuntimeError(f"{name} is defined twice.")
        ACTS[name] = Act(name, label, perm, fn, fields, step_up=perm in STEP_UP if step_up is None else step_up, **kw)
        return fn
    return add


def F(name: str, label: str, type: str = "text", **kw) -> dict:
    return {"name": name, "label": label, "type": type, "required": kw.pop("required", True), **kw}


def O(pairs) -> list[dict]:
    return [p if isinstance(p, dict) else {"value": p[0], "label": p[1]} for p in pairs]


def micro(v) -> int:
    """An amount someone typed, as millionths. Exact: never through a binary fraction."""
    from decimal import Decimal, InvalidOperation
    try:
        x = Decimal(str(v).replace(",", "").strip())
    except InvalidOperation:
        raise Invalid("Write an amount like 25 or 12.50.") from None
    if not x.is_finite() or abs(x) > 10_000_000:
        raise Invalid("This amount is out of range.")
    return int(x * 1_000_000)


def tx(q: Ask, fn):
    with q.core.store.tx() as c:
        return fn(c)


# stop and resume --------------------------------------------------------------------------------------
def _mine(q: Ask, perm: str) -> list[str]:
    return [r["workspace_id"] for r in q.core.store.all("SELECT workspace_id,role FROM membership WHERE principal_id=?", q.actor) if perm in ROLES[r["role"]]]


@act("stop.all", "Stop all publishing", "stop", words="halt emergency pause everything kill switch", text="Nothing new is sent after this. Posts on their way are listed.", recovery=True)
def _(q):
    why, out = q.want("reason", default="stopped by a person", most=200), []
    for ws in sorted(_mine(q, "stop"), key=lambda w: w != q.ws):
        out.append(q.core.stop.stop(f"ws:{ws}", q.actor, q.device, why, q.at))
        dispatch.on_stop(q.core, ws)
    return {"stops": out, "received_at": q.at, "committed_at": out[0]["committed_at"], "in_flight": ops.in_flight(q.core.store.c, q.ws) + lines.in_flight(q.core.store.c, q.ws)}


@act("stop.channel", "Pause this channel", "stop", words="pause halt destination", view="destinations", ref=True, recovery=True)
def _(q):
    a = accounts.get(q.core.store.c, q.ws, q.want("id"), line=True)
    r = q.core.stop.stop(f"ch:{a['id']}", q.actor, q.device, q.want("reason", default="paused by a person", most=200), q.at)
    dispatch.on_stop(q.core, q.ws, a["id"])
    return {"stops": [r], "received_at": q.at, "committed_at": r["committed_at"], "in_flight": ops.in_flight(q.core.store.c, q.ws, a["id"]) + lines.in_flight(q.core.store.c, q.ws, a["id"])}


@act("resume", "Resume publishing", "resume", words="start again continue unpause", text="Work that was held does not send itself. Each held delivery waits for a person.")
def _(q):
    scope, epoch = q.want("scope", default=f"ws:{q.ws}"), q.want("epoch", int)
    if scope == "install" and set(_mine(q, "resume")) != {r["id"] for r in q.core.store.all("SELECT id FROM workspace")}:
        raise Denied("This stop covers workspaces you do not own.")
    return q.core.stop.resume(q.token, q.ws, scope, epoch)


# stories and claims ----------------------------------------------------------------------------------------
@act("source.run", "Look for stories now", "source.run", words="refresh discover fetch update hourly", view="rising")
def _(q):
    now = q.core.clock.now()

    def go(c):
        a = q.core.jobs.enqueue(c, q.ws, "discover.hour", f"discover:now:{now // MINUTE}:{q.ws}", {"slot_at": now // HOUR * HOUR, "by": q.actor}, priority=20)
        return {"job": a, "said": "The sources are being read. New stories appear here when they are verified."}
    return tx(q, go)


@act("story.withdraw", "Drop this story", "story.write", lambda q: [F("why", "Why?", "longtext", max=300)], view="board", danger=True, ref=True, words="cancel delete remove", text="Every unsent edition is closed. Posts that are out are listed for withdrawal.")
def _(q):
    return tx(q, lambda c: stories.withdraw(q.core, c, q.ws, q.want("id"), q.actor, q.want("why", most=300)))


@act("claim.confirm", "Confirm I read this page", "review.write", lambda q: [F("url", "Page", "link", value=q.query.get("url", "")), F("says", "What does the page say about it? Write it in your own words.", "longtext", max=400)], view="board", ref=True, words="evidence source check")
def _(q):
    says = q.want("says", most=400)
    if len(says.strip()) < 15:
        raise Invalid("Write a full sentence about what the page says.")
    return tx(q, lambda c: C.confirm(q.core, c, q.ws, q.want("id"), q.want("url", most=600), says, q.actor, names(q.core, q.ws).get(q.actor, q.actor)))


@act("claim.correct", "Correct or withdraw this claim", "recall.write", lambda q: [F("status", "What is wrong?", "choice", options=O((("refuted", "It is false"), ("disputed", "Sources contradict each other"), ("withdrawn", "It should not be used")))), F("why", "Say why, for everyone who reads the history", "longtext", max=300)],
     view="board", danger=True, ref=True, words="false error mistake fix recall", text="Every edition that uses it is found and frozen, in every language.")
def _(q):
    st, why = q.want("status"), q.want("why", most=300)
    if st not in ("refuted", "disputed", "withdrawn"):
        raise Invalid("Choose what is wrong.")

    def go(c):
        r = row(c, "claim", q.ws, q.want("id"))
        x = C.set_status(q.core, c, q.ws, r["key"], st, why, q.actor)
        return {**x, "recall": recall.open_recall(q.core, c, q.ws, "claim", r["id"], f"“{r['text']}”: {why}", q.actor, claims=[r["id"]])}
    return tx(q, go)


# editions -------------------------------------------------------------------------------------------------------
def _ed(q: Ask, key: str = "id"):
    i = q.query.get(key) or q.body.get(key)
    return row(q.core.store.c, "edition", q.ws, i or "")


def text_fields(base: dict, ed: dict, beats: list[str]) -> list[dict]:
    """The words of a film, as a form."""
    out = [F(n, lab, t, value=ed.get(n, base.get(n, "")), max=m) for n, lab, t, m in (("title", "Title", "text", 160), ("cover", "Words on the cover", "text", 80), ("about", "Description", "longtext", 1200))]
    for b in beats:
        x = {**base.get(b, {}), **ed.get("beats", {}).get(b, {})}
        out += [F(f"beats.{b}.{p}", f"{b.replace('_', ' ').capitalize()}: {lab}", t, value=x[p], max=m, required=False) for p, lab, t, m in (("h", "headline", "text", 120), ("s", "spoken words", "longtext", 900), ("n", "small note", "text", 160)) if p in x]
    return out


def typed(base: dict, had: dict, body: dict) -> dict:
    """What a person changed in that form: only the parts that differ from the standard text."""
    ed = {**had}
    beats = {b: {**v} for b, v in ed.pop("beats", {}).items()}
    for n, v in body.items():
        if n in ("title", "cover", "about") and isinstance(v, str):
            ed[n] = v
        elif n.startswith("beats.") and n.count(".") == 2 and isinstance(v, str) and v.strip():
            _, b, p = n.split(".")
            beats.setdefault(b, {})[p] = v
    ed = {n: v for n, v in ed.items() if v != base.get(n)}
    beats = {b: {p: v for p, v in x.items() if v != base.get(b, {}).get(p)} for b, x in beats.items()}
    return {**ed, "beats": beats} if (beats := {b: x for b, x in beats.items() if x}) else ed


def _text_fields(q: Ask) -> list[dict]:
    e = _ed(q)
    s = json.loads(e["script"])
    if s.get("kind") == "clip":
        return ACTS["clip.edit"].fields(q)
    return text_fields(TEXTS.get(s.get("kind"), {}).get(e["lang"], {}), s.get("edits", {}), [b["id"] for b in s.get("beats", [])])


def _new(q: Ask, e, **why) -> dict:
    """Another version of a film. The page goes on to it at once."""
    eid = tx(q, lambda c: studio.create(q.core, c, q.ws, e["story_id"], e["lang"], q.actor, expect=q.want("version", int), of=e["id"], priority=30, **why))
    return {"edition": eid, "go": f"#/edition/{eid}", "said": "The new version is being made. You see it here as soon as it is ready."}


@act("edition.edit", "Change the text", "edition.write", _text_fields, view="board", ref=True, words="correct script title caption wording",
     text="Words in {braces} are verified facts and are filled in for you. A changed text makes a new version, which has to be reviewed again. Other languages stay as they are.")
def _(q):
    e, k = _ed(q), json.loads(_ed(q)["script"])
    if k.get("kind") == "clip":
        return ACTS["clip.edit"].run(q)
    ed = typed(TEXTS[k["kind"]][e["lang"]], k.get("edits", {}), q.body)
    if ed == k.get("edits", {}):
        raise Invalid("Nothing was changed.")
    return _new(q, e, edits=ed, reason="text changed")


@act("edition.voice", "Choose another voice", "edition.write", lambda q: [F("voice", "Voice", "choice", options=[{"value": v["key"], "label": v["title"], "disabled": bool(p := assets.problem(q.core.store.c, q.core.clock.now(), q.ws, v)), "why": p[1] if p else v["conditions"]} for v in assets.voices(q.core.store.c, q.ws, _ed(q)["lang"])])],
     view="board", ref=True, words="narration speaker replace consent", text="The film is made again with the new voice. Other languages stay as they are.")
def _(q):
    e, v = _ed(q), q.want("voice")
    a = assets.get(q.core.store.c, q.ws, v)
    p = a and assets.problem(q.core.store.c, q.core.clock.now(), q.ws, a)
    if p:
        raise Invalid(p[1], p[0])
    return _new(q, e, voice=v, reason="another voice")


@act("edition.redo", "Make it again", "edition.write", view="board", ref=True, words="render reproduce retry rebuild")
def _(q):
    e = _ed(q)
    return _new(q, e, reason="made again")


@act("edition.start", "Make this language", "edition.write", view="board", ref=True, words="add language translate produce")
def _(q):
    return tx(q, lambda c: {"edition": studio.create(q.core, c, q.ws, q.want("story"), q.want("lang", most=5), q.actor, reason="asked for by a person", expect=0, priority=30)})


SCORE_WORDS = {"originality": "Original", "accuracy": "Accurate", "promise": "The opening promises what the video gives", "payoff": "The ending is worth it", "pronunciation": "Pronounced correctly", "naturalness": "Sounds natural", "timing": "Words and pictures fit", "readability": "Easy to read"}


@act("edition.review", "Review", "review.write", lambda q: [F("verdict", "Your decision", "choice", options=O((("pass", "Pass"), ("fail", "Send back")))), *[F(f"score.{k}", SCORE_WORDS.get(k, k), "score", value=None) for k in desk.SCORES], F("note", "What should change? (needed when you send it back)", "longtext", required=False, max=1000)],
     view="board", ref=True, words="watch check language approve pass fail quality", text="Watch the whole video with sound first. Your scores count for this exact file only.")
def _(q):
    s = {k: q.want(f"score.{k}", int) for k in desk.SCORES}
    good = q.want("verdict") == "pass"
    return tx(q, lambda c: {"review": desk.review(q.core, c, q.ws, q.want("id"), q.want("digest"), q.actor, q.want("verdict"), s, q.want("note", default="", most=1000)), "said": "Written down. Next you say where it goes." if good else "Sent back."})


def _targets(q: Ask) -> list[dict]:
    e, out = _ed(q), []
    for a in accounts.listing(q.core.store.c, q.ws):
        why = "" if a["adapter"] in accounts.OWN or e["lang"] in a["langs"] else "Does not take this language."
        why = why or ("" if a["status"] == "connected" else f"Is {a['status'].replace('_', ' ')}.")
        out.append({"value": a["id"], "label": f"{a['label']} ({'you post it' if a['adapter'] == 'hand' else 'test' if a['environment'] == 'test' else 'live'})", "disabled": bool(why), "why": why, "visibility": [v for v in accounts.ADAPTERS[a["adapter"]]["visibility"] if v == "private" or desk.gate.LEVEL[v] <= desk.gate.LEVEL[a["visibility_max"]]]})
    return out


def _down(q: Ask) -> list[dict]:
    o = ops.get(q.core.store.c, q.query.get("id", ""), q.ws)
    why = F("why", "Why?", "longtext", max=300)
    if accounts.get(q.core.store.c, q.ws, o["account_id"])["adapter"] == "hand":
        return [why]  # how is decided there, by the person who takes it down
    return [F("how", "How?", "choice", value="hide", options=O((("hide", "Make it private. It can be shown again."), ("delete", "Delete it for good at the platform.")))), why]


@act("edition.approve", "Approve for a destination", "edition.approve", lambda q: [F("account", "Where should it go?", "choice", options=_targets(q)), F("visibility", "Who may see it?", "choice", options=O(VIS.items()), value="private"), F("publish_at", "When? Leave empty for the next free time.", "time", required=False)],
     view="board", ref=True, words="publish post send schedule deliver", text="You approve exactly this file, for this account and this visibility. Every rule is checked again at the moment of sending.")
def _(q):
    at = q.want("publish_at", int, default=None)
    return tx(q, lambda c: {"op": desk.approve(q.core, c, q.ws, q.want("id"), q.want("digest"), q.want("account"), q.want("visibility"), q.actor, publish_at=at)})


@act("edition.unapprove", "Take the approval back", "edition.approve", view="board", ref=True, words="revoke cancel approval")
def _(q):
    return tx(q, lambda c: desk.unapprove(q.core, c, q.ws, q.want("id"), q.actor) or {"ok": True})


# deliveries ---------------------------------------------------------------------------------------------------------
@act("op.retry", "Check again and send", "edition.approve", view="deliveries", ref=True, words="retry resend held continue")
def _(q):
    return tx(q, lambda c: {"op": dispatch.retry(q.core, c, q.ws, q.want("id"), q.actor)})


@act("op.cancel", "Cancel this delivery", "op.cancel", view="deliveries", ref=True, danger=True, words="stop abort", text="Nothing is sent. The approval stays in the history, and you can approve the edition again later.")
def _(q):
    return tx(q, lambda c: {"op": ops.cancel(q.core, c, q.ws, q.want("id"), q.actor)})


@act("op.withdraw", "Take this post down", "recall.write", _down,
     view="deliveries", ref=True, danger=True, words="remove delete hide unpublish recall", text="The post counts as withdrawn only when the platform confirms it.")
def _(q):
    return tx(q, lambda c: {"op": dispatch.ask_withdraw(q.core, c, q.ws, q.want("id"), q.actor, q.want("why", most=300), delete=q.want("how", default="hide") == "delete")})


@act("op.resend", "I checked the channel: no post is there", "resume", lambda q: [F("sure", "I opened the channel and looked for this video. It is not there.", "bool")], view="deliveries", ref=True, danger=True, words="unknown outcome send again", text="Only then is the same file sent once more.")
def _(q):
    if not q.want("sure", bool, default=False):
        raise Invalid("Look at the channel first.")
    return tx(q, lambda c: {"op": dispatch.resend(q.core, c, q.ws, q.want("id"), q.actor)})


@act("recall.act", "Correct or withdraw", "recall.write", lambda q: [F("action", "What should happen?", "choice", options=O((("correct", "Make a corrected version and replace the post"), ("withdraw", "Take the post down now")))), F("delete", "Delete it at the platform instead of hiding it", "bool", required=False)], view="deliveries", ref=True, words="recall consent claim fix")
def _(q):
    return tx(q, lambda c: recall.act(q.core, c, q.ws, q.want("id"), q.want("edition"), q.want("action"), q.actor, delete=q.want("delete", bool, default=False)))


# destinations and authority ----------------------------------------------------------------------------------------------
LANG = lambda: O(studio.NAMES.items())


def MADE(q: Ask) -> list[dict]:
    """A destination can only take a language that is made. Which ones are made is decided in the workflow."""
    here = flow.settings(q.core.store.c, q.ws)["langs"]
    return [x if x["value"] in here else {**x, "disabled": True, "why": "Not made at the moment. Add it in the workflow first."} for x in LANG()]


def _made(q: Ask) -> list[str]:
    v = q.want("langs", list)
    if no := [x for x in v if x not in flow.settings(q.core.store.c, q.ws)["langs"]]:
        raise Invalid(f"{studio.NAMES.get(no[0], 'This language')} is not made at the moment. Add it in the workflow first.", "language", field="langs")
    return v


MODES = (("observe", "Observe: find and rank only"), ("review", "Review: prepare, then wait for me"), ("autopilot", "Autopilot: post within a signed authorization"))


@act("account.add", "Add a destination", "account.write", lambda q: [F("platform", "Platform", "choice", value="youtube", options=[{"value": "youtube", "label": "YouTube Shorts"}] + [{"value": k, "label": k.capitalize(), "disabled": True, "why": v} for k, v in accounts.NOT_BUILT.items()]), F("label", "Name", max=80, value="My channel"),
     F("environment", "Which kind?", "choice", value="live", options=O((("live", "My real channel"), ("test", "The practice platform on this computer")))), F("langs", "Languages it takes", "choices", options=MADE(q), value=["en"]), F("tz", "Time zone", value=q.core.store.val("SELECT tz FROM workspace WHERE id=?", q.ws))], view="destinations", words="connect channel youtube new")
def _(q):
    env, ep, langs = q.want("environment"), "", _made(q)
    if env == "test":
        ep = q.core.store.setting(q.ws, "practice_url", "")[0] or "http://127.0.0.1:8731"
    return tx(q, lambda c: {"account": accounts.create(c, q.core.clock.now(), q.ws, q.actor, platform=q.want("platform"), label=q.want("label", most=80), environment=env, adapter="youtube", endpoint=ep, langs=langs, tz=q.want("tz"))})


def _acc_fields(q):
    a = accounts.get(q.core.store.c, q.ws, q.query.get("id", ""))
    if a["adapter"] == "hand":
        return [F("label", "Name", value=a["label"], max=80, hint="For example the name of your channel there.")]
    return [F("label", "Name", value=a["label"], max=80), F("mode", "How it works", "choice", options=O(MODES), value=a["mode"]), F("langs", "Languages it takes", "choices", options=MADE(q), value=a["langs"]), F("visibility_max", "Most visible post allowed", "choice", options=O(VIS.items()), value=a["visibility_max"]),
            F("daily_cap", "Most posts a day", "number", min=0, max=50, value=a["daily_cap"]), F("spacing_h", "Hours between posts", "number", min=0, max=168, value=a["spacing_ms"] // HOUR), F("quiet_from", "Quiet from", "clock", required=False, value=a["quiet"][0][0] if a["quiet"] else ""), F("quiet_to", "Quiet until", "clock", required=False, value=a["quiet"][0][1] if a["quiet"] else ""), F("tz", "Time zone", value=a["tz"])]


@act("account.update", "Change the rules of this destination", "account.write", _acc_fields, view="destinations", ref=True, words="mode autopilot quiet hours limit spacing languages")
def _(q):
    if accounts.get(q.core.store.c, q.ws, q.want("id"))["adapter"] == "hand":
        return tx(q, lambda c: {"version": accounts.update(c, q.core.clock.now(), q.ws, q.actor, q.want("id"), q.want("version", int), label=q.want("label", most=80))})
    f = {"label": q.want("label", most=80), "mode": q.want("mode"), "langs": _made(q), "visibility_max": q.want("visibility_max"), "daily_cap": q.want("daily_cap", int), "spacing_ms": q.want("spacing_h", int) * HOUR, "tz": q.want("tz")}
    a, b = q.want("quiet_from", default=""), q.want("quiet_to", default="")
    if bool(a) != bool(b):
        raise Invalid("Give both a start and an end for the quiet hours.")
    f["quiet"] = [[a, b]] if a else []
    if accounts.get(q.core.store.c, q.ws, q.want("id"))["adapter"] == "export":
        f.pop("visibility_max")
    return tx(q, lambda c: {"version": accounts.update(c, q.core.clock.now(), q.ws, q.actor, q.want("id"), q.want("version", int), **f)})


@act("account.connect", "Connect at the platform", "account.write", lambda q: [F("client_id", "Client ID of your Google project", max=200), F("client_secret", "Client secret", "secret", max=200)], view="destinations", ref=True, words="sign in oauth permission youtube google", text="You sign in on YouTube’s own page and come back here. The app keeps the key locked on this computer and never shows it again.")
def _(q):
    return {"go": connect.begin(q.core, q.ws, q.want("id"), q.want("client_id", most=200), q.want("client_secret", most=200), CALLBACK, q.actor)}


@act("account.disconnect", "Disconnect", "account.write", view="destinations", ref=True, danger=True, words="sign out revoke permission remove", text="The key is given back and deleted. Posts that are out stay out.")
def _(q):
    return connect.disconnect(q.core, q.ws, q.want("id"), q.actor) or {"ok": True}


def _grant_fields(q):
    who = names(q.core, q.ws)
    svc = q.core.auth.service(q.ws)
    acc = accounts.listing(q.core.store.c, q.ws)
    return [F("account", "Destination", "choice", value=q.query.get("id"), options=O([(a["id"], f"{a['label']} ({'test' if a['environment'] == 'test' else 'live'})") for a in acc])),
            F("action", "What is allowed?", "choice", value="publish", options=O((("publish", "Publish"), ("withdraw", "Take posts down"), ("approve", "Approve clean editions by itself (Autopilot)")))),
            F("principal", "Who may do it?", "choice", value=q.actor, options=O([(k, "The app by itself (Autopilot)" if k == svc else v) for k, v in who.items() if k not in ("system", "worker")])),
            F("visibility", "Most visible post", "choices", options=O(VIS.items()), value=["private"]), F("languages", "Languages", "choices", options=LANG(), value=["en"]), F("per_day", "Most a day", "number", min=1, max=50, value=1), F("total", "Most altogether", "number", min=1, max=1000, value=1),
            F("days", "Ends after how many days?", "number", min=1, max=MAX_GRANT_DAYS, value=1), F("phrase", "Your password signs this", "passphrase")]


@act("grant.issue", "Authorize", "grant.issue", _grant_fields, view="authority", words="allow permission sign authority publish first trial", text="You sign one narrow permission. It ends by itself and you can take it back at any time.")
def _(q):
    a, now = accounts.get(q.core.store.c, q.ws, q.want("account")), q.core.clock.now()
    r = q.core.auth.issue_grant(q.token, q.want("phrase"), q.ws, q.want("principal"), q.want("action"), a["id"], environment=a["environment"], visibility=q.want("visibility", list), languages=q.want("languages", list),
                                limits={"per_day": q.want("per_day", int), "total": q.want("total", int)}, starts_at=now, expires_at=now + q.want("days", int) * DAY)
    return {"grant": r["id"]}


@act("grant.revoke", "Take this authorization back", "grant.revoke", lambda q: [F("reason", "Why?", required=False, max=200)], view="authority", ref=True, danger=True, words="cancel permission revoke", recovery=True)
def _(q):
    return q.core.auth.revoke_grant(q.token, q.ws, q.want("id"), q.want("reason", default="revoked by a person", most=200)) or {"ok": True}


# sources, rights, assets, consent ---------------------------------------------------------------------------------------------
@act("source.toggle", "Switch this source on or off", "rights.write", view="sources", ref=True, step_up=False, words="enable disable")
def _(q):
    return tx(q, lambda c: sources.set_enabled(c, q.core.clock.now(), q.ws, q.want("key"), q.want("on", bool), q.actor) or {"ok": True})


@act("source.revoke", "Stop using this source and delete its data", "rights.write", lambda q: [F("reason", "Why?", "longtext", max=300), F("sure", "Delete everything this source gave us, including copies in backups", "bool")], view="sources", ref=True, danger=True, words="terms changed purge erase", text="This cannot be undone. Its records, its suggestions and the films made from it are deleted, here and in every copy. The key of its data is destroyed, so no backup can bring it back. Posts that are out come to you as a recall.")
def _(q):
    if not q.want("sure", bool, default=False):
        raise Invalid("Confirm that the data may be deleted for good.")
    return records.revoke_source(q.core, q.ws, q.want("key"), q.actor, q.want("reason", most=300))


def _right_fields(q):
    r = row(q.core.store.c, "right_", q.ws, q.query.get("id", ""))
    return [F("status", "Is this use allowed?", "choice", value=r["status"], options=O((("allowed", "Yes"), ("conditional", "Yes, under conditions"), ("denied", "No"), ("unknown", "Not known yet")))), F("conditions", "Conditions", "longtext", value=r["conditions"], required=False, max=400), F("terms_url", "Page with the terms", value=r["terms_url"], required=False),
            F("days", "Check again after how many days?", "number", min=1, max=365, value=90), F("confirmed", "I opened the page and read the current terms", "bool", required=False)]


@act("right.set", "Record the terms", "rights.write", _right_fields, view="rights", ref=True, words="licence permission policy recheck")
def _(q):
    r = row(q.core.store.c, "right_", q.ws, q.want("id"))
    return tx(q, lambda c: {"right": rights.set_right(c, q.core.clock.now(), q.ws, q.actor, kind=r["subject_kind"], subject=r["subject"], use=r["use"], status=q.want("status"), conditions=q.want("conditions", default="", most=400), terms_url=q.want("terms_url", default=""), account=r["account_id"], market=r["market"],
                                                              recheck_days=q.want("days", int), expect=q.want("version", int), confirmed=q.want("confirmed", bool, default=False))})


@act("asset.add", "Register a picture, sound or voice", "rights.write", lambda q: [F("title", "Name", max=120), F("kind", "What is it?", "choice", options=O((("image", "Picture"), ("music", "Music"), ("sound", "Sound"), ("voice", "Voice"), ("clip", "Video clip")))), F("creator", "Who made it?", max=160),
     F("origin", "Where does it come from?", "choice", options=O((("original", "I made it"), ("licensed", "I have a licence"), ("public_domain", "Public domain"), ("generated", "Made with a tool"), ("lead_only", "Someone else’s clip, only as a hint")))), F("licence", "Under which terms?", max=200), F("licence_url", "Link to the licence", required=False), F("territory", "Countries it covers (* for all)", value="*"),
     F("needs_consent", "A person can be recognised by face or voice", "bool", required=False)], view="assets", words="upload licence rights image music")
def _(q):
    key = "own." + new_id("a")[-10:]
    return tx(q, lambda c: {"asset": assets.add(q.core, c, q.ws, q.actor, key=key, title=q.want("title", most=120), kind=q.want("kind"), creator=q.want("creator", most=160), origin=q.want("origin"), licence=q.want("licence", most=200), licence_url=q.want("licence_url", default=""), territory=q.want("territory", most=80),
                                                 needs_consent=int(q.want("needs_consent", bool, default=False)))})


@act("asset.confirm", "I accept these terms", "rights.write", lambda q: [F("sure", "I read the terms of this asset and accept them for this workspace", "bool")], view="assets", ref=True, words="licence terms conditional voice model")
def _(q):
    if not q.want("sure", bool, default=False):
        raise Invalid("Read the terms first.")
    a = assets.get(q.core.store.c, q.ws, q.want("key"))
    if a is None:
        raise NotFound("No such asset.")
    return tx(q, lambda c: {"right": rights.set_right(c, q.core.clock.now(), q.ws, q.actor, kind="asset", subject=a["key"], use="publishing", status="conditional", conditions=a["conditions"], terms_url=a["licence_url"], confirmed=True)})


@act("consent.give", "Record a signed agreement", "rights.write", lambda q: [F("scope", "What did the person agree to?", "longtext", max=300), F("evidence", "Where is the signed agreement kept?", max=300), F("days", "Ends after how many days? (empty: no end)", "number", required=False, min=1, max=3650)], view="assets", ref=True, words="consent release likeness voice person")
def _(q):
    d = q.want("days", int, default=None)
    return tx(q, lambda c: {"consent": assets.grant_consent(q.core, c, q.ws, q.actor, q.want("key"), q.want("scope", most=300), q.want("evidence", most=300), q.core.clock.now() + d * DAY if d else None)})


@act("consent.withdraw", "The person withdrew their agreement", "recall.write", lambda q: [F("reason", "Details", "longtext", required=False, max=300)], view="assets", ref=True, danger=True, words="consent revoke stop using voice face", text="Every edition with this asset is frozen now, in every language. Posts that are out are listed for withdrawal.")
def _(q):
    return tx(q, lambda c: assets.withdraw_consent(q.core, c, q.ws, q.actor, q.want("key"), q.want("reason", default="", most=300)))


# money -------------------------------------------------------------------------------------------------------------------------------
@act("budget.limit", "Set the spending limit", "budget.write", lambda q: [F("amount", "Most that may be spent this month", "money", value=f"{b['limit'] / 1e6:.2f}" if (b := q.core.budget.summary(q.core.store.c, q.query.get('id', ''))) else "0"), F("unfreeze", "Also continue after an unexpected bill", "bool", required=False)], view="money", ref=True, words="budget cap cost")
def _(q):
    return tx(q, lambda c: q.core.budget.set_limit(c, q.ws, q.want("id"), micro(q.body.get("amount")), q.want("version", int), q.actor, unfreeze=q.want("unfreeze", bool, default=False)) or {"ok": True})


@act("money.add", "Record income or a cost", "money.write", lambda q: [F("kind", "What is it?", "choice", options=O((("revenue", "Income"), ("actual", "A bill"), ("late_bill", "A late bill"), ("credit", "Money back"), ("shared", "A cost shared by several videos"), ("overhead", "Overhead")))), F("amount", "Amount", "money"), F("currency", "Currency", value="USD", max=3), F("note", "What for?", max=200), F("number", "Invoice or statement number", max=80), F("day", "Which day does it belong to?", "time", required=False, more=True, hint="Leave it empty for today.")],
     view="money", words="revenue invoice expense bill profit", text="The number keeps the same bill from being counted twice.")
def _(q):
    m = micro(q.body.get("amount"))
    if m <= 0:
        raise Invalid("Write the amount without a minus sign.")
    k, now, cur = q.want("kind"), q.core.clock.now(), q.want("currency", most=3).upper()
    day = q.want("day", int, default=now)
    if not re.fullmatch(r"[A-Z]{3}", cur):
        raise Invalid("Write the currency with three letters, such as USD.", field="currency")
    if not now - 3 * 366 * DAY < day <= now + HOUR:
        raise Invalid("Choose a day that has already been.", field="day")
    ok = tx(q, lambda c: q.core.budget.money(c, q.ws, f"hand:{k}:{q.want('number', most=80).strip().lower()}", k, m, cur, "manual", q.want("number", most=80), day, note=q.want("note", most=200)))
    return {"recorded": ok is not False, "said": "Recorded." if ok is not False else "This number was already recorded. Nothing changed."}


# incidents, schedule, people ----------------------------------------------------------------------------------------------------------------
@act("incident.retry", "Try the held work again", "incident.write", view="health", ref=True, words="retry failed jobs recover")
def _(q):
    return tx(q, lambda c: {"requeued": q.core.incidents.retry(c, q.ws, q.want("id"), q.actor)})


@act("incident.close", "Close this incident", "incident.write", lambda q: [F("how", "What fixed it?", "longtext", max=300)], view="health", ref=True, words="resolve done")
def _(q):
    r = row(q.core.store.c, "incident", q.ws, q.want("id"))
    return tx(q, lambda c: {"closed": q.core.incidents.resolve(c, q.ws, r["cause_key"], q.want("how", most=300), q.actor)})


@act("schedule.toggle", "Switch this schedule on or off", "workflow.activate", view="health", ref=True, words="pause automation cron")
def _(q):
    s, on = row(q.core.store.c, "schedule", q.ws, q.want("id")), q.want("on", bool)

    def go(c):
        c.execute("UPDATE schedule SET enabled=?,version=version+1,starts_at=CASE WHEN ? THEN ? ELSE starts_at END WHERE id=?", (int(on), int(on), q.core.clock.now(), s["id"]))
        audit.append(c, q.core.clock.now(), q.ws, q.actor, "schedule.changed", s["id"], {"kind": s["kind"], "on": on})
        events.emit(c, q.core.clock.now(), q.ws, "schedule", s["id"], {"on": on})
        return {"on": on}
    return tx(q, go)


def _sure(q) -> dict:
    return F("sure", "Send there what needs me, from now on", "bool")


def _tell(q, kind: str, address: str = "") -> dict:
    if not q.want("sure", bool, default=False):
        raise Invalid("Confirm that messages may be sent there.", "sure", field="sure")
    return {"address": alerts.add(q.core, q.ws, kind, address, q.actor), "said": "A first message is on its way. Press “It arrived” when you see it."}


@act("alert.phone", "Tell me on my phone", "settings.write", lambda q: [F("topic", "Your secret name", max=64, value=alerts.topic(), hint="In the free app “ntfy” on your phone, press plus and type exactly this name. Whoever knows it can read the messages."), F("server", "Server the messages pass through", "address", max=200, value="https://ntfy.sh", hint="ntfy.sh is run by the makers of the app and keeps messages for 12 hours. Your own server works too."), _sure(q)], view="health", words="notification alert closed push ntfy", text="Messages say what kind of thing needs you and what to do next. Titles, names and addresses stay on this computer.")
def _(q):
    return _tell(q, "phone", f"{q.want('server', most=200).rstrip('/')}/{q.want('topic', most=64)}")


@act("alert.desktop", "Tell me on this computer", "settings.write", lambda q: [_sure(q)], view="health", words="notification alert closed notice", text="A notice appears on the computer that runs the app, also when no window is open.")
def _(q):
    return _tell(q, "desktop")


@act("alert.web", "Tell a web address of mine", "settings.write", lambda q: [F("url", "Address", "address", max=400, hint="For a chat or an automation that takes messages at a web address (a webhook). The address is kept like a password and not shown again."), _sure(q)], view="health", words="notification alert closed webhook chat slack discord", text="Each message is sent there as JSON with title and text. Titles of stories, names and addresses stay on this computer.")
def _(q):
    return _tell(q, "web", q.want("url", most=400))


@act("alert.test", "Send a test message", "settings.write", view="health", ref=True, words="notification alert try")
def _(q):
    alerts.test(q.core, q.ws, q.want("id"))
    return {"said": "A test message is on its way."}


@act("alert.arrived", "It arrived", "settings.write", view="health", ref=True, words="notification alert confirm")
def _(q):
    alerts.arrived(q.core, q.ws, q.want("id"), q.actor)
    return {"ok": True}


@act("alert.remove", "Stop telling this address", "settings.write", view="health", ref=True, danger=True, words="notification alert off delete", text="Nothing is sent there any more, and the address is deleted from this computer.")
def _(q):
    alerts.remove(q.core, q.ws, q.want("id"), q.actor)
    return {"ok": True}


@act("member.add", "Invite a person", "member.write", lambda q: [F("name", "Name", max=80), F("phrase", "First password (tell them in person)", "passphrase"), F("role", "Role", "choice", value="reviewer", options=O([(k, v) for k, v in ROLE_NAMES.items() if k not in ("owner", "service")])), F("langs", "Languages they read like a native", "choices", options=LANG(), value=[], required=False), F("login", "Sign-in name, if it should differ from the name", max=40, required=False, more=True)], view="people", words="user reviewer operator team account")
def _(q):
    return {"person": q.core.auth.add_member(q.token, q.ws, q.want("name", most=80), q.want("login", most=40, default=q.want("name", most=80)[:40]), q.want("phrase"), q.want("role"), q.want("langs", list, default=[]))}


@act("member.langs", "Languages I can judge", "review.write", lambda q: [F("langs", "I read and hear these like a native or trained reader", "choices", options=LANG(), value=json.loads(q.core.store.val("SELECT langs FROM membership WHERE workspace_id=? AND principal_id=?", q.ws, q.actor) or "[]"), required=False)], view="people", words="reviewer competent language native", text="Only choose languages you would sign your name under.")
def _(q):
    ls = [x for x in q.want("langs", list, default=[]) if x in studio.NAMES]

    def go(c):
        c.execute("UPDATE membership SET langs=? WHERE workspace_id=? AND principal_id=?", (json.dumps(ls), q.ws, q.actor))
        audit.append(c, q.core.clock.now(), q.ws, q.actor, "member.langs", q.actor, {"langs": ls})
        events.emit(c, q.core.clock.now(), q.ws, "people", q.actor, {})
        return {"langs": ls}
    return tx(q, go)


@act("member.disable", "Remove this person’s access", "member.write", view="people", ref=True, danger=True, words="remove user revoke", text="They are signed out at once, and everything they were authorized to do here ends. What they did stays in the history.")
def _(q):
    return q.core.auth.disable_member(q.token, q.ws, q.want("id")) or {"ok": True}


@act("member.signout", "Sign this person out everywhere", "session.revoke_any", view="people", ref=True, danger=True, words="session revoke device lost phone", text="Every device they use has to sign in again. Their role stays.")
def _(q):
    return {"closed": q.core.auth.revoke_member_sessions(q.token, q.ws, q.want("id"))}


@act("workspace.add", "Add a workspace", "member.write", lambda q: [F("name", "Name", max=80), F("tz", "Time zone", value="UTC"), F("practice", "For practice only: it can never connect a real channel", "bool", required=False), F("phrase", "Your password", "passphrase")], view="people", words="second brand channel team practice")
def _(q):
    ws = q.core.auth.add_workspace(q.token, q.ws, q.want("phrase"), q.want("name", most=80), q.want("tz"), practice=q.want("practice", bool, default=False))
    install.workspace(q.core, ws)
    return {"workspace": ws}


# settings, backup and recovery -----------------------------------------------------------------------------------------------------------------------
SETTINGS = {"staffing": ("Staffing limits", STAFFING)}


def _setting_fields(q):
    k = q.query.get("k", "staffing")
    if k not in SETTINGS:
        raise NotFound("No such setting.")
    v, n = q.core.store.setting(q.ws, k, SETTINGS[k][1])
    return [F("version", "", "hidden", value=n)] + [F(f"v.{x}", w, "number", value=v[x], min=1, max=1000) for x, w in (("minutes_a_day", "Minutes a day I want to spend"), ("decision_age_hours", "Hours a decision may wait"), ("interventions_per_100", "Interventions per 100 editions"))]


@act("setting.set", "Change a setting", "settings.write", _setting_fields, view="settings", ref=True, words="configure preferences staffing time")
def _(q):
    k = q.want("k", default="staffing")
    if k not in SETTINGS:
        raise NotFound("No such setting. Languages, stories and schedules are part of the workflow.")
    v = {x: q.want(f"v.{x}", int) for x in SETTINGS[k][1]}
    if not all(1 <= x <= 1000 for x in v.values()):
        raise Invalid("Choose numbers from 1 to 1,000.")

    def go(c):
        old = q.core.store.setting(q.ws, k, SETTINGS[k][1])[0]
        n = q.core.store.put_setting(c, q.ws, k, v, q.want("version", int), q.actor)
        audit.append(c, q.core.clock.now(), q.ws, q.actor, "setting.changed", k, {"from": old, "to": v})
        return {"version": n}
    return tx(q, go)


@act("backup.protect", "Choose a backup folder", "backup", lambda q: [F("folder", "Folder, best on another disk", value=str(q.core.backup.folder), max=400), F("phrase", "Your password locks the copies", "passphrase")], view="recovery", words="copy save disk usb protect", text="Everything is locked before it leaves this disk. Without your password nobody can open it, and nobody can recover it for you.", step_up=True)
def _(q):
    p = Path(q.want("folder", most=400)).expanduser()
    if not p.is_absolute():
        raise Invalid("Write the full path of the folder.")
    if q.core.home.resolve() in [p.resolve(), *p.resolve().parents] and p.resolve() != (q.core.home / "backup").resolve():
        raise Invalid("Choose a folder outside the app’s own data.")
    return q.core.backup.protect(q.want("phrase"), p, q.actor)


@act("backup.make", "Make a copy now", "backup", view="recovery", words="backup save")
def _(q):
    return q.core.backup.make()


@act("backup.test", "Test bringing it back", "backup", view="recovery", words="rehearse restore verify", text="The newest copy is opened in an empty folder, checked and thrown away. Nothing here changes.")
def _(q):
    return q.core.backup.rehearse()


@act("recovery.look", "Ask the channels what they have", "restore", view="recovery", step_up=False, recovery=True, words="reconcile after restore")
def _(q):
    return recover.look(q.core, q.ws, q.actor)


@act("recovery.settle", "This post is ours", "restore", view="recovery", ref=True, recovery=True, words="unknown post")
def _(q):
    return recover.settle(q.core, q.ws, q.want("post"), q.actor)


@act("recovery.history", "Accept the history as it is", "restore", view="recovery", danger=True, recovery=True, words="anchor audit", text="Every authorization ends and publishing stops until you sign again.")
def _(q):
    return recover.accept_history(q.core, q.token, q.ws) or {"ok": True}


@act("recovery.finish", "Finish the recovery", "restore", view="recovery", recovery=True, words="end read-only", text="Work starts again. Publishing stays stopped and old authorizations stay suspended until you sign them again.")
def _(q):
    return recover.finish(q.core, q.token, q.ws) or {"ok": True}


# forms and search ---------------------------------------------------------------------------------------------------------------------------------------
def allowed(q: Ask, a: Act) -> str:
    """Empty when this person may use it, otherwise the reason in words."""
    if a.perm in ROLES[q.who["role"]]:
        return ""
    who = [ROLE_NAMES[r] for r in ("reviewer", "operator", "owner") if a.perm in ROLES[r]]
    return f"Your role is {ROLE_NAMES[q.who['role']]}. This needs {' or '.join(who)}."


def form(q: Ask) -> dict:
    a = ACTS.get(q.args["name"])
    if a is None:
        raise NotFound("No such action.")
    why = allowed(q, a)
    return {"name": a.name, "label": a.label, "text": a.text, "danger": a.danger, "passphrase": a.step_up, "allowed": not why, "why": why, "fields": a.fields(q) if a.fields and not why else []}


def commands(q: Ask) -> dict:
    from .views import backup
    m = backup.mode(q.core.store.c)
    return {"actions": [{"name": a.name, "label": a.label, "words": a.words, "view": a.view, "needs_pick": a.ref, "form": a.fields is not None, "danger": a.danger, "why": allowed(q, a) or ("" if m == "normal" or a.recovery else "The app is read-only until the recovery is finished."), "text": a.text} for a in ACTS.values()]}


PAGES = {"home": "Home", "rising": "Rising", "board": "Board and editions", "deliveries": "Deliveries", "destinations": "Destinations", "authority": "Destinations", "sources": "Sources", "rights": "Rights", "assets": "Assets", "money": "Money",
         "health": "Health", "people": "People", "settings": "Settings", "recovery": "Recovery", "workflows": "Workflows", "changes": "Changes", "checks": "Checks"}


def helping(q: Ask) -> dict:
    """The guides and the list of everything the program can do, made from the program itself, so the two cannot drift apart."""
    guides = []
    for k in ("OPERATOR", "RECOVERY"):
        p = DOCS / f"{k}.md"
        if p.exists():
            t = p.read_text("utf-8")
            guides.append({"key": k.lower(), "title": next((x[2:] for x in t.splitlines() if x.startswith("# ")), k), "text": "\n".join(x for x in t.splitlines() if not x.startswith("<!--")) + (_added(q) if k == "RECOVERY" else "")})
    who = lambda a: next((r for r in ("readonly", "reviewer", "operator", "owner") if a.perm in ROLES[r]), "owner")
    return {"version": VERSION, "guides": guides, "pages": PAGES, "actions": [{"name": a.name, "label": a.label, "text": a.text, "words": a.words, "view": a.view, "needs_pick": a.ref, "again": a.step_up, "role": who(a), "can": a.perm in ROLES[q.who["role"]]} for a in ACTS.values()],
            "features": Features(q.core).visible(q.ws, q.actor) if "feature.use" in ROLES[q.who["role"]] else []}


def _added(q: Ask) -> str:
    """The part of the recovery guide that depends on what was added here."""
    out = []
    for r in q.core.store.all("SELECT f.id,f.version,f.state,f.scope,p.doc FROM feature f LEFT JOIN package p ON p.digest=f.package_sha WHERE f.workspace_id=? AND f.state<>'removed' ORDER BY f.id", q.ws):
        s = json.loads(r["scope"])
        out.append(f"- **{json.loads(r['doc'] or '{}').get('title', r['id'])} {r['version']}** ({ {'trial': 'only you try it', 'limited': 'open to some people', 'enabled': 'open to everyone', 'disabled': 'switched off'}[r['state']]}). If it causes trouble, open Changes and choose “Switch this feature off”. "
                   + (f"“Undo this change” brings back version {s['before']['version']} with its data as it was." if s.get("before") else "“Undo this change” takes it out of use and keeps its entries for an export."))
    return "\n\n## Features added here\n\n" + "\n".join(out) + "\n- If the app does not start any more because of a feature, open the recovery page and choose the start without added features.\n" if out else ""


def touch(q: Ask) -> dict:
    """What people opened, gave up on or got stuck at. It stays on this computer and helps to find confusing places."""
    k = q.want("kind")
    if k not in ("open", "abandoned", "error", "search", "no_result", "watch", "confused", "frames"):
        raise Invalid("Unknown kind.")
    ms = max(0, min(q.want("spent_ms", int, default=0), 30 * MINUTE))
    tx(q, lambda c: ins(c, "touch", id=new_id("to"), workspace_id=q.ws, principal_id=q.actor, kind=k, ref=q.want("ref", default="", most=120), at=q.core.clock.now(), spent_ms=ms))
    return {"ok": True}


def do(a: Act) -> Callable:
    def run(q: Ask) -> dict:
        spent = q.body.pop("spent_ms", 0)
        t = time.monotonic()
        out = a.run(q)
        out = out if isinstance(out, dict) else {"result": out}
        with q.core.store.tx() as c:
            ins(c, "touch", id=new_id("to"), workspace_id=q.ws, principal_id=q.actor, kind="act", ref=a.name, at=q.core.clock.now(), spent_ms=max(0, min(int(spent) if isinstance(spent, (int, float)) else 0, 30 * MINUTE)))
        return {"ok": True, "took_ms": round((time.monotonic() - t) * 1000), **out}
    return run


# before a workspace is known ---------------------------------------------------------------------------------------------------------------------------------
def login(q: Ask) -> dict:
    s = q.core.auth.login(q.want("login", most=80, default=""), q.want("phrase", most=400), q.device)
    return {"_cookie": s["token"], "csrf": s["csrf"]}


def logout(q: Ask) -> dict:
    q.core.auth.revoke_session(q.token, q.who["id"])
    return {"_cookie": "", "ok": True}


def step_up(q: Ask) -> dict:
    return {"until": q.core.auth.step_up(q.token, q.want("phrase", most=400))}


def setup(q: Ask) -> dict:
    """The first start on an empty computer. Works exactly once."""
    core, name, phrase = q.core, q.want("name", most=80).strip(), q.want("phrase", most=400)
    if core.store.val("SELECT 1 FROM workspace LIMIT 1") is not None:
        raise Conflict("This installation already has an owner. Sign in instead.", "already")
    if q.want("again", most=400, default=phrase) != phrase:
        raise Invalid("The two passwords differ.", "differ", field="again")
    ws, _ = core.auth.setup_owner(q.want("workspace", most=80, default=f"{name}’s desk"), q.want("tz", most=60, default="UTC"), name, q.want("login", most=40, default=name[:40]), phrase)
    install.workspace(core, ws)
    core.hand_over()
    try:
        core.backup.protect(phrase, None, "setup")
    except (AttnError, OSError):
        pass  # the page about backups says what is missing
    s = core.auth.login("", phrase, q.device)
    return {"_cookie": s["token"], "csrf": s["csrf"], "workspace": ws}


def passphrase(q: Ask) -> dict:
    new = q.want("new", most=400)
    if new != q.want("again", most=400):
        raise Invalid("The two new passwords differ.")
    r = q.core.auth.change_phrase(q.token, q.want("old", most=400), new, keep_grants=q.want("keep", bool, default=True))
    q.core.hand_over()
    if any(x["role"] == "owner" for x in q.core.store.all("SELECT role FROM membership WHERE principal_id=?", q.actor)) and q.core.backup.status()["protected"]:
        r["backup"] = q.core.backup.protect(new, None, q.actor)["protected"]
    return r


def end_session(q: Ask) -> dict:
    full = q.core.store.val("SELECT id_hash FROM session WHERE principal_id=? AND substr(id_hash,1,12)=?", q.actor, q.want("id", most=64)[:12])
    q.core.auth.revoke_session(q.token, full or "")
    return {"ok": True}


def register(d: Door) -> None:
    d.add("POST", "/api/login", OPEN, login, recovery=True)
    d.add("POST", "/api/setup", OPEN, setup)
    d.add("POST", "/api/logout", SIGNED_IN, logout, recovery=True)
    d.add("POST", "/api/step_up", SIGNED_IN, step_up, recovery=True)
    d.add("POST", "/api/passphrase", SIGNED_IN, passphrase)
    d.add("POST", "/api/session/end", SIGNED_IN, end_session, recovery=True)
    d.add("GET", "/api/w/{ws}/form/{name}", "view", form)
    d.add("GET", "/api/w/{ws}/commands", "view", commands)
    d.add("GET", "/api/w/{ws}/help", "view", helping, recovery=True)
    d.add("POST", "/api/w/{ws}/touch", "view", touch, recovery=True)
    for a in ACTS.values():
        d.add("POST", f"/api/w/{{ws}}/do/{a.name}", a.perm, do(a), step_up=a.step_up, recovery=a.recovery, name=a.name)
