"""The whole thing as it runs on a computer: one command, one address, the real app and its real workers. Updated, broken on purpose,
and brought back through the recovery page at the same address."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

from attn.core import Core
from attn.kernel import audit
from attn.kernel.clock import DAY
from gateway import pack
from gateway.releases import Releases, load, owner_card, save
from tests.support import HERE, PASS, above
from tests.test_package import Key
from tests.test_server import Web
from tools import release

ROOT = Path(__file__).resolve().parents[1]


def ports(n: int) -> list[int]:
    ss = [socket.socket() for _ in range(n)]
    for s in ss:
        s.bind(("127.0.0.1", 0))
    out = [s.getsockname()[1] for s in ss]
    for s in ss:
        s.close()
    return out


class WholeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="attn-whole-"))
        self.addCleanup(self.clean)
        self.port, self.inner = ports(2)
        self.proc = None
        self.start()

    def clean(self) -> None:
        self.halt()
        for r, _, _ in os.walk(self.home):
            os.chmod(r, 0o700)
        shutil.rmtree(self.home, ignore_errors=True)

    def start(self) -> None:
        dead = {k: "http://127.0.0.1:9" for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")}  # no outside world in a test
        self.log = open(self.home / "gateway.log", "ab")
        self.addCleanup(self.log.close)
        self.proc = subprocess.Popen([sys.executable, "-m", "gateway", "--home", str(self.home), "--port", str(self.port), "--app-port", str(self.inner)], cwd=ROOT, env={**os.environ, **dead, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}, stdout=self.log, stderr=self.log)
        self.web = Web(self.port)
        self.wait(lambda: self.state().get("pid") == self.proc.pid and self.state()["phase"] == "running", 40)  # not what a killed one left behind

    def halt(self, sig=signal.SIGTERM) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(sig)
            self.proc.wait(40)

    def state(self) -> dict:
        return load(self.home / "gateway/state.json") or {}

    def wait(self, f, s: float = 40, what: str = "") -> None:
        end = time.monotonic() + s
        while time.monotonic() < end:
            try:
                if f():
                    return
            except OSError:
                pass
            time.sleep(0.1)
        logs = {p.name: p.read_text(errors="replace")[-600:] for p in (self.home / "gateway/log").glob("*.log")}
        self.fail(f"Not within {s} s {what}: {json.dumps(self.state(), indent=1)[:2500]}\n{json.dumps(logs, indent=1)}\n{(self.home / 'gateway.log').read_text()[-800:]}")

    def version(self) -> str:
        s, b, _ = self.web.get("/api/session")
        return b.get("version", "") if s == 200 and isinstance(b, dict) else ""

    def owner(self) -> None:
        s, b, h = self.web.post("/api/setup", {"workspace": "My desk", "tz": "UTC", "name": "Owner", "login": "owner", "phrase": PASS, "again": PASS})
        self.assertEqual(s, 200, b)
        self.web.token, self.web.csrf, self.ws = h["Set-Cookie"].split("attn=")[1].split(";")[0], b["csrf"], b["workspace"]

    def core(self) -> Core:
        c = Core(self.home)
        self.addCleanup(c.close)
        return c

    def program(self) -> dict[str, bytes]:
        r = Releases(self.home, ROOT)
        f = r.folder(r.state()["active"])
        return {str(p.relative_to(f)): p.read_bytes() for p in f.rglob("*") if p.is_file()}

    def recovery(self, do: str, **kw) -> int:
        s, b, _ = self.web.get("/recovery")
        self.assertEqual(s, 200)
        t = re.search(rb'name="token" value="([^"]+)"', b)[1].decode()
        return self.web.ask("POST", "/recovery", raw=urllib.parse.urlencode({"token": t, "do": do, **kw}).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"})[0]


class SwitchedOff(WholeCase):
    def test_off_from_the_page_and_on_again(self):
        self.owner()
        s, b, _ = self.web.post(f"/api/w/{self.ws}/do/app.quit", {})
        self.assertEqual((s, b.get("off")), (200, True), b)
        self.assertEqual(self.proc.wait(30), 0, "whoever watches over it (launchd, systemd) starts it again only after a fault")
        with self.assertRaises(OSError):
            self.web.get("/api/session")
        self.start()
        self.wait(lambda: self.version() == HERE)


class RenewedFromThePage(WholeCase):
    """Nothing but the web address: a person hands in a file and signs. The app rehearses it, and the real supervisor switches, and switches back."""

    def do(self, action: str, /, **body) -> dict:
        s, b, _ = self.web.post(f"/api/w/{self.ws}/do/{action}", body)
        self.assertEqual(s, 200, (action, b))
        return b

    def change(self, cid: str) -> dict:
        s, b, _ = self.web.get(f"/api/w/{self.ws}/change/{cid}")
        return b if s == 200 else {}

    def test_hand_in_rehearse_sign_run_and_back(self):
        self.owner()
        core = self.core()
        with core.store.tx() as c:
            job = core.jobs.enqueue(c, self.ws, "backup.whole", "a job that waits", {}, not_before=core.clock.now() + 30 * DAY)[0]
        pub, files, n = Key(), self.program(), core.store.schema_version() + 1
        files[f"attn/migrations/{n:04d}_note.sql"] = b"CREATE TABLE note_of_the_new_version(id TEXT PRIMARY KEY) STRICT;\n"
        p = self.home / "new.attnpkg"
        release.app(p, files, "0" * 40, pub, publisher="maker", version=above(1), number=2, title="A place for notes", migrations=[{"n": n, "undo": "code"}])
        s, b, _ = self.web.ask("POST", f"/api/w/{self.ws}/upload", raw=p.read_bytes(), headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(s, 200, b)
        cid = self.do("update.take", upload=b["upload"])["change"]
        self.do("update.trust", publisher="maker", name="Maker", key=pub.public.hex(), days=30, phrase=PASS, change=cid)
        self.do("update.rehearse", id=cid)
        self.wait(lambda: self.change(cid).get("state") in ("rehearsed", "failed"), 150, "for the rehearsal")
        v = self.change(cid)
        self.assertEqual(v["state"], "rehearsed", v["evidence"]["rehearsal"]["tests"])
        self.assertGreater(int(next(t["detail"] for t in v["evidence"]["rehearsal"]["tests"] if t["id"] == "protected").split(" ")[0]), 100)
        self.assertEqual(self.version(), HERE, "the app went on working, unchanged")

        self.do("update.approve", id=cid, when="now", phrase=PASS)
        self.wait(lambda: self.version() == above(1), 60, "for the new version")
        self.wait(lambda: self.change(cid).get("state") == "active", 30, "for the report of the supervisor")
        self.assertGreater(self.change(cid)["evidence"]["outcome"]["down_ms"], 0)
        self.assertEqual(core.store.val("SELECT count(*) FROM note_of_the_new_version"), 0, "the data has its new form")
        self.assertTrue(self.web.get("/api/session")[1]["signed_in"])

        self.do("update.back", id=cid, phrase=PASS)
        self.wait(lambda: self.version() == HERE, 60, "for the way back")
        self.wait(lambda: self.change(cid).get("state") == "undone", 30, "for the report of the way back")
        self.assertEqual(core.store.val("SELECT state FROM job WHERE id=?", job), "queued")
        self.assertLessEqual({r["cause_key"] for r in core.store.all("SELECT cause_key FROM incident WHERE state<>'resolved'")}, {"internet"}, "a test has no outside world, and the app says so once")
        self.assertEqual(audit.verify(core.store.c)["ok"], True)
        self.assertEqual([r["action"] for r in core.store.all("SELECT action FROM audit WHERE ref=? ORDER BY seq", cid)], [f"change.{k}" for k in ("taken", "recognised", "rehearsing", "rehearsed", "signed", "asked_for", "installed", "asked_for", "went_back")])


class BreakAndRecover(WholeCase):
    def test_a_broken_update_is_taken_back_at_the_same_address(self):
        self.owner()
        core = self.core()
        t = core.auth.login("owner", PASS, "test")["token"]
        now = core.clock.now()
        me = core.auth.session(t)["principal_id"]
        g = core.auth.issue_grant(t, PASS, self.ws, me, "approve", "*", environment="test", visibility=["private"], languages=["en"], limits={"per_day": 1, "total": 1}, starts_at=now, expires_at=now + DAY)
        core.auth.revoke_grant(t, self.ws, g["id"], "test")
        with core.store.tx() as c:
            job = core.jobs.enqueue(c, self.ws, "backup.whole", "a job that waits", {}, not_before=now + 30 * DAY)[0]
        decisions = core.store.val("SELECT max(seq) FROM audit")
        good = self.web.get("/js/main.js")[1]

        # a version whose interface does not work, although every file is there
        pub, files = Key(), self.program()
        files["web/js/main.js"] = b"throw new Error('broken on purpose');\n"
        n = core.store.schema_version() + 1
        files[f"attn/migrations/{n:04d}_note.sql"] = b"CREATE TABLE note_of_the_new_version(id TEXT PRIMARY KEY) STRICT;\n"
        p = self.home / "new.attnpkg"
        d = release.app(p, files, "0" * 40, pub, publisher="maker", version=above(), number=2, title="A broken interface", migrations=[{"n": n, "undo": "code"}])
        save(self.home / "releases/trust.json", core.auth.sign_release(t, PASS, self.ws, {"schema": pack.TRUST, "version": 1, "at": now, "publishers": [{"id": "maker", "name": "Maker", "public": pub.public.hex(), "kinds": ["app"], "until": now + DAY}]}))
        r = Releases(self.home, ROOT)
        self.assertEqual(r.add(p)["digest"], d)
        ask = {"schema": pack.APPROVAL, "action": "activate", "package": d, "install": owner_card(self.home)["install"], "scope": "installation", "from": r.state()["active"], "at": now, "until": now + DAY}
        save(self.home / "gateway/ask.json", {"id": "one", "do": "activate", "package": d, "approval": core.auth.sign_release(t, PASS, self.ws, ask)})
        self.wait(lambda: (self.state().get("last") or {}).get("id") == "one", 60, "for the update")
        self.assertTrue(self.state()["last"]["ok"], self.state()["last"])
        self.assertEqual((self.version(), self.web.get("/js/main.js")[1]), (above(), files["web/js/main.js"]))

        # the operator sees a dead page, opens /recovery at the same address, and goes back
        self.assertEqual(self.recovery("back", phrase="not the passphrase"), 303)
        self.assertEqual(self.version(), above())
        self.assertEqual(self.recovery("back", phrase=PASS), 303)
        self.wait(lambda: self.state()["phase"] == "running" and self.version() == HERE, 60, "for the way back")
        self.assertEqual(self.web.get("/js/main.js")[1], good)

        # nothing is lost, nothing is revived
        s, b, _ = self.web.get("/api/session")
        self.assertTrue(b["signed_in"], "the same browser is still signed in")
        self.assertEqual(core.store.val("SELECT state FROM job WHERE id=?", job), "queued")
        self.assertIsNotNone(core.store.val("SELECT revoked_at FROM grant_ WHERE id=?", g["id"]))
        self.assertGreaterEqual(core.store.val("SELECT max(seq) FROM audit"), decisions)
        self.assertTrue(audit.verify(core.store.c)["ok"])
        self.assertEqual(core.store.val("SELECT count(*) FROM op"), 0)
        self.assertEqual(core.store.schema_version(), n, "the newer data stays; the older version works with it")

        # the power goes off: programs left behind do not block the next start
        left = [x["pid"] for x in self.state()["parts"].values()]
        self.halt(signal.SIGKILL)
        self.start()
        self.assertEqual(self.version(), HERE)
        self.assertFalse(set(left) & {x["pid"] for x in self.state()["parts"].values()})


class StopAndBackup(WholeCase):
    def test_stop_and_a_backup_on_a_new_computer(self):
        self.owner()
        d = Path(tempfile.mkdtemp(prefix="attn-bk-"))
        self.addCleanup(shutil.rmtree, d, True)
        core = self.core()
        core.backup.protect(PASS, d)
        core.backup.make()
        self.assertEqual(self.recovery("stop"), 303)
        s, b, _ = self.web.get(f"/api/w/{self.ws}/state")
        self.assertTrue(b["stop"]["stopped"], "the app shows the stop that was pressed outside it")
        core.close()
        self.halt()

        # another computer: an empty folder, the same address, no owner yet
        self.home = Path(tempfile.mkdtemp(prefix="attn-new-"))
        self.start()
        self.assertTrue(self.web.get("/api/session")[1]["setup"], "nobody owns this computer yet")
        self.assertEqual(self.recovery("restore", folder=str(d), phrase="not the passphrase"), 303)
        self.wait(lambda: (self.state().get("last") or {}).get("do") == "restore", 60)
        self.assertFalse(self.state()["last"]["ok"])
        self.assertEqual(self.recovery("restore", folder=str(d), phrase=PASS), 303)
        self.wait(lambda: (self.state().get("last") or {}).get("ok") and self.state()["phase"] == "running", 60)
        w = Web(self.port).login("owner")
        s, b, _ = w.get("/api/session")
        self.assertEqual((b["mode"], b["workspaces"][0]["id"]), ("recovering", self.ws))
        self.assertTrue(w.get(f"/api/w/{self.ws}/state")[1]["stop"]["stopped"])


if __name__ == "__main__":
    unittest.main()
