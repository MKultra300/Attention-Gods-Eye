"""Buttons for new versions of the app itself: hand in, trust, rehearse, sign, go back, and what may happen without a person."""
from __future__ import annotations

from ..change.newer import Newer
from ..change.updates import Updates
from ..kernel.errors import Conflict, NotFound
from gateway.renew import LINE
from .actions import F, O, act
from .changes import Taken
from .door import Ask

DAYS = O([(30, "One month"), (90, "Three months"), (365, "One year")])
HOURS = O([("1-3", "Between 1:00 and 3:00 at night"), ("3-5", "Between 3:00 and 5:00 at night"), ("12-14", "Between 12:00 and 14:00"), ("0-24", "At any time")])
PHRASE = lambda say: F("phrase", say, "passphrase")


@act("update.look", "Look for a newer version", "change.propose", view="changes", words="update upgrade newest version check", text="The app asks the address it was installed from. It says nothing about you there.")
def _(q):
    v = Newer(q.core).look()
    if not v["can"]:
        raise Conflict(f"This copy of the app cannot renew itself. {LINE}", "no_supervisor")
    return {**v, "said": f"Version {v['newer']} is ready." if v["newer"] and not v["why"] else v["why"] or "You have the newest version."}


def _renew_fields(q: Ask) -> list[dict]:
    n = Newer(q.core)
    v = n.view()["newer"]
    if not v:
        raise NotFound("You have the newest version.")
    lines = [f"Version {v} comes from the address this app was installed from, in place of {n.running()}", "Your work is copied first and stays as it is. Waiting posts and every permission stay as well", f"The app is away for some seconds. If version {v} does not work, {n.running()} comes back by itself"]
    return [F("sign", "You sign exactly this", "note", value=lines), PHRASE("Your password")]


@act("update.renew", "Update the app", "change.approve", _renew_fields, view="changes", words="update upgrade newest version install renew", step_up=False, text="The app fetches the newest version and puts it in place. You can go on working until it is there.")
def _(q):
    r = Newer(q.core).ask(q.token, q.want("phrase", most=400), q.ws)
    return {**r, "said": f"Version {r['version']} is being fetched. This page comes back by itself."}


@act("update.take", "Hand in an update", "change.propose", lambda q: [F("upload", "The package of the new version", "file", accept=".attnpkg")], view="changes", words="upgrade patch new version install upload package release",
     text="It is checked and stored beside the version you use. Nothing is installed yet.")
def _(q):
    with Taken(q) as p:
        r = Updates(q.core).take(q.ws, q.actor, p)
    return {**r, "said": "Its publisher is not on your list. Decide first whether you trust them." if r["state"] == "stranger" else "The package is genuine. Next it is rehearsed on a copy of your data."}


def _trust_fields(q: Ask) -> list[dict]:
    p = Updates(q.core).view(q.ws, q.query["id"])["plan"]["publisher"]["id"] if q.query.get("id") else ""
    return [F("publisher", "Their short name", value=p, max=40, hint="It stands in every package they sign."), F("name", "Who is it?", max=60), F("key", "Their key", value="", max=100, hint="64 letters and digits. Ask them for it directly. A key that came with the package proves nothing."),
            F("days", "How long do you trust them?", "choice", options=DAYS, value=365), PHRASE("Your password signs this"), *([F("change", "", "hidden", value=q.query["id"])] if q.query.get("id") else [])]


@act("update.trust", "Trust a publisher", "change.approve", _trust_fields, view="changes", words="key signature publisher allow maker", step_up=False,
     text="Only packages signed with this key are accepted as updates. Each one still needs a rehearsal and your signature.")
def _(q):
    u = Updates(q.core)
    r = u.trust(q.token, q.want("phrase", most=400), q.ws, q.want("publisher", most=40), q.want("name", most=60), q.want("key", most=100), q.want("days", int, default=365))
    if c := q.want("change", default="", most=60):
        u.again(q.ws, c, q.actor)
        return {**r, "change": c, "said": "They are on your list, and the package is checked: it is genuine."}
    return {**r, "said": "They are on your list."}


def _known(q: Ask) -> list[dict]:
    p = Updates(q.core).publishers()
    if not p:
        raise NotFound("Nobody is on your list yet.")
    return O([(x["id"], x["name"]) for x in p])


@act("update.distrust", "Stop trusting a publisher", "change.approve", lambda q: [F("publisher", "Who?", "choice", options=_known(q), value=q.query.get("publisher", "")), PHRASE("Your password signs this")], view="changes", danger=True, step_up=False,
     words="remove publisher key revoke", text="Waiting packages of theirs can no longer be installed. The version you use keeps running.")
def _(q):
    return {**Updates(q.core).distrust(q.token, q.want("phrase", most=400), q.ws, q.want("publisher", most=40)), "said": "They are off your list."}


def _standing_fields(q: Ask) -> list[dict]:
    s = Updates(q.core).allowed()
    return [F("publishers", "From whom?", "choices", options=_known(q), value=s["publishers"] if s else [], required=False, hint="Leave all of them out to end the permission."),
            F("hours", "When?", "choice", options=HOURS, value="-".join(map(str, s["hours"])) if s else "3-5"), F("days", "For how long?", "choice", options=DAYS, value=90), PHRASE("Your password signs this")]


@act("update.standing", "Small patches on their own", "change.approve", _standing_fields, view="changes", words="automatic unattended night patch schedule", step_up=False,
     text="Only patches that passed their rehearsal, are marked as low risk, ask for no new permission and leave the form of your data alone. Everything else waits for you.")
def _(q):
    h = q.want("hours", most=5)
    if h not in {x["value"] for x in HOURS}:
        raise Conflict("Choose one of the times.", "form")
    r = Updates(q.core).standing(q.token, q.want("phrase", most=400), q.ws, q.want("publishers", list, default=[]), tuple(int(x) for x in h.split("-")), q.want("days", int, default=90))
    return {**r, "said": "Small patches go in at the chosen time once they passed their rehearsal." if r["allowed"] else "From now on every patch waits for you."}


@act("update.rehearse", "Rehearse it on a copy", "change.propose", view="changes", ref=True, words="test try migration safe", text="A copy of your data without keys and permissions. It takes one to three minutes, and the app keeps working.")
def _(q):
    return {**Updates(q.core).start(q.ws, q.want("id", most=60), q.actor), "said": "The rehearsal has started. The result appears here."}


def _approve_fields(q: Ask) -> list[dict]:
    u = Updates(q.core)
    v = u.view(q.ws, q.query.get("id", ""))
    p, r = v["plan"], v["evidence"].get("rehearsal") or {}
    lines = [f"Version {p['to']} of {p['publisher']['name'] or p['publisher']['id']}, package {v['package'][:16]}, on this computer, in place of version {p['from']}", f"Rehearsed: {sum(t['result'] == 'pass' for t in r.get('tests', []))} checks passed, {r.get('cases', {}).get('n', 0)} frozen cases compared",
             f"The app is away for about {p['downtime_s']} seconds. If it does not answer afterwards, version {p['from']} comes back by itself", "Waiting work, posts and every permission stay as they are"]
    return [F("sign", "You sign exactly this", "note", value=lines), F("when", "When?", "choice", options=O([("now", "Now"), ("later", "At a time I choose")]), value="now"), F("at", "The time, if later", "time", required=False),
            *([F("one_way", f"I accept that version {p['from']} cannot read my data afterwards. Going back means the copy from just before, without what was done since.", "bool")] if u.one_way(v) else []), PHRASE("Your password signs this")]


@act("update.approve", "Install this version", "change.approve", _approve_fields, view="changes", ref=True, words="sign install activate schedule upgrade", step_up=False, text="The program outside the app checks both signatures and every file again before it switches.")
def _(q):
    later = q.want("when", most=5, default="now") == "later"
    at = q.want("at", int, default=0)
    if later and not at:
        raise Conflict("Choose the time, or install it now.", "form")
    r = Updates(q.core).approve(q.token, q.want("phrase", most=400), q.ws, q.want("id", most=60), at if later else 0, one_way=q.want("one_way", bool, default=False))
    return {**r, "said": "Signed. The app will be away for a few seconds." if r["state"] == "asked" else "Signed. It goes in at the time you chose. You can call it off until then."}


@act("update.cancel", "Call this update off", "change.propose", view="changes", ref=True, danger=True, words="cancel stop drop update", text="The version you use stays. The package can be handed in again later.")
def _(q):
    return {**Updates(q.core).cancel(q.ws, q.want("id", most=60), q.actor), "said": "Called off. Your version stays."}


@act("update.back", "Go back to the version before", "change.approve", lambda q: [PHRASE("Your password signs this")], view="changes", ref=True, danger=True, words="roll back revert previous version undo", step_up=False,
     text="Your stories, posts and waiting work stay. The app is away for a few seconds.")
def _(q):
    return {**Updates(q.core).back(q.token, q.want("phrase", most=400), q.ws, q.want("id", most=60)), "said": "Signed. The version before starts in a few seconds."}


@act("app.restart", "Restart the app", "settings.write", view="health", danger=True, words="start again reboot service", text="It is away for a few seconds. Work that was under way goes on where it stopped.")
def _(q):
    Updates(q.core).please(q.ws, q.actor, "restart")
    return {"ok": True, "said": "The app restarts now."}


@act("app.quit", "Switch the app off", "settings.write", view="health", danger=True, words="quit exit close shut down turn off end",
     text="Nothing runs until you start the app again with its icon: no lists, no clips, and planned posts wait. When you sign in to this computer the next time, it starts by itself.")
def _(q):
    Updates(q.core).please(q.ws, q.actor, "quit")
    return {"ok": True, "off": True, "said": "The app switches off now. Its icon starts it again."}
