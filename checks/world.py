"""An isolated practice desk for checks: its own folder, its own clock, recorded data of 23 December 2026 and the practice platform.

Nothing here can reach a real account. The people in it are scripts, and every result says so."""
from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from attn import flow, install
from attn.core import Core
from attn.data import assets, records, sources
from attn.deliver import accounts, connect, desk, emulator
from attn.discover.hourly import event_time
from attn.kernel.clock import DAY, HOUR, Shifted

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures"
AFTERNOON = 1_798_032_600_000  # 2026-12-23T13:30Z
DAYS = ("2026-12-20", "2026-12-21", "2026-12-23")
PHRASE = "practice only: four random words"
SCORES = {k: 4 for k in desk.SCORES}
BACK = "http://127.0.0.1:8728/connect/youtube/callback"


def ms(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() * 1000)


def put(core, ws: str, src: str, ext: str, at: int, body: bytes):
    """Store one recorded answer the way the hourly job would."""
    with core.store.tx() as c:
        r = records.ingest(core, c, ws, sources.get(c, ws, src), ext, at, body)
        sources.mark(c, core.clock.now(), ws, src, True, "recorded data")
    return r


def bulletins(core, ws: str, three_day: str = "three_day.1230.txt") -> None:
    for name, f in {"alerts": "alerts.json", "three_day": three_day, "geomag": "geomag.txt", "flares": "flares.json"}.items():
        b = (FX / "noaa" / f).read_bytes()
        put(core, ws, "noaa_swpc", name, event_time(name, b), b)


def image(day: str, cache: Path) -> bytes:
    """One of the pinned NOAA images, downloaded once and compared with its recorded digest."""
    d = json.loads((FX / "goes" / "images.json").read_text())
    q = d["images"][day]
    f = cache / f"sun-{day}.fits"
    if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != q["sha256"]:
        cache.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(d["host"] + q["key"], timeout=60) as r:
            b = r.read(32 << 20)
        if hashlib.sha256(b).hexdigest() != q["sha256"]:
            raise RuntimeError(f"The Sun image of {day} differs from the recorded one.")
        f.write_bytes(b)
    return f.read_bytes()


def sun(core, ws: str, cache: Path | None) -> None:
    """Images and our own measurements. Without a cache folder only the measurements are real; the pictures are placeholders."""
    for day, m in zip(DAYS, json.loads((FX / "goes" / "measure.json").read_text())):
        at = ms(day) + 12 * HOUR
        put(core, ws, "noaa_goes", f"suvi195/{day}", at, image(day, cache) if cache else b"SIMPLE  = T " + day.encode())
        put(core, ws, "noaa_goes", f"suvi195/{day}#measure", at, json.dumps(m).encode())


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


LOCAL = urllib.request.build_opener(_Stay(), urllib.request.ProxyHandler({}))


def allow(url: str, answer: str = "allow") -> dict:
    """What a person does on the practice platform's permission page. Returns what the browser brings back."""
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
    with LOCAL.open(url) as r:
        if "practice platform" not in r.read().decode():
            raise RuntimeError("This is not the practice platform.")
    body = urllib.parse.urlencode({**{k: q[k] for k in ("redirect_uri", "state", "code_challenge", "scope", "client_id")}, "answer": answer}).encode()
    try:
        LOCAL.open(url.split("/o/oauth2")[0] + "/_test/consent", body)
    except urllib.error.HTTPError as e:
        if e.code == 302:
            return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(e.headers["Location"]).query).items()}
        raise
    raise RuntimeError("The practice platform did not send the browser back.")


def rule(core, ws: str, by: str, langs=None, voices: dict | None = None, **kw) -> None:
    """Rules straight into force, without the page: these languages, for every kind of story, to every destination that takes them."""
    with core.store.tx() as c:
        r, now = flow.read(c, ws), core.clock.now()
        if langs is not None:
            to = {x: sorted(a["id"] for a in accounts.listing(c, ws) if a["adapter"] == "export" or x in a["langs"]) for x in langs}
            r["langs"] = {x: {"voice": assets.HOUSE_VOICE, "every": True, **{k: v for k, v in r["langs"].get(x, {}).items() if k != "to"}, "to": to[x]} for x in langs}
            for k in r["kinds"].values():
                k["langs"] = sorted(langs)
        for x, v in (voices or {}).items():
            r["langs"][x]["voice"] = v
        flow.write(core, c, ws, r | kw, by)
        flow.record(c, now, ws, by, "Set by a script")


def films(core, ws: str) -> None:
    """A new workspace finds and shares, and makes no films by itself. Whoever checks the film maker switches it on first, before the workspace is set up."""
    with core.store.tx() as c:
        core.store.put_setting(c, ws, "flow", flow.settings(c, ws), 0, "system")


class World:
    def __init__(self, home: Path, *, at: int | None = AFTERNOON, clock=None, langs: tuple = ("en",), kdf_n: int = 2 ** 10) -> None:
        self.home = Path(home)
        self.clock = clock or Shifted(at)
        self.core = Core(self.home, self.clock, kdf_n=kdf_n)
        self.ws, self.owner = self.core.auth.setup_owner("Practice desk", "America/New_York", "Practice owner (script)", "owner", PHRASE, practice=True)
        films(self.core, self.ws)
        install.workspace(self.core, self.ws)
        self.token = self.core.auth.login("owner", PHRASE, "check")["token"]
        with self.core.store.tx() as c:
            c.execute("UPDATE membership SET langs=? WHERE workspace_id=? AND principal_id=?", (json.dumps(list(langs)), self.ws, self.owner))
        rule(self.core, self.ws, self.owner, langs)
        self.langs, self.url, self.yt, self.srv = langs, None, None, None

    def channel(self, label: str = "Practice YouTube", **kw) -> str:
        if self.srv is None:
            self.url, self.yt, self.srv = emulator.start(self.home / "practice-youtube", now=lambda: self.clock.now() / 1000)
        d = dict(platform="youtube", label=label, environment="test", adapter="youtube", endpoint=self.url, langs=list(self.langs), visibility_max="public", spacing_ms=0, daily_cap=50)
        with self.core.store.tx() as c:
            aid = accounts.create(c, self.clock.now(), self.ws, self.owner, **{**d, **kw})
        back = allow(connect.begin(self.core, self.ws, aid, "practice-client", "practice-secret", BACK, self.owner))
        connect.finish(self.core, back["state"], back["code"])
        return aid

    def grant(self, action: str, account: str, principal: str | None = None, **kw) -> dict:
        now = self.clock.now()
        d = {**dict(environment="test", visibility=["private", "unlisted", "public"], languages=list(self.langs), limits={"per_day": 50, "total": 500}), **kw}
        return self.core.auth.issue_grant(self.token, PHRASE, self.ws, principal or self.owner, action, account, starts_at=now, expires_at=now + DAY, **d)

    def export_account(self) -> str:
        return self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", self.ws)

    def close(self) -> None:
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
        self.core.close()


def models() -> str | None:
    """Why the real media engine cannot run here, or None."""
    from attn.produce import studio
    if not Path(studio.python()).exists():
        return "The media engine is not installed on this computer."
    m = Path(os.environ.get("ATTN_MODELS") or ROOT / "models")
    return None if any(m.glob("sherpa-onnx-supertonic-3*")) and any(m.glob("sherpa-onnx-whisper-*")) else f"The voice and listening models are not in {m}."
