"""The Change Center's addresses and buttons: asking, handing work out and in, trying, approving, and the closed frame a feature lives in."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import replace

from ..change import box
from ..change.center import OPEN as UNFINISHED, Center
from ..change.features import NEXT, TRIAL, Features
from ..change.plan import PERMISSIONS
from ..change.updates import KINDS, Updates
from ..kernel.clock import DAY, HOUR, new_id
from ..kernel.db import row
from ..kernel.errors import Conflict, Invalid, NotFound
from ..kernel.files import load_json, save_json
from .actions import F, O, act, tx
from .door import Ask, Door
from .views import names

CHUNK, SPARE = 1 << 20, 512 << 20
UPLOAD_ID = re.compile(r"up_[a-z0-9]{1,40}")


# files that come in ---------------------------------------------------------------------------------------------------------
def _uploads(core):
    d = core.home / "work" / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def upload(q: Ask) -> dict:
    """One file, written as it arrives. The door has already let the person in; what the file is worth is decided by the step that uses it."""
    s, d, now = q.stream, _uploads(q.core), q.core.clock.now()
    if s is None or s.kind != "application/octet-stream":
        raise Invalid("Send a plain file here.", "form")
    if not s.size:
        raise Invalid("This file is empty.", "form")
    for f in d.iterdir():  # what nobody used within a day
        if f.stat().st_mtime * 1000 < now - DAY:
            f.unlink(missing_ok=True)
    if shutil.disk_usage(d).free < s.size + SPARE:
        raise Conflict("This computer has too little free space for the file.", "space")
    uid, h, n = new_id("up"), hashlib.sha256(), 0
    part = d / f".{uid}"
    try:
        with open(part, "wb") as f:
            while b := s.read(CHUNK):
                h.update(b)
                f.write(b)
                n += len(b)
        if n != s.size:
            raise Invalid("The file did not arrive completely. Try again.", "form")
        save_json(d / f"{uid}.json", {"by": q.actor, "ws": q.ws, "at": now, "bytes": n, "sha256": h.hexdigest()})
        os.replace(part, d / uid)
    finally:
        part.unlink(missing_ok=True)
    return {"upload": uid, "bytes": n, "sha256": h.hexdigest()}


class Taken:
    """An uploaded file while one step uses it. Only the person who sent it can use it, once. With `keep` a refused step leaves it there, so a large file is not sent twice."""

    def __init__(self, q: Ask, name: str = "upload", keep: bool = False) -> None:
        self.keep = keep
        uid, d = q.want(name, most=60), _uploads(q.core)
        if not UPLOAD_ID.fullmatch(uid):
            raise Invalid("Choose the file again.", "form")
        self.path, self.card = d / uid, d / f"{uid}.json"
        self.about = c = load_json(self.card) if self.card.is_file() else None
        if not c or not self.path.is_file() or c.get("by") != q.actor or c.get("ws") != q.ws:
            raise NotFound("This file is not here any more. Choose it again.")

    def __enter__(self):
        return self.path

    def __exit__(self, kind, *a) -> None:
        if kind is not None and self.keep:
            return
        self.path.unlink(missing_ok=True)
        self.card.unlink(missing_ok=True)


# looking --------------------------------------------------------------------------------------------------------------------
def listing(q: Ask) -> dict:
    f, who = Features(q.core), _who(q)
    keys = [r["id"] for r in q.core.store.all("SELECT id,state FROM feature WHERE workspace_id=? ORDER BY id", q.ws)]
    t = box.tight()
    return {"changes": Center(q.core).listing(q.ws), "updates": Updates(q.core).listing(q.ws), "features": [{**a, "people": who(a["people"])} for a in (f.about(q.ws, k) for k in keys)], "box": {"ok": t["ok"], "why": t["why"], "tried": t["checks"]}, "permissions": PERMISSIONS, "rules": _rules(q, names(q.core, q.ws) | {"system": "The system"})}


def _rules(q: Ask, who: dict) -> dict:
    """The last changes of the workflow. They are made and undone on its own page."""
    r = q.core.store.all("SELECT version,state,created_by,created_at,activated_at,note FROM workflow WHERE workspace_id=? ORDER BY version DESC LIMIT 6", q.ws)
    d = q.core.store.one("SELECT created_by,created_at FROM workflow WHERE workspace_id=? AND state='draft'", q.ws)
    return {"versions": [{"version": x["version"], "state": x["state"], "by": who.get(x["created_by"], "Somebody who left"), "at": x["activated_at"], "note": x["note"]} for x in r if x["state"] != "draft"][:5],
            "draft": {"by": who.get(d["created_by"], "Somebody who left"), "at": d["created_at"]} if d else None}


def _who(q: Ask):
    """Names for people instead of the numbers the database knows them by."""
    n = names(q.core, q.ws) | {"system": "The app"}
    return lambda x: [n.get(p, "Somebody who left") for p in x] if isinstance(x, list) else x if x == "all" else n.get(x, "Somebody who left")


def one(q: Ask) -> dict:
    who = _who(q)
    if row(q.core.store.c, "change_", q.ws, q.args["id"])["kind"] in KINDS:
        v = Updates(q.core).view(q.ws, q.args["id"])
        return {**v, "created_by": who(v["created_by"]), "events": [{**e, "actor": who(e["actor"])} for e in v["events"]]}
    v = Center(q.core).view(q.ws, q.args["id"])
    ev, ap = v["evidence"], v["approval"]
    ev["tries"] = [{**t, "by": who(t["by"])} for t in ev.get("tries", [])]
    if ev.get("pending"):
        ev["pending"] = {**ev["pending"], "by": who(ev["pending"]["by"])}
    events_ = [{**e, "actor": who(e["actor"]), "detail": {k: who(x) if k == "people" else x for k, x in e["detail"].items()}} for e in v["events"]]
    return {**v, "created_by": who(v["created_by"]), "events": events_, "approval": {**ap, "people": who(ap["people"])} if ap else None}


def work_zip(q: Ask):
    from .http import File
    r = row(q.core.store.c, "change_", q.ws, q.args["id"])
    p = q.core.home / "work" / f"builder-{r['id']}.zip"
    if not p.is_file():
        raise NotFound("There is no work folder yet. Make one first.")
    return File(p, name=f"work-{re.sub(r'[^a-z0-9]+', '-', r['title'].lower()).strip('-')[:40] or 'folder'}.zip", kind="application/zip", download=True)


def mine(q: Ask) -> dict:
    return {"features": Features(q.core).visible(q.ws, q.actor)}


def call(q: Ask) -> dict:
    return {"value": Features(q.core).call(q.ws, q.actor, q.args["key"], q.want("name", most=60), q.want("data", dict, default={}))}


def frame(q: Ask):
    from .http import FRAME_CSP, Page
    text, code = Features(q.core).page(q.ws, q.actor, q.args["key"])
    return Page(text, csp=FRAME_CSP.format(code))


def export(q: Ask):
    from .http import Page
    k = q.args["key"]
    if q.core.store.val("SELECT 1 FROM feature WHERE workspace_id=? AND id=?", q.ws, k.split("~")[0]) is None:
        raise NotFound("There is no such feature here.")
    return Page(json.dumps(Features(q.core).export(q.ws, k), ensure_ascii=False, indent=1), kind="application/json; charset=utf-8", name=f"{k.replace('~', '-')}-entries.json")


def proposal(q: Ask) -> dict:
    p = dict(row(q.core.store.c, "proposal", q.ws, q.args["id"]))
    e = q.core.store.one("SELECT id,lang,version,script,meta FROM edition WHERE id=?", p["edition_id"])
    s = json.loads(e["script"])
    now = {"title": s.get("title") or json.loads(e["meta"]).get("title", ""), "cover": s.get("cover", ""), "about": s.get("about", ""), "beats": {b["id"]: {"h": b.get("headline", ""), "s": b.get("say", ""), "n": b.get("note", "")} for b in s.get("beats", [])}}
    return {**p, "edits": json.loads(p["edits"]), "lang": e["lang"], "now": now, "stale": e["version"] != p["edition_version"]}


# asking and building ------------------------------------------------------------------------------------------------------------------
def _ask_fields(q: Ask) -> list[dict]:
    have = [f for f in Features(q.core).visible(q.ws, q.actor) if "~" not in f["key"]]
    return [F("text", "What should the app be able to do?", "longtext", max=4000, hint="Write it the way you would tell a colleague. One thing in each sentence becomes one point to check."), F("title", "A short name", required=False, max=120),
            *([F("feature", "Is it new, or should one you have change?", "choice", options=O([("new", "New"), *((f["key"], f"Change “{f['title']}”") for f in have)]), value=q.query.get("feature", "new"))] if have else [])]


@act("change.ask", "Ask for a new feature", "change.propose", _ask_fields, view="changes", words="feature request idea wish build program plain english add", text="You describe it in your own words. Nothing is installed until you have tried it and signed.")
def _(q):
    f = q.want("feature", default="new", most=60)
    return {"change": Center(q.core).ask(q.ws, q.actor, q.want("text"), q.want("title", default="", most=120), "" if f == "new" else f), "said": "The request is written down. Look at the plan next."}


def _plan_fields(q: Ask) -> list[dict]:
    v = Center(q.core).view(q.ws, q.query.get("id", ""))
    p, a = v["plan"], v["plan"]["assignment"]
    lines = lambda how: "\n".join(c["text"] for c in p["criteria"] if c["how"] == how and c.get("from") != "standard")
    return [F("version", "", "hidden", value=v["version"]), F("title", "Name", value=p["title"], max=120), F("points", "What has to be true when it is done? One point in each line", "longtext", value=lines("machine"), max=4000),
            F("look", "What will you judge yourself?", "longtext", value=lines("you"), required=False, max=2000), F("examples", "What will you see?", "longtext", value="\n".join(p["examples"]), required=False, max=2000),
            F("permissions", "What may it ask the app for?", "choices", options=O(PERMISSIONS.items()), value=[x["id"] for x in p["permissions"]]), F("builder", "Who builds it?", value=a["builder"], required=False, max=120, hint="A person or a program. They get a folder, never a key."),
            F("hours", "Hours until it has to be back", "number", value=a["hours"], min=1, max=720), F("max_tries", "Stop after so many failed tries", "number", value=a["max_tries"], min=1, max=10), F("notes", "Anything else for the builder", "longtext", value=p["notes"], required=False, max=2000)]


@act("change.plan", "Change the plan", "change.propose", _plan_fields, view="changes", ref=True, words="edit criteria permissions examples", text="A result that was built for the old plan has to be checked again.")
def _(q):
    """Only what was sent is changed. A point whose text stays keeps its number, because examples refer to it."""
    c, cid, b, new = Center(q.core), q.want("id", most=60), q.body, {}
    old = c.view(q.ws, cid)["plan"]
    for k in ("title", "notes"):
        if k in b:
            new[k] = q.want(k, default="", most=2000)
    if "examples" in b:
        new["examples"] = [x.strip() for x in q.want("examples", default="").splitlines() if x.strip()]
    if "permissions" in b:
        new["permissions"] = [{"id": x} for x in q.want("permissions", list, default=[])]
    if "points" in b or "look" in b:
        own = {(x["text"], x["how"]): x["id"] for x in old["criteria"]}
        n, out = max([int(x["id"][1:]) for x in old["criteria"] if x["id"][1:].isdigit() and x["id"][0] == "c"], default=0), []
        for name, how in (("points", "machine"), ("look", "you")):
            if name not in b:
                out += [x for x in old["criteria"] if x["how"] == how and x.get("from") != "standard"]
                continue
            for t in dict.fromkeys(x.strip() for x in q.want(name, default="").splitlines() if x.strip()):
                if (t, how) not in own:
                    n += 1
                out.append({"id": own.get((t, how)) or f"c{n}", "text": t, "how": how, "from": "you"})
        new["criteria"] = out + [x for x in old["criteria"] if x.get("from") == "standard"]
    who = {k: q.want(k, t, default=d) for k, t, d in (("builder", str, ""), ("hours", int, 72), ("max_tries", int, 3)) if k in b}
    if who:
        new["assignment"] = who
    return c.change_plan(q.ws, cid, q.actor, q.want("version", int), new)


@act("change.work", "Make the folder for the builder", "change.propose", view="changes", ref=True, words="hand out build workspace download", text="It holds the request, invented sample data and a way to try the result. No key, no account and none of your records.")
def _(q):
    c = Center(q.core)
    c.workspace(q.ws, q.want("id", most=60), q.actor)
    return {"file": f"/api/w/{q.ws}/change/{q.want('id', most=60)}/work.zip", "said": "The folder is ready to download."}


@act("change.return", "Hand in the result", "change.propose", lambda q: [F("upload", "The zip the builder made, or a signed package", "file", accept=".zip,.attnpkg")], view="changes", ref=True, words="upload return build zip", text="It is checked in a closed box first. Nothing is installed.")
def _(q):
    with Taken(q) as p:
        return {**Center(q.core).hand_in(q.ws, q.want("id", most=60), q.actor, p), "said": "The result is being checked. The outcome appears here."}


@act("change.hidden", "Add checks the builder does not see", "change.approve", lambda q: [F("upload", "A file with checks", "file", accept=".json"), F("by", "Who wrote them?", max=120, hint="Best somebody else than the builder.")], view="changes", ref=True, step_up=False,
     words="hidden tests independent", text="The builder is told how many did not pass, never what they ask.")
def _(q):
    with Taken(q) as p:
        try:
            checks = json.loads(p.read_bytes()[:1 << 20])
        except ValueError:
            raise Invalid("This file holds no checks that can be read.") from None
    checks = checks.get("checks") if isinstance(checks, dict) else checks
    if not isinstance(checks, list):
        raise Invalid("This file holds no list of checks.")
    Center(q.core).hidden(q.ws, q.want("id", most=60), q.actor, checks, q.want("by", most=120))
    return {"count": len(checks)}


@act("change.cancel", "Cancel this change", "change.propose", view="changes", ref=True, danger=True, words="stop drop", text="Nothing of it remains except its history.")
def _(q):
    return Center(q.core).cancel(q.ws, q.want("id", most=60), q.actor) or {"ok": True}


@act("change.go_on", "Allow more tries", "change.propose", view="changes", ref=True, words="continue again time", text="The builder gets the same time again.")
def _(q):
    return Center(q.core).go_on(q.ws, q.want("id", most=60), q.actor) or {"ok": True}


# trying, approving, undoing --------------------------------------------------------------------------------------------------------------
@act("change.trial", "Try it, only for me", "change.approve", view="changes", ref=True, step_up=False, words="preview private test", text="It works on a copy of its data. Nobody else sees it.")
def _(q):
    r = Center(q.core).trial(q.token, q.ws, q.want("id", most=60))
    return {**r, "said": f"Version {_version(q, r['key'])} is open for you alone, on a copy of its data."}


@act("change.reject", "Send it back", "change.approve", lambda q: [F("why", "What should be different?", "longtext", max=2000)], view="changes", ref=True, step_up=False, words="reject revise refuse", text="The builder gets your words. The trial and its copy of the data end.")
def _(q):
    return Center(q.core).reject(q.ws, q.want("id", most=60), q.actor, q.want("why", most=2000)) or {"ok": True}


def _approve_fields(q: Ask) -> list[dict]:
    v = Center(q.core).view(q.ws, q.query.get("id", ""))
    ev = v["evidence"]
    d, t = ev.get("about") or {}, ev.get("tests", [])
    n = lambda r: sum(1 for x in t if x["result"] == r)
    people = q.core.store.all("SELECT p.id,p.name FROM membership m JOIN principal p ON p.id=m.principal_id WHERE m.workspace_id=? AND p.disabled_at IS NULL AND m.role<>'service' ORDER BY p.name", q.ws)
    now = q.core.store.one("SELECT scope FROM feature WHERE workspace_id=? AND id IN(?,?) AND state='limited' ORDER BY id DESC", q.ws, d.get("id", ""), d.get("id", "") + NEXT)
    return [F("sign", "You sign exactly this", "note", value=[f"{d.get('title', '')} {d.get('version', '')}, package {(v['package'] or '')[:16]}", "It may: " + ("; ".join(PERMISSIONS[p] for p in d.get("permissions", [])) or "nothing beyond its own page"),
                                                             f"Checks: {n('pass')} passed, {n('note')} for you to look at", "Only in this workspace, for one year. A changed file ends it."]),
            F("to", "Who gets it?", "choice", options=O([("some", "Some people first"), ("all", "Everyone in this workspace")]), value="some"),
            F("people", "Some people", "choices", options=O([(p["id"], p["name"]) for p in people]), value=json.loads(now["scope"])["people"] if now else [q.actor], required=False), F("phrase", "Your passphrase signs this", "passphrase")]


@act("change.approve", "Approve and open it", "change.approve", _approve_fields, view="changes", ref=True, words="sign allow install roll out release", text="Your signature covers this package, these permissions and these people. Any change needs a new one.")
def _(q):
    to = q.want("to", most=10)
    if to not in ("all", "some"):
        raise Invalid("Choose who gets it.")
    r = Center(q.core).approve(q.token, q.want("phrase", most=400), q.ws, q.want("id", most=60), "all" if to == "all" else q.want("people", list, default=[]))
    return {**r, "said": "Signed. It is open to everyone who may use features." if to == "all" else "Signed. It is open to the people you chose."}


def _version(q: Ask, key: str) -> str:
    return q.core.store.val("SELECT version FROM feature WHERE workspace_id=? AND id=?", q.ws, key) or ""


@act("change.undo", "Undo this change", "change.approve", view="changes", ref=True, danger=True, words="roll back revert return previous version", text="The version before comes back with its data as it was. What was entered since stays in an export.")
def _(q):
    r = Center(q.core).undo(q.token, q.ws, q.want("id", most=60))
    return {**r, "said": f"Version {r['version']} is back." if r["version"] else "The feature is out of use."}


# a feature in use ------------------------------------------------------------------------------------------------------------------------
@act("feature.off", "Switch this feature off", "change.propose", lambda q: [F("why", "Why?", required=False, max=300)], view="changes", ref=True, words="disable pause feature", text="Nobody can use it and its work waits. Its data stays.")
def _(q):
    return {**(Features(q.core).off(q.ws, q.want("key", most=60), q.actor, q.want("why", default="", most=300)) or {}), "said": "It is switched off. Its data stays, its work waits."}


@act("feature.on", "Switch this feature on", "change.approve", view="changes", ref=True, words="enable feature", text="Its waiting work continues where it stopped.")
def _(q):
    return {**(Features(q.core).on(q.ws, q.want("key", most=60), q.actor) or {}), "said": "It is in use again."}


@act("feature.remove", "Remove this feature", "change.approve", lambda q: [F("data", "Delete what people entered in it, too", "bool", required=False)], view="changes", ref=True, danger=True, words="uninstall delete feature", text="Its work ends. Without the tick its entries stay for an export.")
def _(q):
    return {**(Features(q.core).remove(q.ws, q.want("key", most=60), q.actor, q.want("data", bool, default=False)) or {}), "said": "The feature is removed."}


def _decide_fields(q: Ask) -> list[dict]:
    """What would change, in words, next to the question."""
    a = proposal(replace(q, args={"id": q.query.get("id", "")}))
    title = json.loads(q.core.store.val("SELECT p.doc FROM package p JOIN feature f ON f.package_sha=p.digest WHERE f.workspace_id=? AND f.id=?", q.ws, a["feature_id"]) or "{}").get("title", a["feature_id"])
    lines, now, say = [f"{title} says: {a['reason']}"], a["now"], lambda x: f"“{x}”" if x else "nothing"
    lines += [f"{n}: {say(now[k])} becomes {say(a['edits'][k])}" for k, n in (("title", "Title"), ("cover", "Cover"), ("about", "Description")) if k in a["edits"]]
    for b, x in a["edits"].get("beats", {}).items():
        lines += [f"{n} in part “{b}”: {say(now['beats'].get(b, {}).get(k, ''))} becomes {say(x[k])}" for k, n in (("h", "Headline"), ("s", "Spoken text"), ("n", "Small note")) if k in x]
    if a["stale"]:
        lines.append("The edition was changed since, so this suggestion does not fit any more.")
    return [F("change", "What would change", "note", value=lines), F("yes", "Use the suggested text?", "choice", options=O([("true", "Yes, make a new version of the edition"), ("false", "No, leave it as it is")]))]


@act("proposal.decide", "Decide about this suggestion", "edition.write", _decide_fields, view="inbox", ref=True, words="accept decline suggestion feature",
     text="A new version goes through every check and your review again.")
def _(q):
    r = tx(q, lambda c: Center(q.core).decide(c, q.ws, q.want("id", most=60), q.actor, q.want("yes", bool)))
    return {**r, "said": {"accepted": "A new version is being made.", "declined": "Nothing was changed.", "stale": "The edition was changed in the meantime, so the suggestion does not fit any more."}[r["state"]]}


def register(d: Door) -> None:
    W = "/api/w/{ws}"
    d.add("GET", f"{W}/changes", "view", listing)
    d.add("GET", f"{W}/change/{{id}}", "view", one)
    d.add("GET", f"{W}/change/{{id}}/work.zip", "change.propose", work_zip)
    d.add("GET", f"{W}/proposal/{{id}}", "view", proposal)
    d.add("GET", f"{W}/features", "feature.use", mine)
    d.add("GET", f"{W}/feature/{{key}}/export", "export", export)
    d.add("GET", "/feature/{ws}/{key}", "feature.use", frame)
    d.add("POST", f"{W}/upload", "change.propose", upload)
    d.add("POST", f"{W}/feature/{{key}}/call", "feature.use", call)


__all__ = ["register", "Taken", "HOUR", "TRIAL", "UNFINISHED"]
