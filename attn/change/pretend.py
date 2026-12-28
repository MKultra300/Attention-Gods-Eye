"""Try your feature without the app:  python try.py

Runs every check of your feature.json against sample.json with the same rules as the app: only the permissions you declared, a
small store of your own, background work step by step. Change sample.json as you like, also its time (“now”), and run it again.
Nothing here is live: there is no account, no money and no network. The app repeats these checks in a closed box, with more of its own.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

PERMISSIONS = {
    "editions.read": "Read editions: title, texts, captions with their times, state",
    "stories.read": "Read stories and their checked facts",
    "deliveries.read": "Read what was sent where",
    "costs.read": "Read what editions cost",
    "store": "Keep its own notes and numbers",
    "jobs": "Work in the background",
    "edition.propose": "Suggest a text change, which a person accepts or declines"}
NEEDS = {"editions.read": "editions.read", "edition.read": "editions.read", "stories.read": "stories.read", "deliveries.read": "deliveries.read", "costs.read": "costs.read",
         "store.get": "store", "store.put": "store", "store.delete": "store", "store.keys": "store", "job.later": "jobs", "edition.propose": "edition.propose"}
MOST_KEYS, MOST_VALUE, MOST_STORE, MOST_WAITING, MOST_ROWS = 2000, 256 << 10, 8 << 20, 20, 500
MOST_STEPS = 100  # of background work on the sample


class Refused(Exception):
    """The app said no to a question."""


def size(v) -> int:
    return len(json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())


class Rules:
    """What the app and the sample have in common: who may ask what, and how much a feature may keep and queue. A step is kept
    whole or not at all, so changes are only collected here."""

    def __init__(self, allowed: list[str]) -> None:
        self.allowed, self.asked, self.puts, self.jobs, self.wishes = set(allowed), [], {}, [], []

    def __call__(self, name: str, args: dict):
        self.asked.append(name)
        need = NEEDS.get(name)
        if need is None:
            raise self.refuse(f"The app does not answer “{str(name)[:60]}”.")
        if need not in self.allowed:
            raise self.refuse(f"This feature has no permission for “{need}”.")
        for k in ("id", "story", "lang", "state", "edition", "prefix"):
            if k in args and args[k] is not None and (not isinstance(args[k], str) or len(args[k]) > 200):
                raise self.refuse(f"“{k}” is a short text.")
        if not isinstance(args.get("limit", 1), int):
            raise self.refuse("“limit” is a whole number.")
        try:
            return getattr(self, name.replace(".", "_"))(**args)
        except TypeError as e:
            raise self.refuse(f"“{name}” was asked in the wrong form ({e}).") from None

    refuse = Refused

    def store_get(self, key: str):
        self._key(key)
        return copy.deepcopy(self.puts[key]) if key in self.puts else self.read(key)

    def store_put(self, key: str, value) -> bool:
        self._key(key)
        if value is None:
            return self.store_delete(key)
        if size(value) > MOST_VALUE:
            raise self.refuse(f"One entry can keep at most {MOST_VALUE >> 10} KB.")
        have = {**self.sizes(), **{k: size(v) for k, v in self.puts.items() if v is not None}}
        for k in [k for k, v in self.puts.items() if v is None]:
            have.pop(k, None)
        have[key] = size(value)
        if len(have) > MOST_KEYS or sum(have.values()) > MOST_STORE:
            raise self.refuse(f"A feature can keep at most {MOST_KEYS} entries and {MOST_STORE >> 20} MB.")
        self.puts[key] = copy.deepcopy(value)
        return True

    def store_delete(self, key: str) -> bool:
        self._key(key)
        self.puts[key] = None
        return True

    def store_keys(self, prefix: str = "") -> list[str]:
        ks = {k for k in self.sizes() if self.puts.get(k, 0) is not None} | {k for k, v in self.puts.items() if v is not None}
        return sorted(k for k in ks if k.startswith(str(prefix)))

    def job_later(self, data, seconds: int = 0, name: str = "job") -> int:
        if not isinstance(seconds, (int, float)) or not 0 <= seconds <= 31 * 86400:
            raise self.refuse("Later means within the next 31 days.")
        if self.waiting() + len(self.jobs) >= MOST_WAITING:
            raise self.refuse(f"At most {MOST_WAITING} pieces of its work can be waiting.")
        self.jobs.append({"data": copy.deepcopy(data), "ms": round(seconds * 1000), "name": str(name)[:80]})
        return len(self.jobs)

    def edition_propose(self, edition: str, lines: dict, reason: str) -> dict:
        if not isinstance(lines, dict) or not lines or not isinstance(reason, str) or not reason.strip() or size(lines) > 20_000:
            raise self.refuse("A suggestion needs changed texts and a reason.")
        self.edition_read(edition)
        self.wishes.append({"edition": edition, "lines": copy.deepcopy(lines), "reason": reason[:500]})
        return {"proposal": self.wish_id()}

    def _key(self, key) -> None:
        if not isinstance(key, str) or not 0 < len(key) <= 200:
            raise self.refuse("A key is a short text.")


class Sample(Rules):
    """The sample data behind the same questions."""

    def __init__(self, data: dict, allowed: list[str], store: dict | None = None) -> None:
        super().__init__(allowed)
        self.data, self.kept, self.queue = data, dict(store or {}), []

    def _rows(self, kind: str, limit: int, drop=(), **want) -> list[dict]:
        out = [{k: copy.deepcopy(v) for k, v in r.items() if k not in drop} for r in self.data.get(kind, []) if all(v is None or r.get(k) == v for k, v in want.items())]
        return out[:max(1, min(int(limit), MOST_ROWS))]

    def editions_read(self, story=None, lang=None, state=None, limit=200):
        return self._rows("editions", limit, ("captions", "beats", "problems", "about"), story=story, lang=lang, state=state)

    def edition_read(self, id):
        r = next((r for r in self.data.get("editions", []) if r["id"] == id), None)
        if r is None:
            raise self.refuse("No such edition.")
        return copy.deepcopy(r)

    def stories_read(self, state=None, limit=200):
        return self._rows("stories", limit, state=state)

    def deliveries_read(self, state=None, limit=200):
        return self._rows("deliveries", limit, state=state)

    def costs_read(self):
        return copy.deepcopy(self.data.get("costs", {"currency": "USD", "editions": {}}))

    def read(self, key):
        return copy.deepcopy(self.kept.get(key))

    def sizes(self):
        return {k: size(v) for k, v in self.kept.items()}

    def waiting(self):
        return len(self.queue)

    def wish_id(self):
        return f"pr_sample_{len(self.wishes)}"

    def commit(self) -> None:
        for k, v in self.puts.items():
            self.kept.pop(k, None) if v is None else self.kept.__setitem__(k, v)
        self.queue += self.jobs
        self.puts, self.jobs, self.wishes = {}, [], []

    def forget(self) -> None:
        self.puts, self.jobs, self.wishes = {}, [], []


def at(value, path: str):
    """`rows.0.speed` in the answer. Missing parts give None."""
    for p in path.split(".") if path else []:
        value = value[int(p)] if isinstance(value, list) and p.lstrip("-").isdigit() and -len(value) <= int(p) < len(value) else value.get(p) if isinstance(value, dict) else None
    return value


OPS = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, ">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, "len": lambda a, b: len(a) == b,
       "has": lambda a, b: b in a, "near": lambda a, b: abs(a - b[0]) <= b[1], "is": lambda a, b: {"text": str, "number": (int, float), "list": list, "object": dict, "yes/no": bool}[b] is not None and isinstance(a, {"text": str, "number": (int, float), "list": list, "object": dict, "yes/no": bool}[b])}


def judge(value, expect: list) -> list[str]:
    """What does not hold, in words. An empty list of expectations is itself a problem."""
    if not isinstance(expect, list) or not expect:
        return ["It expects nothing, so it checks nothing."]
    out = []
    for e in expect:
        try:
            path, op, want = e
            got = at(value, path)
            if not OPS[op](got, want):
                out.append(f"{path or 'the answer'} is {json.dumps(got, ensure_ascii=False)[:120]}, expected {op} {json.dumps(want, ensure_ascii=False)[:120]}")
        except (KeyError, TypeError, ValueError, AttributeError) as x:
            out.append(f"“{str(e)[:120]}” cannot be judged ({type(x).__name__}: {str(x)[:80]})")
    return out


class Host:
    """What the added code gets to talk to. Every question goes to the app, which decides by the owner's permission."""
    Refused = Refused

    def __init__(self, say, hear, now: int) -> None:
        self._say, self._hear, self._n, self.now = say, hear, 0, now

    def ask(self, name: str, /, **args):
        self._n += 1
        self._say({"ask": name, "args": args, "n": self._n})
        r = self._hear()
        if "refuse" in r:
            raise Refused(r["refuse"])
        return r["answer"]

    # shorter names for the usual questions
    def editions(self, **f): return self.ask("editions.read", **f)
    def edition(self, id): return self.ask("edition.read", id=id)
    def stories(self, **f): return self.ask("stories.read", **f)
    def deliveries(self, **f): return self.ask("deliveries.read", **f)
    def costs(self): return self.ask("costs.read")
    def get(self, key, default=None):
        v = self.ask("store.get", key=key)
        return default if v is None else v
    def put(self, key, value): return self.ask("store.put", key=key, value=value)
    def delete(self, key): return self.ask("store.delete", key=key)
    def keys(self, prefix=""): return self.ask("store.keys", prefix=prefix)
    def later(self, data, seconds=0, name="job"): return self.ask("job.later", data=data, seconds=seconds, name=name)
    def propose(self, edition, lines, reason): return self.ask("edition.propose", edition=edition, lines=lines, reason=reason)


def work(s: Sample, do) -> int:
    """Background work until nothing is left. Returns the number of steps."""
    n = 0
    while s.queue:
        d = s.queue.pop(0)["data"]
        while d is not None:
            n += 1
            if n > MOST_STEPS:
                raise RuntimeError(f"Its background work never ends (more than {MOST_STEPS} steps on the sample).")
            r = do(s, "job", {"data": d})
            d = r.get("next") if isinstance(r, dict) else None
    return n


def follow(check: dict, s: Sample, do) -> tuple[list[str], int]:
    """One check from start to end: what comes first, the question, the background work, and what is asked then."""
    steps = 0
    for b in check.get("first", []):
        do(s, "call", {"name": b["call"], "data": b.get("data", {})})
        steps += work(s, do)
    out = do(s, "call", {"name": check["call"], "data": check.get("data", {})})
    steps += work(s, do)
    if check.get("then"):
        out = do(s, "call", {"name": check["then"]["call"], "data": check["then"].get("data", {})})
    return judge(out, check.get("expect")), steps


def main(folder: Path) -> int:
    about, data = json.loads((folder / "feature.json").read_text("utf-8")), json.loads((folder / "sample.json").read_text("utf-8"))
    sys.path.insert(0, str(folder))
    space = {"__name__": "main", "__file__": str(folder / "main.py")}
    exec(compile((folder / "main.py").read_text("utf-8"), str(folder / "main.py"), "exec"), space)
    same = lambda v: json.loads(json.dumps(v, allow_nan=False))  # as it travels between the box and the app

    def do(s: Sample, fn: str, args: dict):
        last = {}

        def say(m):
            try:
                last["r"] = {"answer": same(s(m["ask"], same(m["args"])))}
            except Refused as e:
                last["r"] = {"refuse": str(e)}
        out = same(space[fn](Host(say, lambda: last["r"], data["now"]), **same(args)))
        s.commit()
        return out
    good, checks = 0, about.get("checks", [])
    for c in checks:
        try:
            bad, _ = follow(c, Sample(data, about.get("permissions", [])), do)
        except Exception as e:
            bad = [f"{type(e).__name__}: {e}"]
        good += not bad
        print(("ok    " if not bad else "WRONG ") + str(c.get("name", c.get("call"))) + "".join(f"\n        {b}" for b in bad))
    print(f"{good} of {len(checks)} checks passed." + ("" if checks else " Without checks nothing can be accepted."))
    return 0 if checks and good == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parent))
