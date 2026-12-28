"""Make attn/change/sample.json from finished films: real texts and real caption times, invented names for records.

  python -m tools.make_sample var/benchmark/editions var/demo/attention.db
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from attn.change.host import captions
from attn.story.lang import MARKET

OUT = Path(__file__).resolve().parents[1] / "attn/change/sample.json"
NOW, HOUR = 1_798_032_600_000, 3_600_000
FACTS = {"storm": [("NOAA has a level 1 storm watch in force for 24 Dec (UTC)", "prediction", "supported"), ("The coronal hole was about 30 Earths wide on 2026-12-21", "derived", "supported"), ("Bright moonlight hides faint aurora", "observation", "supported")],
         "moon": [("The full Moon of 24 Dec 2026 is the closest of 2026: 356,729 km", "derived", "supported"), ("The size difference between full Moons is hard to notice; the brightness is easier", "observation", "supported")]}
TITLES = {"storm": "A hole in the Sun’s atmosphere, aimed at Earth", "moon": "The closest full Moon of 2026"}


def main(films: Path, desk: Path) -> int:
    c = sqlite3.connect(f"file:{desk}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    done = {(r["kind"], r["lang"]): r for r in c.execute("SELECT s.kind,e.* FROM edition e JOIN story s ON s.id=e.story_id ORDER BY e.revision")}
    eds, n = [], 0
    for kind in ("storm", "moon"):
        for lang in ("en", "ko", "vi", "ja", "hi"):
            d = films / f"{kind}.{lang}"
            if not (d / "subtitles.srt").exists():
                continue
            n += 1
            q, e = json.loads((d / "quality.json").read_text()), done[kind, lang]
            meta, sc = json.loads(e["meta"]), json.loads(e["script"])
            cap = captions((d / "subtitles.srt").read_text("utf-8"))
            eds.append({"id": f"ed_sample_{n}", "story": f"st_sample_{kind}", "title": meta["title"], "lang": lang, "market": MARKET.get(lang, "*"), "state": "approved" if (kind, lang) == ("storm", "en") else "review" if n % 4 else "held", "revision": 1 + (n % 3 == 0),
                        "duration_ms": round(q["container"]["duration"] * 1000), "updated_at": NOW - n * HOUR, "about": meta["description"].split("\n")[0], "captions": cap, "beats": [{"id": x["id"], "headline": x["headline"], "say": y.replace(" / ", " "), "as_written": x["say"]} for x, y in zip(sc["beats"], sc["read"])],
                        "problems": [] if n % 4 else ["A number was heard differently."]})
    stories = [{"id": f"st_sample_{k}", "title": TITLES[k], "kind": k, "state": "verified", "created_at": NOW - 20 * HOUR, "expires_at": NOW + 16 * HOUR, "editions": {e["lang"]: {"id": e["id"], "state": e["state"]} for e in eds if e["story"] == f"st_sample_{k}"},
                "facts": [{"text": t, "kind": a, "status": b} for t, a, b in FACTS[k]]} for k in ("storm", "moon")]
    one = next(e for e in eds if e["state"] == "approved")
    ops = [{"id": "op_sample_1", "edition": one["id"], "story": one["story"], "lang": "en", "to": "Practice channel", "environment": "test", "state": "public", "visibility": "public", "publish_at": NOW - 3 * HOUR, "confirmed_at": NOW - 3 * HOUR + 90_000},
           {"id": "op_sample_2", "edition": eds[1]["id"], "story": eds[1]["story"], "lang": eds[1]["lang"], "to": "Practice channel", "environment": "test", "state": "held", "visibility": "public", "publish_at": NOW + 2 * HOUR, "confirmed_at": None}]
    data = {"about": "Sample data. Texts and caption times come from films this app made on 23 December 2026; record names, states and costs are invented.", "now": NOW, "editions": eds, "stories": stories, "deliveries": ops, "costs": {"currency": "USD", "editions": {e["id"]: {"estimate": 7000 + 150 * i, "actual": 0} for i, e in enumerate(eds)}}}
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(eds)} editions, {sum(len(e['captions']) for e in eds)} captions -> {OUT}")
    return 0 if len(eds) >= 8 else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2])))
