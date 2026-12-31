"""Puts the app on this computer, brings a newer version over it, starts it from its icon, and takes it away again. Standard library only.

install.sh brings a Python of our own and hands over to this. The new version is laid complete beside the old one, then the link `app` is
turned, then the computer starts it. If it does not answer, the link is turned back. Nothing needs an administrator, and nothing is written
outside of this folder, the data folder and the few files the computer needs to start the app and to show its icon.

  <root>/app                     -> app-<version>-<digest>, the one that runs
  <root>/app-…/                  the program, with links to the parts it was made for
  <root>/parts/python-…          its Python, brought by install.sh
  <root>/parts/core-… media-…    its packages, exactly those of packaging/requirements-*.txt
  <root>/parts/ffmpeg-…          the video tool
  <root>/models/                 the speech parts, which the app brings itself when a video needs them
  <root>/installed.json          the address, the data folder and the version before
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import platform
import plistlib
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import unquote
from xml.parsers.expat import ExpatError

from attn.brand import NAME, SLUG

from . import pack, parts
from .keeper import PASS, alive, command
from .parts import Bad
from .releases import PARTS, SKIP, load, save

BASE = Path(__file__).resolve().parents[1]
NEEDED = ("VERSION", "attn/brand.py", "web/index.html", "gateway/__main__.py")
ROOM, ROOM_AGAIN = 2 << 30, 1 << 30  # the first time with room for the work, later only for what is new
TRY = {"core": "import cryptography.hazmat.primitives.ciphers.aead, astronomy, ephem", "media": "import skia, numpy, sherpa_onnx, budoux"}
LACK = {"apt-get": "sudo apt-get install -y libegl1 libgl1 libgles2", "dnf": "sudo dnf install -y mesa-libEGL mesa-libGL libglvnd-gles", "zypper": "sudo zypper install -y Mesa-libEGL1 Mesa-libGL1 Mesa-libGLESv2-devel", "pacman": "sudo pacman -S --needed libglvnd mesa"}


def run(*a: str, limit: float = 60, **k: Any) -> tuple[int, str]:
    try:
        r = subprocess.run(a, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit, text=True, errors="replace", **k)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def root(system: str, me: Path, env: dict) -> Path:
    if system == "Darwin":
        return me / "Library/Application Support" / SLUG
    return Path(env.get("XDG_DATA_HOME") or me / ".local/share") / SLUG


class Place:
    """Where everything lies. An address that was used once stays, because the person has saved it."""

    def __init__(self, root: Path, home: Path, me: Path, port: int = 8728, inner: int = 8729, env: dict | None = None) -> None:
        self.root, self.home, self.me = Path(root), Path(home), Path(me)
        self.parts, self.app, self.start, self.open, self.about = self.root / "parts", self.root / "app", self.root / NAME, self.root / "open", self.root / "installed.json"
        was = load(self.about) or {}
        self.port, self.inner = was.get("port", port), was.get("inner", inner)
        self.log = self.home / "gateway/log/service.log"
        e = env or {}
        self.config, self.data = Path(e.get("XDG_CONFIG_HOME") or self.me / ".config"), Path(e.get("XDG_DATA_HOME") or self.me / ".local/share")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def version(self) -> str:
        try:
            return (self.app / "VERSION").read_text().strip()
        except OSError:
            return ""


def busy(p: Place) -> bool:
    """Does a supervisor hold this data folder? It keeps a lock for as long as it lives."""
    try:
        fd = os.open(p.home / "gateway/lock", os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def answers(p: Place) -> bool:
    """Our own supervisor lives and somebody listens at the address."""
    if not alive((load(p.home / "gateway/state.json") or {}).get("pid")):
        return False
    try:
        socket.create_connection(("127.0.0.1", p.port), 2).close()
        return True
    except OSError:
        return False


def ask(p: Place) -> None:
    """Ask our supervisor to end. Its number may belong to another program by now."""
    pid = (load(p.home / "gateway/state.json") or {}).get("pid")
    if pid and alive(pid) and "-m gateway" in (c := command(pid)) and str(p.home) in c:
        os.kill(pid, signal.SIGTERM)


def quiet(p: Place, seconds: float = 60) -> None:
    """Wait until the app has ended. One that this computer's service does not know is asked by us."""
    end, asked = time.monotonic() + seconds, False
    while busy(p):
        if not asked and time.monotonic() > end - seconds + 3:
            ask(p)
            asked = True
        if time.monotonic() > end:
            raise Bad("The app that is running does not end. Restart the computer, then run the installer again.", True)
        time.sleep(0.1)


def free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


# how each kind of computer runs a program and shows its icon -----------------------------------------------------------------------------------
class Service:
    kind = ""

    def __init__(self, p: Place, run: Callable[..., tuple[int, str]] = run) -> None:
        self.p, self.run = p, run

    def files(self) -> dict[Path, tuple[bytes, int]]:
        return {}

    def put(self) -> None:
        self.p.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.p.log.parent.mkdir(parents=True, exist_ok=True)
        for f, (b, mode) in self.files().items():
            write(f, b, mode)

    def remove(self) -> None:
        for f in self.files():
            f.unlink(missing_ok=True)

    def start(self) -> None:
        """Without help from the computer: a program of its own that goes on when this window is closed."""
        with open(self.p.log, "ab") as w:
            subprocess.Popen([str(self.p.start)], cwd="/", stdin=subprocess.DEVNULL, stdout=w, stderr=w, start_new_session=True)

    def stop(self) -> None:
        ask(self.p)

    def apart(self, cmd: list[str], log: Path, env: dict[str, str]) -> bool:
        """Start a program that goes on when the app and everything it started ends. False when this computer has no way."""
        with open(log, "ab") as w:
            subprocess.Popen(cmd, cwd="/", env={**os.environ, **env}, stdin=subprocess.DEVNULL, stdout=w, stderr=w, start_new_session=True)
        return True

    def browse(self, url: str) -> None:
        self.run("xdg-open", url)

    def pin(self) -> bool:
        """Put the icon where a person looks for an app. True when it is there."""
        return False

    def alert(self, text: str) -> None:
        print(text, file=sys.stderr)
        self.run("notify-send", NAME, text)


class Mac(Service):
    kind = "mac"

    def __init__(self, p: Place, run: Callable[..., tuple[int, str]] = run) -> None:
        super().__init__(p, run)
        self.domain, self.agent = f"gui/{os.getuid()}", p.me / f"Library/LaunchAgents/{SLUG}.plist"
        self.bundle, self.id = p.me / f"Applications/{NAME}.app", f"local.{SLUG}"

    def files(self) -> dict[Path, tuple[bytes, int]]:
        agent = {"Label": SLUG, "ProgramArguments": [str(self.p.start)], "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ProcessType": "Interactive", "ExitTimeOut": 60,
                 "SoftResourceLimits": {"NumberOfFiles": 4096}, "StandardOutPath": str(self.p.log), "StandardErrorPath": str(self.p.log), "AssociatedBundleIdentifiers": [self.id]}
        v, icon = self.p.version(), self.p.app / "packaging/icon.icns"
        info = {"CFBundleName": NAME, "CFBundleDisplayName": NAME, "CFBundleIdentifier": self.id, "CFBundleExecutable": "open", "CFBundleIconFile": "icon", "CFBundlePackageType": "APPL", "CFBundleShortVersionString": v,
                "CFBundleVersion": v, "CFBundleInfoDictionaryVersion": "6.0", "LSMinimumSystemVersion": "12.0", "NSHighResolutionCapable": True,
                "LSArchitecturePriority": ["arm64"], "LSRequiresNativeExecution": True}  # a script has no processor of its own: without these two lines a Mac asks to install Rosetta
        c = self.bundle / "Contents"
        return {self.agent: (plistlib.dumps(agent), 0o644), c / "Info.plist": (plistlib.dumps(info), 0o644), c / "PkgInfo": (b"APPL????", 0o644),
                c / "MacOS/open": (f"#!/bin/sh\nexec {shlex.quote(str(self.p.open))}\n".encode(), 0o755), **({c / "Resources/icon.icns": (icon.read_bytes(), 0o644)} if icon.exists() else {})}

    def put(self) -> None:
        """A Mac keeps the drawing of an app it knows. A new date and a new entry in its list make it look again; only the Dock waits until the app is put there anew."""
        super().put()
        os.utime(self.bundle)
        self.run("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister", "-f", str(self.bundle))

    def pin(self, there: bool = True) -> bool:
        """Our icon in the Dock, or out of it. The Dock reads its list only when it starts, so it starts anew. One that was never shown, or whose list cannot be read, is left alone."""
        said = self.run("defaults", "export", "com.apple.dock", "-")[1]
        try:
            have = plistlib.loads(said[said.index("<?xml"):].encode())
            tiles = have["persistent-apps"]
        except (ValueError, KeyError, ExpatError):
            return False
        ours = [t for t in tiles if unquote(t.get("tile-data", {}).get("file-data", {}).get("_CFURLString", "")).rstrip("/").endswith(f"/{self.bundle.name}")]
        if bool(ours) == there:
            return True
        tile = {"tile-type": "file-tile", "tile-data": {"file-label": NAME, "file-data": {"_CFURLString": self.bundle.as_uri() + "/", "_CFURLStringType": 15}}}
        new = self.p.root / ".dock.plist"
        write(new, plistlib.dumps({**have, "persistent-apps": [*tiles, tile] if there else [t for t in tiles if t not in ours]}), 0o600)
        code = self.run("defaults", "import", "com.apple.dock", str(new))[0]
        new.unlink()
        if not code:
            self.run("killall", "Dock")
        return not code

    def remove(self) -> None:
        self.pin(False)
        super().remove()
        shutil.rmtree(self.bundle, ignore_errors=True)

    def start(self) -> None:
        self.stop()
        for n in range(15):
            if not self.run("launchctl", "bootstrap", self.domain, str(self.agent))[0]:
                self.run("launchctl", "kickstart", f"{self.domain}/{SLUG}")
                return
            time.sleep(1)  # launchctl answers before the old one has really gone
        super().start()  # switched off under Login Items, or nobody is signed in at the screen

    def stop(self) -> None:
        self.run("launchctl", "bootout", f"{self.domain}/{SLUG}")

    def browse(self, url: str) -> None:
        for _ in range(15):  # half a minute. With -1712 a busy browser did not take the page, and it has to be handed over again (attn/browse.py)
            code, said = self.run("/usr/bin/open", "-b", "com.google.Chrome", url)  # Chrome first, like the pages of the networks
            if not code or "-1712" not in said:
                break
        if code:  # this Mac has none, or it hangs
            self.run("/usr/bin/open", url)

    def alert(self, text: str) -> None:
        print(text, file=sys.stderr)
        self.run("osascript", "-e", "on run a", "-e", "display alert (item 1 of a) message (item 2 of a)", "-e", "end run", NAME, text, limit=600)


class Plain(Service):
    """Linux without systemd: the desktop starts it at the next sign-in."""
    kind = "plain"

    def files(self) -> dict[Path, tuple[bytes, int]]:
        return {self.p.data / f"applications/{SLUG}.desktop": (self.entry(self.p.open), 0o644), self.p.config / f"autostart/{SLUG}.desktop": (self.entry(self.p.start), 0o644)}

    def entry(self, program: Path) -> bytes:
        quoted = re.sub(r'(["`$\\])', r"\\\1", str(program)).replace("\\", "\\\\").replace("%", "%%")
        icon = str(self.p.app / "packaging/icon.png").replace("\\", "\\\\")
        return f'[Desktop Entry]\nType=Application\nVersion=1.0\nName={NAME}\nComment=Find what is going viral and share it with the way to your channel\nExec="{quoted}"\nIcon={icon}\nTerminal=false\nStartupNotify=false\nCategories=AudioVideo;Video;\n'.encode()


class Systemd(Plain):
    kind = "systemd"

    def files(self) -> dict[Path, tuple[bytes, int]]:
        program = str(self.p.start).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
        unit = f'[Unit]\nDescription={NAME}\n\n[Service]\nExecStart=/bin/sh "{program}"\nRestart=on-failure\nRestartSec=5\nKillMode=mixed\nTimeoutStopSec=60\n\n[Install]\nWantedBy=default.target\n'
        return {self.p.data / f"applications/{SLUG}.desktop": (self.entry(self.p.open), 0o644), self.p.config / f"systemd/user/{SLUG}.service": (unit.encode(), 0o644)}

    def start(self) -> None:
        for a in (["daemon-reload"], ["enable", SLUG], ["restart", SLUG]):
            code = self.run("systemctl", "--user", *a)[0]
        if code:
            super().start()

    def stop(self) -> None:
        self.run("systemctl", "--user", "stop", SLUG, limit=90)

    def apart(self, cmd: list[str], log: Path, env: dict[str, str]) -> bool:
        """Whatever a service started is ended with it, so systemd itself starts this one."""
        more = {k: v for k, v in os.environ.items() if k in (*PASS, "XDG_DATA_HOME", "XDG_CONFIG_HOME")} | env
        return not self.run("systemd-run", "--user", "--collect", "--quiet", f"--unit={SLUG}-renew", f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
                            *(f"--setenv={k}={v}" for k, v in more.items()), "--", *cmd)[0]

    def remove(self) -> None:
        self.run("systemctl", "--user", "disable", SLUG)
        super().remove()
        self.run("systemctl", "--user", "daemon-reload")


def service(p: Place) -> Service:
    if platform.system() == "Darwin":
        return Mac(p)
    return (Plain if run("systemctl", "--user", "show-environment", limit=10)[0] else Systemd)(p)


def write(f: Path, b: bytes, mode: int = 0o644) -> None:
    """Beside, then swapped. What the computer reads is never half a file."""
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.new")
    tmp.write_bytes(b)
    os.chmod(tmp, mode)
    os.replace(tmp, f)


# installing --------------------------------------------------------------------------------------------------------------------------------------
class Install:
    WAIT, LEAVE = 240.0, 15.0  # for the first answer (a new version that fails is taken back well within it), and for the old app to give its address back

    def __init__(self, source: Path, place: Place, service: Service, say: Callable[[str], Any] = print) -> None:
        self.source, self.p, self.svc, self.say = Path(source).resolve(), place, service, say

    def go(self, browse: bool = True) -> dict:
        self.fits()
        with self.alone():
            self.say(f"Installing {NAME} {self.version}.")
            links = {".venv": self.env("core"), ".venv-media": self.env("media"), "bin": self.tool(), "models": self.p.root / "models"}
            links["models"].mkdir(exist_ok=True)
            app = self.program(links)
            self.switch(app)
            self.tidy()
            about = load(self.p.about) or {}
            if new := not about.get("pinned") and self.svc.pin():  # once: who takes the icon away has decided
                save(self.p.about, {**about, "pinned": True})
        self.say(f"{NAME} runs: {self.p.url}")
        if new:
            self.say("Its icon is in the Dock: one click opens it.")
        if browse:
            self.svc.browse(self.p.url)
        return {"version": self.version, "url": self.p.url}

    def fits(self) -> None:
        """Everything that can be known before anything is touched."""
        if os.environ.get("SUDO_USER"):
            raise Bad("Run this without sudo. The app belongs to you alone and needs no administrator.")
        lost = [n for n in NEEDED if not (self.source / n).exists()]
        if lost:
            raise Bad(f"The program is not complete ({', '.join(lost)}). Download it again.")
        self.version = (self.source / "VERSION").read_text().strip()
        parts.place()
        if platform.system() == "Darwin" and int(platform.mac_ver()[0].split(".")[0] or 0) < 12:
            raise Bad(f"This Mac runs macOS {platform.mac_ver()[0]}. The app needs macOS 12 or newer.")
        if platform.system() == "Linux":
            kind, v = platform.libc_ver()
            if kind != "glibc" or tuple(map(int, re.findall(r"\d+", v)[:2])) < (2, 28):
                raise Bad(f"This Linux is too old or too different for the app: it needs glibc 2.28 or newer, here is {kind or 'none'} {v}.")
        runs = ((load(self.p.home / "gateway/state.json") or {}).get("release") or {}).get("version")
        if runs and pack.version(runs) > pack.version(self.version):
            raise Bad(f"Version {runs} is already installed, and this is the older {self.version}. Nothing was changed.")
        at, need = self.p.root, ROOM_AGAIN if self.p.about.exists() else ROOM
        while not at.exists():
            at = at.parent
        have = shutil.disk_usage(at).free
        if have < need:
            raise Bad(f"The app needs {need / 1e9:.0f} GB on this disk, and {have / 1e9:.1f} GB are free. Make some room and run this again.")

    @contextmanager
    def alone(self) -> Iterator[None]:
        self.p.root.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.p.root / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Bad("The installer already runs in another window.") from None
            yield
        finally:
            os.close(fd)

    def env(self, name: str) -> Path:
        """One set of packages in a folder of its own, exactly those of the list. A set that is complete is used again."""
        req = self.source / f"packaging/requirements-{name}.txt"
        d = self.p.parts / f"{name}-{hashlib.sha256(req.read_bytes() + sys.version.encode() + platform.platform(terse=True).split('-')[0].encode()).hexdigest()[:12]}"
        py, clean = str(d / "bin/python"), {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PIP_REQUIRE", "PIP_TARGET", "PIP_USER", "VIRTUAL_ENV"))}
        if (d / ".done").exists() and not run(py, "-I", "-c", TRY[name], limit=120)[0]:
            return d
        self.say({"core": "Bringing the packages for the app.", "media": "Bringing the packages for making videos (about 170 MB)."}[name])
        shutil.rmtree(d, ignore_errors=True)
        for a in ([sys.executable, "-I", "-m", "venv", "--without-pip", str(d)],
                  [sys.executable, "-I", "-m", "pip", "--python", py, "install", "--require-hashes", "--only-binary", ":all:", "--no-input", "--disable-pip-version-check", "--no-cache-dir", "--retries", "8", "-q", "-r", str(req)]):
            code, out = run(*a, limit=3600, env=clean)
            if code:
                raise Bad(f"The packages did not arrive. Check the internet connection and run this again.\n\n{last(out)}", True)
        code, out = run(py, "-I", "-c", TRY[name], limit=300)
        if code:
            how = next((v for k, v in LACK.items() if shutil.which(k)), "") if re.search(r"lib(EGL|GL|GLES)", out) else ""
            raise Bad(f"This Linux lacks three libraries for drawing. Paste this line, then run the installer again:\n\n  {how}" if how else f"The packages do not work on this computer.\n\n{last(out)}")
        (d / ".done").write_text("")
        return d

    def tool(self) -> Path:
        f = parts.listed(self.source / "packaging/parts.json")["programs"]["ffmpeg"]
        p, d = f["for"][parts.place()], self.p.parts / f"ffmpeg-{f['version']}"
        if not parts.there(p, d):
            self.say(f"Bringing the video tool ({p['bytes'] / 1e6:.0f} MB).")
            parts.get(p, d, run=("ffmpeg", "ffprobe"))
        for n in ("ffmpeg", "ffprobe"):
            code, out = run(str(d / n), "-version")
            if code:
                raise Bad(f"The video tool does not work on this computer.\n\n{last(out)}")
        return d

    def program(self, links: dict[str, Path]) -> Path:
        """The program's own files, laid down beside what is there, with links to the parts it was made for."""
        new, h = self.p.root / ".new-app", hashlib.sha256()
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir()
        for n in PARTS:
            src = self.source / n
            if src.is_dir():
                shutil.copytree(src, new / n, ignore=lambda _, ns: [x for x in ns if x.endswith(SKIP)], copy_function=shutil.copyfile)
            elif src.exists():
                shutil.copyfile(src, new / n)
        for f in sorted(x for x in new.rglob("*") if x.is_file()):
            h.update(f"{f.relative_to(new)}\0{hashlib.sha256(f.read_bytes()).hexdigest()}\n".encode())
        for n, to in links.items():
            (new / n).symlink_to(os.path.relpath(to, new))
        return new.rename(self.p.root / f".new-app-{self.version}-{h.hexdigest()[:12]}")

    def switch(self, new: Path) -> None:
        """The only moment in which the app does not run."""
        old = self.p.app.resolve() if self.p.app.exists() else None
        app = new.with_name(new.name.removeprefix(".new-"))
        self.svc.stop()
        quiet(self.p)
        self.address()
        shutil.rmtree(app, ignore_errors=True)  # there only when it is the same version, perhaps damaged
        new.rename(app)
        old = old if old and old != app and old.exists() else None
        why = self.turn(app, self.version)
        if not why:
            was = load(self.p.about) or {}
            save(self.p.about, {**was, "previous": old.name if old else was.get("previous")})
            return
        self.svc.stop()
        quiet(self.p)
        if not old:
            raise Bad(f"{NAME} does not start on this computer. {why}\n\n{self.tail()}".rstrip())
        v = (old / "VERSION").read_text().strip()
        again = self.turn(old, v)
        shutil.rmtree(app, ignore_errors=True)
        text = why if f"{v} runs again" in why else f"Version {self.version} does not start on this computer. {why} Version {v} {'runs again and nothing was lost.' if not again else 'does not start either.'}"
        raise Bad(text if not again else f"{text}\n\n{self.tail()}")

    def turn(self, app: Path, version: str) -> str:
        """Make this one the app of the computer and wait for its answer. Empty when it runs."""
        tmp = self.p.root / ".app"
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(app.name)
        os.replace(tmp, self.p.app)
        was = load(self.p.about) or {}
        save(self.p.about, {**was, "schema": "attn.installed.v1", "app": app.name, "version": version, "port": self.p.port, "inner": self.p.inner, "home": str(self.p.home), "at": int(time.time() * 1000)})
        q, py = shlex.quote, self.p.app / ".venv/bin/python"
        head = f"#!/bin/sh\n# Written by the installer.\ncd {q(str(self.p.root))} || exit 1\nexport PYTHONPATH={q(str(self.p.app))} PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1\nexec {q(str(py))} -P -m "
        write(self.p.start, f'{head}gateway --home {q(str(self.p.home))} --port {self.p.port} --app-port {self.p.inner} "$@"\n'.encode(), 0o755)
        write(self.p.open, f"{head}gateway.install --root {q(str(self.p.root))} --open\n".encode(), 0o755)
        self.svc.put()
        since = int(time.time() * 1000)
        self.svc.start()
        return self.up(version, since)

    def up(self, version: str, since: int) -> str:
        end, s = time.monotonic() + self.WAIT, {}
        while time.monotonic() < end:
            s = load(self.p.home / "gateway/state.json") or {}
            if s.get("at", 0) >= since and s.get("phase") == "running" and alive(s.get("pid")):
                v = (s.get("release") or {}).get("version") or "0.0.0"
                return "" if pack.version(v) >= pack.version(version) else (s.get("last") or {}).get("text") or f"Version {v} runs in its place."
            time.sleep(0.2)
        return (s.get("text") if s.get("at", 0) >= since else "") or "It gave no answer."

    def address(self) -> None:
        """The usual address, or the next pair that no other program uses. Asked while our own app does not run. One that was used before is not given up lightly."""
        end = time.monotonic() + (self.LEAVE if self.p.about.exists() else 0)
        while time.monotonic() < end and not (free(self.p.port) and free(self.p.inner)):
            time.sleep(0.1)
        for n in range(0, 300, 10):
            if free(self.p.port + n) and free(self.p.inner + n):
                self.p.port, self.p.inner = self.p.port + n, self.p.inner + n
                return
        raise Bad("No free address was found on this computer. Restart it, then run this again.")

    def tail(self) -> str:
        try:
            return "The last lines it wrote:\n" + last(self.p.log.read_text("utf-8", "replace"))
        except OSError:
            return ""

    def tidy(self) -> None:
        """Keep what runs and one step back, with the parts both of them use. Everything else that the installer laid down goes."""
        about = load(self.p.about) or {}
        keep = [self.p.root / n for n in (about.get("app"), about.get("previous")) if n and (self.p.root / n).exists()]
        used = {(a / x).resolve() for a in keep for x in (".venv", ".venv-media", "bin", ".venv/bin/python", ".venv-media/bin/python")}
        for d in [*self.p.root.glob("app-*"), *self.p.root.glob(".new-*"), *self.p.root.glob(".source*")]:
            if d not in keep and not (d.is_relative_to(self.source) or self.source.is_relative_to(d)):
                shutil.rmtree(d, ignore_errors=True)
        base = self.p.parts.resolve()
        for d in self.p.parts.iterdir() if self.p.parts.is_dir() else ():
            if not any(u == base / d.name or u.is_relative_to(base / d.name) for u in used):
                shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink()


def last(text: str, n: int = 12) -> str:
    return "\n".join(f"  {x}" for x in text.strip().splitlines()[-n:])


def reopen(p: Place, svc: Service, wait: float = 90) -> int:
    """What the icon does: make sure it runs, then show it."""
    if not answers(p):
        if not busy(p):
            svc.start()
        end = time.monotonic() + wait
        while not answers(p):
            if time.monotonic() > end:
                svc.alert(f"{NAME} does not start. Restart the computer and open it again. If that does not help, run the installer once more: your work stays.")
                return 1
            time.sleep(0.2)
    svc.browse(p.url)
    return 0


def remove(p: Place, svc: Service, forget: bool = False, say: Callable[[str], Any] = print) -> None:
    if not p.about.exists():
        if p.root.name == SLUG:
            shutil.rmtree(p.root, ignore_errors=True)  # the Python that was brought for this answer, or what an interrupted try left
        raise Bad(f"{NAME} is not installed here. Nothing was changed.")
    svc.stop()
    quiet(p)
    svc.remove()
    shutil.rmtree(p.root)
    if forget:
        shutil.rmtree(p.home)
        say(f"{NAME} is removed, with everything you made in it.")
    else:
        say(f"{NAME} is removed. Your work and your settings are still in {p.home}, and a new installation goes on with them.")


def sure() -> bool:
    """Deleting somebody's work needs the word typed by that person, not an option in a line that was copied from somewhere."""
    try:
        with open("/dev/tty", "r+") as t:
            t.write("This also deletes everything you made: videos, settings, history. Type DELETE to go on: ")
            t.flush()
            return t.readline().strip() == "DELETE"
    except OSError:
        return False


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="install", description=f"Installs {NAME} on this computer.")
    a.add_argument("--source", type=Path, default=BASE, help=argparse.SUPPRESS)
    a.add_argument("--root", type=Path, help="where the program goes")
    a.add_argument("--home", type=Path, help="where your work goes")
    a.add_argument("--port", type=int, default=8728, help="the address people open")
    a.add_argument("--no-browser", action="store_true", help="do not open the browser at the end")
    a.add_argument("--open", action="store_true", help="start it if needed and show it")
    a.add_argument("--remove", action="store_true", help="take the program away and keep your work")
    a.add_argument("--forget", action="store_true", help="with --remove: delete your work as well")
    o = a.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)  # through a pipe, the reason for a failure would stand before what was being done
    me, env = Path.home(), dict(os.environ)
    at = o.root or root(platform.system(), me, env)
    home = o.home or (load(at / "installed.json") or {}).get("home") or env.get("ATTN_HOME") or me / ".attention"
    p = Place(at, Path(home).absolute(), me, o.port, o.port + 1, env)
    parts.trust()
    try:
        if o.open:
            return reopen(p, service(p))
        if o.remove:
            if o.forget and not sure():
                raise Bad("Nothing was changed.")
            remove(p, service(p), o.forget)
        else:
            Install(o.source, p, service(p)).go(not o.no_browser)
        return 0
    except Bad as e:
        print(f"\n{e.text}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run it again to go on where it was.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
