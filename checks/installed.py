"""The whole life of an installation, on this very computer and through the front door: install, first start, a clip of today with its picture, speech parts, a clip from a film with
speech, a crash, a newer version, a broken one, the same by the button in the app, switching off, the icon, removing. Nothing is replaced by a stand-in and no outside account is touched.

    python3 checks/installed.py [--out report.json]

It changes the computer like a real installation, so it does nothing where the app is installed already. Any Python from 3.9 on can run it."""
from __future__ import annotations

import argparse
import http.server
import io
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from attn.brand import NAME, SLUG  # noqa: E402

URL, PHRASE = "http://127.0.0.1:8728", "installed check: four random words"
MAC, ME = platform.system() == "Darwin", Path.home()
ROOT = ME / "Library/Application Support" / SLUG if MAC else Path(os.environ.get("XDG_DATA_HOME") or ME / ".local/share") / SLUG
HOME = ME / ".attention"
CONFIG, DATA = Path(os.environ.get("XDG_CONFIG_HOME") or ME / ".config"), ROOT.parent
LEFT = [ROOT, ME / f"Library/LaunchAgents/{SLUG}.plist", ME / f"Applications/{NAME}.app"] if MAC else [ROOT, DATA / f"applications/{SLUG}.desktop", CONFIG / f"autostart/{SLUG}.desktop", CONFIG / f"systemd/user/{SLUG}.service"]
TALK = ("Why does nobody talk about this?", "I lost forty thousand dollars in a single afternoon.", "And the worst part is that I knew better.", "So here is the one rule that I wrote on the wall.",
        "I never trade before ten in the morning.", "Because the first hour belongs to people who are faster than me.", "Since that day I have not lost a single month.", "It is a boring rule, and it works.",
        "Try it for two weeks and tell me what happens.")
SPEAK = """import sys, wave
import numpy as np
from pathlib import Path
from attn.produce.speech import SR, Voice
v, gap = Voice(Path(sys.argv[1]), Path(sys.argv[2])), np.zeros(int(SR * 0.35), np.float32)
x = np.concatenate([y for line in sys.argv[4:] for y in (v.say(line, "en", 0, 1.0), gap)])
with wave.open(sys.argv[3], "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((x * 32000).clip(-32768, 32767).astype("<i2").tobytes())
"""


VOICE = """import sys
from pathlib import Path
from attn import parts
p = parts._list()["speak"]
parts.parts.get(p, Path(sys.argv[1]) / p["folder"])
"""


class Failed(Exception):
    pass


def chip() -> str:
    """The name of this processor. The part that listens reckons in another way on older ones."""
    r = run("sysctl", "-n", "machdep.cpu.brand_string") if sys.platform == "darwin" else run("grep", "-m1", "model name", "/proc/cpuinfo")
    return r.stdout.split(":")[-1].strip() or platform.machine()


def must(yes: object, why: str) -> None:
    if not yes:
        raise Failed(why)


def run(*a: object, limit: float = 900, **k) -> subprocess.CompletedProcess:
    return subprocess.run([str(x) for x in a], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=limit, **k)


def give(q: http.server.BaseHTTPRequestHandler, shelf: dict[str, bytes]) -> None:
    b = shelf.get(q.path)
    if b is None:
        return q.send_error(404)
    q.send_response(200)
    q.send_header("Content-Length", str(len(b)))
    q.end_headers()
    q.wfile.write(b)


def until(f, seconds: float, what: str, every: float = 0.5):
    end = time.monotonic() + seconds
    while True:
        r = f()
        if r:
            return r
        if time.monotonic() > end:
            raise Failed(f"Not within {seconds:.0f} seconds: {what}.")
        time.sleep(every)


class App:
    """The app as the browser sees it."""

    def __init__(self) -> None:
        self.o, self.cookie, self.csrf, self.ws = urllib.request.build_opener(urllib.request.ProxyHandler({})), "", "", ""

    def ask(self, method: str, path: str, body: object = None, raw: bytes | None = None):
        head = {"Origin": URL, "Content-Type": "application/octet-stream" if raw is not None else "application/json", "X-Attn-Token": self.csrf, "X-Device": "check", "Cookie": self.cookie}
        q = urllib.request.Request(URL + path, raw if raw is not None else None if body is None else json.dumps(body).encode(), head, method=method)
        try:
            with self.o.open(q, timeout=60) as r:
                b = r.read()
                if c := re.search(r"attn=[^;]+", r.headers.get("Set-Cookie") or ""):
                    self.cookie = c[0]
                return json.loads(b) if "json" in r.headers.get("Content-Type", "") else b
        except urllib.error.HTTPError as e:
            raise Failed(f"{method} {path}: {e.code} {e.read()[:300].decode(errors='replace')}") from None

    def version(self) -> str:
        try:
            return self.ask("GET", "/api/session")["version"]
        except (OSError, Failed, ValueError, KeyError):
            return ""

    def w(self, method: str, path: str, body: object = None, raw: bytes | None = None):
        return self.ask(method, f"/api/w/{self.ws}/{path}", body, raw)

    def state(self) -> dict:
        return self.w("GET", "state")


class Life:
    def __init__(self) -> None:
        self.app, self.steps, self.dir, self.v = App(), [], Path(tempfile.mkdtemp(prefix="attn-installed-")), (SOURCE / "VERSION").read_text().strip()
        self.film = self.clip = ""
        self.shelf: dict[str, bytes] = {}
        self.place = http.server.ThreadingHTTPServer(("127.0.0.1", 0), type("Shelf", (http.server.BaseHTTPRequestHandler,), {"do_GET": lambda q: give(q, self.shelf), "log_message": lambda *a: None}))
        threading.Thread(target=self.place.serve_forever, daemon=True).start()

    def step(self, f) -> bool:
        t, name = time.monotonic(), f.__doc__.strip()
        try:
            told, ok = f() or "", True
        except Exception as e:
            told, ok = f"{type(e).__name__}: {e}" if not isinstance(e, Failed) else str(e), False
            if not isinstance(e, Failed):
                traceback.print_exc()
        s = round(time.monotonic() - t, 1)
        self.steps.append({"step": name, "ok": ok, "seconds": s, "told": told})
        print(f"{'ok  ' if ok else 'FAIL'} {s:7.1f} s  {name}  {told}", flush=True)
        if os.environ.get("GITHUB_ACTIONS"):
            line = f"{s} s. {told}".replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::{'notice' if ok else 'error'} title={name.replace(',', ' ').replace(':', ' ')}::{line}", flush=True)
        return ok

    def installer(self, source: Path, *a: str) -> subprocess.CompletedProcess:
        return run("bash", source / "install.sh", *a, cwd=str(ME))

    def copy(self, version: str, broken: bool = False) -> Path:
        d = self.dir / version
        d.mkdir()
        for n in ("attn", "web", "assets", "docs", "checks", "tests", "gateway", "packaging", "tools"):
            shutil.copytree(SOURCE / n, d / n, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(SOURCE / "install.sh", d / "install.sh")
        (d / "VERSION").write_text(version + "\n")
        at, f = f"http://127.0.0.1:{self.place.server_address[1]}", d / "packaging/parts.json"  # this copy looks for newer ones here, not in the real place
        p = json.loads(f.read_text("utf-8"))
        p["source"] |= {"refs": ["work"], "version": at + "/VERSION", "news": at + "/NEWS.md", "archive": at + "/all.tar.gz"}
        f.write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")
        if broken:
            (d / "attn/__main__.py").write_text("raise SystemExit('broken on purpose')\n")
        return d

    def above(self, n: int) -> str:
        a, b, c = map(int, self.v.split("."))
        return f"{a}.{b}.{c + n}"

    def pid(self) -> int:
        return json.loads((HOME / "gateway/state.json").read_text())["pid"]

    def icon(self) -> str:
        """Press it the way a person does."""
        if MAC:
            r = run("/usr/bin/open", ME / f"Applications/{NAME}.app", limit=120)
        else:
            exec_ = re.search(r'^Exec="(.*)"$', (DATA / f"applications/{SLUG}.desktop").read_text(), re.M)[1]
            r = run(re.sub(r"\\(.)", r"\1", exec_.replace("\\\\", "\\").replace("%%", "%")), limit=120)
        must(r.returncode == 0, f"The icon answered {r.returncode}: {r.stdout[-400:]}")
        return r.stdout

    # the steps ------------------------------------------------------------------------------------------------------------------------------
    def install(self) -> str:
        """Install from nothing"""
        r = self.installer(SOURCE, "--no-browser")
        must(r.returncode == 0, r.stdout[-1500:])
        must(self.app.version() == self.v, f"The app says version {self.app.version()!r}, not {self.v}.")
        n = dock() if MAC else 1
        must(n == 1, f"The icon stands in the Dock {n} times.")
        size = sum(f.stat().st_size for f in ROOT.rglob("*") if f.is_file() and not f.is_symlink())
        return f"Version {self.v} runs. {size / 1e6:.0f} MB on the disk."

    def owner(self) -> str:
        """Name and password"""
        b = self.app.ask("POST", "/api/setup", {"name": "Mai", "phrase": PHRASE})
        self.app.csrf, self.app.ws = b["csrf"], b["workspace"]
        s = self.app.state()
        until(lambda: len(self.app.state()["workers"]) == 3 and all(w["ok"] for w in self.app.state()["workers"]), 60, "three workers show a sign of life")
        return f"The workspace is called “{s['workspace']['name']}”."

    def clip_of_today(self) -> str:
        """A real clip of today with its picture"""
        t, first = time.monotonic(), ""

        def answers(url: str) -> int:
            """What this place says to this computer: a number like 200, or 0 when nobody is there. Then nothing about it can be tested here."""
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "media-desk/1.0"}), timeout=20) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
            except OSError:
                return 0

        def clips(seconds: float, good) -> list:
            nonlocal first
            while time.monotonic() - t < seconds:
                got = self.app.w("GET", "share")["clips"]
                if got and not first:
                    first = f"The first clip was there after {time.monotonic() - t:.1f} s."
                if got and good(got[0]):
                    return got
                time.sleep(0.5)
            return []
        if not clips(120, lambda x: True):
            must((n := answers("https://api.dailymotion.com/videos?limit=1")) != 200, "No clip in two minutes, although Dailymotion answers this computer.")
            return f"Not tested: Dailymotion does not answer this computer ({n or 'no connection'})."
        if not answers("https://s1.dmcdn.net/"):
            return f"{first} Its picture was not tested: the place of the pictures cannot be reached from this computer."
        got = clips(180, lambda x: x["picture"])
        must(got, f"{first} It has no picture, although the place of the pictures answers this computer.")
        b, took = self.app.w("GET", f"viral/picture/{got[0]['id']}"), time.monotonic() - t
        must(isinstance(b, bytes) and b[:3] in (b"\xff\xd8\xff", b"\x89PN", b"RIF"), f"This is no picture: {b[:60]!r}")
        return f"{first} Its picture after {took:.1f} s, {len(b) / 1000:.0f} KB. {sum(x['picture'] for x in got)} of {len(got)} clips have one."

    def parts(self) -> str:
        """Nothing large comes before a video needs it"""
        a = ROOT / "app"
        time.sleep(8)
        p, size = self.app.state()["parts"], sum(f.stat().st_size for f in (a / "models").rglob("*") if f.is_file())
        must(p and not p["wanted"] and len(p["gone"]) == 3 and size < 1000, f"{p}, {size} bytes")
        r = run(a / ".venv/bin/python", "-c", VOICE, a / "models", env={**os.environ, "PYTHONPATH": str(a)})  # the sample film needs a voice, and nobody is here to speak
        must(r.returncode == 0, f"The part that speaks could not be fetched: {r.stdout[-800:]}")
        return f"{p['bytes'] / 1e6:.0f} MB stayed away. The part that speaks was fetched now, for the sample film."

    def make(self) -> str:
        """A film with speech brings the part that listens, and becomes a finished clip"""
        a, wav, mp4 = ROOT / "app", self.dir / "talk.wav", self.dir / "talk.mp4"
        r = run(a / ".venv-media/bin/python", "-c", SPEAK, a / "models", self.dir / "said", wav, *TALK, env={**os.environ, "PYTHONPATH": str(a)})
        must(r.returncode == 0, f"The part that speaks failed: {r.stdout[-800:]}")
        r = run(a / "bin/ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30", "-i", wav, "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", mp4)
        must(r.returncode == 0, f"The video tool failed: {r.stdout[-800:]}")
        t, said = time.monotonic(), []
        up = self.app.w("POST", "film", raw=mp4.read_bytes())["upload"]
        self.film = self.app.w("POST", "do/film.add", {"upload": up, "name": "talk.mp4", "mine": True})["film"]

        def ready():
            p = self.app.state()["parts"]
            if p and p["wanted"]:
                said.append(p["done"])
                must(not p["why"], p["why"])
            f = next(x for x in self.app.w("GET", f"clips?film={self.film}")["films"] if x["id"] == self.film)
            must(f["state"] != "failed", f"The film failed: {f.get('why')}")
            bad = [c for c in f["clips"] if c["state"] in ("failed", "held")]
            must(not bad, f"A clip is on hold: {json.dumps(bad)[:600]}")
            return next((c for c in f["clips"] if c["state"] == "review"), None)
        c = until(ready, 2100, "the first clip is finished", 1)
        must(said, "The part that listens came without being asked for.")
        self.clip, took = c.get("edition") or c["id"], time.monotonic() - t
        v = self.dir / "clip.mp4"
        v.write_bytes(self.app.w("GET", f"file/{self.clip}/video.mp4"))
        words = self.app.w("GET", f"file/{self.clip}/subtitles.srt")
        words = words.decode() if isinstance(words, bytes) else str(words)
        q = json.loads(run(a / "bin/ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration", "-of", "json", v).stdout)
        s, secs = {x["codec_name"]: x for x in q["streams"]}, float(q["format"]["duration"])
        must({"h264", "aac"} <= set(s) and (s["h264"]["width"], s["h264"]["height"]) == (1080, 1920), json.dumps(q)[:400])
        must(8 <= secs <= 60, f"The clip is {secs} s long.")
        must(re.search(r"nobody|rule|trade|afternoon", words), f"The captions do not hold what was said, on {chip()}: {words[:300]!r}")
        return f"“{c['title']}”, {secs:.1f} s, 1080 × 1920, {took:.0f} s after the file was handed in, with the part that listens fetched on the way ({len(set(said))} steps seen). Heard on {chip()}."

    def crash(self) -> str:
        """The supervisor is killed"""
        old = self.pid()
        os.kill(old, signal.SIGKILL)
        until(lambda: not self.app.version(), 15, "the address falls silent", 0.1)
        t, by = time.monotonic(), "by itself"
        try:
            until(self.app.version, 60 if MAC or run("systemctl", "--user", "is-enabled", SLUG).returncode == 0 else 0, "it is back by itself")
        except Failed:
            must(not MAC, "This Mac did not start it again.")
            self.icon()
            by = "through its icon"
        until(self.app.version, 60, "it answers again")
        until(lambda: self.pid() != old, 15, "another supervisor says that it is in charge")
        must(self.app.w("GET", f"file/{self.clip}/video.mp4") == (self.dir / "clip.mp4").read_bytes(), "The clip differs after the crash.")
        return f"Back {by} after {time.monotonic() - t:.1f} s, still signed in, the clip is unchanged."

    def newer(self) -> str:
        """A newer version"""
        r = self.installer(self.copy(self.above(1)), "--no-browser")
        must(r.returncode == 0 and self.app.version() == self.above(1), r.stdout[-1200:])
        must(any(f["id"] == self.film for f in self.app.state()["films"]), "The film is gone.")
        return f"Version {self.above(1)} runs with the same work."

    def broken(self) -> str:
        """A version that does not start"""
        r = self.installer(self.copy(self.above(2), broken=True), "--no-browser")
        must(r.returncode != 0, "The installer did not notice.")
        must(self.app.version() == self.above(1), f"The app says version {self.app.version()!r}.")
        must(any(f["id"] == self.film for f in self.app.state()["films"]), "The film is gone.")
        return r.stdout.strip().split("\n")[-1][:300]

    def offer(self, version: str, broken: bool = False) -> None:
        """Lay it out where the installed app looks for newer ones."""
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz", compresslevel=1) as t:
            t.add(self.copy(version, broken), "app-work")
        self.shelf.update({"/VERSION": f"{version}\n".encode(), "/NEWS.md": f"## {version}\n\n* Something **new**.\n".encode(), "/all.tar.gz": out.getvalue()})
        n = self.app.w("POST", "do/update.look", {})
        must(n["newer"] == version and n["news"] == ["Something new."], json.dumps(n)[:400])

    def renew(self) -> dict:
        """Press Update now, as the owner, and wait until the app has written down what came of it."""
        self.app.w("POST", "do/update.renew", {"phrase": PHRASE})

        def over():
            try:
                n = self.app.w("GET", "changes")["updates"]["app"]["newer"]
            except (OSError, Failed, ValueError):
                return None  # it is being replaced at this moment
            return None if n["way"] else n
        return until(over, 400, "the update has ended", 0.25)

    def button(self) -> str:
        """Updated by the button in the app"""
        v, films, pid = self.above(3), lambda: any(f["id"] == self.film for f in self.app.state()["films"]), self.pid()
        self.offer(v)
        t = time.monotonic()
        n = self.renew()
        took = time.monotonic() - t
        must(self.app.version() == v and not n["newer"], f"The app says version {self.app.version()!r}. {json.dumps(n)[:600]}")
        must(self.pid() != pid and films() and self.app.w("GET", f"file/{self.clip}/video.mp4") == (self.dir / "clip.mp4").read_bytes(), "The supervisor is the old one, or the work differs.")
        self.offer(self.above(4), broken=True)
        n = self.renew()
        must(self.app.version() == v and n["failed"] and films(), f"The app says version {self.app.version()!r}. {json.dumps(n)[:600]}")
        return f"Version {v} was in after {took:.1f} s, supervisor included, still signed in. The next one did not start, and the app said: {n['failed']}"

    def off(self) -> str:
        """Switched off from the page, on again through the icon"""
        must(self.app.w("POST", "do/app.quit", {}).get("off"), "The app did not agree.")
        until(lambda: not self.app.version(), 40, "the address falls silent")
        for _ in range(15):
            time.sleep(1)
            must(not self.app.version(), "It came back although a person switched it off.")
        t = time.monotonic()
        self.icon()
        until(self.app.version, 60, "the icon starts it")
        return f"It stayed off. The icon had it back in {time.monotonic() - t:.1f} s."

    def remove(self) -> str:
        """Remove it and keep the work"""
        r = self.installer(SOURCE, "--remove")
        must(r.returncode == 0, r.stdout[-800:])
        must(not self.app.version(), "The address still answers.")
        left = [str(p) for p in LEFT if p.exists()]
        must(not left, f"Left behind: {left}")
        must(not MAC or not dock(), "The icon is still in the Dock.")
        must((HOME / "attention.db").exists(), "The work is gone.")
        return "Only the folder with the work is left."


def dock() -> int:
    """How often our icon stands in the Dock, by the Dock's own list."""
    return run("defaults", "export", "com.apple.dock", "-").stdout.count(quote(f"/{NAME}.app/"))


def computer() -> dict:
    mem = run("sysctl", "-n", "hw.memsize").stdout.strip() if MAC else ""
    return {"system": platform.platform(), "machine": platform.machine(), "processor": run("sysctl", "-n", "machdep.cpu.brand_string").stdout.strip() if MAC else "", "cores": os.cpu_count(),
            "memory_gb": round((int(mem) if mem.isdigit() else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")) / 2 ** 30, 1)}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", type=Path, help="write the report as JSON")
    p.add_argument("--keep", action="store_true", help="leave the app installed at the end")
    a, life = p.parse_args(), Life()
    there = [str(x) for x in [*LEFT, HOME] if x.exists()]
    if there or life.app.version():
        print("The app is installed on this computer, or its data folder exists. This check would change it, so nothing was done.\n" + "\n".join(there), file=sys.stderr)
        return 2
    c, t = computer(), time.time()
    print(json.dumps(c), flush=True)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice title=Computer::{json.dumps(c)}", flush=True)
    try:
        if life.step(life.install) and life.step(life.owner):
            life.step(life.clip_of_today)
            if life.step(life.parts) and life.step(life.make):
                life.step(life.crash)
            for f in (life.newer, life.broken, life.button, life.off) if life.film else ():
                life.step(f)
        if not a.keep:
            life.step(life.remove)
    finally:
        log = HOME / "gateway/log/service.log"
        if not all(s["ok"] for s in life.steps) and log.exists():
            print("--- the last lines of the app\n" + "\n".join(log.read_text(errors="replace").splitlines()[-30:]))
        if a.out:
            a.out.write_text(json.dumps({"schema": "attn.installed-check.v1", "version": life.v, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)), "computer": c, "steps": life.steps, "ok": all(s["ok"] for s in life.steps)}, ensure_ascii=False, indent=1))
        shutil.rmtree(life.dir, ignore_errors=True)
    good = sum(s["ok"] for s in life.steps)
    want = 10 + (not a.keep)
    print(f"{good} of {want} steps passed.")
    return 0 if good == want else 1


if __name__ == "__main__":
    sys.exit(main())
