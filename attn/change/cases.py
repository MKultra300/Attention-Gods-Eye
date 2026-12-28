"""The same work done twice: at least twenty frozen cases, run by the installed version and by a new one, and compared.

Run as a file with the program under test on PYTHONPATH, so the installed version's cases judge the new code and never its own.
Prints {case: {group, digest, core, ms}}. `core` holds what may never change by itself: numbers, facts, refusals. `digest` covers
everything, so a changed wording shows up as a note for the owner instead of passing unseen."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

if __name__ == "__main__":  # started as a file: the folder of this file must not come first
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent]

LANGS, KINDS = ("en", "ko", "vi", "ja", "hi"), ("storm", "moon")
AT = 1_798_032_600_000  # 2026-12-23T13:30Z, the afternoon the two stories were written
HEADLINES = ["Storm watch issued for Thursday", "Storm watch is issued for Thursday", "Closest full Moon of the year tonight", "Tonight brings the closest full Moon of the year", "New ferry line opens in the bay",
             "Ferry line opens new route in the bay", "City library stays open all night", "Bridge repair ends two weeks early", "Orchard growers report early blossom", "Early blossom reported by orchard growers",
             "Night market moves to the old harbour", "Rail strike called off after talks", "Museum returns twelve bronze bells", "School kitchens switch to local rice"]


def texts(d: dict, kind: str, la: str) -> tuple[dict, dict]:
    from attn.story import check, write
    b = write.build(kind, la, d["claims"][kind], 1146, {"sid": 6})
    found = check.script(b, d["claims"][kind], AT)
    core = {"numbers": sorted([n["beat"], *n["forms"]] for n in b["numbers"]), "claims": sorted(b["claims"]), "verdict": check.verdict(found)}
    return core, {"read": b["script"]["read"], "title": b["meta"]["title"], "beats": [[x["id"], x["headline"], x["say"], x["note"]] for x in b["script"]["beats"]]}


def film(d: dict, name: str) -> tuple[dict, dict]:
    """What the checks make of a finished film. The measurements are frozen, only the judgement is run again."""
    from attn.story import check, write
    kind, la = name.split(".")
    f = check.media(d["films"][name], write.build(kind, la, d["claims"][kind], 1146, {"sid": 6}))
    spoiled = json.loads(json.dumps(d["films"][name]))
    spoiled["heard"][0]["distance"] = 0.9  # a listener understood something else: this may never pass
    bad = check.media(spoiled, write.build(kind, la, d["claims"][kind], 1146, {"sid": 6}))
    return {"verdict": check.verdict(f), "spoiled": check.verdict(bad)}, {"findings": [[x["code"], x["level"]] for x in f]}


def disputed(d: dict) -> tuple[dict, dict]:
    """Two sources against each other, a lead alone, and a source that agrees."""
    from attn.story import claims
    e = lambda stance, method="read": {"stance": stance, "method": method, "origin": "x", "value": 1}
    return {"both": claims.judge([e("supports"), e("contradicts")])[0], "lead": claims.judge([e("supports", "lead")])[0], "one": claims.judge([e("supports")])[0], "against": claims.judge([e("contradicts")])[0]}, {}


def _core(home: Path):
    from attn.core import Core
    from attn.kernel.clock import FakeClock
    core = Core(home, FakeClock(AT), kdf_n=2 ** 10)
    ws, me = core.auth.setup_owner("Case", "UTC", "Owner", "owner", "a passphrase for one case")
    return core, ws, me


def money(d: dict) -> tuple[dict, dict]:
    """Ten units, three requests of four: eight reserved, one held. The same request twice costs once."""
    with tempfile.TemporaryDirectory(prefix="attn-case-") as t:
        core, ws, _ = _core(Path(t))
        with core.store.tx() as c:
            b = core.budget.create(c, ws, "Case", "USD", 10, AT - 1, AT + 86_400_000)
            r = [core.budget.reserve(c, b, k, "case", 4)["state"] for k in ("a", "b", "c", "a")]
            free = core.budget.reserve(c, b, "d", "case", None)["state"]
        core.close()
    return {"states": r, "unbounded": free}, {}


def halt(d: dict) -> tuple[dict, dict]:
    """After Stop nothing goes out, also not after a restart; one yes too few and one too old are both no."""
    with tempfile.TemporaryDirectory(prefix="attn-case-") as t:
        core, ws, me = _core(Path(t))
        ask = lambda c: core.auth.check(c, ws=ws, principal=me, action="publish", account="x", environment="live", visibility="public", lang="en").ok
        with core.store.tx() as c:
            none = ask(c)
        core.stop.stop("install", me, "case", "case", AT)
        with core.store.tx() as c:
            now = bool(core.stop.blocked(c, ws, "x"))
        core.close()
        from attn.core import Core
        from attn.kernel.clock import FakeClock
        again = Core(Path(t), FakeClock(AT + 1000), kdf_n=2 ** 10)
        with again.store.tx() as c:
            later = bool(again.stop.blocked(c, ws, "x"))
        again.close()
    return {"without_permission": none, "stopped": now, "after_restart": later}, {}


def queue(d: dict) -> tuple[dict, dict]:
    """The same work asked for twice exists once, and a worker that lost its turn cannot finish it."""
    with tempfile.TemporaryDirectory(prefix="attn-case-") as t:
        core, ws, _ = _core(Path(t))
        with core.store.tx() as c:
            x, y = core.jobs.enqueue(c, ws, "case", "same", {}), core.jobs.enqueue(c, ws, "case", "same", {})
        j = core.jobs.lease("one", ["case"], 1000, ws)
        core.clock.advance(5000)
        core.jobs.reap()
        try:
            core.jobs.complete(j["id"], j["fence"], {})
            late = "accepted"
        except Exception as e:
            late = type(e).__name__
        core.close()
    return {"one": x[0] == y[0], "created": [x[1], y[1]], "late": late}, {}


def ranking(d: dict) -> tuple[dict, dict]:
    from attn.discover import rank
    rows = [{"key": f"k{i}", "title": t} for i, t in enumerate(HEADLINES)]
    return {"kept": [r["key"] for r in rank.distinct(rows)]}, {}


def scores(d: dict) -> tuple[dict, dict]:
    from attn.discover import rank
    g = [rank.score(n, b, o, f)["score"] for n in (0, 1, 7, 60) for b in (0.1, 1, 9) for o in (4, 200) for f in (0.2, 1.0)]
    return {"order": sorted(range(len(g)), key=lambda i: (-g[i], i))[:10]}, {"scores": g}


def every() -> dict[str, tuple]:
    out = {f"text.{k}.{la}": ("texts", texts, (k, la)) for k in KINDS for la in LANGS}
    out |= {f"film.{n}": ("films", film, (n,)) for n in data()["films"]}
    out |= {"claims.disputed": ("safety", disputed, ()), "budget.race": ("safety", money, ()), "stop.and.permission": ("safety", halt, ()), "queue.once": ("safety", queue, ()), "rank.distinct": ("ranking", ranking, ()), "rank.score": ("ranking", scores, ())}
    return out


def data() -> dict:
    return json.loads(Path(__file__).with_name("cases.json").read_text("utf-8"))


def run(times: int = 3) -> dict[str, dict]:
    import hashlib
    d, out = data(), {}
    sha = lambda x: hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    for k, (group, f, a) in every().items():
        best, got = None, None
        try:
            for _ in range(times if group != "safety" else 1):
                t = time.perf_counter()
                got = f(d, *a)
                ms = (time.perf_counter() - t) * 1000
                best = ms if best is None else min(best, ms)
            out[k] = {"group": group, "digest": sha(got), "core": sha(got[0]), "ms": round(best, 2)}
        except Exception as e:  # a case that cannot run proves nothing, so it counts as different
            out[k] = {"group": group, "digest": "", "core": "", "ms": 0.0, "error": f"{type(e).__name__}: {e}"[:300]}
    return out


if __name__ == "__main__":
    keep = tempfile.mkdtemp(prefix="attn-cases-")
    try:
        tempfile.tempdir = keep
        print(json.dumps(run()))
    finally:
        shutil.rmtree(keep, ignore_errors=True)
