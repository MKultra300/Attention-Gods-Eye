"""The page Checks: what is proven, running the tests, what people managed, and the proof as a file."""
from __future__ import annotations

import json

from .. import proof
from ..kernel.clock import iso
from ..kernel.errors import NotFound
from .actions import F, act, tx
from .door import Ask, Door
from .http import Page


def page(q: Ask) -> dict:
    """The browser reads this again after every change: each proof and each computer stands in it once, and the parts point to them."""
    d, facts, places = proof.judge(q.core, q.ws), {}, {}
    for p in (p for c in d["checks"] for p in c["parts"]):
        p["facts"] = [facts.setdefault(json.dumps({**f, "where": places.setdefault(f.get("where", ""), len(places))}), len(facts)) for f in p["facts"]]
    return {**d, "facts": [json.loads(f) for f in facts], "places": list(places)}


def output(q: Ask) -> dict:
    """What one group of tests wrote the last time it ran here."""
    if not (t := proof.log(q.core, q.args["name"])):
        raise NotFound("Nothing was written down for this group.")
    return {"name": q.args["name"], "text": t}


def bundle(q: Ask) -> Page:
    f = proof.export(q.core, q.ws, q.actor)
    try:
        return Page(f.read_bytes(), kind="application/zip", name=f"proof-{iso(q.core.clock.now())[:10]}.zip")
    finally:
        f.unlink()


SAFE = "The tests run in the background, behind your clips, in empty folders of their own. Nothing is posted, spent or changed."


@act("proof.run", "Run checks", "proof.run", view="checks", words="test verify acceptance proof self-test", text=SAFE)
def _(q):
    which = q.want("which", default="open")
    out = tx(q, lambda c: proof.start(q.core, c, q.ws, q.actor, "all" if which == "all" else "open"))
    return {"result": out, "said": f"{SAFE} {out['jobs']} groups are in line." if out["jobs"] else "Nothing new to run: what can run here has run, or is in line already."}


@act("proof.stop", "Stop the checks", "proof.run", view="checks", words="cancel tests", text="What has finished stays written down.")
def _(q):
    return {"stopped": tx(q, lambda c: proof.stop(q.core, c, q.ws, q.actor)), "said": "Stopped. What had finished stays written down."}


def _people(q: Ask) -> list[dict]:
    _, p = proof._of(q.query.get("ref", ""))
    n, m = p["of"]
    return [F("what", "What has to be seen", "note", value=[f"{p['what']}.", f"Asked for: {m} of {n} people. Write each of them down when it happens; the app adds them up." if n > 1 else "One person is enough."], required=False),
            F("tried", "How many people tried it?", "number", value="1", min=1, max=100), F("managed", "How many of them managed it without help?", "number", value="", min=0, max=100),
            F("who", "Who was there and saw it?", max=80), F("text", "What was difficult?", "longtext", max=600, required=False)]


@act("proof.note", "Write down a result", "proof.run", _people, view="checks", ref=True, words="usability test people newcomers novices", text="Write down only what somebody has really seen.")
def _(q):
    proof.note(q.core, q.actor, q.want("ref"), q.want("tried", int), q.want("managed", int), q.want("who", most=80), q.want("text", default="", most=600))
    return {"said": "It is written down."}


@act("proof.export", "Export proof", "export", view="checks", words="evidence report zip auditor", text="One file with every check, what was found, the outputs, the receipts and the open risks. Names, addresses and titles are left out.")
def _(q):
    return {"said": "The file is ready.", "see": {"href": f"/api/w/{q.ws}/checks/proof.zip", "label": "Save the file"}}


def register(d: Door) -> None:
    W = "/api/w/{ws}"
    d.add("GET", f"{W}/checks", "view", page)
    d.add("GET", f"{W}/checks/proof.zip", "export", bundle)
    d.add("GET", f"{W}/checks/output/{{name}}", "view", output)
