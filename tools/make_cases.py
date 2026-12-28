"""Freeze the inputs of the matched cases: `python -m tools.make_cases <database> <editions folder>` writes attn/change/cases.json.

Two real stories with their claims and the measurements of finished films. Nothing in it is a secret."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from attn.story import claims


def main(db: str, films: str) -> None:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    out = {"claims": {}, "films": {}}
    for s in c.execute("SELECT id,kind FROM story WHERE kind IN('storm','moon') ORDER BY kind"):
        out["claims"][s["kind"]] = {k: {x: v[x] for x in ("id", "key", "text", "kind", "value", "status", "resolution", "expires_at", "revision")} | {"id": f"{s['kind']}.{i}"} for i, (k, v) in enumerate(sorted(claims.of_story(c, s["id"]).items()))}
    for d in sorted(Path(films).iterdir()):
        out["films"][d.name] = json.loads((d / "quality.json").read_text("utf-8"))
    p = Path(__file__).resolve().parents[1] / "attn/change/cases.json"
    p.write_text(json.dumps(out, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", "utf-8")
    print(p, p.stat().st_size, {k: len(v) for k, v in out.items()})


if __name__ == "__main__":
    main(*sys.argv[1:3])
