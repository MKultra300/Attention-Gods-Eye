"""The first working path, end to end: python -m checks.working_path [folder]

source → verified story → one language → real render → deliberate hold → correction → confirmed delivery to the practice platform,
plus a package to post by hand. Live YouTube delivery is not part of it: that needs the owner's own permission."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from attn import work
from attn.deliver import accounts, desk, dispatch, ops
from attn.kernel.clock import iso
from attn.kernel.errors import Invalid
from attn.produce import studio
from attn.story import stories

from . import world


class Steps(list):
    def __init__(self, clock) -> None:
        super().__init__()
        self.clock, self.t = clock, time.monotonic()

    def add(self, name: str, ok: bool, **detail) -> bool:
        s = round(time.monotonic() - self.t, 1)
        self.t = time.monotonic()
        self.append({"step": name, "ok": bool(ok), "seconds": s, "desk_time": iso(self.clock.now()), **detail})
        print(f"{'✓' if ok else '✗'} {name} ({s} s) " + json.dumps(detail, ensure_ascii=False, default=str)[:600], flush=True)
        return ok


def drain(w, *kinds) -> None:
    for _ in range(60):
        if work.one(w.core, "check", list(kinds)) is None:
            t = w.core.store.val(f"SELECT MIN(not_before) FROM job WHERE state='queued' AND kind IN({','.join('?' * len(kinds))})", *kinds)
            if t is None or t > w.clock.now() + 60_000:
                return
            time.sleep(max(0.05, (t - w.clock.now()) / 1000))


def run(out: Path, cache: Path | None = None) -> dict:
    why = world.models()
    if why:
        return {"result": "blocked", "why": why, "steps": []}
    tmp = Path(tempfile.mkdtemp(prefix="attn-path-"))
    w = world.World(tmp / "home")
    s, core, ws = Steps(w.clock), w.core, w.ws
    try:
        # 1. What NOAA published at 00:30 UTC contradicts itself: the table reaches storm level, the text says no storm.
        world.bulletins(core, ws, "three_day.0030.txt")
        world.sun(core, ws, cache or Path(tempfile.gettempdir()) / "attn-images")
        r = stories.refresh_kind(core, ws, "storm")
        st = core.store.one("SELECT * FROM story WHERE kind='storm'")
        s.add("The recorded 00:30 bulletin contradicts itself, so the story is held before anything is made", r["state"] == "held" and core.store.val("SELECT count(*) FROM edition") == 0, why=st["hold_reason"])
        # 2. The bulletin NOAA re-issued at 12:30 UTC agrees with itself again.
        world.bulletins(core, ws, "three_day.1230.txt")
        r = stories.refresh_kind(core, ws, "storm")
        n = core.store.val("SELECT count(*) FROM story_claim WHERE story_id=?", st["id"])
        s.add("NOAA's corrected 12:30 bulletin releases the story", r["state"] == "verified", claims=n, evidence=core.store.val("SELECT count(*) FROM evidence e JOIN story_claim x ON x.claim_id=e.claim_id WHERE x.story_id=?", st["id"]))
        # 3. Real narration, music, pictures and checks.
        with core.store.tx() as c:
            studio.create(core, c, ws, st["id"], "en", w.owner)
        drain(w, "edition.render")
        e = core.store.one("SELECT * FROM edition ORDER BY revision DESC LIMIT 1")
        q = json.loads(e["qc"])
        s.add("Real English video rendered and checked", e["state"] == "review" and q["verdict"] == "clean", title=json.loads(e["meta"]).get("title"), length_s=(e["duration_ms"] or 0) / 1000, render_s=q.get("seconds"), sound=q.get("sound"),
              findings=q.get("findings"), spoken_parts_heard_right=sum(1 for h in q.get("heard", []) if h.get("distance", 1) < 0.34), spoken_parts=len(q.get("heard", [])), hold=e["hold_reason"])
        # 4. A deliberate hold: the reviewer sends the finished video back.
        with core.store.tx() as c:
            desk.review(core, c, ws, e["id"], e["digest"], w.owner, "fail", {**world.SCORES, "promise": 2}, "The title sounds like a danger. Promise what the video gives: honest odds.")
        h = core.store.one("SELECT state,hold_reason FROM edition WHERE id=?", e["id"])
        s.add("The reviewer (a script here) sends it back; the edition is held", h["state"] == "held", why=h["hold_reason"])
        # 5. The correction keeps the approved picture and voice and gets a new seal.
        with core.store.tx() as c:
            studio.create(core, c, ws, st["id"], "en", w.owner, edits={"title": "Will you see the aurora {night}? The honest odds"}, reason="the title promised too much")
        drain(w, "edition.render")
        n = core.store.one("SELECT * FROM edition ORDER BY revision DESC LIMIT 1")
        s.add("Corrected edition made, with the same film and a new seal", n["state"] == "review" and n["digest"] != e["digest"] and json.loads(n["files"])["video"] == json.loads(e["files"])["video"], title=json.loads(n["meta"])["title"], revision=n["revision"])
        # 6. Without permission nothing leaves, even when approved.
        acc = w.channel()
        with core.store.tx() as c:
            desk.review(core, c, ws, n["id"], n["digest"], w.owner, "pass", world.SCORES)
            o = desk.approve(core, c, ws, n["id"], n["digest"], acc, "public", w.owner)
        drain(w, "op.dispatch")
        o = ops.get(core.store.c, o["id"])
        s.add("Approved but not authorized: delivery is held and nothing is sent", o["state"] == "held" and not w.yt.d["videos"] and not w.yt.d["sessions"], why=o["hold_reason"])
        # 7. With the owner's signed limit it goes out private first, is confirmed, then becomes public, and is confirmed again.
        w.grant("publish", acc)
        with core.store.tx() as c:
            dispatch.retry(core, c, ws, o["id"], w.owner)
        drain(w, "op.dispatch")
        o = ops.get(core.store.c, o["id"])
        v = list(w.yt.d["videos"].values())
        receipts = [json.loads(r["body"]) for r in core.store.all("SELECT body FROM receipt WHERE op_id=? ORDER BY rowid", o["id"])]
        s.add("Delivered to the practice YouTube and confirmed there", o["state"] == "public" and len(v) == 1 and v[0]["sha256"] == json.loads(n["files"])["video"]["sha256"], states=[x["to_state"] for x in ops.history(core.store.c, o["id"])], receipts=[x["kind"] for x in receipts], posts=len(v))
        # 8. A package to post by hand.
        with core.store.tx() as c:
            x = desk.approve(core, c, ws, n["id"], n["digest"], w.export_account(), "private", w.owner)
        drain(w, "op.dispatch")
        d = core.home / "exports" / x["id"]
        s.add("Ready-to-post package made; nothing was posted", ops.get(core.store.c, x["id"])["state"] == "private" and (d / "video.mp4").exists(), files=sorted(p.name for p in d.iterdir()))
        # 9. The live route stays closed here.
        try:
            with core.store.tx() as c:
                accounts.create(c, w.clock.now(), ws, w.owner, platform="youtube", label="Live", environment="live")
            s.add("A practice desk cannot connect a live channel", False)
        except Invalid as err:
            s.add("A practice desk cannot connect a live channel", True, why=err.message)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copytree(d, out / "package", dirs_exist_ok=True)
        (out / "receipts.json").write_text(json.dumps(receipts, ensure_ascii=False, indent=1))
        (out / "quality.json").write_text(json.dumps(q, ensure_ascii=False, indent=1))
        res = {"result": "pass" if all(x["ok"] for x in s) else "fail", "steps": list(s)}
    finally:
        w.close()
        shutil.rmtree(tmp, ignore_errors=True)
    res.update(schema="attn.working_path.v1", made_at=iso(int(time.time() * 1000)), data="recorded NOAA bulletins and images of 20–23 December 2026", people="scripts, not people: this does not count as a language review", platform="practice platform on this computer",
               live_delivery={"result": "blocked", "why": "No YouTube channel has been authorized by the owner.", "owner": "workspace owner", "next": "Connect a channel in Destinations, then sign a limit for one private trial post."})
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str))
    return res


if __name__ == "__main__":
    r = run(Path(sys.argv[1] if len(sys.argv) > 1 else "var/working-path"))
    print(r["result"].upper(), r.get("why", ""))
    raise SystemExit(0 if r["result"] == "pass" else 1)
