"""Twenty-five editions, five kinds of story in five languages, made with the real voice, the real pictures and the real inspection.

    python -m checks.benchmark var/benchmark [--kinds storm,moon] [--langs en,ko]

It answers four questions about this computer: how long until a preview is ready, how many editions are usable without a repair,
how long a post takes after the decision, and what one usable edition costs with the failed ones included. The decision itself is made
by a script here, so the time a person takes is reported as not measured."""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import shutil
import sys
import time
from pathlib import Path

from attn import work
from attn.deliver import desk, ops
from attn.produce import studio
from attn.story import stories
from .world import World, SCORES, models, rule, sun, bulletins

RATE = 0.17  # US dollars an hour for a rented computer of this size (4 virtual processors); an assumption, stated in the result
TARGET = {"usable_min": 20, "duration_s": [30, 60], "preview_p95_s": 600}  # fixed before the run


def hardware() -> dict:
    cpu = next((x.split(":")[1].strip() for x in open("/proc/cpuinfo") if x.startswith("model name")), platform.processor()) if sys.platform == "linux" else platform.processor()
    mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") if hasattr(os, "sysconf") else 0
    return {"cpu": cpu, "cores": os.cpu_count(), "memory_gb": round(mem / 2 ** 30, 1), "gpu": "not used", "system": platform.platform(), "python": platform.python_version()}


def rank(xs: list[float], q: float) -> float:
    """The nearest-rank percentile: always a value that was really measured."""
    xs = sorted(xs)
    return xs[max(0, -(-int(q * 1000) * len(xs) // 1000) - 1)] if xs else float("nan")


def summary(rows: list[dict], wall_s: float) -> dict:
    ok = [r for r in rows if r["usable"]]
    pre, dly = [r["preview_s"] for r in rows if r["preview_s"] is not None], [r["delivery_s"] for r in rows if r["delivery_s"] is not None]
    cost = wall_s / 3600 * RATE
    return {"made": len(rows), "usable": len(ok), "outside_30_60_s": [r["name"] for r in rows if r["duration_s"] and not 30 <= r["duration_s"] <= 60],
            "preview_s": {"median": rank(pre, 0.5), "p95": rank(pre, 0.95), "worst": max(pre, default=None), "counted_from": "the moment the verified story was handed to production; five languages wait in one line"},
            "own_work_s": {"median": rank([r["render_s"] + r["inspect_s"] for r in rows if r["render_s"]], 0.5), "p95": rank([r["render_s"] + r["inspect_s"] for r in rows if r["render_s"]], 0.95)},
            "delivery_s": {"median": rank(dly, 0.5), "p95": rank(dly, 0.95), "against": "the practice platform on this computer; a real platform adds its own processing time"},
            "approval_wait_s": "not measured: no person took part",
            "cost": {"charges_from_others": 0, "machine_hours": round(wall_s / 3600, 3), "estimated_usd_per_usable_edition": round(cost / len(ok), 4) if ok else None, "assumed_usd_per_machine_hour": RATE, "includes_failed": True},
            "targets": TARGET, "meets": {"usable": len(ok) >= TARGET["usable_min"], "preview_p95": rank(pre, 0.95) < TARGET["preview_p95_s"]}}


def run(out: Path, kinds: list[str], langs: list[str]) -> dict:
    if why := models():
        raise SystemExit(why)
    out.mkdir(parents=True, exist_ok=True)
    home = out / "home"
    shutil.rmtree(home, ignore_errors=True)
    os.environ.setdefault("ATTN_MEDIA_CACHE", str(out / "cache"))
    cache = Path(os.environ["ATTN_MEDIA_CACHE"])
    shutil.rmtree(cache / "speech", ignore_errors=True)  # speech is made again, so its time counts
    w = World(home, langs=tuple(langs))
    core, rows, t0 = w.core, [], time.monotonic()
    bulletins(core, w.ws)
    sun(core, w.ws, cache.parent / "images" if (cache.parent / "images").exists() else out / "images")
    ch = w.channel()
    w.grant("publish", ch)
    rule(core, w.ws, w.owner, stories_per_day=len(kinds))
    head = {"schema": "attn.benchmark.v1", "engine": studio.engine(), "hardware": hardware(), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "facts": "real measurements and bulletins of 2026-12-23"}
    for kind in kinds:
        stories.refresh_kind(core, w.ws, kind)
        stories.produce(core, w.ws)
        t_story, load = time.monotonic(), os.getloadavg()[0]
        while True:
            cpu0 = resource.getrusage(resource.RUSAGE_CHILDREN)
            if work.one(core, "bench", ["edition.render"]) is None:
                break
            t1, cpu1 = time.monotonic(), resource.getrusage(resource.RUSAGE_CHILDREN)
            e = core.store.one("SELECT * FROM edition ORDER BY updated_at DESC, rowid DESC LIMIT 1")
            q, f, secs = json.loads(e["qc"] or "{}"), json.loads(e["files"] or "{}"), json.loads(e["qc"] or "{}").get("seconds", {})
            row = {"name": f"{kind}.{e['lang']}", "state": e["state"], "usable": e["state"] == "review", "why": e["hold_reason"], "findings": [(x["code"], x["level"]) for x in q.get("findings", [])],
                   "preview_s": round(t1 - t_story, 1) if e["state"] == "review" else None, "render_s": secs.get("render"), "inspect_s": secs.get("inspect"), "duration_s": round((e["duration_ms"] or 0) / 1000, 2),
                   "heard": [h.get("distance") for h in q.get("heard", [])], "sound": q.get("sound"), "cpu_s": round(cpu1.ru_utime + cpu1.ru_stime - cpu0.ru_utime - cpu0.ru_stime, 1), "peak_mb": round(cpu1.ru_maxrss / 1024),
                   "load_before": round(load, 2), "digest": e["digest"], "title": json.loads(e["meta"] or "{}").get("title"), "delivery_s": None}
            if f:
                d = out / "editions" / row["name"]
                d.mkdir(parents=True, exist_ok=True)
                for k, n in {"video": "video.mp4", "cover": "cover.jpg", "subtitles": "subtitles.srt", "qc": "quality.json"}.items():
                    shutil.copyfile(studio.blob(core, f[k]["sha256"]), d / n)
            if row["usable"]:
                with core.store.tx() as c:
                    desk.review(core, c, w.ws, e["id"], e["digest"], w.owner, "pass", SCORES, "Scripted decision for the benchmark; no person judged this.")
                    e = core.store.one("SELECT * FROM edition WHERE id=?", e["id"])
                t2 = time.monotonic()
                with core.store.tx() as c:
                    o = desk.approve(core, c, w.ws, e["id"], e["digest"], ch, "private", w.owner)
                for _ in range(400):
                    if work.one(core, "bench", ["op.dispatch"]) is None:
                        if ops.get(core.store.c, o["id"])["state"] in ("private", "held", "failed", "unknown"):
                            break
                        time.sleep(0.25)
                row["delivery_s"], row["delivery_state"] = round(time.monotonic() - t2, 1), ops.get(core.store.c, o["id"])["state"]
            rows.append(row)
            print(row["name"], row["state"], row["preview_s"], row["render_s"], row["inspect_s"], row["duration_s"], row["heard"], row["findings"], row.get("delivery_state"), flush=True)
            (out / "result.json").write_text(json.dumps({**head, "summary": summary(rows, time.monotonic() - t0), "rows": rows}, ensure_ascii=False, indent=1))
    w.close()
    return json.loads((out / "result.json").read_text())


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("out", type=Path)
    a.add_argument("--kinds", default="storm,moon,sunrise,quiet_sun,new_year")
    a.add_argument("--langs", default="en,ko,vi,ja,hi")
    a = a.parse_args()
    r = run(a.out.resolve(), a.kinds.split(","), a.langs.split(","))
    print(json.dumps(r["summary"], indent=1))
