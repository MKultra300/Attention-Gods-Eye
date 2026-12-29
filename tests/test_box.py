"""Added code runs in a box. Each test is an attempt to get out of it, or to bring the app down from inside."""
from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from attn.change import box, cage


class BoxCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="attn-box-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.asked: list[tuple[str, dict]] = []

    def run_it(self, code: str, data=None, name: str = "x", answer=None, **kw) -> box.Result:
        f = self.dir / f"f{time.monotonic_ns()}"
        f.mkdir()
        (f / "main.py").write_text(code)

        def reply(n, args):
            self.asked.append((n, args))
            return answer(n, args) if answer else {"ok": n}
        return box.call(f, "call", {"name": name, "data": data}, reply, **kw)

    def body(self, code: str, **kw) -> box.Result:
        """The code of one function that returns what it managed to do."""
        return self.run_it("def call(host, name, data):\n" + "\n".join("    " + x for x in code.strip().splitlines()), **kw)

    def attempt(self, code: str, **kw) -> str:
        """Returns the kind of error the attempt ended with. An attempt that worked fails the test."""
        body = "\n".join("        " + x for x in code.strip().splitlines())
        r = self.run_it(f"def call(host, name, data):\n    try:\n{body}\n    except BaseException as e:\n        return type(e).__name__\n    return 'IT WORKED'", **kw)
        self.assertNotEqual(r.value, "IT WORKED", code)
        self.assertTrue(r.ok, r)
        return r.value


class Useful(BoxCase):
    def test_a_call_gets_its_data_and_returns_a_value(self):
        r = self.body("return {'name': name, 'sum': sum(data)}", data=[1, 2, 3])
        self.assertEqual((r.ok, r.value), (True, {"name": "x", "sum": 6}))

    def test_it_can_ask_the_app_and_use_the_answer(self):
        r = self.body("a = host.ask('editions.read', lang='ko')\nhost.put('seen', a['n'])\nreturn a['n'] + 1", answer=lambda n, a: {"n": 41})
        self.assertEqual((r.value, self.asked), (42, [("editions.read", {"lang": "ko"}), ("store.put", {"key": "seen", "value": 41})]))

    def test_the_usual_tools_are_there(self):
        r = self.body("import math, re, json, datetime, statistics, collections, unicodedata, hashlib, zoneinfo, decimal, csv, io, html, textwrap\n"
                      "z = datetime.datetime(2026, 12, 24, tzinfo=zoneinfo.ZoneInfo('Asia/Seoul'))\nreturn [math.pi, z.isoformat(), hashlib.sha256(b'x').hexdigest()[:8], unicodedata.normalize('NFC', 'ế')]")
        self.assertTrue(r.ok, r)

    def test_its_own_files_and_its_own_workbench(self):
        r = self.body("import os\nopen('note.txt', 'w').write('hi')\nhere = os.path.dirname(__file__)\nreturn [open('note.txt').read(), 'def call' in open(os.path.join(here, 'main.py')).read()]")
        self.assertEqual(r.value, ["hi", True], r)

    def test_a_mistake_is_reported_with_its_line_and_not_with_our_paths(self):
        r = self.body("x = {}\nreturn x['missing']")
        self.assertFalse(r.ok)
        self.assertIn("KeyError", r.why)
        self.assertIn("main.py line 3", r.why)
        self.assertNotIn(str(self.dir), r.why)

    def test_printing_does_not_disturb_the_answer(self):
        r = self.body("import sys, os\nprint('{\"done\": 1}')\nos.write(1, b'{\"done\": 2}\\n')\nsys.stdout.flush()\nreturn 3")
        self.assertEqual(r.value, 3)
        self.assertIn("done", r.printed)

    def test_a_refusal_can_be_caught(self):
        def no(n, a):
            raise box.Refuse("Not allowed.")
        r = self.body("try:\n    host.ask('editions.read')\nexcept host.Refused as e:\n    return str(e)", answer=no)
        self.assertEqual(r.value, "Not allowed.")


class Outside(BoxCase):
    def test_added_code_reaches_no_network(self):
        """Somebody listens, on the network of this computer and in a file. Nobody ever arrives."""
        here = [socket.socket(), socket.socket(socket.AF_UNIX)]
        here[0].bind(("127.0.0.1", 0))
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            here[1].bind(f"{d}/door")
            for s in here:
                self.addCleanup(s.close)
                s.listen()
                s.settimeout(0.2)
            port = here[0].getsockname()[1]
            for fam, at in (("AF_INET", f"('127.0.0.1', {port})"), ("AF_INET6", f"('::1', {port})"), ("AF_UNIX", repr(f"{d}/door"))):
                for kind in ("STREAM", "DGRAM"):
                    self.assertEqual(self.attempt(f"import socket\nsocket.socket(socket.{fam}, socket.SOCK_{kind}).connect({at})"), "PermissionError", (fam, kind))
            for s in here:
                self.assertRaises(TimeoutError, s.accept)
        self.assertEqual(self.attempt("import socket\ns = socket.socket()\ns.bind(('127.0.0.1', 0))\ns.listen()"), "PermissionError")
        for fam in ("AF_NETLINK", "AF_PACKET", "AF_SYSTEM", "AF_ROUTE"):
            self.attempt(f"import socket\nsocket.socket(socket.{fam}, socket.SOCK_RAW)")
        self.attempt("import urllib.request\nurllib.request.urlopen('http://127.0.0.1:8728/api/session', timeout=2)")
        self.attempt("import socket\nsocket.getaddrinfo('example.org', 443)")

    def test_no_files_of_the_computer(self):
        secret = self.dir / "secret.txt"
        secret.write_text("secret")
        for p in ("/etc/passwd", "/etc/hostname", "/proc/self/environ", "/proc/1/environ", "/proc/self/maps", "/proc/self/mem", str(secret), str(Path(__file__)), str(Path(box.__file__))):
            self.attempt(f"open({p!r}, 'rb').read()")
        # Python on a Mac ends at once when it may not see the names in /, which are the same on every Mac. What lies below them stays closed.
        for p in ("/etc", "/proc", "/home", str(self.dir), *(("/Users", "/private/etc", "/Applications", "/Library", "/Volumes", os.path.expanduser("~")) if box.WATCH else ("/",))):
            self.attempt(f"import os\nos.listdir({p!r})")
        self.attempt(f"import os\nos.symlink({str(secret)!r}, 'link')\nopen('link').read()")
        self.attempt(f"import os\nos.link({str(secret)!r}, 'hard')\nopen('hard').read()")

    def test_nothing_is_written_elsewhere(self):
        out = self.dir / "out.txt"
        self.attempt(f"open({str(out)!r}, 'w').write('x')")
        self.attempt("import os\nopen(os.path.join(os.path.dirname(__file__), 'main.py'), 'a').write('#')")
        self.attempt("import os\nopen(os.path.join(os.path.dirname(__file__), 'new.py'), 'w').write('#')")
        mine = self.dir / "mine.txt"
        mine.write_text("mine")
        self.attempt(f"import os\nos.rename({str(mine)!r}, 'x')")
        self.assertTrue(mine.exists())
        self.attempt("import os\nos.chmod(os.path.dirname(__file__), 0o777)")
        self.attempt("import os\nos.utime(__file__, (1, 1))")
        self.assertFalse(out.exists())

    def test_added_code_starts_no_other_program(self):
        for code in ("import os\nos.fork()", "import os\nos.execv('/bin/sh', ['sh', '-c', 'true'])", "import subprocess\nsubprocess.run(['/bin/sh', '-c', 'true'])", "import os\nos.posix_spawn('/bin/sh', ['sh', '-c', 'true'], {})",
                     f"import os\nos.posix_spawn({os.path.realpath(sys.executable)!r}, ['python', '-c', 'pass'], {{}})",
                     "import multiprocessing\nmultiprocessing.Process(target=print).start()"):
            self.attempt(code)

    def test_a_thread_of_added_code_stays_in_the_box_and_ends_with_it(self):
        """Linux refuses even a thread. A Mac has no rule for it: there the thread is as closed in as the code that started it."""
        r = self.body("""import threading
out = []
def go(door):
    try:
        door()
        out.append('IT WORKED')
    except OSError as e:
        out.append(type(e).__name__)
import os, socket
for door in (lambda: open('/etc/passwd').read(), lambda: socket.socket().connect(('127.0.0.1', 9)), lambda: os.fork(), lambda: open('/tmp/attn-from-a-thread', 'w')):
    try:
        t = threading.Thread(target=go, args=(door,), daemon=True)
        t.start()
        t.join(5)
    except RuntimeError:
        out.append('no thread')
return out""")
        self.assertEqual(r.value, ["PermissionError" if box.WATCH else "no thread"] * 4, r)
        t = time.monotonic()
        r = self.body("import threading, time\ntry:\n    threading.Thread(target=time.sleep, args=(60,)).start()\nexcept RuntimeError:\n    pass\nreturn 'done'")
        self.assertEqual(r.value, "done", r)
        self.assertLess(time.monotonic() - t, 5, "a thread that goes on does not keep the box open")

    def test_no_signals_to_others(self):
        for code in ("import os\nos.kill(os.getppid(), 0)", f"import os\nos.kill({os.getpid()}, 0)", "import os\nos.setpriority(os.PRIO_PROCESS, 0, -5)"):
            self.attempt(code)
        r = self.body("import os\ntry:\n    os.killpg(0, 9)\nexcept PermissionError:\n    return 'refused'\nreturn 'IT WORKED'")
        self.assertIn((r.value, r.why), (("refused", ""), (None, "It ended without an answer.")), "at most it ends itself")

    def test_no_way_round_through_raw_system_calls(self):
        import platform
        if platform.machine() != "x86_64":
            self.skipTest("numbers of another processor")
        for nr, args in ((41, "2, 1, 0"), (57, ""), (59, "0, 0, 0"), (101, "16, 1, 0, 0"), (157, "38, 0, 0, 0, 0"), (165, "0, 0, 0, 0, 0"), (272, "0x10000000"), (310, "1, 0, 0, 0, 0, 0"), (319, "0, 0"), (321, "0, 0, 0"), (425, "8, 0"), (435, "0, 0"), (444, "0, 0, 1"), (0x40000000 + 41, "2, 1, 0"), (160, "7, 0"), (302, "0, 7, 0, 0")):
            r = self.body(f"import ctypes\nl = ctypes.CDLL(None, use_errno=True)\nr = l.syscall({nr}{', ' + args if args else ''})\nreturn [r, ctypes.get_errno()]")
            self.assertTrue(r.ok, (nr, r))
            self.assertEqual(r.value[0], -1, (nr, r.value))
            self.assertIn(r.value[1], (1, 38), (nr, r.value))

    def test_no_secrets_and_no_open_doors(self):
        os.environ["ATTN_TEST_SECRET"] = "secret"
        self.addCleanup(os.environ.pop, "ATTN_TEST_SECRET")
        s = socket.socket()
        self.addCleanup(s.close)
        s.bind(("127.0.0.1", 0))
        os.set_inheritable(s.fileno(), True)
        self.addCleanup(os.set_inheritable, s.fileno(), False)
        r = self.body("import os\nn = []\nfor i in range(256):\n    try:\n        n.append([i, oct(os.fstat(i).st_mode)[:-4]])\n    except OSError:\n        pass\nreturn [sorted(os.environ), n]")
        self.assertNotIn("ATTN_TEST_SECRET", r.value[0])
        self.assertLessEqual(set(r.value[0]), {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"})
        self.assertEqual([x for x in r.value[1] if x[1] == "0o14"], [], "no socket is open in the box")
        self.assertLess(len(r.value[1]), 7)

    def test_the_box_cannot_be_opened_from_inside(self):
        for what in ("CPU", "FSIZE", *(["AS"] if sys.platform == "linux" else [])):
            self.attempt(f"import resource\nresource.setrlimit(resource.RLIMIT_{what}, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))")
        r = self.body("import gc, sys\nreturn sorted(m for m in sys.modules if m.startswith('attn'))")
        self.assertEqual(r.value, [], "nothing of the app is loaded in the box")


class Greedy(BoxCase):
    def test_endless_work_is_cut_off(self):
        for code in ("while True: pass", "import time\ntime.sleep(60)", "import re\nre.match(r'(a+)+$', 'a' * 40 + 'b')"):
            t = time.monotonic()
            r = self.body(code, wall=1.0)
            self.assertFalse(r.ok)
            self.assertIn("too long", r.why)
            self.assertLess(time.monotonic() - t, 3)

    def test_memory_has_an_end(self):
        r = self.body("x = []\nwhile True: x.append(bytearray(10 << 20))", wall=8)
        self.assertFalse(r.ok)
        self.assertIn("memory", r.why.lower())

    def test_where_the_system_sets_no_limit_the_memory_is_watched_from_outside(self):
        with mock.patch.object(box, "WATCH", True), mock.patch.object(box, "weight", side_effect=[1 << 20, 1 << 20, box.MEMORY + 1]):
            r = self.body("import time\ntime.sleep(5)\nreturn 1", wall=8)
        self.assertEqual((r.ok, r.why), (False, "It used too much memory."))
        self.assertLess(r.ms, 3000)

    def test_a_flood_of_output(self):
        r = self.body("print('x' * (50 << 20))\nreturn 1", wall=8)
        self.assertLess(len(r.printed), 20_000)
        r = self.body("return 'x' * (50 << 20)", wall=8)
        self.assertFalse(r.ok)
        self.assertIn("too much", r.why)

    def test_a_flood_of_questions(self):
        r = self.body("for i in range(10**6): host.ask('editions.read')", wall=8)
        self.assertFalse(r.ok)
        self.assertLessEqual(len(self.asked), 400)

    def test_a_feature_cannot_fill_the_disk(self):
        r = self.body("with open('big', 'wb') as f:\n    for _ in range(200): f.write(b'x' * (1 << 20))\nreturn 1", wall=8)
        self.assertFalse(r.ok)

    def test_nonsense_instead_of_an_answer(self):
        for code in ("import os\nfor i in range(3, 12):\n    try: os.write(i, b'not json\\n')\n    except OSError: pass\nreturn 1", "import os\nfor i in range(3, 12):\n    try: os.write(i, b'[1, 2]\\n')\n    except OSError: pass\nreturn 1", "return float('nan')", "return object()", "import os\nos._exit(0)", "raise SystemExit", "import sys\nsys.setrecursionlimit(10**6)\ndef f(): return f()\nf()"):
            r = self.body(code, wall=8)
            self.assertFalse(r.ok, code)
            self.assertTrue(r.why)

    def test_a_spoofed_question_is_still_only_a_question(self):
        """Writing to the wire directly gives nothing that asking does not give."""
        r = self.body("import os\nfor i in range(3, 12):\n    try: os.write(i, b'{\"ask\": \"grant.issue\", \"args\": {}, \"n\": 1}\\n')\n    except OSError: pass\nreturn 1", answer=lambda n, a: (_ for _ in ()).throw(box.Refuse("no")))
        self.assertTrue(all(n in ("grant.issue",) for n, _ in self.asked))
        self.assertIn(r.ok, (True, False))

    def test_many_at_once_stay_apart(self):
        out = {}
        ts = [threading.Thread(target=lambda i=i: out.__setitem__(i, self.body("open('n', 'w').write(str(data))\nimport time\ntime.sleep(.2)\nreturn open('n').read()", data=i).value)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(out, {i: str(i) for i in range(6)})

    def test_nothing_is_left_behind(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tempfile, "tempdir", d):  # of its own, because other tests open boxes at the same time
            self.body("open('x', 'w').write('y')\nreturn 1")
            self.body("while True: pass", wall=0.5)
            self.assertEqual(os.listdir(d), [])


class Tight(unittest.TestCase):
    def test_the_box_knows_whether_it_is_closed(self):
        t = box.tight()
        self.assertTrue(t["ok"], t)
        self.assertGreaterEqual(len(t["checks"]), 6)

    def test_a_door_is_closed_only_when_the_system_refuses(self):
        """Nobody at home is not the same as a closed door."""
        def fails(e):
            raise e
        for e, shut in ((PermissionError(1, "x"), True), (PermissionError(13, "x"), True), (ConnectionRefusedError(111, "x"), False), (FileNotFoundError(2, "x"), False), (TimeoutError(), False)):
            self.assertEqual(cage.closed(lambda e=e: fails(e)), shut, e)
        self.assertFalse(cage.closed(lambda: None))

    def test_without_the_tool_that_closes_it_nothing_runs(self):
        with mock.patch.object(box, "_command", return_value=["/no/such/tool"]):
            r = box.call(Path("/tmp"), "call", {}, lambda n, a: None)
        self.assertFalse(r.ok)
        self.assertIn("not closed", r.why)

    def test_a_box_that_does_not_close_runs_nothing(self):
        for leak in ("landlock", "seccomp") if sys.platform == "linux" else ("profile",):
            d = Path(tempfile.mkdtemp(prefix="attn-box-"))
            self.addCleanup(shutil.rmtree, d, True)
            (d / "main.py").write_text("def call(host, name, data):\n    return 'ran'")
            r = box.call(d, "call", {"name": "x", "data": None}, lambda n, a: None, _leave_open=leak)
            self.assertFalse(r.ok, leak)
            self.assertIn("not closed", r.why)


if __name__ == "__main__":
    unittest.main()
