"""Small features for the tests, handed in the way any builder hands them in: a zip with a description and plain files."""
from __future__ import annotations

import io
import json
import tempfile
import zipfile
from pathlib import Path

V1 = '''"""Counts editions per language and keeps notes. Its background work counts slowly, one language at a time."""


def call(host, name, data):
    if name == "show":
        n = {}
        for e in host.editions():
            n[e["lang"]] = n.get(e["lang"], 0) + 1
        return {"counts": n, "notes": host.get("notes", []), "total": host.get("total", 0)}
    if name == "note":
        notes = host.get("notes", [])
        notes.append(str(data["text"])[:200])
        host.put("notes", notes)
        return {"notes": notes}
    if name == "count":
        return {"job": host.later({"left": sorted({e["lang"] for e in host.editions()})})}
    raise ValueError("unknown")


def job(host, data):
    left = data["left"]
    if not left:
        return {"done": True}
    n = sum(1 for e in host.editions() if e["lang"] == left[0])
    seen = host.get("seen", [])
    host.put("seen", seen + [left[0]])
    host.put("total", host.get("total", 0) + n)
    return {"next": {"left": left[1:]}}
'''
V2 = V1.replace('notes.append(str(data["text"])[:200])', 'notes.append({"text": str(data["text"])[:200], "at": host.now})') + '''

def upgrade(host, old):
    host.put("notes", [{"text": t, "at": 0} for t in host.get("notes", [])])
'''
PANEL = '<main><h1>Tally</h1><p id="out">…</p><label for="t">Note</label><input id="t"><button id="b">Save the note</button></main>'
JS = 'app.call("show").then(r => { document.getElementById("out").textContent = JSON.stringify(r.counts); });\ndocument.getElementById("b").addEventListener("click", () => app.call("note", {text: document.getElementById("t").value}));\n'
CHECKS = [{"criterion": "c1", "name": "It counts the editions of each language", "call": "show", "data": {}, "expect": [["counts.en", "==", 2], ["counts.hi", "==", 1]]},
          {"criterion": "c1", "name": "A note is kept", "call": "note", "data": {"text": "x"}, "expect": [["notes", "len", 1]]},
          {"criterion": "c3", "name": "It counts everything in the background", "call": "count", "data": {}, "then": {"call": "show", "data": {}}, "expect": [["total", "==", 8]]}]


def about(**kw) -> dict:
    return {"schema": "attn.feature.v1", "id": "tally", "title": "Tally", "version": "1.0.0", "permissions": ["editions.read", "store", "jobs"], "help": "Counts editions per language and keeps your notes.", "changes": "First version.", "checks": CHECKS, **kw}


def bundle(files: dict | None = None, **kw) -> Path:
    """A zip as a builder would return it. A value of None leaves a file out."""
    f = {"main.py": V1, "panel.html": PANEL, "panel.js": JS, "feature.json": json.dumps(about(**kw)), **(files or {})}
    p = Path(tempfile.mkstemp(prefix="attn-test-bundle-", suffix=".zip")[1])
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in f.items():
            if t is not None:
                z.writestr(n, t)
    p.write_bytes(b.getvalue())
    return p


def second(**kw) -> Path:
    return bundle({"main.py": V2}, version="1.1.0", changes="Notes carry a time.", checks=[CHECKS[0], {**CHECKS[1], "expect": [["notes.0.text", "==", "x"], ["notes.0.at", ">", 0]]}, CHECKS[2]], **kw)
