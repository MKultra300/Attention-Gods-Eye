"""The app brings its own newest version: where it looks, what it takes, who may say so, and what happens when it does not work."""
from __future__ import annotations

import http.server
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from attn import tasks
from attn.change.newer import Newer
from attn.kernel.clock import HOUR, MINUTE
from attn.kernel.errors import Conflict, Denied
from gateway import install as I
from gateway import pack, renew
from gateway.parts import Bad
from gateway.releases import Releases, load, save
from tests.support import PASS, CoreCase
from tests.test_keeper import KeeperCase as _Keeper
from tests.test_server import Served as _Served

ROOT = Path(__file__).resolve().parents[1]
SLUG = (ROOT / "attn/brand.py").read_text("utf-8")
NEWS = "<!-- class: REFERENCE -->\n# What is new\n\n## 1.0.9\n\n* Share with **one** press.\n* It learns.\n\n## 1.0.8\n\n* The globe.\n\n## 1.0.7\n\n* Old.\n"


class Shelf(http.server.ThreadingHTTPServer):
    """Stands in for the place the app came from."""
    daemon_threads = True

    def __init__(self) -> None:
        self.files, self.asked, self.cut = {}, [], 0
        super().__init__(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    @property
    def list(self) -> dict:
        at = f"http://127.0.0.1:{self.server_address[1]}"
        return {"repo": "one/app", "refs": ["work", "main"], "version": at + "/{repo}/{ref}/VERSION", "news": at + "/{repo}/{ref}/docs/NEWS.md", "archive": at + "/{repo}/tar.gz/{ref}"}


class Answer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        s = self.server
        s.asked.append(self.path)
        b = s.files.get(self.path)
        if b is None:
            return self.send_error(404)
        if isinstance(b, str) and b.startswith("->"):
            self.send_response(302)
            self.send_header("Location", b[2:].strip())
            return self.end_headers()
        b = b.encode() if isinstance(b, str) else b
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if s.cut:
            s.cut -= 1
            b = b[:len(b) // 2]
        self.wfile.write(b)


def archive(version: str = "1.0.9", script: str = 'echo "root=$ATTN_ROOT with $*"\n', more: dict | None = None, lack: tuple = (), extra: list[tarfile.TarInfo] = ()) -> bytes:
    """What the address gives for the whole program: one folder with everything in it."""
    files = {"VERSION": version + "\n", "install.sh": "#!/bin/bash\n" + script, "attn/__init__.py": "", "attn/brand.py": SLUG, "web/index.html": "<html>", "gateway/__main__.py": "", "gateway/install.py": "", **(more or {})}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for n, x in files.items():
            if n not in lack:
                m, b = tarfile.TarInfo(f"app-work/{n}"), x.encode()
                m.size = len(b)
                t.addfile(m, io.BytesIO(b))
        for m in extra:
            t.addfile(m)
    return out.getvalue()


class Shelved(unittest.TestCase):
    def setUp(self) -> None:
        self.shelf = Shelf()
        self.addCleanup(self.shelf.server_close)
        self.addCleanup(self.shelf.shutdown)
        self.dir = Path(tempfile.mkdtemp(prefix="attn-renew-")).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root, self.home, self.rests = self.dir / "it's $here", self.dir / "home", []
        self.root.mkdir()

    def put(self, ref: str = "work", version: str = "1.0.9", news: str | None = NEWS, **k) -> None:
        f = self.shelf.files
        f[f"/one/app/{ref}/VERSION"], f[f"/one/app/tar.gz/{ref}"] = version + "\n", archive(version, **k)
        if news:
            f[f"/one/app/{ref}/docs/NEWS.md"] = news


class Look(Shelved):
    def test_a_newer_version_and_what_is_new_in_it(self):
        self.put()
        d = renew.look(self.shelf.list, "1.0.7")
        self.assertEqual((d["version"], d["ref"], d["news"]), ("1.0.9", "work", ["Share with one press.", "It learns.", "The globe."]))
        self.assertEqual(renew.look(self.shelf.list, "1.0.8")["news"], ["Share with one press.", "It learns."])

    def test_when_its_own_line_of_work_is_gone_it_asks_the_main_one(self):
        self.put("main", "1.2.0", news=None)
        d = renew.look(self.shelf.list, "1.0.7")
        self.assertEqual((d["version"], d["ref"], d["news"]), ("1.2.0", "main", []))

    def test_what_is_no_version_is_said_and_not_believed(self):
        for text in ("<html>Sign in</html>", "1.0", "x" * 100_000, "1.0.9; rm -rf /"):
            self.put(version=text)
            with self.assertRaises(Bad, msg=text[:20]) as e:
                renew.look(self.shelf.list, "1.0.7")
            self.assertIn("no version", e.exception.text)
        self.shelf.files.clear()
        with self.assertRaises(Bad) as e:
            renew.look(self.shelf.list, "1.0.7")
        self.assertIn("nothing", e.exception.text)

    def test_it_never_asks_over_an_open_line(self):
        for to in ("http://example.org/VERSION", "file:///etc/passwd", "ftp://example.org/x"):
            with self.assertRaises(Bad):
                renew.look({**self.shelf.list, "version": to}, "1.0.7")
            self.shelf.files["/one/app/work/VERSION"] = f"-> {to}"
            with self.assertRaises(Bad):
                renew.look(self.shelf.list, "1.0.7")

    def test_the_place_is_the_one_the_installation_line_uses(self):
        d, sh = renew.source(ROOT / "packaging/parts.json"), (ROOT / "install.sh").read_text("utf-8")
        self.assertIn(f"\nREPO={d['repo']}\nREF={d['refs'][0]}\n", sh)
        self.assertEqual(d["refs"], ["main"], "everybody gets the main version, never one that is still being worked on")
        self.assertEqual(d["archive"], "https://codeload.github.com/{repo}/tar.gz/refs/heads/{ref}")
        self.assertTrue(all(d[k].startswith("https://raw.githubusercontent.com/{repo}/{ref}/") for k in ("version", "news")))
        self.assertTrue((ROOT / d["news"].partition("{ref}/")[2]).exists())


class Bring(Shelved):
    """The half that works outside the app, while the app is replaced."""

    def bring(self, want: str = "1.0.9") -> dict:
        renew.bring(self.shelf.list, self.root, self.home, "ask-1", want, pause=self.rests.append)
        return load(self.home / "gateway/renew.json")

    def test_it_runs_the_installer_of_the_new_version(self):
        self.put()
        s = self.bring()
        self.assertEqual((s["id"], s["phase"], s["version"], s["text"]), ("ask-1", "done", "1.0.9", ""))
        self.assertIn(f"root={self.root} with --no-browser", (self.home / "gateway/log/renew.log").read_text())
        self.assertEqual(list(self.root.iterdir()), [], "nothing of it is left lying about")

    def test_one_that_came_out_since_is_taken_as_well_and_an_older_one_is_not(self):
        self.put(version="1.1.0")
        self.assertEqual(self.bring()["version"], "1.1.0")
        self.put(version="1.0.8", script=f"touch '{self.dir}/ran'\n")
        s = self.bring()
        self.assertEqual((s["phase"], (self.dir / "ran").exists()), ("failed", False))
        self.assertIn("1.0.8", s["text"])

    def test_what_the_installer_says_is_the_reason(self):
        self.put(script="echo 'Installing 1.0.9.'\nprintf '\\nThe app needs 1 GB on this disk.\\n\\n  more for experts\\n' >&2\nexit 1\n")
        s = self.bring()
        self.assertEqual((s["phase"], s["text"]), ("failed", "The app needs 1 GB on this disk."))

    def test_a_broken_line_is_tried_again(self):
        self.put()
        self.shelf.cut = 2
        self.assertEqual((self.bring()["phase"], len(self.rests)), ("done", 2))
        self.shelf.cut = 99
        s = self.bring()
        self.assertEqual(s["phase"], "failed")
        self.assertIn("127.0.0.1", s["text"])

    def test_something_else_in_its_place_is_not_run(self):
        ran = f"touch '{self.dir}/ran'\n"
        out, link = tarfile.TarInfo("app-work/../../evil"), tarfile.TarInfo("app-work/attn/link")
        link.type, link.linkname = tarfile.SYMTYPE, "../../../../etc"
        for n, k in {"no installer": {"lack": ("install.sh",)}, "another program": {"more": {"attn/brand.py": 'SLUG = "other-app"\n'}}, "a way out": {"extra": [out]}, "a link out": {"extra": [link]}}.items():
            with self.subTest(n):
                self.put(script=ran, **k)
                self.assertEqual(self.bring()["phase"], "failed")
        self.shelf.files["/one/app/tar.gz/work"] = b"<html>not an archive</html>"
        self.assertEqual(self.bring()["phase"], "failed")
        self.assertFalse((self.dir / "ran").exists() or (self.dir / "evil").exists() or list(self.root.iterdir()))

    def test_no_more_than_a_program_can_need(self):
        self.put(more={"assets/big": "0" * 3_000_000})
        with mock.patch.object(renew, "ROOM", 2_000_000):
            self.assertEqual(self.bring()["phase"], "failed")


class Apart(Shelved):
    """What replaces the app must not end with it."""

    def service(self, kind: type, run=lambda *a, **k: (0, "")) -> I.Service:
        return kind(I.Place(self.root, self.home, self.dir), run)

    def test_it_goes_on_when_the_one_that_started_it_ends(self):
        log = self.dir / "log"
        self.assertTrue(self.service(I.Plain).apart([sys.executable, "-c", "import os; print(os.getsid(0) == os.getpid(), os.environ['WORD'])"], log, {"WORD": "said"}))
        end = time.monotonic() + 10
        while not log.read_text().strip() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(log.read_text().split(), ["True", "said"], "a session of its own")

    def test_systemd_ends_everything_the_app_started_so_it_is_asked_itself(self):
        seen = []
        s = self.service(I.Systemd, lambda *a, **k: (seen.append(a), (0, ""))[1])
        self.assertTrue(s.apart(["/a b/python", "-m", "x"], self.dir / "log", {"PYTHONPATH": "/p"}))
        a = seen[0]
        self.assertEqual((a[:2], a[-4:]), (("systemd-run", "--user"), ("--", "/a b/python", "-m", "x")))
        self.assertIn("--setenv=PYTHONPATH=/p", a)
        self.assertFalse(self.service(I.Systemd, lambda *a, **k: (127, "")).apart(["x"], self.dir / "log", {}), "otherwise the app would go and nobody would bring it back")

    def test_only_what_the_installer_put_here_can_renew_itself(self):
        app = self.root / "app-1.0.0-abc"
        app.mkdir()
        self.assertIsNone(renew.ready(app, self.home), "a copy that somebody started from a folder")
        save(self.root / "installed.json", {"schema": "attn.installed.v1", "home": str(self.dir / "other")})
        self.assertIsNone(renew.ready(app, self.home), "the work of another one")
        save(self.root / "installed.json", {"schema": "attn.installed.v1", "home": str(self.home)})
        got = []
        go = renew.ready(app, self.home, lambda p: mock.Mock(apart=lambda *a: (got.append(a), True)[1]))
        self.assertEqual(go("ask-1", "1.0.9"), "")
        cmd, log, env = got[0]
        self.assertEqual((cmd[1:4], cmd[4:], env["PYTHONPATH"]), (["-P", "-m", "gateway.renew"], ["--root", str(self.root), "--home", str(self.home), "--id", "ask-1", "--want", "1.0.9"], str(app)))
        self.assertEqual(load(self.home / "gateway/renew.json")["phase"], "fetching")
        go = renew.ready(app, self.home, lambda p: mock.Mock(apart=lambda *a: False))
        self.assertIn("installation line", go("ask-2", "1.0.9"))
        self.assertEqual(load(self.home / "gateway/renew.json")["phase"], "failed")

    def test_the_script_puts_it_where_the_app_is(self):
        sh = (ROOT / "install.sh").read_text("utf-8")
        self.assertEqual(sh.count("  command -v curl"), 1)
        sh = sh.replace("  command -v curl", '  echo "root=$root"; exit 0\n  command -v curl')
        for env, want in (({"ATTN_ROOT": "/some where/else"}, "/some where/else"), ({}, str(I.root(platform.system(), Path("/me"), {})))):
            r = subprocess.run(["bash", "-c", sh], env={"HOME": "/me", "PATH": os.environ["PATH"], **env}, capture_output=True, text=True, timeout=20)
            self.assertIn(f"root={want}\n", r.stdout, r.stderr)


class Supervised(_Keeper):
    """The supervisor asks for the owner's signature before anything is fetched."""

    def test_only_with_the_owners_signature_for_this_version(self):
        k, got = self.run_it(), []
        self.assertFalse(k.view()["renews"])
        ask = lambda i, doc, v="1.0.9": save(self.home / "gateway/ask.json", {"id": i, "do": "renew", "version": v, "approval": doc})
        yes = lambda v="1.0.9", key=None: self.approve("", key, action="renew", version=v)
        said = lambda i: (self.wait(lambda: (k.view()["last"] or {}).get("id") == i), k.view()["last"])[1]
        ask("early", yes())
        self.assertFalse(said("early")["ok"], "this one cannot renew itself")
        k.renew = lambda i, v: (got.append((i, v)), "")[1]
        self.assertTrue(k.view()["renews"])
        for i, doc in (("other", yes("1.0.8")), ("stranger", yes(key=self.publisher)), ("none", None), ("switch", self.approve("", version="1.0.9"))):
            ask(i, doc)
            self.assertEqual((said(i)["ok"], got), (False, []), i)
        ask("good", yes())
        self.assertEqual((said("good")["ok"], got, self.version()), (True, [("good", "1.0.9")], "1.0.0"), "the app goes on while it is fetched")
        k.renew = lambda i, v: "This computer does not let it."
        ask("not", yes())
        self.assertEqual((said("not")["ok"], said("not")["text"]), (False, "This computer does not let it."))


class Says(CoreCase):
    """Inside the app: every hour it looks, the owner says yes, and what came of it is written down."""

    def setUp(self) -> None:
        super().setUp()
        self.found = {"version": "9.1.0", "ref": "work", "news": ["Share with one press."]}
        p = mock.patch.object(renew, "look", side_effect=lambda *a: self.found if isinstance(self.found, dict) else (_ for _ in ()).throw(self.found))
        self.looks = p.start()
        self.addCleanup(p.stop)
        self.n = Newer(self.core)
        self.supervisor()

    def supervisor(self, renews: bool = True, **last) -> None:
        save(self.home / "gateway/state.json", {"at": self.clock.now(), "phase": "running", "renews": renews, "last": last or None})

    def way(self, phase: str, text: str = "") -> None:
        save(self.home / "gateway/renew.json", {"id": self.ask()["id"], "phase": phase, "version": "9.1.0", "text": text, "at": self.clock.now()})

    def ask(self) -> dict:
        return load(self.home / "gateway/ask.json") or self.asked

    def line(self) -> dict | None:
        r = self.core.store.one("SELECT * FROM inbox WHERE dedupe='newer' AND resolved_at IS NULL")
        return {**dict(r), "next": json.loads(r["next_action"])} if r else None

    def yes(self) -> None:
        self.n.ask(self.sess["token"], PASS, self.ws)
        self.asked = self.ask()

    def test_it_says_once_that_a_newer_version_is_there(self):
        self.n.look()
        self.n.look()
        x = self.line()
        self.assertEqual((x["title"], x["cause"], x["next"]["do"]), ("Version 9.1.0 is ready", "Share with one press.", "update.renew"))
        v = self.n.view()
        self.assertEqual((v["newer"], v["can"], v["why"], v["at"]), ("9.1.0", True, "", self.clock.now()))
        self.found = {**self.found, "version": self.n.running(), "news": []}
        self.n.look()
        self.assertEqual((self.line(), self.n.view()["newer"]), (None, ""), "it is the newest itself now")

    def test_no_internet_is_no_alarm(self):
        self.n.look()
        self.found = Bad("github.com cannot be reached. Is this computer connected to the internet?", True)
        self.n.look()
        v = self.n.view()
        self.assertEqual((v["newer"], v["why"][:10], self.line() is not None), ("9.1.0", "github.com", True), "what was known stays known")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident"), 0)

    def test_a_copy_that_cannot_renew_itself_does_not_even_ask(self):
        self.supervisor(renews=False)
        self.assertFalse(self.n.view()["can"])
        self.n.look()
        self.assertEqual((self.looks.call_count, self.line()), (0, None))

    def test_by_itself_it_asks_every_hour(self):
        """The chores that call it run every hour, sometimes some seconds early, and once more after every start."""
        for minutes, times in ((0, 1), (30, 1), (29, 2), (60, 3)):
            self.clock.advance(minutes * MINUTE)
            self.supervisor()
            tasks.data_purge(self.core, {"payload": {}})
            self.assertEqual(self.looks.call_count, times, f"{minutes} more minutes")

    def test_the_owner_signs_and_the_supervisor_accepts_exactly_that(self):
        with self.assertRaises(Conflict):
            self.yes()  # nothing newer is known
        self.n.look()
        with self.assertRaises(Denied):
            self.n.ask(self.sess["token"], "wrong wrong wrong", self.ws)
        self.assertIsNone(load(self.home / "gateway/ask.json"))
        self.yes()
        a, r = self.ask(), Releases(self.home, self.home, self.clock.now)
        self.assertEqual((a["do"], a["version"]), ("renew", "9.1.0"))
        self.core.hand_over()
        r.signed(a["approval"], "renew", version="9.1.0")
        with self.assertRaises(pack.Refused):
            r.signed(a["approval"], "renew", version="9.2.0")
        self.clock.advance(20 * MINUTE)
        with self.assertRaises(pack.Refused, msg="a yes from this morning brings nothing in tonight"):
            r.signed(a["approval"], "renew", version="9.1.0")

    def test_on_its_way_in_and_there(self):
        self.n.look()
        self.yes()
        with self.assertRaises(Conflict):
            self.yes()
        (self.home / "gateway/ask.json").unlink()
        self.way("fetching")
        self.n.watch()
        self.assertEqual(self.n.view()["way"]["phase"], "fetching")
        with self.assertRaises(Conflict, msg="it is on its way already"):
            self.n.ask(self.sess["token"], PASS, self.ws)
        self.way("done")
        with mock.patch.object(Newer, "running", return_value="9.1.0"):
            self.n.watch()
            self.assertEqual((self.line(), self.n.view()["way"], self.n.view()["newer"]), (None, None, ""))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='app.renewed'"), 1)
        self.n.watch()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='app.renewed'"), 1)

    def test_when_it_does_not_work_the_reason_stands_beside_the_button(self):
        for n, end in enumerate((lambda: self.way("failed", "The app needs 1 GB on this disk."), lambda: self.supervisor(id=self.asked["id"], ok=False, text="The owner has not signed this."), lambda: (self.way("installing"), self.clock.advance(40 * MINUTE)))):
            with self.subTest(n):
                self.supervisor()
                self.n.look()
                self.yes()
                (self.home / "gateway/ask.json").unlink()
                end()
                self.n.watch()
                x, v = self.line(), self.n.view()
                self.assertEqual((x["title"], x["next"]["do"], v["way"]), ("Version 9.1.0 did not go in", "update.renew", None))
                self.assertEqual(x["cause"], v["failed"])
                self.assertTrue(("1 GB" in x["cause"], "signed" in x["cause"], "interrupted" in x["cause"])[n], x["cause"])
                (self.home / "gateway/renew.json").unlink(missing_ok=True)


class Pressed(_Served):
    def setUp(self) -> None:
        super().setUp()
        save(self.home / "gateway/state.json", {"at": self.clock.now(), "phase": "running", "renews": True})
        p = mock.patch.object(renew, "look", return_value={"version": "9.1.0", "ref": "work", "news": ["Share with one press."]})
        p.start()
        self.addCleanup(p.stop)

    def test_look_and_update_by_two_buttons(self):
        s, r, _ = self.do("update.look", {})
        self.assertEqual((s, r["said"]), (200, "Version 9.1.0 is ready."))
        s, d, _ = self.web.get(f"{self.W}/changes")
        self.assertEqual((d["updates"]["app"]["newer"]["newer"], d["updates"]["app"]["newer"]["news"]), ("9.1.0", ["Share with one press."]))
        s, f, _ = self.web.get(f"{self.W}/form/update.renew")
        self.assertIn("9.1.0", json.dumps(f))
        s, r, _ = self.do("update.renew", {"phrase": "wrong wrong wrong"})
        self.assertEqual(s, 403)
        s, r, _ = self.do("update.renew", {"phrase": PASS})
        self.assertEqual(s, 200, r)
        self.assertEqual(load(self.home / "gateway/ask.json")["do"], "renew")

    def test_only_the_owner_brings_a_version_in(self):
        self.do("update.look", {})
        self.person("operator")
        web = self.browser("operator")
        self.assertEqual(self.do("update.look", {}, web)[0], 200)
        self.assertEqual(self.do("update.renew", {"phrase": PASS}, web)[0], 403)
        self.assertIsNone(load(self.home / "gateway/ask.json"))


del _Keeper, _Served

if __name__ == "__main__":
    unittest.main()
