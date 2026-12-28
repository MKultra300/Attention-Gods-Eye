"""From a sentence to a plan a person can read and change. Written by fixed rules, not by a language model, and labelled so: every
sentence of the request becomes something to check, and the rules add what every feature has to respect."""
from __future__ import annotations

import re

from ..kernel.errors import Invalid
from ..kernel.words import cut
from .pretend import PERMISSIONS

WORDS = {"editions.read": r"edition|caption|subtitle|video|film|script|title|language|voice|segment|word|hook|cover|headline|speed|korean|vietnamese|japanese|hindi|english",
         "stories.read": r"stor(y|ies)|claim|fact|source|topic|angle|evidence", "deliveries.read": r"deliver|post(ed|s|ing)?\b|publish|channel|account|upload|sent|schedule",
         "costs.read": r"cost|money|spen[dt]|price|budget|expens", "store": r"remember|save|keep|note|list of|mark|store|history|track|count|tag|favou?rite|collect|checklist|score",
         "jobs": r"background|every (hour|day|night|week|morning)|hourly|daily|weekly|nightly|later|remind|automatic|overnight|while i|digest", "edition.propose": r"rewrite|suggest|propose|fix (the|this)|change the (text|title|caption)|shorten|improve"}
RISK = {"edition.propose": "It can fill your inbox with suggestions. It cannot change a text by itself.", "jobs": "Its background work uses this computer. It waits while anything else is in the queue.", "store": "What it keeps can be lost when you remove it. You can export it first."}
FIELDS = ("title", "examples", "criteria", "permissions", "risks", "assignment", "notes")


def draft(text: str, title: str = "") -> dict:
    text = text.strip()
    if len(text) < 12:
        raise Invalid("Describe in one or two sentences what the feature should do.")
    if len(text) > 4000:
        raise Invalid("Please describe it in at most 4,000 characters.")
    low = text.lower()
    perms = [k for k, rx in WORDS.items() if re.search(rx, low)] or ["editions.read"]
    lines = [x.strip() for x in re.split(r"(?<=[.!?。])\s+|\n+", text) if len(x.strip()) > 3]
    crit = [{"id": f"c{i}", "text": x, "how": "machine", "from": "you"} for i, x in enumerate(lines[:20], 1)]
    also = ["It works when there is nothing to show yet.", "Everything can be reached with the keyboard and is named for a screen reader.", "It touches nothing outside its permissions."]
    if "store" in perms:
        also.append("What it keeps is still there after a restart, and after its next version.")
    if "jobs" in perms:
        also.append("Its background work continues after an interruption, without losing or repeating a step.")
    return {"schema": "attn.plan.v1", "by": "rules", "title": title.strip()[:120] or cut(lines[0].rstrip(".!?"), 70), "request": text, "criteria": crit + [{"id": f"s{i}", "text": x, "how": "machine", "from": "standard"} for i, x in enumerate(also, 1)],
            "examples": [f"You open it and see: {cut(lines[0], 160)}"], "permissions": [{"id": p, "why": PERMISSIONS[p]} for p in perms], "depends": ["This version of the app or a later one with the same first number", "Nothing outside the app: a feature brings its own code and has no network"],
            "downtime_s": 0, "cost_cap_micro": 0, "risks": [RISK[p] for p in perms if p in RISK] or ["Low: it only reads."], "cancel": "Until you open it to other people you can cancel at any time. Nothing remains.", "undo": "One click brings back the version before, with its data as it was.",
            "notes": "", "assignment": {"builder": "", "may_change": "Only the files of this feature. Never the app, your accounts, your data or your permissions.", "tools": "The sample data and the try script in the work folder", "hours": 72, "max_tries": 3, "until": None}}


def change(old: dict, new: dict) -> dict:
    """A person's edits. Unknown fields are refused, so a page and the server cannot drift apart silently."""
    bad = set(new) - set(FIELDS)
    if bad:
        raise Invalid(f"A plan has no “{sorted(bad)[0]}”.")
    out = {**old, **new}
    if not isinstance(out["title"], str) or not 0 < len(out["title"].strip()) <= 120:
        raise Invalid("Give it a short title.")
    c = out["criteria"]
    if not isinstance(c, list) or not 0 < len(c) <= 40 or not all(isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("text"), str) and 0 < len(x["text"].strip()) <= 500 and x.get("how") in ("machine", "you") for x in c) or len({x["id"] for x in c}) != len(c):
        raise Invalid("Each point to check needs a text, and whether the program or you check it.")
    p = out["permissions"]
    if not isinstance(p, list) or not all(isinstance(x, dict) and x.get("id") in PERMISSIONS for x in p):
        raise Invalid("Choose permissions from the list.")
    out["permissions"] = [{"id": x["id"], "why": PERMISSIONS[x["id"]]} for x in p]
    a = {**old["assignment"], **(new.get("assignment") or {})}
    if not isinstance(a["hours"], int) or not 1 <= a["hours"] <= 720 or not isinstance(a["max_tries"], int) or not 1 <= a["max_tries"] <= 10 or not isinstance(a["builder"], str) or len(a["builder"]) > 120:
        raise Invalid("The time for the work is 1 to 720 hours, with 1 to 10 tries.")
    out["assignment"] = a
    return out
