"""A practice desk you can open in the browser: recorded data of 23 December 2026, a practice platform, scripted people, nothing real.

    python -m checks.demo var/demo [--films var/benchmark/editions] [--port 8728]

With --films the finished videos of an earlier run are shown instead of making them again, so the desk is ready in seconds.
Every start continues the same practice afternoon in the same folder."""
from __future__ import annotations

import argparse
import json
import shutil
import threading
import time
from pathlib import Path
from unittest import mock

from attn import work
from attn.core import Core
from attn.data import fetch
from attn.deliver import desk, emulator
from attn.discover import hourly, noaa
from attn.kernel.clock import HOUR, Shifted
from attn.produce import studio
from attn.server.http import App
from attn.story import stories
from attn.story.text import T as TEXTS
from tests.media_stub import Stub
from .world import AFTERNOON, FX, PHRASE, SCORES, World, bulletins, sun


class Recorded:
    """NOAA's bulletins of that day from the repository, and the public news archive for the same hours."""

    def __init__(self) -> None:
        self.net, self.known = fetch.Fetcher(), {}
        for name, f in {"alerts": "alerts.json", "three_day": "three_day.1230.txt", "geomag": "geomag.txt", "flares": "flares.json"}.items():
            self.known[noaa.BASE + noaa.FILES[name]] = (FX / "noaa" / f).read_bytes()

    def get(self, url, hosts, source, cap=None, headers=None):
        return self.known.get(url) if "noaa" in url else self.net.get(url, hosts, source, cap, headers)


class Films(Stub):
    """Hands out finished films of an earlier real run. The quality report belongs to that film."""

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder

    def __call__(self, args, cwd, limit_s, alive=lambda: True):
        r = super().__call__(args, cwd, limit_s, alive)
        if args[0] == "measure":
            return r
        plan = json.loads(Path(args[1]).read_text("utf-8"))
        parts = {b["id"] for b in plan["beats"]}
        kind = max(TEXTS, key=lambda k: len(parts & set(TEXTS[k][plan["lang"]])))
        src = self.folder / f"{kind}.{plan['lang']}"
        if args[0] == "render" and (src / "video.mp4").exists():
            for n in ("video.mp4", "cover.jpg", "subtitles.srt"):
                shutil.copyfile(src / n, Path(args[2]) / n)
        return r


def build(home: Path) -> None:
    w = World(home, langs=("en", "ko", "vi", "ja", "hi"))
    core = w.core
    bulletins(core, w.ws)
    sun(core, w.ws, None)
    for back in (2, 1, 0):
        print(json.dumps({"hour": hourly.run(core, Recorded(), w.ws, AFTERNOON // HOUR * HOUR - back * HOUR)["state"]}), flush=True)
    ch = w.channel(spacing_ms=2 * HOUR, daily_cap=6)
    w.grant("publish", ch)
    for kind in ("storm", "moon"):
        stories.refresh_kind(core, w.ws, kind)
        stories.produce(core, w.ws)
    while work.one(core, "demo", ["edition.render"]):
        pass
    e = core.store.one("SELECT e.* FROM edition e JOIN story s ON s.id=e.story_id WHERE s.kind='storm' AND e.lang='en' AND e.state='review' ORDER BY revision DESC")
    if e:
        with core.store.tx() as c:
            desk.review(core, c, w.ws, e["id"], e["digest"], w.owner, "pass", SCORES, "scripted practice review")
            desk.approve(core, c, w.ws, e["id"], e["digest"], ch, "public", w.owner)
    (home / "practice.json").write_text(json.dumps({"url": w.url, "started": time.time(), "at": w.clock.now()}))
    w.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("--films", default="")
    p.add_argument("--port", type=int, default=8728)
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--still", action="store_true", help="do not run a worker")
    a = p.parse_args(argv)
    home = Path(a.folder).resolve()
    if a.fresh:
        shutil.rmtree(home, ignore_errors=True)
    if a.films:
        mock.patch.object(studio, "worker", Films(Path(a.films).resolve())).start()
    if not (home / "practice.json").exists():
        build(home)
    d = json.loads((home / "practice.json").read_text())
    core = Core(home, Shifted(d["at"] + int((time.time() - d["started"]) * 1000)), kdf_n=2 ** 10)
    port = int(d["url"].rsplit(":", 1)[1])
    emulator.start(home / "practice-youtube", port=port, now=lambda: core.clock.now() / 1000)
    app = App(core, a.port, a.port)
    t = threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    t.start()
    print(json.dumps({"open": f"http://127.0.0.1:{a.port}/", "sign_in": "owner", "passphrase": PHRASE, "note": "Practice only. Nothing here reaches a real account."}), flush=True)
    if a.still:
        t.join()
    kinds = [*work.LANES["media"], *work.LANES["delivery"], "data.purge", "story.refresh", "backup.make"]  # no fetching: this desk lives in a recorded afternoon
    work.loop(core, "all", [k for k in kinds if k in work.handlers()], chores=True)
    app.shutdown()
    app.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
