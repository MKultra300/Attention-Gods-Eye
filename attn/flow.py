"""The workflow: which stories are made, in which language and voice, who looks at them, where they go and when.

The rules act from the rows that the producer and the gate read; there is no second truth. A version is a drawing of those rows: `read` takes
the picture, `write` brings the rows in line with one. A drawing can say anything, so `parse` accepts only one without a loop, without a dead
end and without a way around a check. A workflow never gives permission to post: only a signed authorization does."""
from __future__ import annotations

import json
import re
import statistics
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .data import assets
from .deliver import accounts, ops
from .kernel import audit, events
from .kernel.clock import DAY, HOUR, MINUTE, new_id
from .kernel.db import J, bump, ins
from .kernel.errors import Conflict, Invalid, NotFound
from .kernel.files import digest_of
from .story import check, claims as C, stories, write as W
from .story.numbers import NAMES
from .story.text import T

SCHEMA, MAIN = "attn.flow.v1", "main"
KINDS = {"storm": "Aurora alerts", "quiet_sun": "Quiet Sun", "moon": "Closest full Moon", "sunrise": "Latest sunrise", "new_year": "Lunar New Year"}
GAP_H = {"storm": 20, "quiet_sun": 336, "moon": 480, "sunrise": 1440, "new_year": 1440}  # the same kind again too soon tires an audience
WHO = {"nobody": "observe", "person": "review", "autopilot": "autopilot"}
WHO_SAY = {"nobody": "only watched, nothing goes there", "person": "a person approves", "autopilot": "Autopilot approves within the signed authorization"}
SEE = ("private", "unlisted", "public")
NEXT = {"find": ("story",), "story": ("verify",), "verify": ("language",), "language": ("check",), "check": ("review",), "review": ("approve",), "approve": ("destination",), "destination": ("destination", "measure"), "measure": ()}
ORDER = list(NEXT)
FIELDS = {"story": {"of", "gap_h", "texts"}, "verify": {"of"}, "language": {"of", "voice"}, "check": {"of"}, "review": {"of", "every"}, "approve": {"of", "who"}, "destination": {"of", "visibility", "daily", "spacing_h", "quiet", "times"}}
STEP = {"find": "the search for stories", "story": "the kind of story", "verify": "the check of the facts", "language": "the language", "check": "the automatic check", "review": "the reader", "approve": "the approval",
        "destination": "the destination", "measure": "the measuring"}
PREFIX = {"story": "story", "verify": "verify", "language": "lang", "check": "check", "review": "review", "approve": "approve", "destination": "to"}
NEVER = {"shape", "unknown", "twice", "loop", "skip", "backwards", "mismatch"}  # what is not even kept as a draft
READERS = 10  # good reviews in a row before a language may go out on Autopilot without a reader for every film
ASIDE = "Put aside: the workflow does not make this at the moment."
ASIDE_OP = "Put aside: the workflow does not send this here at the moment."
CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")


# the rules in force -------------------------------------------------------------------------------------------------------
def settings(c, ws: str) -> dict:
    r = c.execute("SELECT v FROM setting WHERE workspace_id=? AND k='flow'", (ws,)).fetchone()
    return json.loads(r["v"]) if r else {"stories_per_day": 3, "hours": ["00:00", "24:00"], "kinds": {k: {"gap_h": GAP_H[k], "langs": ["en"], "texts": {}} for k in KINDS},
                                         "langs": {"en": {"voice": assets.HOUSE_VOICE, "every": True}}, "dests": {}}


def makes(c, ws: str, kind: str | None = None) -> bool:
    """Whether films are made here by themselves, of this kind of story or of any. On a new desk they are not: it finds clips and shares them."""
    s = settings(c, ws)
    return s["stories_per_day"] > 0 and any(k["langs"] for x, k in s["kinds"].items() if kind in (None, x))


def places(c, ws: str) -> list[dict]:
    """The destinations these rules speak of. Where a person posts by hand, nothing runs by itself, so there is no rule to draw."""
    return [a for a in accounts.listing(c, ws) if a["adapter"] != "hand"]


def read(c, ws: str) -> dict:
    s, acc = settings(c, ws), places(c, ws)
    here, mode = {a["id"] for a in acc}, {v: k for k, v in WHO.items()}
    return {"stories_per_day": s["stories_per_day"], "hours": s["hours"], "kinds": {k: {**v, "langs": sorted(v["langs"])} for k, v in s["kinds"].items()},
            "langs": {k: {**v, "to": sorted(a["id"] for a in acc if k in a["langs"])} for k, v in s["langs"].items()},
            "dests": {a["id"]: {"who": mode[a["mode"]], "visibility": a["visibility_max"], "daily": a["daily_cap"], "spacing_h": _num(a["spacing_ms"] / HOUR), "quiet": a["quiet"],
                                "times": s["dests"].get(a["id"], {}).get("times", []), "after": sorted(set(s["dests"].get(a["id"], {}).get("after", [])) & here)} for a in acc}}


def write(core, c, ws: str, new: dict, by: str) -> list[str]:
    """Bring the rows in line. Touches only what differs and returns the destinations it changed."""
    now, s, moved = read(c, ws), settings(c, ws), []
    v = {"stories_per_day": new["stories_per_day"], "hours": new["hours"], "kinds": new["kinds"], "langs": {k: {"voice": x["voice"], "every": x["every"]} for k, x in new["langs"].items()},
         "dests": {k: {"times": x["times"], "after": x["after"]} for k, x in new["dests"].items() if x["times"] or x["after"]}}
    if v != s:
        r = c.execute("SELECT version FROM setting WHERE workspace_id=? AND k='flow'", (ws,)).fetchone()
        core.store.put_setting(c, ws, "flow", v, r[0] if r else 0, by)
    for a in places(c, ws):
        d = new["dests"][a["id"]]
        f = {"mode": WHO[d["who"]], "langs": sorted(k for k, x in new["langs"].items() if a["id"] in x["to"]), "visibility_max": d["visibility"], "daily_cap": d["daily"], "spacing_ms": round(d["spacing_h"] * HOUR), "quiet": d["quiet"]}
        f = {k: x for k, x in f.items() if x != (sorted(a[k]) if k == "langs" else a[k])}
        if f:
            bump(c, "account", ws, a["id"], None, **{k: J(x) if isinstance(x, list) else x for k, x in f.items()})
            events.emit(c, core.clock.now(), ws, "accounts", a["id"], {})
            moved.append(a["id"])
    if v != s or moved or now != new:
        events.emit(c, core.clock.now(), ws, "workflow", MAIN, {})
    return moved


def taking(c, ws: str, r: dict) -> set[str]:
    """The connected destinations that something may be made for."""
    return {a["id"] for a in places(c, ws) if a["status"] == "connected" and r["dests"].get(a["id"], {}).get("who", "nobody") != "nobody"}


def _num(x):
    return int(x) if x == int(x) else round(x, 3)


# facts: every single thing a workflow says, one line each ----------------------------------------------------------------------
def facts(r: dict) -> dict:
    f = {"stories_per_day": r["stories_per_day"], "hours": r["hours"]}
    for k, v in r["kinds"].items():
        f |= {f"kind/{k}": v["gap_h"], **{f"kind/{k}/in/{x}": True for x in v["langs"]}, **{f"kind/{k}/text/{x}": t for x, t in v["texts"].items()}}
    for k, v in r["langs"].items():
        f |= {f"lang/{k}": {"voice": v["voice"], "every": v["every"]}, **{f"lang/{k}/to/{x}": True for x in v["to"]}}
    for k, v in r["dests"].items():
        f |= {**{f"dest/{k}/{x}": v[x] for x in ("who", "visibility", "daily", "spacing_h", "quiet", "times")}, **{f"dest/{k}/after/{x}": True for x in v["after"]}}
    return f


def unfold(f: dict) -> dict:
    """The drawing of these facts. It draws whatever is asked for; whether it holds together is for `parse` to say."""
    steps, edges, texts = [{"id": "find", "kind": "find"}], [], {}
    for k, v in f.items():
        if k.startswith("kind/") and "/text/" in k:
            texts.setdefault(k.split("/")[1], {})[k.split("/")[3]] = v
    for k in sorted(f):
        p, v = k.split("/"), f[k]
        if p[0] == "kind" and len(p) == 2:
            steps += [{"id": f"story.{p[1]}", "kind": "story", "of": p[1], "gap_h": v, "texts": texts.pop(p[1], {})}, {"id": f"verify.{p[1]}", "kind": "verify", "of": p[1]}]
            edges += [["find", f"story.{p[1]}"], [f"story.{p[1]}", f"verify.{p[1]}"]]
        elif p[0] == "kind" and p[2] == "in":
            edges.append([f"verify.{p[1]}", f"lang.{p[3]}"])
        elif p[0] == "lang" and len(p) == 2:
            steps += [{"id": f"lang.{p[1]}", "kind": "language", "of": p[1], "voice": v["voice"]}, {"id": f"check.{p[1]}", "kind": "check", "of": p[1]}, {"id": f"review.{p[1]}", "kind": "review", "of": p[1], "every": v["every"]}]
            edges += [[f"lang.{p[1]}", f"check.{p[1]}"], [f"check.{p[1]}", f"review.{p[1]}"]]
        elif p[0] == "lang":
            edges.append([f"review.{p[1]}", f"approve.{p[3]}"])
        elif p[0] == "dest" and p[2] == "who":
            steps += [{"id": f"approve.{p[1]}", "kind": "approve", "of": p[1], "who": v}, {"id": f"to.{p[1]}", "kind": "destination", "of": p[1], **{x: f[f"dest/{p[1]}/{x}"] for x in ("visibility", "daily", "spacing_h", "quiet", "times")}}]
            edges += [[f"approve.{p[1]}", f"to.{p[1]}"], [f"to.{p[1]}", "measure"]]
        elif p[0] == "dest" and p[2] == "after":
            edges.append([f"to.{p[3]}", f"to.{p[1]}"])
    if texts:  # a text for a kind of story that is not there
        edges += [[f"story.{k}", f"verify.{k}"] for k in texts]
    return {"schema": SCHEMA, "limits": {"stories_per_day": f["stories_per_day"], "hours": f["hours"]}, "steps": [*steps, {"id": "measure", "kind": "measure"}], "edges": sorted(edges)}


def draw(r: dict) -> dict:
    return unfold(facts(r))


# reading a drawing --------------------------------------------------------------------------------------------------------------
def _loops(after: dict) -> list[list[str]]:
    out, done = [], set()

    def walk(n: str, way: list[str]) -> None:
        if n in way:
            out.append(way[way.index(n):])
        elif n not in done:
            for m in sorted(after.get(n, ())):
                walk(m, [*way, n])
            done.add(n)
    for n in sorted(after):
        walk(n, [])
    return out


def _and(x: list[str]) -> str:
    return x[0] if len(x) == 1 else f"{', '.join(x[:-1])} and {x[-1]}"


def _clocks(v, n=None) -> bool:
    return isinstance(v, list) and (n is None or len(v) == n) and all(isinstance(x, str) and CLOCK.fullmatch(x) for x in v)


def _whole(v, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


VALUE = {"gap_h": (lambda v: _whole(v, 0, 8760), "The time between two stories of a kind is 0 to 8,760 hours."), "texts": (lambda v: isinstance(v, dict) and all(isinstance(x, dict) for x in v.values()), "These texts cannot be read."),
         "voice": (lambda v: isinstance(v, str) and 0 < len(v) <= 80, "Choose a voice."), "every": (lambda v: isinstance(v, bool), "Say whether a reader watches every film."),
         "who": (lambda v: isinstance(v, str) and v in WHO, "Choose who approves: nobody, a person or Autopilot."), "visibility": (lambda v: v in SEE, "Choose private, unlisted or public."),
         "daily": (lambda v: _whole(v, 0, 50), "The daily limit is a number from 0 to 50."), "spacing_h": (lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 168, "The gap between posts is 0 to 168 hours."),
         "quiet": (lambda v: isinstance(v, list) and len(v) <= 4 and all(_clocks(x, 2) and x[0] != x[1] for x in v), "Write quiet hours like 22:00 to 07:00."),
         "times": (lambda v: _clocks(v) and len(v) <= 12, "Write posting times like 18:30.")}


def parse(g, names: dict | None = None) -> tuple[dict | None, list[dict]]:
    """The rules a drawing stands for, or what is wrong with it. Never both."""
    bad: list[dict] = []

    def no(code: str, text: str, *at: str) -> None:
        bad.append({"code": code, "text": text, "at": list(at)})
    if not (isinstance(g, dict) and set(g) == {"schema", "limits", "steps", "edges"} and g["schema"] == SCHEMA and isinstance(g["limits"], dict) and set(g["limits"]) == {"stories_per_day", "hours"}
            and isinstance(g["steps"], list) and isinstance(g["edges"], list) and len(g["steps"]) <= 300 and len(g["edges"]) <= 3000):
        return None, [{"code": "shape", "text": "This is not a workflow this version can read.", "at": []}]
    step: dict[str, dict] = {}
    for s in g["steps"]:
        k = s.get("kind") if isinstance(s, dict) else None
        if not isinstance(k, str) or k not in NEXT or not isinstance(s.get("id"), str) or set(s) != {"id", "kind", *FIELDS.get(k, ())} or not isinstance(s.get("of", ""), str):
            no("unknown", "There is a step nobody knows.", str(s.get("id", ""))[:80] if isinstance(s, dict) else "")
        elif s["id"] in step or any(x["kind"] == k and x.get("of") == s.get("of") for x in step.values()):
            no("twice", "The same step is there twice.", s["id"])
        elif (k in ("story", "verify") and s["of"] not in KINDS) or (k in ("language", "check", "review") and s["of"] not in NAMES):
            no("unknown", f"Nobody here knows “{s['of'][:40]}”.", s["id"])
        else:
            step[s["id"]] = s
            for f, v in s.items():
                if f in VALUE and not VALUE[f][0](v):
                    no("value", f"{_name(s, names)}: {VALUE[f][1]}", s["id"])
    if not _whole(g["limits"]["stories_per_day"], 0, 20):
        no("value", "Stories a day: a number from 0 to 20.")
    h = g["limits"]["hours"]
    if not (isinstance(h, list) and len(h) == 2 and _clocks(h[:1]) and (h[1] == "24:00" or _clocks(h[1:])) and h[0] != h[1]):
        no("value", "Write the hours of production like 06:00 to 22:00.")
    edges, after = set(), {}
    for e in g["edges"]:
        if not (isinstance(e, list) and len(e) == 2 and all(isinstance(x, str) and x in step for x in e)):
            no("unknown", "There is a connection to a step that does not exist.", *[str(x)[:80] for x in e if isinstance(x, str)] if isinstance(e, list) else ())
            continue
        a, b = (step[x] for x in e)
        ka, kb = a["kind"], b["kind"]
        after.setdefault(e[0], set()).add(e[1])
        if e[0] == e[1]:
            continue  # named below, with the other loops
        if kb not in NEXT[ka]:
            between = ORDER[ORDER.index(ka) + 1:ORDER.index(kb)]
            if between:
                no("skip", f"The connection from {_name(a, names)} to {_name(b, names)} leaves out {_and([STEP[x] for x in between])}. Nothing gets around that.", *e)
            else:
                no("backwards", f"The connection from {_name(a, names)} to {_name(b, names)} leads backwards.", *e)
        elif (ka, kb) in PAIRS and a["of"] != b["of"]:
            no("mismatch", f"{_name(a, names)} is connected to {STEP[kb]} for {_name({'kind': ka, 'of': b['of']}, names)}. Each needs its own.", *e)
        else:
            edges.add((*e,))
    for way in _loops(after):
        w = [_name(step[x], names) for x in way]
        no("loop", f"{' waits for '.join([*w[::-1], w[-1]])}. This goes round in a circle, so nothing would ever arrive." if len(w) > 1 else f"{w[0]} waits for itself.", *way)
    if bad:
        return None, bad
    if [s["kind"] for s in step.values() if s["kind"] in ("find", "measure")].count("find") != 1 or "measure" not in {s["kind"] for s in step.values()}:
        no("missing", "A workflow begins with the search and ends with the measuring.")
    of = lambda kind: {s["of"]: i for i, s in step.items() if s["kind"] == kind}
    for ka, kb in PAIRS:
        x, y = of(ka), of(kb)
        for o in sorted({*x, *y}):
            if o not in x or o not in y or (x[o], y[o]) not in edges:
                no("missing", f"{_name({'kind': ka, 'of': o}, names)}: {STEP[kb] if o in x else STEP[ka]} is missing or not connected.", *[q[o] for q in (x, y) if o in q])
    ends = {s["kind"]: i for i, s in step.items() if s["kind"] in ("find", "measure")}
    story, verify, lang, look, ask, to = (of(k) for k in ("story", "verify", "language", "review", "approve", "destination"))
    if not bad:
        for o, i in story.items():
            if (ends["find"], i) not in edges:
                no("missing", f"{KINDS[o]}: not connected to the search.", i)
            if not any((verify[o], j) in edges for j in lang.values()):
                no("unmapped", f"“{KINDS[o]}” leads nowhere. Connect it to a language or take it out.", i)
        for o, i in lang.items():
            if not any((j, i) in edges for j in verify.values()):
                no("unmapped", f"{NAMES[o]} has no stories. Connect a kind of story to it or take it out.", i)
            if not any((look[o], j) in edges for j in ask.values()):
                no("unmapped", f"{NAMES[o]} is made but goes nowhere. Connect it to a destination or take it out.", i)
        for o, i in to.items():
            if (i, ends["measure"]) not in edges:
                no("missing", f"{_name(step[i], names)}: not connected to the measuring.", i)
    if bad:
        return None, bad
    return {"stories_per_day": g["limits"]["stories_per_day"], "hours": h,
            "kinds": {o: {"gap_h": step[i]["gap_h"], "langs": sorted(x for x, j in lang.items() if (verify[o], j) in edges), "texts": step[i]["texts"]} for o, i in story.items()},
            "langs": {o: {"voice": step[i]["voice"], "every": step[look[o]]["every"], "to": sorted(x for x, j in ask.items() if (look[o], j) in edges)} for o, i in lang.items()},
            "dests": {o: {"who": step[ask[o]]["who"], **{k: step[i][k] for k in ("visibility", "daily", "quiet")}, "spacing_h": _num(step[i]["spacing_h"]), "times": sorted(set(step[i]["times"])),
                          "after": sorted(x for x, j in to.items() if (j, i) in edges)} for o, i in to.items()}}, []


PAIRS = (("story", "verify"), ("language", "check"), ("check", "review"), ("approve", "destination"))


def _name(s: dict, names: dict | None = None) -> str:
    k, o = s["kind"], s.get("of", "")
    if k in ("approve", "destination"):
        n = f"“{(names or {}).get(o, o)}”"
        return n if k == "destination" else f"the approval for {n}"
    if k in ("story", "verify"):
        return KINDS.get(o, o) if k == "story" else f"the facts of {KINDS.get(o, o)}"
    if k in ("language", "check", "review"):
        return {"language": "{}", "check": "the check of {}", "review": "the reader of {}"}[k].format(NAMES.get(o, o))
    return STEP[k]


# time ---------------------------------------------------------------------------------------------------------------------------------
def within(hours: list[str], tz: str, now: int) -> bool:
    if hours == ["00:00", "24:00"]:
        return True
    t = datetime.fromtimestamp(now / 1000, ZoneInfo(tz)).strftime("%H:%M")
    a, b = hours
    return a <= t < b if a < b else t >= a or t < b


def next_time(times: list[str], tz: str, now: int) -> int:
    """The next usual posting time of a destination, or now when it has none."""
    if not times:
        return now
    z = ZoneInfo(tz)
    d = datetime.fromtimestamp(now / 1000, z).date()
    all_ = [int(datetime(x.year, x.month, x.day, int(t[:2]), int(t[3:]), tzinfo=z).timestamp() * 1000) for x in (d, d + timedelta(days=1), d + timedelta(days=2)) for t in times]
    return min(t for t in all_ if t >= now)


def usual(c, ws: str, account: dict, now: int) -> int:
    return next_time(settings(c, ws)["dests"].get(account["id"], {}).get("times", []), account["tz"], now)


def waits_for(c, ws: str, e, account_id: str) -> list[dict]:
    """The destinations that get this film first and do not have it yet."""
    out, first = [], settings(c, ws)["dests"].get(account_id, {}).get("after", [])
    for a in places(c, ws) if first else []:
        if a["id"] in first and e["lang"] in a["langs"] and a["mode"] != "observe":
            if c.execute("SELECT 1 FROM op WHERE edition_id=? AND account_id=? AND kind='publish' AND state IN('private','unlisted','public')", (e["id"], a["id"])).fetchone() is None:
                out.append(a)
    return out


def opened(c, ws: str, lang: str) -> bool:
    """The owner decided that not every film in this language needs a reader before Autopilot sends it."""
    return settings(c, ws)["langs"].get(lang, {}).get("every") is False


# versions --------------------------------------------------------------------------------------------------------------------------------
def _active(c, ws: str) -> dict | None:
    r = c.execute("SELECT * FROM workflow WHERE workspace_id=? AND state='active'", (ws,)).fetchone()
    return dict(r) if r else None


def _keep(c, now: int, ws: str, g: dict, by: str, note: str) -> int:
    n = c.execute("SELECT coalesce(max(version),0)+1 FROM workflow WHERE workspace_id=? AND state<>'draft'", (ws,)).fetchone()[0]
    c.execute("UPDATE workflow SET state='retired' WHERE workspace_id=? AND state='active'", (ws,))
    ins(c, "workflow", id=new_id("wf"), workspace_id=ws, name=MAIN, version=n, graph=g, sha256=digest_of(g), state="active", note=note[:200], created_by=by, created_at=now, activated_at=now)
    return n


def begin(c, now: int, ws: str) -> None:
    if _active(c, ws) is None:
        _keep(c, now, ws, draw(read(c, ws)), "system", "As it was set up")


def record(c, now: int, ws: str, by: str, note: str) -> None:
    """A rule was changed on another page. The history of versions stays complete, so that one can also be compared and taken back."""
    a = _active(c, ws)
    g = draw(read(c, ws))
    if a is not None and a["sha256"] != digest_of(g):
        _keep(c, now, ws, g, by, note)


def tend(core) -> None:
    """Every workspace has a first version, also one that was set up before there were versions."""
    if core.store.val("SELECT count(*) FROM setting WHERE k='flow' AND workspace_id NOT IN(SELECT workspace_id FROM workflow WHERE state='active')"):
        with core.store.tx() as c:
            for r in c.execute("SELECT workspace_id FROM setting WHERE k='flow'").fetchall():
                begin(c, core.clock.now(), r[0])


class Flow:
    def __init__(self, core) -> None:
        self.core = core

    # what is wrong with rules that hold together as a drawing ---------------------------------------------------------------------------
    def problems(self, c, ws: str, r: dict) -> list[dict]:
        out, now, acc = [], self.core.clock.now(), {a["id"]: a for a in places(c, ws)}
        no = lambda code, text, *at: out.append({"code": code, "text": text, "at": list(at)})
        for a in sorted({*r["dests"], *acc}):
            if a not in acc:
                no("unknown", "This destination does not exist any more.", f"to.{a}")
            elif a not in r["dests"]:
                no("missing", f"“{acc[a]['label']}” is missing. To send nothing there, set it to “nobody”.")
            else:
                ad, d = accounts.ADAPTERS[acc[a]["adapter"]], r["dests"][a]
                if d["visibility"] not in ad["visibility"]:
                    no("value", f"“{acc[a]['label']}” does not support {d['visibility']}.", f"to.{a}")
                if acc[a]["adapter"] == "export" and (d["who"] == "autopilot" or d["times"] or d["after"]):
                    no("value", "A download package has nothing to post by itself, so Autopilot and posting times do nothing there.", f"approve.{a}")
        for k, v in r["langs"].items():
            voice = assets.get(c, ws, v["voice"])
            why = "Choose a voice from the list." if voice is None or voice["kind"] != "voice" else "" if k in json.loads(voice["generation"]).get("langs", []) else f"{voice['title']} does not speak {NAMES[k]}."
            why = why or (assets.problem(c, now, ws, voice) or ("", ""))[1]
            if why:
                no("voice", f"{NAMES[k]}: {why}", f"lang.{k}")
            if not v["every"] and (n := readers(c, ws, k)) < READERS:
                no("readers", f"{NAMES[k]}: a reader has to watch every film until {READERS} films in a row were passed. So far {n} of {READERS}.", f"review.{k}")
        for k, v in r["kinds"].items():
            for x, t in v["texts"].items():
                why = "This language is not made for this kind of story." if x not in v["langs"] else self.try_text(k, x, t)
                if why:
                    no("text", f"{KINDS[k]} in {NAMES.get(x, x)}: {why}", f"story.{k}")
        return out

    @staticmethod
    def try_text(kind: str, la: str, edits: dict) -> str:
        """Try a changed text before any film depends on it. Numbers and names come from verified facts, never from the keyboard."""
        from .change import cases
        try:
            W.valid_edits(kind, la, edits)
        except (Invalid, AttributeError, TypeError) as e:
            return getattr(e, "message", "These texts cannot be read.")
        flat = [v for k, v in edits.items() if k != "beats"] + [v for b in (edits.get("beats") or {}).values() for v in b.values()]
        known = {x for v in _strings(T[kind]) for x in re.findall(r"\{(\w+)", v)}
        for v in flat:
            for x in re.findall(r"\{(\w+)", v):
                if x not in known:
                    return f"There is no fact called “{x}” in this kind of story."
            if re.search(r"\d", re.sub(r"\{[^}]*\}", "", v)):
                return "A number was typed by hand. Use the verified fact in {braces} instead."
        example = cases.data()["claims"].get(kind)
        if example:
            hard = lambda ed: [x["detail"] for x in check.script(W.build(kind, la, example, 1, {"sid": 6}, ed), example, cases.AT) if x["level"] == "critical"]
            try:
                new, old = hard(edits), hard({})
            except KeyError as e:
                return f"There is no fact called {e} in this kind of story."
            except Invalid as e:
                return e.message
            return next((x for x in new if x not in old), "")
        return ""

    # what a change means -----------------------------------------------------------------------------------------------------------------------
    def names(self, c, ws: str) -> dict:
        return {a["id"]: a["label"] for a in places(c, ws)}

    def differences(self, c, ws: str, a: dict, b: dict) -> list[dict]:
        x, y, n = facts(a), facts(b), self.names(c, ws)
        voice = {r["key"]: r["title"] for r in c.execute("SELECT key,title FROM asset WHERE workspace_id=? AND kind='voice'", (ws,))}
        out = []
        for k in sorted({*x, *y}, key=_rank):
            f, t, p = x.get(k), y.get(k), k.split("/")
            if f != t:
                if p[0] == "dest" and (p[1] in a["dests"]) != (p[1] in b["dests"]) and p[2] != "who":
                    continue  # a destination that came or went is one line
                text, wider = _say(k, f, t, n, voice)
                if p[0] == "dest" and p[2] == "who" and None in (f, t):
                    text = f"“{n.get(p[1], 'A destination')}” was removed" if t is None else f"“{n.get(p[1], 'A destination')}” was added: {WHO_SAY[t]}, at most {b['dests'][p[1]]['visibility']}"
                out.append({"id": k, "text": text, "from": f, "to": t, "wider": wider})
        return out

    def compare(self, ws: str, a: int, b: int) -> list[dict]:
        """What changed from one version to another."""
        c = self.core.store.c
        g = {r["version"]: json.loads(r["graph"]) for r in c.execute("SELECT version,graph FROM workflow WHERE workspace_id=? AND version IN(?,?) AND state<>'draft'", (ws, a, b))}
        if {a, b} - set(g):
            raise NotFound("There is no such version.")
        return self.differences(c, ws, parse(g[a])[0], parse(g[b])[0])

    def _touched(self, c, ws: str, r: dict) -> dict:
        """Which waiting films and planned posts no longer fit, and which of those put aside earlier fit again. Clips are asked for one by one, so these rules do not touch them."""
        open_, out = taking(c, ws, r), {"wait": [], "back": [], "posts_wait": [], "posts_back": []}
        made = lambda kind, la: la in r["kinds"].get(kind, {}).get("langs", ()) and bool(open_ & set(r["langs"].get(la, {}).get("to", ())))
        for e in c.execute("SELECT e.id,e.lang,e.state,s.kind,s.title FROM edition e JOIN story s ON s.id=e.story_id WHERE e.workspace_id=? AND s.kind<>'clip' AND (e.state='queued' OR (e.state='held' AND e.hold_reason=?)) ORDER BY e.created_at", (ws, ASIDE)).fetchall():
            by = c.execute("SELECT actor FROM audit WHERE action='edition.created' AND ref=? ORDER BY seq DESC LIMIT 1", (e["id"],)).fetchone()
            row = {"id": e["id"], "kind": e["kind"], "lang": e["lang"], "title": e["title"]}
            if e["state"] == "held":
                if made(e["kind"], e["lang"]):
                    out["back"].append(row)
            elif not made(e["kind"], e["lang"]) and by is not None and by[0] == "system":  # what a person asked for stays
                out["wait"].append(row)
        for o in c.execute("SELECT o.*,e.lang,a.label,a.adapter,s.title FROM op o JOIN edition e ON e.id=o.edition_id JOIN story s ON s.id=e.story_id JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND o.kind='publish' AND s.kind<>'clip' AND a.adapter<>'hand' AND (o.state='planned' OR (o.state='held' AND o.hold_reason=?)) ORDER BY o.created_at", (ws, ASIDE_OP)).fetchall():
            d = r["dests"].get(o["account_id"], {"who": "nobody"})
            fits = d["who"] != "nobody" and (o["adapter"] == "export" or o["account_id"] in r["langs"].get(o["lang"], {}).get("to", ()))
            if fits == (o["state"] == "held") and not ops.committed(c, o["id"]):
                out["posts_back" if fits else "posts_wait"].append({"id": o["id"], "edition": o["edition_id"], "account": o["account_id"], "label": o["label"], "lang": o["lang"], "title": o["title"]})
        return out

    def effects(self, c, ws: str, old: dict, new: dict) -> dict:
        now, svc, acc = self.core.clock.now(), self.core.auth.service(ws), {a["id"]: a for a in places(c, ws)}
        t = self._touched(c, ws, new)
        a, b = facts(old), facts(new)
        most = lambda r: r["stories_per_day"] * max((sum(1 for x in v["langs"]) for v in r["kinds"].values()), default=0)
        since = now - 30 * DAY
        ms = [x[0] for x in c.execute("SELECT render_ms FROM edition WHERE workspace_id=? AND render_ms>0 AND created_at>? AND coalesce(json_extract(qc,'$.reused'),0)=0", (ws, since))]
        paid = c.execute("SELECT coalesce(sum(micro),0) FROM money WHERE workspace_id=? AND kind='actual' AND event_at>?", (ws, since)).fetchone()[0] / max(1, len(ms))
        missing = []
        for i, d in new["dests"].items():
            for la in sorted(k for k, v in new["langs"].items() if i in v["to"]) if d["who"] == "autopilot" and i in acc else ():
                for act in ("approve", "publish"):
                    q = self.core.auth.check(c, ws=ws, principal=svc, action=act, account=i, environment=acc[i]["environment"], visibility=d["visibility"], lang=la)
                    if not q.ok:
                        missing.append({"account": i, "label": acc[i]["label"], "lang": la, "action": act, "text": q.reasons[0]})
        diff = self.differences(c, ws, old, new)
        return {"jobs": {**t, "start": [{"story": s["id"], "kind": s["kind"], "title": s["title"], "lang": x} for s, langs in stories.pending(self.core, c, ws, new) for x in langs if not any(q["kind"] == s["kind"] and q["lang"] == x for q in t["back"])]},
                "accounts": [{"id": i, "label": acc[i]["label"], "before": _of(old, i), "after": _of(new, i)} for i in sorted(new["dests"]) if i in acc and any(a.get(k) != b.get(k) for k in {*a, *b} if i in k.split("/"))],
                "spend": {"editions_a_day": [most(old), most(new)], "minutes_each": round(statistics.median(ms) / MINUTE, 1) if ms else None, "paid_micro": [round(paid * most(old)), round(paid * most(new))]},
                "authority": {"missing": missing, "wider": [x["text"] for x in diff if x["wider"]], "needs": "The owner signs in with the password. A workflow gives no permission to post; only a signed authorization does."}}

    def replay(self, ws: str, r: dict, days: int) -> dict:
        """What these rules would have done in the last days, from the stored history of the stories. Nothing is made, sent or written."""
        c, now = self.core.store.c, self.core.clock.now()
        start, tz = now - max(1, min(days, 90)) * DAY, c.execute("SELECT tz FROM workspace WHERE id=?", (ws,)).fetchone()[0]
        story = {s["id"]: dict(s) for s in c.execute("SELECT * FROM story WHERE workspace_id=? AND created_at<=? AND (expires_at IS NULL OR expires_at>?)", (ws, now, start))}
        past: dict[str, list] = {}
        for x in c.execute("SELECT ref,at,action FROM audit WHERE workspace_id=? AND action IN('story.verified','story.held','story.expired','story.withdrawn') ORDER BY seq", (ws,)):
            if x["ref"] in story:
                past.setdefault(x["ref"], []).append((x["at"], x["action"][6:]))
        real = stories.history(c, ws)
        made = {i: {**m, "langs": {k: t for k, t in m["langs"].items() if t < start}} for i, m in real.items() if m["at"] < start}
        ticks = sorted({t for v in past.values() for t, _ in v if t >= start} | {*range(now, start - 1, -HOUR)})  # each change of a story, and every hour as the producer looks
        open_, out = taking(c, ws, r), []
        acc = {a["id"]: a for a in places(c, ws)}
        for t in ticks:
            live = []
            for i, s in story.items():
                st = [x for at, x in past.get(i, []) if at <= t]
                if st and st[-1] in ("verified", "held"):
                    live.append({**s, "state": st[-1]})
            for s, langs in stories.choose(r, open_, tz, t, live, made):
                m = made.setdefault(s["id"], {"kind": s["kind"], "at": t, "langs": {}, "gone": real.get(s["id"], {}).get("gone")})
                m["langs"] |= dict.fromkeys(langs, t)
                out.append({"at": t, "story": s["id"], "kind": s["kind"], "title": s["title"], "langs": langs,
                            "to": [{"lang": x, "account": i, "label": acc[i]["label"], "who": r["dests"][i]["who"], "at": next_time(r["dests"][i]["times"], acc[i]["tz"], t)} for x in langs for i in r["langs"][x]["to"] if i in open_]})
        return {"from": start, "to": now, "looked": len(ticks), "stories": len(story), "made": out}

    # drafts ------------------------------------------------------------------------------------------------------------------------------------
    def _draft(self, c, ws: str, expect: str | None = None) -> dict:
        r = c.execute("SELECT * FROM workflow WHERE workspace_id=? AND state='draft'", (ws,)).fetchone()
        if expect is not None and (r["sha256"] if r else "") != expect:
            raise Conflict("The draft was changed in another window. It is loaded again now; nothing was lost.", "stale")
        if r is None:
            raise NotFound("There is no draft.")
        return dict(r)

    def _put(self, c, ws: str, by: str, g: dict, base: str) -> None:
        now = self.core.clock.now()
        c.execute("DELETE FROM workflow WHERE workspace_id=? AND state='draft'", (ws,))
        ins(c, "workflow", id=new_id("wf"), workspace_id=ws, name=MAIN, version=0, graph=g, sha256=digest_of(g), state="draft", note="", created_by=by, created_at=now, base=base)
        events.emit(c, now, ws, "workflow", "draft", {})

    def save(self, ws: str, by: str, graph: dict, expect: str) -> dict:
        """Keep a draft, also an unfinished one: the page says what is still missing. A loop or a way around a check is refused
        the moment it is drawn. Nothing that is in force changes."""
        r, bad = parse(graph, self.names(self.core.store.c, ws))
        for p in bad:
            if p["code"] in NEVER:
                raise Invalid(p["text"], p["code"], at=p["at"])
        with self.core.store.tx() as c:
            begin(c, self.core.clock.now(), ws)
            have = c.execute("SELECT base FROM workflow WHERE workspace_id=? AND state='draft'", (ws,)).fetchone()
            if have or expect:
                self._draft(c, ws, expect)
            now = _active(c, ws)
            if digest_of(graph) == now["sha256"] or (r is not None and r == read(c, ws)):
                c.execute("DELETE FROM workflow WHERE workspace_id=? AND state='draft'", (ws,))  # changed back by hand: nothing is left to decide
                events.emit(c, self.core.clock.now(), ws, "workflow", "draft", {})
            else:
                self._put(c, ws, by, draw(r) if r else graph, have["base"] if have else now["sha256"])
        return self.view(ws)["draft"]

    def discard(self, ws: str, by: str, expect: str) -> None:
        with self.core.store.tx() as c:
            self._draft(c, ws, expect)
            c.execute("DELETE FROM workflow WHERE workspace_id=? AND state='draft'", (ws,))
            events.emit(c, self.core.clock.now(), ws, "workflow", "draft", {})

    def renew(self, ws: str, by: str, expect: str) -> dict:
        """Something else came into force meanwhile. The changes of the draft are put on top of it."""
        with self.core.store.tx() as c:
            d = self._draft(c, ws, expect)
            mine, bad = parse(json.loads(d["graph"]), self.names(c, ws))
            old = c.execute("SELECT graph FROM workflow WHERE workspace_id=? AND sha256=? AND state<>'draft' ORDER BY version DESC LIMIT 1", (ws, d["base"])).fetchone()
            if bad or old is None:
                raise Conflict("Repair the draft first: " + bad[0]["text"] if bad else "Start again from what is in force.", "repair")
            a, b, f = facts(parse(json.loads(old["graph"]))[0]), facts(mine), facts(read(c, ws))
            for k in {*a, *b}:
                if a.get(k) != b.get(k):
                    f.pop(k, None) if k not in b else f.update({k: b[k]})
            self._put(c, ws, by, unfold(f), _active(c, ws)["sha256"])
        return self.view(ws)["draft"]

    def take(self, ws: str, by: str, version: int) -> dict:
        """An earlier version as a draft. Destinations that came later stay as they are."""
        with self.core.store.tx() as c:
            if c.execute("SELECT 1 FROM workflow WHERE workspace_id=? AND state='draft'", (ws,)).fetchone():
                raise Conflict("There is a draft already. Put it in force or throw it away first.", "draft")
            self._put(c, ws, by, unfold(self._like(c, ws, version)), _active(c, ws)["sha256"])
        return self.view(ws)["draft"]

    def _like(self, c, ws: str, version: int) -> dict:
        """The facts of an earlier version, for the destinations that exist now."""
        r = c.execute("SELECT graph FROM workflow WHERE workspace_id=? AND version=? AND state<>'draft'", (ws, version)).fetchone()
        if r is None:
            raise NotFound("There is no such version.")
        old = parse(json.loads(r["graph"]))[0]
        f, now, here = facts(old), facts(read(c, ws)), set(self.names(c, ws))
        dest = lambda k: {x for x, before in zip(k.split("/")[1:], k.split("/")) if before in ("dest", "to", "after")}
        f = {k: v for k, v in f.items() if dest(k) <= here}
        new = here - set(old["dests"])
        return f | {k: v for k, v in now.items() if dest(k) & new and (not k.startswith("lang/") or "/".join(k.split("/")[:2]) in f)}

    # into force ------------------------------------------------------------------------------------------------------------------------------------
    def activate(self, token: str, ws: str, expect: str, only: list[str] | None = None, note: str = "") -> dict:
        by = self.core.auth.require(token, ws, "workflow.activate")["principal_id"]
        with self.core.store.tx() as c:
            d = self._draft(c, ws, expect)
            if d["base"] != _active(c, ws)["sha256"]:
                raise Conflict("Something else came into force since this draft was started. Bring the draft up to date and look at the changes again.", "base")
            new, bad = parse(json.loads(d["graph"]), self.names(c, ws))
            if bad:
                raise Invalid(bad[0]["text"], bad[0]["code"])
            whole = True
            if only is not None:
                f, b = facts(read(c, ws)), facts(new)
                diff = {k for k in {*f, *b} if f.get(k) != b.get(k)}
                if not only or not set(only) <= diff:
                    raise Invalid("Choose from the listed changes.", "choice")
                whole = set(only) == diff
                for k in only:
                    f.pop(k, None) if k not in b else f.update({k: b[k]})
                new, bad = parse(unfold(f), self.names(c, ws))
                if bad:
                    raise Invalid(f"These changes do not work without the others. {bad[0]['text']}", bad[0]["code"])
            out = self._force(c, ws, new, by, note)
            if whole:
                c.execute("DELETE FROM workflow WHERE workspace_id=? AND state='draft'", (ws,))
            else:
                c.execute("UPDATE workflow SET base=? WHERE workspace_id=? AND state='draft'", (_active(c, ws)["sha256"], ws))
        return out

    def undo(self, token: str, ws: str) -> dict:
        """Back to what was in force before the last change. A second time brings the change back."""
        by = self.core.auth.require(token, ws, "workflow.activate")["principal_id"]
        with self.core.store.tx() as c:
            r = c.execute("SELECT version FROM workflow WHERE workspace_id=? AND state='retired' ORDER BY version DESC LIMIT 1", (ws,)).fetchone()
            if r is None:
                raise Conflict("There is no earlier version.", "first")
            new, bad = parse(unfold(self._like(c, ws, r["version"])), self.names(c, ws))
            if bad:
                raise Invalid(bad[0]["text"], bad[0]["code"])
            if new == read(c, ws):
                raise Conflict("The last change was a new destination. It is taken away on the Destinations page.", "nothing")
            return self._force(c, ws, new, by, f"Back to version {r['version']}")

    def _force(self, c, ws: str, new: dict, by: str, note: str) -> dict:
        bad, now, had = self.problems(c, ws, new), self.core.clock.now(), makes(c, ws)
        if bad:
            raise Invalid(bad[0]["text"], bad[0]["code"])
        diff = self.differences(c, ws, read(c, ws), new)
        if not diff:
            raise Conflict("This is in force already.", "same")
        write(self.core, c, ws, new, by)
        n = _keep(c, now, ws, draw(new), by, note)
        t = self._touched(c, ws, new)
        for e in t["wait"]:
            c.execute("UPDATE edition SET state='held',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (ASIDE, now, e["id"]))
            for j in c.execute("SELECT id FROM job WHERE workspace_id=? AND kind='edition.render' AND state IN('queued','held') AND json_extract(payload,'$.edition_id')=?", (ws, e["id"])).fetchall():
                self.core.jobs.cancel(c, ws, j[0], ASIDE)
            events.emit(c, now, ws, "editions", e["id"], {"state": "held", "lang": e["lang"]})
        for e in t["back"]:
            c.execute("UPDATE edition SET state='queued',hold_reason=NULL,version=version+1,updated_at=? WHERE id=?", (now, e["id"]))
            self.core.jobs.enqueue(c, ws, "edition.render", f"render:{e['id']}:{n}", {"edition_id": e["id"]})
            events.emit(c, now, ws, "editions", e["id"], {"state": "queued", "lang": e["lang"]})
        for o in t["posts_wait"]:
            ops.move(self.core, c, o["id"], "held", {"why": ASIDE_OP, "by": by}, hold_reason=ASIDE_OP)
        for o in t["posts_back"]:
            ops.enqueue(self.core, c, ops.move(self.core, c, o["id"], "planned", {"why": "The workflow sends this here again.", "by": by}))
        self.core.jobs.enqueue(c, ws, "story.refresh", f"flow:{ws}:{n}", {}, priority=30)
        if makes(c, ws) and not had:
            self.core.jobs.enqueue(c, ws, "goes.backfill", f"backfill:{ws}:{n}", {}, priority=30)
        audit.append(c, now, ws, by, "workflow.activated", f"{MAIN}/{n}", {"version": n, "note": note[:200], "changes": [x["text"] for x in diff][:60], "aside": len(t["wait"]) + len(t["posts_wait"]), "back": len(t["back"]) + len(t["posts_back"])})
        events.emit(c, now, ws, "workflow", MAIN, {"version": n})
        return {"version": n, "changes": len(diff)}

    # for the page --------------------------------------------------------------------------------------------------------------------------------------
    def view(self, ws: str) -> dict:
        c = self.core.store.c
        now, a, n = read(c, ws), _active(c, ws), self.names(c, ws)
        g = draw(now)
        d = c.execute("SELECT * FROM workflow WHERE workspace_id=? AND state='draft'", (ws,)).fetchone()
        out = {"now": {"version": a["version"] if a else 0, "sha": digest_of(g), "graph": g, "by": a["created_by"] if a else "system", "at": a["activated_at"] if a else 0, "note": a["note"] if a else ""}, "draft": None,
               "versions": [{"version": r["version"], "state": r["state"], "by": r["created_by"], "at": r["activated_at"], "note": r["note"]} for r in c.execute("SELECT * FROM workflow WHERE workspace_id=? AND state<>'draft' ORDER BY version DESC LIMIT 60", (ws,))]}
        if d is not None:
            r, bad = parse(json.loads(d["graph"]), n)
            bad = bad or self.problems(c, ws, r)
            out["draft"] = {"sha": d["sha256"], "graph": json.loads(d["graph"]), "by": d["created_by"], "at": d["created_at"], "stale": a is not None and d["base"] != a["sha256"], "problems": bad,
                            "differences": self.differences(c, ws, now, r) if r else [], "effects": self.effects(c, ws, now, r) if r and not bad else None}
        return out


def readers(c, ws: str, lang: str) -> int:
    """How many films in a row people who read this language have passed, counted from the latest."""
    n = 0
    for r in c.execute("SELECT r.verdict,m.langs FROM review r JOIN membership m ON m.principal_id=r.reviewer AND m.workspace_id=r.workspace_id WHERE r.workspace_id=? AND r.lang=? AND r.reviewer_kind='human' ORDER BY r.at DESC LIMIT ?", (ws, lang, READERS)):
        if r["verdict"] != "pass":
            break
        n += lang in json.loads(r["langs"])
    return n


def _of(r: dict, i: str) -> dict:
    return {**r["dests"].get(i, {}), "langs": sorted((k for k, v in r["langs"].items() if i in v["to"]), key=list(NAMES).index)}


def _strings(x) -> list[str]:
    return [x] if isinstance(x, str) else [s for v in (x.values() if isinstance(x, dict) else x) for s in _strings(v)] if isinstance(x, (dict, list, tuple)) else []


def _rank(k: str) -> tuple:
    """The order people read changes in: limits, languages, destinations, stories, and last where the languages go."""
    p = k.split("/")
    return 0 if len(p) == 1 else 4 if p[2:3] == ["to"] else {"lang": 1, "dest": 2, "kind": 3}[p[0]], p


def _hours(h: int) -> str:
    return f"{h // 24} days" if h >= 48 and h % 24 == 0 else f"{h} hours"


def _say(k: str, a, b, names: dict, voice: dict) -> tuple[str, bool]:
    """One change in one sentence, and whether more can go out because of it."""
    p = k.split("/")
    if k == "stories_per_day":
        return f"Stories a day: {a} → {b}", b > a
    if k == "hours":
        say = lambda h: "all day" if h == ["00:00", "24:00"] else f"{h[0]} to {h[1]}"
        return f"Hours of production: {say(a)} → {say(b)}", False
    if p[0] == "kind":
        kind = KINDS.get(p[1], p[1])
        if len(p) == 2:
            return (f"{kind}: made from now on, at least {_hours(b)} apart" if a is None else f"{kind}: no longer made" if b is None else f"{kind}: {_hours(a)} → {_hours(b)} apart"), False
        la = NAMES.get(p[3], p[3])
        if p[2] == "in":
            return f"{kind}: {'made in' if b else 'no longer made in'} {la}", False
        parts = lambda t: _and(sorted({"title": "the title", "cover": "the cover", "about": "the description", "beats": "the spoken text"}[x] for x in t))
        return f"{kind} in {la}: {'the standard texts again' if not b else 'your own words for ' + parts(b)}", False
    if p[0] == "lang":
        la = NAMES.get(p[1], p[1])
        if len(p) == 4:
            return f"{la} {'goes' if b else 'no longer goes'} to “{names.get(p[3], p[3])}”", bool(b)
        v = lambda x: voice.get(x["voice"], x["voice"])
        if a is None:
            return f"{la} is made, with the voice “{v(b)}”", False
        if b is None:
            return f"{la} is no longer made", False
        w = [f"voice “{v(a)}” → “{v(b)}”"] if a["voice"] != b["voice"] else []
        w += [("a reader watches every film → not every film" if a["every"] else "a reader watches every film again")] if a["every"] != b["every"] else []
        return f"{la}: {_and(w)}", a["every"] and not b["every"]
    n = f"“{names.get(p[1], p[1])}”"
    if p[2] == "after":
        o = f"“{names.get(p[3], p[3])}”"
        return (f"{n} waits until a film is out at {o}" if b else f"{n} no longer waits for {o}"), not b
    if a is None or b is None:
        return n, b is not None and b != "nobody"
    if p[2] == "who":
        return f"{n}: {WHO_SAY[a]} → {WHO_SAY[b]}", list(WHO).index(b) > list(WHO).index(a)
    if p[2] == "visibility":
        return f"{n}: at most {a} → {b}", SEE.index(b) > SEE.index(a)
    if p[2] == "daily":
        return f"{n}: at most {a} → {b} posts a day", b > a
    if p[2] == "spacing_h":
        return f"{n}: {a:g} → {b:g} hours between posts", b < a
    if p[2] == "quiet":
        q = lambda x: _and([f"{s} to {e}" for s, e in x]) if x else "no quiet hours"
        return f"{n}: quiet hours {q(a)} → {q(b)}", len(b) < len(a)
    t = lambda x: "as soon as it may" if not x else "at " + _and(x)
    return f"{n}: posts go out {t(a)} → {t(b)}", False


__all__ = ["Flow", "read", "write", "draw", "parse", "facts", "record", "begin", "tend"]
