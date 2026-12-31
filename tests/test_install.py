"""Putting the app on a computer: everything beside each other first, then one switch, and back if the new one does not answer."""
from __future__ import annotations

import configparser
import json
import os
import plistlib
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from attn.brand import NAME, SLUG
from gateway import install as I
from gateway import parts
from gateway.releases import load, save

ROOT = Path(__file__).resolve().parents[1]


class Stand(I.Service):
    """In place of the computer's own way of running things. Says what was asked of it, and answers like the supervisor."""
    kind = "stand"

    def __init__(self, p: I.Place) -> None:
        super().__init__(p, run=lambda *a, **k: (0, ""))
        self.did, self.dead, self.back, self.seen, self.pins, self.sight = [], set(), set(), [], 0, True

    def files(self) -> dict:
        return {self.p.me / "icon": (b"an icon", 0o644)}

    def start(self) -> None:
        v = (self.p.app / "VERSION").read_text().strip()
        self.did.append(f"start {v}")
        if v in self.dead:
            return
        old = v in self.back
        save(self.p.home / "gateway/state.json", {"at": time.time_ns() // 10 ** 6, "pid": os.getpid(), "phase": "running", "release": {"version": "1.0.0" if old else v},
                                                  "last": {"ok": False, "text": f"Version {v} did not work: it fell over. Version 1.0.0 runs again and nothing was lost."} if old else None})

    def stop(self) -> None:
        self.did.append("stop")

    def browse(self, url: str) -> None:
        self.seen.append(url)

    def pin(self) -> bool:
        self.pins += 1
        return self.sight


class Quick(I.Install):
    """Without the network: the packages and the video tool are empty stand-ins."""
    WAIT, fail = 0.4, ""

    def env(self, name: str) -> Path:
        if self.fail == name:
            raise parts.Bad("github.com cannot be reached. Is this computer connected to the internet?", True)
        d = self.p.parts / f"{name}-{'n' if self.fail == 'renew' else 'a'}"
        (d / "bin").mkdir(parents=True, exist_ok=True)
        if not (d / "bin/python").exists():
            (d / "bin/python").symlink_to(sys.executable)
        return d

    def tool(self) -> Path:
        d = self.p.parts / "ffmpeg-1"
        d.mkdir(parents=True, exist_ok=True)
        return d


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="attn-inst-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.me, self.home, self.source, self.said = self.dir / "me", self.dir / "me/.attention", self.dir / "source", []
        self.me.mkdir()
        self.p = I.Place(self.dir / "me/Application Support" / "it's $here", self.home, self.me, port=self.free(), inner=self.free())
        self.svc = Stand(self.p)
        self.program("1.0.0")

    def free(self) -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def program(self, version: str) -> None:
        for n, b in {"VERSION": version, "attn/__init__.py": "", "attn/brand.py": (ROOT / "attn/brand.py").read_text("utf-8"), "web/index.html": "<html>", "gateway/__main__.py": "import sys, json, os\nprint(json.dumps([sys.argv[1:], os.environ['PYTHONPATH'], os.getcwd()]))",
                     "packaging/icon.icns": "icns", "packaging/icon.png": "png", "notes.txt": "mine", "var/x": "work"}.items():
            (self.source / n).parent.mkdir(parents=True, exist_ok=True)
            (self.source / n).write_text(b, "utf-8")

    def make(self, **k) -> Quick:
        q = Quick(self.source, self.p, self.svc, say=self.said.append)
        for n, v in k.items():
            setattr(q, n, v)
        return q

    def apps(self) -> list[str]:
        return sorted(p.name.rsplit("-", 1)[0] for p in self.p.root.glob("app-*"))


class Lay(Case):
    def test_the_first_installation_starts_the_app(self):
        r = self.make().go()
        self.assertEqual((r["version"], r["url"]), ("1.0.0", f"http://127.0.0.1:{self.p.port}/"))
        app = self.p.app.resolve()
        self.assertRegex(app.name, r"^app-1\.0\.0-[0-9a-f]{12}$")
        self.assertTrue((app / "attn/__init__.py").exists() and (app / "packaging/icon.png").exists())
        self.assertFalse((app / "notes.txt").exists() or (app / "var").exists(), "only the program, nothing that lies beside it")
        for link, to in ((".venv", "core-a"), (".venv-media", "media-a"), ("bin", "ffmpeg-1"), ("models", "models")):
            self.assertEqual((app / link).resolve().name, to)
            self.assertFalse(os.path.isabs(os.readlink(app / link)), "links stay right when the folder is copied")
        self.assertTrue((app / "models").is_dir(), "an empty folder tells the app to bring the speech parts")
        self.assertEqual(self.svc.did, ["stop", "start 1.0.0"])
        self.assertEqual(self.svc.seen, [r["url"]])
        self.assertTrue((self.me / "icon").exists())
        self.assertIn("1.0.0", self.said[0])

    def test_what_the_computer_starts(self):
        """Names with spaces, an apostrophe and a dollar sign: real folders are called worse things."""
        self.make().go()
        self.assertEqual(self.p.start.name, NAME, "macOS shows the name of this file to the person")
        r = subprocess.run([str(self.p.start), "--more"], capture_output=True, text=True, cwd="/")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv, path, cwd = json.loads(r.stdout)
        self.assertEqual(argv, ["--home", str(self.home), "--port", str(self.p.port), "--app-port", str(self.p.inner), "--more"])
        self.assertEqual((path, os.path.realpath(cwd)), (str(self.p.app), os.path.realpath(self.p.root)))

    def test_a_newer_version_is_built_beside_the_old_one_and_takes_over(self):
        self.make().go()
        old = self.p.app.resolve()
        self.program("1.0.1")
        self.svc.did.clear()
        real, seen = self.svc.stop, []
        self.svc.stop = lambda: (seen.append([p for p in self.p.root.glob("*app-1.0.1-*") if (p / "VERSION").exists() and (p / ".venv/bin/python").exists()]), real())
        self.make().go()
        self.assertEqual(self.svc.did, ["stop", "start 1.0.1"])
        self.assertEqual(len(seen[0]), 1, "the old one runs until the new one lies there complete")
        self.assertNotEqual(self.p.app.resolve(), old)
        self.assertTrue(old.exists())
        self.program("1.0.2")
        self.make(fail="renew").go()
        self.assertEqual(self.apps(), ["app-1.0.1", "app-1.0.2"], "one step back is kept, not a museum")
        self.assertEqual(sorted(p.name for p in self.p.parts.iterdir()), ["core-a", "core-n", "ffmpeg-1", "media-a", "media-n"])
        self.program("1.0.3")
        self.make(fail="renew").go()
        self.assertEqual(sorted(p.name for p in self.p.parts.iterdir()), ["core-n", "ffmpeg-1", "media-n"], "parts nobody uses any more are gone")

    def test_the_same_version_again_repairs_it(self):
        self.make().go()
        f = self.p.app.resolve() / "web/index.html"
        os.chmod(f.parent, 0o755)
        f.unlink()
        self.make().go()
        self.assertEqual((self.p.app / "web/index.html").read_text(), "<html>")
        self.assertEqual(self.apps(), ["app-1.0.0"])

    def test_a_new_one_that_does_not_answer_leaves_the_old_one_running(self):
        self.make().go()
        old = self.p.app.resolve()
        self.program("1.0.1")
        self.svc.dead.add("1.0.1")
        self.svc.did.clear()
        with self.assertRaisesRegex(parts.Bad, "1.0.1 does not start.*1.0.0 runs again"):
            self.make().go()
        self.assertEqual(self.p.app.resolve(), old)
        self.assertEqual(self.svc.did, ["stop", "start 1.0.1", "stop", "start 1.0.0"])
        self.assertEqual(self.apps(), ["app-1.0.0"])

    def test_the_first_one_that_does_not_answer_says_where_to_look(self):
        self.svc.dead.add("1.0.0")
        (self.home / "gateway/log").mkdir(parents=True)
        (self.home / "gateway/log/service.log").write_text("line one\nPort 8728 is used by another program\n")
        with self.assertRaisesRegex(parts.Bad, "(?s)does not start.*Port 8728 is used by another program"):
            self.make().go()

    def test_a_new_one_that_the_supervisor_took_back_is_said(self):
        self.make().go()
        self.program("1.0.1")
        self.svc.back.add("1.0.1")
        with self.assertRaisesRegex(parts.Bad, "it fell over.*1.0.0 runs again"):
            self.make().go()

    def test_a_part_that_does_not_arrive_changes_nothing(self):
        self.make().go()
        self.program("1.0.1")
        self.svc.did.clear()
        with self.assertRaisesRegex(parts.Bad, "internet"):
            self.make(fail="media").go()
        self.assertEqual((self.svc.did, (self.p.app / "VERSION").read_text(), self.apps()), ([], "1.0.0", ["app-1.0.0"]))

    def test_an_address_that_is_taken_moves_on_and_stays(self):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", self.p.port))
            s.listen()
            was = self.p.port
            r = self.make().go()
            self.assertIn(self.p.port - was, range(10, 300, 10))
            self.assertIn(f":{self.p.port}/", r["url"])
            self.assertIn(f"--port {self.p.port} ", self.p.start.read_text())
        again = I.Place(self.p.root, self.home, self.me, port=was)
        self.assertEqual((again.port, again.inner), (self.p.port, self.p.inner), "an update keeps the address that the person has saved")

    def test_the_old_app_may_give_its_address_back_a_moment_later(self):
        """Seen on a real installation: the address moved with every update, because the old app was asked a blink too early."""
        self.make().go()
        s, was, real = socket.socket(), self.p.port, self.svc.stop
        self.addCleanup(s.close)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        def stop() -> None:
            real()
            s.bind(("127.0.0.1", was))
            s.listen()
            threading.Timer(0.7, s.close).start()
        self.svc.stop = stop
        self.program("1.0.1")
        self.make().go()
        self.assertEqual(self.p.port, was)

    def test_the_icon_is_put_in_sight_once(self):
        """Who takes it away has decided, and no update puts it back. Where it did not work, the next version tries again."""
        self.svc.sight = False
        self.make().go()
        self.assertNotIn("icon", " ".join(self.said))
        self.svc.sight = True
        for v in ("1.0.1", "1.0.2", "1.0.3"):
            self.program(v)
            self.make().go()
        self.assertEqual(self.svc.pins, 2)
        self.assertEqual(sum("icon" in x for x in self.said), 1, "it is said once where the icon is")

    def test_two_installations_at_once_do_not_mix(self):
        a = self.make()
        with a.alone(), self.assertRaisesRegex(parts.Bad, "already"):
            self.make().go()

    def test_not_as_the_administrator(self):
        with mock.patch.dict(os.environ, {"SUDO_USER": "mai"}), self.assertRaisesRegex(parts.Bad, "without sudo"):
            self.make().go()
        self.assertFalse(self.p.root.exists())

    def test_too_little_space_is_said_before_anything_changes(self):
        with mock.patch.object(I.shutil, "disk_usage", return_value=mock.Mock(free=10 ** 9)), self.assertRaisesRegex(parts.Bad, "free"):
            self.make().go()


class Remove(Case):
    def test_the_program_goes_and_the_work_stays(self):
        self.make().go()
        (self.home / "attention.db").write_text("mine")
        (self.me / "other").write_text("not ours")
        self.svc.did.clear()
        I.remove(self.p, self.svc, say=self.said.append)
        self.assertEqual(self.svc.did, ["stop"])
        self.assertFalse(self.p.root.exists() or (self.me / "icon").exists())
        self.assertEqual(((self.home / "attention.db").read_text(), (self.me / "other").read_text()), ("mine", "not ours"))
        self.assertIn(str(self.home), self.said[-1], "it says where the work still lies")

    def test_where_nothing_is_installed_nothing_stays_behind(self):
        """The line has just brought a Python to say so. Only a folder that carries the app's own name is cleared, whatever somebody typed."""
        for name, stays in ((SLUG, False), ("projects", True)):
            root = self.dir / name
            (root / "parts/python-3").mkdir(parents=True)
            with self.assertRaisesRegex(parts.Bad, "is not installed here"):
                I.remove(I.Place(root, self.home, self.me), self.svc, say=self.said.append)
            self.assertEqual((root.exists(), self.svc.did, self.said), (stays, [], []), name)

    def test_everything_goes_when_the_person_says_so(self):
        self.make().go()
        (self.home / "attention.db").write_text("mine")
        I.remove(self.p, self.svc, forget=True, say=self.said.append)
        self.assertFalse(self.home.exists())

    def test_a_folder_that_is_not_ours_is_left_alone(self):
        self.p.root.mkdir(parents=True)
        (self.p.root / "photos").write_text("x")
        with self.assertRaisesRegex(parts.Bad, "not installed"):
            I.remove(self.p, self.svc, say=self.said.append)
        self.assertTrue((self.p.root / "photos").exists())


class Reopen(Case):
    def test_the_icon_starts_what_does_not_run_and_opens_the_page(self):
        q = self.make()
        q.go()
        self.svc.did.clear()
        self.svc.seen.clear()
        with mock.patch.object(I, "answers", side_effect=[False, False, True]):
            self.assertEqual(I.reopen(self.p, self.svc, wait=2), 0)
        self.assertEqual((self.svc.did, self.svc.seen), (["start 1.0.0"], [f"http://127.0.0.1:{self.p.port}/"]))
        with mock.patch.object(I, "answers", return_value=True):
            I.reopen(self.p, self.svc, wait=2)
        self.assertEqual(self.svc.did, ["start 1.0.0"], "what runs is not started again")

    def test_it_says_so_when_it_cannot_start(self):
        self.make().go()
        self.svc.alert = lambda text: self.said.append(text)
        with mock.patch.object(I, "answers", return_value=False):
            self.assertEqual(I.reopen(self.p, self.svc, wait=0.3), 1)
        self.assertRegex(self.said[-1], "does not start")


class Ways(Case):
    """What each system is told. The files are read back with the system's own rules; the commands are written down, not run."""

    def svc_(self, cls):
        self.ran = []
        self.make().go()
        s = cls(self.p, run=lambda *a, **k: (self.ran.append(list(a)), (0, ""))[1])
        s.put()
        return s

    def test_it_starts_by_itself_on_a_mac(self):
        s = self.svc_(I.Mac)
        agent = plistlib.loads((self.me / f"Library/LaunchAgents/{SLUG}.plist").read_bytes())
        self.assertEqual(agent["ProgramArguments"], [str(self.p.start)])
        self.assertEqual((agent["Label"], agent["RunAtLoad"], agent["KeepAlive"], agent["ProcessType"]), (SLUG, True, {"SuccessfulExit": False}, "Interactive"))
        self.assertGreaterEqual(agent["SoftResourceLimits"]["NumberOfFiles"], 2048, "256 open files are not enough for the pages and the database")
        self.assertTrue(Path(agent["StandardErrorPath"]).parent.is_dir(), "launchd makes no folders")
        app = self.me / f"Applications/{NAME}.app/Contents"
        info = plistlib.loads((app / "Info.plist").read_bytes())
        self.assertEqual((info["CFBundleName"], info["CFBundlePackageType"], info["CFBundleShortVersionString"], info["LSArchitecturePriority"]), (NAME, "APPL", "1.0.0", ["arm64"]))
        self.assertEqual(agent["AssociatedBundleIdentifiers"], [info["CFBundleIdentifier"]])
        self.assertTrue((app / "Resources" / f"{info['CFBundleIconFile']}.icns").exists())
        run = app / "MacOS" / info["CFBundleExecutable"]
        self.assertTrue(os.access(run, os.X_OK))
        self.assertEqual(shlex.split(run.read_text().splitlines()[-1]), ["exec", str(self.p.open)])
        s.start()
        self.assertEqual([c[1] for c in self.ran], ["-f", "bootout", "bootstrap", "kickstart"])
        self.assertEqual(self.ran[2][2:], [f"gui/{os.getuid()}", str(self.me / f"Library/LaunchAgents/{SLUG}.plist")])
        s.stop()
        self.assertEqual(self.ran[-1][1:], ["bootout", f"gui/{os.getuid()}/{SLUG}"])
        s.remove()
        self.assertFalse(app.parent.exists() or (self.me / f"Library/LaunchAgents/{SLUG}.plist").exists())

    def test_a_mac_opens_the_app_in_chrome_and_without_chrome_in_its_own_browser(self):
        """The networks are signed in there, and one browser for the app and for them is simpler than two."""
        s, url = self.svc_(I.Mac), "http://127.0.0.1:8728/"
        self.ran.clear()
        s.browse(url)
        self.assertEqual(self.ran, [["/usr/bin/open", "-b", "com.google.Chrome", url]])
        chrome, other, busy = ["/usr/bin/open", "-b", "com.google.Chrome", url], ["/usr/bin/open", url], "_LSOpenURLsWithCompletionHandler() failed with error -1712 for the URL"
        for says, want in (([(1, "LSCopyApplicationURLsForBundleIdentifier() failed")], [chrome, other]),  # there is no Chrome
                           ([(1, busy), (1, busy), (0, "")], [chrome] * 3),  # it is busy, and does not have the page until the third time
                           ([(1, busy)] * 99, [chrome] * 15 + [other])):  # it hangs for half a minute: the page never came there, so it may open elsewhere
            says = iter(says)
            s.run = lambda *a, **k: (self.ran.append(list(a)), next(says) if "-b" in a else (0, ""))[1]
            self.ran.clear()
            s.browse(url)
            self.assertEqual(self.ran, want)

    def test_a_mac_is_told_that_the_icon_changed(self):
        """It goes on showing the old drawing until the app has a new date and stands in its list anew."""
        s, app = self.svc_(I.Mac), self.me / f"Applications/{NAME}.app"
        self.assertEqual((Path(self.ran[0][0]).name, self.ran[0][1:]), ("lsregister", ["-f", str(app)]))
        os.utime(app, (1, 1))
        os.chmod(self.p.app / "packaging/icon.icns", 0o644)
        (self.p.app / "packaging/icon.icns").write_text("another drawing")
        s.put()
        self.assertEqual((app / "Contents/Resources/icon.icns").read_text(), "another drawing")
        self.assertGreater(app.stat().st_mtime, 1)
        self.assertEqual(len(self.ran), 2)

    def dock(self, s, out: str) -> list[dict]:
        """Stands in for the Dock's own list. Gives back what was brought into it."""
        new: list[dict] = []

        def run(*a, **k):
            self.ran.append(list(a))
            if a[:2] == ("defaults", "export"):
                return 0, out
            if a[:2] == ("defaults", "import"):
                new.append(plistlib.loads(Path(a[3]).read_bytes()))
            return 0, ""
        s.run = run
        self.ran.clear()
        return new

    def test_on_a_mac_the_icon_stands_in_the_dock(self):
        """That is where a person looks for an app. Everything else in the Dock stays as it is."""
        s, app = self.svc_(I.Mac), self.me / f"Applications/{NAME}.app"
        safari = {"tile-type": "file-tile", "tile-data": {"file-label": "Safari", "book": b"\0\1\2", "file-data": {"_CFURLString": "file:///Applications/Safari.app/", "_CFURLStringType": 15}}}
        have = {"tilesize": 48.5, "autohide": True, "persistent-apps": [safari, {"tile-type": "spacer-tile", "tile-data": {}}], "persistent-others": []}
        new = self.dock(s, "2026-12-31 12:00 defaults[7] a word of warning\n" + plistlib.dumps(have).decode())
        self.assertTrue(s.pin())
        self.assertEqual({k: v for k, v in new[0].items() if k != "persistent-apps"}, {k: v for k, v in have.items() if k != "persistent-apps"})
        *before, tile = new[0]["persistent-apps"]
        self.assertEqual(before, have["persistent-apps"])
        self.assertEqual((tile["tile-type"], tile["tile-data"]["file-label"], tile["tile-data"]["file-data"]), ("file-tile", NAME, {"_CFURLString": app.as_uri() + "/", "_CFURLStringType": 15}))
        self.assertEqual([c[:2] for c in self.ran], [["defaults", "export"], ["defaults", "import"], ["killall", "Dock"]], "the Dock reads its list only when it starts")
        self.assertEqual([p.name for p in self.p.root.glob(".dock*")], [], "nothing is left behind")

    def test_a_dock_that_needs_nothing_is_left_alone(self):
        s, app = self.svc_(I.Mac), self.me / f"Applications/{NAME}.app"
        by_hand = {"persistent-apps": [{"tile-type": "file-tile", "tile-data": {"file-data": {"_CFURLString": str(app), "_CFURLStringType": 0}}}]}
        for out, there in ((plistlib.dumps(by_hand).decode(), True), (plistlib.dumps({"tilesize": 48}).decode(), False), ("The domain/default pair of (com.apple.dock) does not exist", False), ("<?xml version='1.0'?><plist><dict>", False)):
            new = self.dock(s, out)
            self.assertEqual((s.pin(), new, [c[0] for c in self.ran]), (there, [], ["defaults"]), out[-90:])

    def test_the_icon_leaves_the_dock_with_the_app(self):
        s, app = self.svc_(I.Mac), self.me / f"Applications/{NAME}.app"
        chess, ours = ({"tile-type": "file-tile", "tile-data": {"file-data": {"_CFURLString": x, "_CFURLStringType": 15}}} for x in ("file:///System/Applications/Chess.app/", app.as_uri() + "/"))
        new = self.dock(s, plistlib.dumps({"persistent-apps": [ours, chess]}).decode())
        s.remove()
        self.assertEqual(new, [{"persistent-apps": [chess]}])
        self.assertIn(["killall", "Dock"], self.ran)
        self.assertFalse(app.exists())

    def ini(self, f: Path) -> configparser.ConfigParser:
        c = configparser.ConfigParser(interpolation=None, strict=True, delimiters=("=",))
        c.optionxform = str
        c.read(f, "utf-8")
        return c

    def test_it_starts_by_itself_on_linux_with_systemd(self):
        s = self.svc_(I.Systemd)
        u = self.ini(self.me / f".config/systemd/user/{SLUG}.service")
        self.assertEqual(u["Service"]["ExecStart"], '/bin/sh "' + str(self.p.start).replace("$", "$$") + '"', "systemd reads a dollar sign as a variable, and turns two back into one only behind the program")
        if shutil.which("systemd-analyze"):
            f = self.me / f".config/systemd/user/{SLUG}.service"
            for text, good in ((f.read_text(), True), (f.read_text().replace("/bin/sh ", ""), False)):
                f.write_text(text)
                r = subprocess.run(["systemd-analyze", "verify", "--user", "--man=no", str(f)], capture_output=True, text=True, env={**os.environ, "XDG_RUNTIME_DIR": str(self.me)})
                self.assertEqual(SLUG not in r.stdout + r.stderr, good, "what systemd's own checker says: " + r.stderr)
        self.assertEqual((u["Service"]["Restart"], u["Install"]["WantedBy"]), ("on-failure", "default.target"))
        self.icon()
        s.start()
        self.assertEqual([c[2] for c in self.ran], ["daemon-reload", "enable", "restart"])
        s.stop()
        self.assertEqual(self.ran[-1][2:], ["stop", SLUG])
        s.remove()
        self.assertEqual(list(self.me.glob(f".config/**/{SLUG}*")) + list(self.me.glob(f".local/**/{SLUG}*")), [])

    def test_without_help_from_the_computer_it_is_asked_to_end_at_once(self):
        s = self.svc_(I.Plain)
        for argv, ours in (([sys.executable, "-c", "import time; time.sleep(60)", "-m", "gateway", "--home", str(self.home)], True), ([sys.executable, "-c", "import time; time.sleep(60)", str(self.home)], False)):
            p = subprocess.Popen(argv)
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
            save(self.home / "gateway/state.json", {"pid": p.pid})
            s.stop()
            try:
                self.assertEqual((p.wait(0.6 if not ours else 5), ours), (-15, True))
            except subprocess.TimeoutExpired:
                self.assertFalse(ours, "another program that got the number later is left alone")

    def test_it_starts_by_itself_on_linux_without_systemd(self):
        self.svc_(I.Plain)
        self.icon()
        self.assertEqual(self.command(self.ini(self.me / f".config/autostart/{SLUG}.desktop")["Desktop Entry"]["Exec"]), [str(self.p.start)])

    def icon(self) -> None:
        d = self.ini(self.me / f".local/share/applications/{SLUG}.desktop")["Desktop Entry"]
        self.assertEqual((d["Type"], d["Name"], d["Terminal"]), ("Application", NAME, "false"))
        self.assertEqual(self.command(d["Exec"]), [str(self.p.open)])
        self.assertTrue(Path(d["Icon"]).exists())

    def command(self, text: str) -> list[str]:
        """The rules of the desktop entry specification: a quoted word, in it a backslash before " ` $ and backslash, and the whole value escaped once more."""
        value = text.replace("\\\\", "\\")
        self.assertRegex(value, r'^"(?:[^"`$\\]|\\["`$\\])*"$')
        return [re.sub(r'\\(["`$\\])', r"\1", value[1:-1])]


class Words(unittest.TestCase):
    def test_they_come_in_the_order_in_which_things_happened(self):
        """Written into a file or through a pipe, the reason must stand after what was being done, not before it."""
        code = "from gateway import install as I\ndef go(s, b):\n    s.say('Installing.')\n    raise I.Bad('It did not work.')\nI.Install.go = go\nI.Install.__init__ = lambda s, *a: setattr(s, 'say', print)\nraise SystemExit(I.main([]))"
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30,
                           env={k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"})
        self.assertEqual((r.returncode, r.stdout.split()), (1, "Installing. It did not work.".split()))


class Icons(unittest.TestCase):
    """Drawn by tools/icon.py."""

    def png(self, b: bytes) -> tuple[int, int]:
        self.assertEqual((b[:8], b[12:16], b[24:26]), (b"\x89PNG\r\n\x1a\n", b"IHDR", b"\x08\x06"), "eight bits for each colour, and transparency")
        return struct.unpack(">II", b[16:24])

    def mac(self) -> dict[str, bytes]:
        b = (ROOT / "packaging/icon.icns").read_bytes()
        self.assertEqual((b[:4], struct.unpack(">I", b[4:8])[0]), (b"icns", len(b)))
        at, seen = 8, {}
        while at < len(b):
            kind, n = b[at:at + 4].decode(), struct.unpack(">I", b[at + 4:at + 8])[0]
            seen[kind], at = b[at + 8:at + n], at + n
        return seen

    def points(self, b: bytes) -> list[list[bytes]]:
        """The picture itself: rows of points, each red, green, blue and how solid it is."""
        (w, h), at, data = self.png(b), 8, b""
        while at < len(b):
            n = struct.unpack(">I", b[at:at + 4])[0]
            data, at = data + (b[at + 8:at + 8 + n] if b[at + 4:at + 8] == b"IDAT" else b""), at + 12 + n
        raw, rows, last = zlib.decompress(data), [], bytearray(w * 4)
        for y in range(h):
            how, line = raw[y * (w * 4 + 1)], bytearray(raw[y * (w * 4 + 1) + 1:(y + 1) * (w * 4 + 1)])
            for i in range(w * 4):
                a, up, c = line[i - 4] if i > 3 else 0, last[i], last[i - 4] if i > 3 else 0
                line[i] = (line[i] + (0, a, up, (a + up) // 2, min((abs(up - c), 0, a), (abs(a - c), 1, up), (abs(a + up - 2 * c), 2, c))[2])[how]) % 256
            rows.append([bytes(line[i:i + 4]) for i in range(0, w * 4, 4)])
            last = line
        return rows

    def test_the_icon_for_a_mac_has_every_size(self):
        self.assertEqual({k: self.png(b)[0] for k, b in self.mac().items()}, {"ic11": 32, "ic12": 64, "ic07": 128, "ic13": 256, "ic08": 256, "ic14": 512, "ic09": 512, "ic10": 1024})

    def test_the_tile_stands_where_a_mac_puts_all_its_tiles(self):
        """824 of 1024 points, a round corner, and around it nothing but a soft shadow: beside its neighbours it is neither larger nor smaller."""
        p = self.points(self.mac()["ic07"])
        row, column = [q[3] for q in p[64]], [r[64][3] for r in p]
        for line in (row, column):
            self.assertEqual({line[14], line[64], line[113]}, {255})
            self.assertLess(max(line[:11] + line[118:]), 110)
        self.assertEqual({p[y][x][3] for y in (0, 127) for x in (0, 127)}, {0})
        self.assertLess(p[14][14][3], 90, "a corner is round")


    def test_its_edge_is_sharp_at_every_size(self):
        """The tile begins and ends with a whole point. Half a point would be a soft grey line around it, and newer Macs put a drawing that is not solid to its edge on a grey plate."""
        for kind, b in self.mac().items():
            p = self.points(b)
            m = len(p) // 2
            for line in (p[m], [r[m] for r in p]):
                solid = [i for i, x in enumerate(line) if x[3] == 255]
                self.assertEqual(len(solid), solid[-1] - solid[0] + 1, kind)
                self.assertEqual(solid[0], len(p) - 1 - solid[-1], f"{kind} stands in the middle")
                self.assertLess(max(line[solid[0] - 1][3], line[solid[-1] + 1][3]), 100, f"{kind}: only its shadow lies outside")

    def test_the_eye_can_be_made_out_in_a_list(self):
        """There a Mac shows it with 32 points. The upper lid against the tile above it: 3 to 1 is what a sign needs that must be recognized."""
        def bright(q: bytes) -> float:
            return sum(k * (v / 255 / 12.92 if v < 11 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), q))
        for b, top in ((self.mac()["ic11"], 4), ((ROOT / "web/icon-32.png").read_bytes(), 1)):  # the first row that is tile and nothing else
            p = self.points(b)
            for x in (11, 13, 16):
                lid = max(bright(p[y][x]) for y in range(top + 2, top + 6))
                self.assertGreaterEqual((lid + .05) / (bright(p[top][x]) + .05), 3)

    def test_the_icon_for_linux_has_the_right_size(self):
        self.assertEqual(self.png((ROOT / "packaging/icon.png").read_bytes()), (512, 512))

    def test_every_browser_gets_an_icon_it_can_show(self):
        """Safari before version 26 shows no drawing (SVG) in a tab, and takes a picture of its own for its start page and for the Dock. It rounds the corners itself: open ones would turn black."""
        links = {(m["rel"], m.get("sizes", "")): m["href"] for m in (dict(re.findall(r'(\w[\w-]*)="([^"]*)"', t)) for t in re.findall(r"<link [^>]*>", (ROOT / "web/index.html").read_text("utf-8"))) if "icon" in m["rel"]}
        self.assertEqual(links, {("icon", "32x32"): "/icon-32.png", ("icon", ""): "/icon.svg", ("apple-touch-icon", ""): "/icon-180.png"})
        self.assertEqual(self.png((ROOT / "web/icon-32.png").read_bytes()), (32, 32))
        self.assertEqual(self.png((ROOT / "web/icon-180.png").read_bytes()), (180, 180))
        self.assertEqual({q[3] for r in self.points((ROOT / "web/icon-180.png").read_bytes()) for q in r}, {255})

    def test_the_drawing_for_the_browser_is_small_and_complete(self):
        b = (ROOT / "web/icon.svg").read_bytes()
        self.assertLess(len(b), 12_000)
        names = {e.tag.split("}")[1] for e in ElementTree.fromstring(b).iter()}
        self.assertLessEqual(names, {"svg", "defs", "linearGradient", "radialGradient", "stop", "clipPath", "path", "circle", "g"}, "nothing that a page's rules would refuse, nothing fetched from elsewhere")
        ids = re.findall(rb'id="(\w+)"', b)
        self.assertEqual(set(ids), set(re.findall(rb"url\(#(\w+)\)", b)), "every part is there, and none is left over")
        self.assertEqual(len(ids), len(set(ids)))


class Script(unittest.TestCase):
    """install.sh, the only part that runs before there is anything of ours on the computer."""
    TEXT = (ROOT / "install.sh").read_text("utf-8") if (ROOT / "install.sh").exists() else ""

    def test_it_is_a_correct_script_that_does_nothing_when_cut_off(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(ROOT / "install.sh")], capture_output=True).returncode, 0)
        self.assertEqual(self.TEXT.rstrip().splitlines()[-1], 'main "$@"', "half a download must not do half of the work")
        self.assertIn("set -eu", self.TEXT)
        for n in range(200, len(self.TEXT) - 12, 331):
            r = subprocess.run([shutil.which("bash")], input=self.TEXT[:n], capture_output=True, text=True, env={"PATH": "/nowhere", "HOME": "/nowhere"}, timeout=10)
            self.assertEqual(r.stdout, "", f"cut off after {n} letters")

    def test_python_is_the_listed_one(self):
        py = parts.listed(ROOT / "packaging/parts.json")["programs"]["python"]
        for q in py["for"].values():
            self.assertIn(q["sha256"], self.TEXT)
            self.assertIn(q["url"].rsplit("/", 1)[1].replace("%2B", "+").split(f"{py['build']}-")[1].split("-install_only")[0], self.TEXT)
        self.assertIn(f"PYTHON={py['version']}", self.TEXT)
        self.assertIn(f"BUILD={py['build']}", self.TEXT)

    def test_the_folders_are_those_of_the_second_half(self):
        self.assertIn(f'root="$HOME/Library/Application Support/{SLUG}"', self.TEXT)
        self.assertIn(f'root="${{XDG_DATA_HOME:-$HOME/.local/share}}/{SLUG}"', self.TEXT)
        self.assertEqual(I.root("Darwin", Path("/Users/mai"), {}), Path(f"/Users/mai/Library/Application Support/{SLUG}"))
        self.assertEqual(I.root("Linux", Path("/home/mai"), {}), Path(f"/home/mai/.local/share/{SLUG}"))
        self.assertEqual(I.root("Linux", Path("/home/mai"), {"XDG_DATA_HOME": "/data"}), Path(f"/data/{SLUG}"))

    def test_the_line_in_the_guides_fetches_this_script(self):
        ref = re.search(r"^REF=(\S+)$", self.TEXT, re.M)[1]
        repo = re.search(r"^REPO=(\S+)$", self.TEXT, re.M)[1]
        line = f"curl -fsSL https://raw.githubusercontent.com/{repo}/{ref}/install.sh | bash"
        for f in ("README.md", "docs/OPERATOR.md"):
            self.assertIn(line, (ROOT / f).read_text("utf-8"), f)
        self.assertNotRegex(self.TEXT, r"(?m)^[^#\n]*\bsudo ", "it never asks for the administrator")


if __name__ == "__main__":
    unittest.main()
