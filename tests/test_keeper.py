"""The supervisor: restarts what dies, notices what hangs, switches versions with a way back, and never loses the data on the way."""
from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from gateway import keeper as K
from gateway import pack
from gateway.releases import load, save

from .test_releases import BASE, ReleaseCase

# A stand-in for the app: answers like it, has a small database with a schema number, and can be told to misbehave by the version's files.
MINI = b'''
import http.server, json, os, sqlite3, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
V = (HERE / "VERSION").read_text().strip()
args = sys.argv[1:]
home, cmd = Path(args[args.index("--home") + 1]), next(a for a in args if a in ("serve", "work"))
db = sqlite3.connect(home / "attention.db", isolation_level=None, timeout=5)
PLAN = json.loads((HERE / "attn/plan.json").read_text())
if PLAN.get("crash") in ("all", cmd): sys.exit("told to crash")
have = db.execute("PRAGMA user_version").fetchone()[0]
if have > PLAN["schema"] and have > int(os.environ.get("ATTN_SCHEMA_OK", 0)): sys.exit("newer data")
db.execute("CREATE TABLE IF NOT EXISTS heartbeat(name TEXT PRIMARY KEY, kind TEXT, pid INT, at INT, every_ms INT, detail TEXT)")
db.execute("CREATE TABLE IF NOT EXISTS note(t TEXT)")
if have < PLAN["schema"]:
    db.execute(f"CREATE TABLE IF NOT EXISTS v{PLAN['schema']}(x)")
    if PLAN.get("crash") == "after": db.execute(f"PRAGMA user_version={PLAN['schema']}"); sys.exit("crash after the data change")
    db.execute(f"PRAGMA user_version={PLAN['schema']}")
if cmd == "work":
    lane = args[args.index("--lane") + 1]
    while True:
        if not (home / f"hang-{lane}").exists():
            db.execute("INSERT INTO heartbeat VALUES(?,?,?,?,?,'{}') ON CONFLICT(name) DO UPDATE SET at=excluded.at,pid=excluded.pid", (f"worker-{lane}", "worker", os.getpid(), time.time_ns() // 1000000, 10000))
        time.sleep(0.1)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if (home / "deaf").exists(): time.sleep(60)
        p = {"/": b"<html><script type=module src=/js/main.js></script>" + V.encode(), "/js/main.js": b"1", "/api/session": json.dumps({"version": V, "home": str(home)}).encode(), "/env": json.dumps(dict(os.environ)).encode()}.get(self.path)
        if PLAN.get("broken") and self.path == "/js/main.js": p = None
        self.send_response(200 if p else 404); self.send_header("Content-Length", str(len(p or b""))); self.end_headers(); self.wfile.write(p or b"")
http.server.ThreadingHTTPServer(("127.0.0.1", int(args[args.index("--port") + 1])), H).serve_forever()
'''


def port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class KeeperCase(ReleaseCase):
    FAST = dict(probe=0.2, patience=1.5, up=8.0, beat_late=1200, grace=2.0)

    def setUp(self) -> None:
        more = {"attn/__main__.py": MINI, "attn/plan.json": b'{"schema":3}', **{f"attn/migrations/000{n}_x.sql": b"" for n in (1, 2, 3)}}
        BASE.update(more)
        self.addCleanup(lambda: [BASE.pop(k, None) for k in more])
        super().setUp()
        self.k = None

    def run_it(self) -> K.Keeper:
        self.port = port()
        self.k = K.Keeper(self.home, self.base, app_port=self.port, public=port(), python=sys.executable, lanes=("data", "delivery"), now=self.now, **self.FAST)
        self.addCleanup(self.k.close)
        self.k.open()
        self.wait(lambda: self.k.view()["phase"] == "running" and self.version() == "1.0.0", 10)
        return self.k

    now = staticmethod(lambda: time.time_ns() // 1_000_000)

    def wait(self, f, s: float = 10.0) -> None:
        end = time.monotonic() + s
        while time.monotonic() < end:
            if f():
                return
            time.sleep(0.05)
        self.fail(f"Not within {s} s: {json.dumps(self.k.view())[:1500]}")

    def version(self) -> str:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/session", timeout=1) as r:
                return json.loads(r.read())["version"]
        except (OSError, urllib.error.URLError, ValueError):
            return ""

    def plan(self, version="1.0.1", number=2, plan=None, **kw) -> str:
        n = self.now()
        d = self.k.rel.add(self.package(version, number, files={"attn/plan.json": json.dumps(plan or {"schema": 3}).encode(), **({"attn/migrations/0004_x.sql": b""} if (plan or {}).get("schema") == 4 else {})}, built_at=n - 1000, expires_at=n + 86_400_000, **kw))["digest"]
        return d

    def trust(self, **kw) -> None:
        super().trust(until=self.now() + 10 ** 10, **kw)

    def approve(self, digest, key=None, **kw):
        return super().approve(digest, key, **{"until": self.now() + 10 ** 8, **kw})

    def db(self, sql, *a):
        c = sqlite3.connect(self.home / "attention.db", isolation_level=None, timeout=5)
        try:
            return c.execute(sql, a).fetchall()
        finally:
            c.close()


class Alive(KeeperCase):
    def test_a_dead_worker_and_a_dead_app_come_back(self):
        k = self.run_it()
        self.wait(lambda: len(self.db("SELECT pid FROM heartbeat")) == 2)
        for name in ("data", "app"):
            old = k.view()["parts"][name]["pid"]
            os.kill(old, signal.SIGKILL)
            self.wait(lambda: k.view()["parts"][name]["pid"] not in (None, old) and self.version() == "1.0.0")
        self.assertGreaterEqual(k.view()["parts"]["data"]["restarts"], 1)

    def test_a_request_to_switch_off_goes_to_whoever_started_it(self):
        k, off = self.run_it(), []
        k.off = lambda: off.append(1)
        save(self.home / "gateway/ask.json", {"id": "ask_1", "do": "quit"})
        self.wait(lambda: off)
        self.wait(lambda: (k.view()["last"] or {}).get("id") == "ask_1")
        self.assertEqual((k.view()["last"]["do"], k.view()["last"]["ok"], off), ("quit", True, [1]))
        self.assertFalse((self.home / "gateway/ask.json").exists(), "the next start must not read it again")

    def test_a_worker_that_hangs_is_replaced(self):
        k = self.run_it()
        self.wait(lambda: len(self.db("SELECT pid FROM heartbeat")) == 2)
        old = k.view()["parts"]["delivery"]["pid"]
        (self.home / "hang-delivery").touch()
        self.wait(lambda: k.view()["parts"]["delivery"]["pid"] != old, 8)
        (self.home / "hang-delivery").unlink()
        self.wait(lambda: k.view()["parts"]["delivery"]["ok"])

    def test_an_app_that_does_not_answer_is_replaced(self):
        k = self.run_it()
        old = k.view()["parts"]["app"]["pid"]
        (self.home / "deaf").touch()
        self.wait(lambda: k.view()["parts"]["app"]["pid"] != old, 8)
        (self.home / "deaf").unlink()
        self.wait(lambda: self.version() == "1.0.0")

    def test_after_a_long_sleep_nothing_is_killed_at_once(self):
        """A laptop that slept has old heartbeats everywhere. That is not a fault of the workers."""
        k = self.run_it()
        self.wait(lambda: len(self.db("SELECT pid FROM heartbeat")) == 2)
        pids = {n: p["pid"] for n, p in k.view()["parts"].items()}
        k.skew += 3_600_000
        time.sleep(1.0)
        self.assertEqual({n: p["pid"] for n, p in k.view()["parts"].items()}, pids)

    def test_two_supervisors_on_one_folder(self):
        self.run_it()
        with self.assertRaises(K.Busy):
            K.Keeper(self.home, self.base, app_port=port(), public=port(), python=sys.executable, lanes=()).open()

    def test_programs_left_over_from_a_killed_supervisor_are_cleared(self):
        k = self.run_it()
        left = k.view()["parts"]["app"]["pid"]
        k.abandon()  # as if the supervisor itself was killed
        self.assertTrue(self.version())
        self.run_it()
        self.assertFalse(K.alive(left))

    def test_the_app_gets_no_secrets_of_the_shell(self):
        os.environ["MY_API_TOKEN"], os.environ["ATTN_MODELS"] = "secret", "/models"
        self.addCleanup(os.environ.pop, "MY_API_TOKEN", None)
        self.addCleanup(os.environ.pop, "ATTN_MODELS", None)
        self.run_it()
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/env", timeout=2) as r:
            env = json.loads(r.read())
        self.assertEqual((env.get("MY_API_TOKEN"), env.get("ATTN_MODELS")), (None, "/models"))
        self.assertEqual(env["PYTHONUTF8"], "1", "a service gets no language setting from anybody")

    def test_the_tools_beside_the_program_come_first(self):
        """The installer puts the tested video tool in bin/. Another one on the same computer must not take its place."""
        k = K.Keeper(self.home, self.base, python=sys.executable)
        k.rel.start()
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            self.assertEqual(k.env()["PATH"], "/usr/bin:/bin")
            (self.base / "bin").mkdir()
            self.assertEqual(k.env()["PATH"], f"{k.base / 'bin'}:/usr/bin:/bin")

    def test_an_ended_child_counts_as_gone_on_every_system(self):
        """A Mac has no /proc. Waiting there for a program that has already ended made every stop take 20 seconds."""
        for proc in (K.PROC, Path("/nowhere")):
            with self.subTest(str(proc)), mock.patch.object(K, "PROC", proc):
                p = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
                self.assertTrue(K.alive(p.pid))
                p.stdin.close()
                end = time.monotonic() + 10
                while K.alive(p.pid) and time.monotonic() < end:
                    time.sleep(0.02)
                self.assertFalse(K.alive(p.pid), "it has ended, although nobody has collected it yet")
                self.assertEqual(p.wait(), 0, "its result is still there for the one who started it")


class Installed(KeeperCase):
    """A newer version was put over this one by the installer while nothing ran. It gets the same trial as an update from inside the app."""

    def over(self, plan: dict, version: str = "1.0.1") -> K.Keeper:
        self.run_it()
        self.db("INSERT INTO note VALUES('kept')")
        self.k.close()
        (self.base / "VERSION").write_text(version)
        (self.base / "attn/plan.json").write_text(json.dumps(plan))
        if plan["schema"] == 4:
            (self.base / "attn/migrations/0004_x.sql").write_text("")
        self.k = K.Keeper(self.home, self.base, app_port=self.port, public=port(), python=sys.executable, lanes=("data", "delivery"), now=self.now, **self.FAST)
        self.addCleanup(self.k.close)
        self.k.open()
        return self.k

    def test_a_good_one_runs_and_the_old_one_stays_for_the_way_back(self):
        k = self.over({"schema": 4})
        self.assertEqual((self.version(), k.view()["phase"], k.last["ok"], k.last["version"]), ("1.0.1", "running", True, "1.0.1"))
        s = k.rel.state()
        self.assertNotIn("trial", s)
        self.assertEqual(k.rel.info(s["previous"])["version"], "1.0.0")
        w = k.way_back()
        self.assertEqual((w["code"], w["version"]), ("data", "1.0.0"))
        self.assertEqual(w["copy"]["from"], s["previous"], "the copy from before belongs to the old version")

    def test_one_that_does_not_start_is_taken_back_with_the_data_from_before(self):
        k = self.over({"schema": 4, "crash": "after"})
        self.assertEqual((self.version(), k.view()["phase"], k.last["ok"], k.last["returned"]), ("1.0.0", "running", False, True))
        self.assertEqual(self.db("PRAGMA user_version"), [(3,)])
        self.assertEqual(self.db("SELECT t FROM note"), [("kept",)])
        k.close()
        self.k = K.Keeper(self.home, self.base, app_port=self.port, public=port(), python=sys.executable, lanes=("data", "delivery"), now=self.now, **self.FAST)
        self.addCleanup(self.k.close)
        self.k.open()
        self.wait(lambda: self.version() == "1.0.0")
        self.assertNotIn("trial", self.k.rel.state(), "the same version is not tried again at every start")

    def test_the_power_fails_before_the_copy_is_made(self):
        self.run_it()
        self.k.close()
        (self.base / "VERSION").write_text("1.0.1")
        s = self.k.rel.start()  # what the supervisor does first
        self.assertTrue(s["trial"])
        self.assertFalse((self.home / "releases/before").exists())
        self.k = K.Keeper(self.home, self.base, app_port=self.port, public=port(), python=sys.executable, lanes=("data", "delivery"), now=self.now, **self.FAST)
        self.addCleanup(self.k.close)
        self.k.open()
        self.assertEqual((self.version(), self.k.last["ok"]), ("1.0.1", True))
        self.assertEqual(load(self.home / "releases/before" / f"{s['active'][:16]}.json")["from"], s["previous"])


class Update(KeeperCase):
    def test_a_good_update_takes_over_and_keeps_the_work(self):
        k = self.run_it()
        self.db("INSERT INTO note VALUES('before')")
        d = self.plan(plan={"schema": 4}, migrations=[{"n": 4, "undo": "code"}])
        out = k.switch(d, self.approve(d), "owner")
        self.assertTrue(out["ok"], out)
        self.assertEqual((self.version(), k.rel.state()["active"], self.db("PRAGMA user_version")[0][0], self.db("SELECT t FROM note")), ("1.0.1", d, 4, [("before",)]))
        self.assertTrue(all(p["ok"] for p in k.view()["parts"].values()))
        self.assertLess(out["down_ms"], 8000)

    def test_an_update_that_does_not_start_returns_by_itself(self):
        k = self.run_it()
        a = k.rel.state()["active"]
        self.db("INSERT INTO note VALUES('kept')")
        for n, plan in enumerate(({"schema": 3, "crash": "serve"}, {"schema": 4, "crash": "after"}, {"schema": 3, "broken": True}, {"schema": 3, "crash": "work"})):
            d = self.plan(f"1.0.{n + 1}", n + 2, plan=plan, migrations=[{"n": 4, "undo": "backup"}] if plan["schema"] == 4 else [])
            out = k.switch(d, self.approve(d, one_way=True), "owner")
            self.assertEqual((out["ok"], out["returned"], k.rel.state()["active"], self.version(), self.db("PRAGMA user_version")[0][0], self.db("SELECT t FROM note")), (False, True, a, "1.0.0", 3, [("kept",)]), plan)
            self.assertIn("1.0.0", out["text"])

    def test_no_owner_no_switch(self):
        k = self.run_it()
        d = self.plan()
        pid = k.view()["parts"]["app"]["pid"]
        with self.assertRaises(pack.Refused):
            k.switch(d, self.approve(d, key=self.publisher), "somebody")
        self.assertEqual((self.version(), k.view()["parts"]["app"]["pid"]), ("1.0.0", pid), "a refused update does not even interrupt the app")

    def test_back_by_the_owner_keeps_the_records(self):
        k = self.run_it()
        a = k.rel.state()["active"]
        d = self.plan(plan={"schema": 4}, migrations=[{"n": 4, "undo": "code"}])
        k.switch(d, self.approve(d), "owner")
        self.db("INSERT INTO note VALUES('written by the new version')")
        out = k.back("owner")
        self.assertTrue(out["ok"], out)
        self.assertEqual((self.version(), k.rel.state()["active"], self.db("SELECT t FROM note"), self.db("PRAGMA user_version")[0][0]), ("1.0.0", a, [("written by the new version",)], 4))

    def test_back_is_refused_where_the_old_version_cannot_read_the_data(self):
        k = self.run_it()
        d = self.plan(plan={"schema": 4}, migrations=[{"n": 4, "undo": "backup"}])
        k.switch(d, self.approve(d, one_way=True), "owner")
        out = k.back("owner")
        self.assertEqual((out["ok"], out["code"], self.version()), (False, "data", "1.0.1"), out)
        self.assertTrue(out["copy"])

    def test_the_app_asks_through_a_file(self):
        """The app can only ask. The signature on the request decides."""
        k = self.run_it()
        d = self.plan()
        for doc, ok in ((self.approve(d, key=self.publisher), False), (self.approve(d), True)):
            (self.home / "gateway/ask.json").write_text(json.dumps({"id": f"r{ok}", "do": "activate", "package": d, "approval": doc}))
            self.wait(lambda: (k.view()["last"] or {}).get("id") == f"r{ok}", 15)
            self.assertEqual((k.view()["last"]["ok"], self.version()), (ok, "1.0.1" if ok else "1.0.0"))
        self.assertFalse((self.home / "gateway/ask.json").exists())
        self.assertEqual(load(self.home / "gateway/state.json")["release"]["version"], "1.0.1")

    def test_writes_wait_while_an_update_runs(self):
        k = self.run_it()
        d = self.plan(plan={"schema": 3, "crash": "serve"})
        seen = []
        t = threading.Thread(target=lambda: k.switch(d, self.approve(d), "owner"))
        t.start()
        while t.is_alive():
            seen.append(k.closed_for_writes())
            time.sleep(0.02)
        t.join()
        self.assertTrue(any(seen))
        self.assertEqual(k.closed_for_writes(), "")


if __name__ == "__main__":
    unittest.main()
