"""The app's door and everything behind it, asked over real HTTP the way a browser, a curious colleague and an attacker would."""
from __future__ import annotations

import dataclasses
import http.client
import json
import re
import threading
import time
import urllib.parse
from pathlib import Path
from unittest import mock

from attn import clips
from attn.change.center import Center
from attn.change.updates import ROOT, Updates
from attn.data import sources
from attn.deliver import accounts, hand
from attn.discover import hourly, rank
from attn.kernel.authority import ALL_PERMS, ROLES, STEP_UP
from attn.kernel.backup import set_meta
from attn.kernel.clock import DAY, MINUTE, new_id
from attn.kernel.db import ins
from attn.produce import studio
from attn.server import actions, state, views
from attn.server.door import OPEN, SIGNED_IN, Door
from attn.server.http import App
from attn.story import stories
from attn.viral import board, lists
from gateway.releases import Releases
from tests.clip_support import Cutter
from tests.story_support import SCORES, StoryCase
from tests.support import PASS, CoreCase
from tests.test_delivery import Platform as _Platform, allow
from tests.update_kit import PUB, base, package

ROOT = Path(__file__).resolve().parents[1]
PEOPLE = ("operator", "reviewer", "readonly")


class Web:
    """One browser: a cookie, a write token and a name for the device."""

    def __init__(self, port: int, device: str = "desk") -> None:
        self.port, self.device, self.token, self.csrf = port, device, None, None

    def ask(self, method: str, path: str, body=None, *, headers: dict | None = None, raw: bytes | None = None, timeout: float = 20):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = {"Host": f"127.0.0.1:{self.port}", "X-Device": self.device}
        if self.token:
            h["Cookie"] = f"attn={self.token}"
        if method != "GET":
            h |= {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json", "X-Attn-Token": self.csrf or ""}
            raw = json.dumps(body or {}).encode() if raw is None else raw
        for k, v in (headers or {}).items():
            h.pop(k, None) if v is None else h.__setitem__(k, v)
        try:
            c.request(method, path, body=raw, headers=h)
            r = c.getresponse()
            b = r.read()
            kind = r.getheader("Content-Type") or ""
            return r.status, json.loads(b) if "json" in kind else b, dict(r.getheaders())
        finally:
            c.close()

    def get(self, path: str, **k):
        return self.ask("GET", path, **k)

    def post(self, path: str, body=None, **k):
        return self.ask("POST", path, body, **k)

    def login(self, login: str, phrase: str = PASS) -> "Web":
        s, b, h = self.post("/api/login", {"login": login, "phrase": phrase})
        assert s == 200, b
        self.token, self.csrf = h["Set-Cookie"].split("attn=")[1].split(";")[0], b["csrf"]
        return self


class Served(StoryCase):
    def setUp(self) -> None:
        super().setUp()
        self.app = App(self.core, 0, 8728)
        t = threading.Thread(target=self.app.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)
        self.port = self.app.server_address[1]
        self.W = f"/api/w/{self.ws}"
        self.web = self.browser("owner")

    def browser(self, login: str | None = None, device: str = "desk") -> Web:
        w = Web(self.port, device)
        return w.login(login) if login else w

    def person(self, role: str, ws: str | None = None, langs=("en",)) -> str:
        self.step_up()
        return self.core.auth.add_member(self.sess["token"], ws or self.ws, role.capitalize(), role, PASS, role, list(langs))

    def do(self, name: str, body=None, web: Web | None = None):
        return (web or self.web).post(f"{self.W}/do/{name}", body or {})

    def again(self, web: Web | None = None) -> None:
        self.assertEqual((web or self.web).post("/api/step_up", {"phrase": PASS})[0], 200)


class Table(CoreCase):
    def test_a_row_without_a_permission_cannot_exist(self):
        d = Door(self.core, set())
        for method, path, perm in (("GET", "/api/w/{ws}/x", ""), ("GET", "/api/w/{ws}/x", "veiw"), ("GET", "/api/w/{ws}/x", OPEN), ("GET", "/api/w/{ws}/x", SIGNED_IN), ("POST", "/api/x", "resume")):
            with self.assertRaises(RuntimeError, msg=f"{path} {perm}"):
                d.add(method, path, perm, lambda q: {})
        d.add("GET", "/api/w/{ws}/x", "view", lambda q: {})
        with self.assertRaises(RuntimeError):
            d.add("GET", "/api/w/{ws}/x", "view", lambda q: {})

    def test_every_dangerous_permission_asks_for_the_passphrase_or_says_why_not(self):
        app = App(self.core, 0, 8728)
        self.addCleanup(app.server_close)
        without = {r.name for r in app.door.rows if r.method == "POST" and r.perm in STEP_UP and not r.step_up}
        signed = {"update.trust", "update.distrust", "update.standing", "update.approve", "update.back", "update.renew", "line.connect", "line.change", "costs.choose", "ai.choose"}  # the passphrase in their own form makes the signature: see test_updates.OnThePage, test_lines.Connect and test_costs.Switch
        self.assertEqual(without, signed | {"source.toggle", "recovery.look", "change.hidden", "change.reject", "change.trial", "line.end", "ai.forget"})  # reversible, reading a channel, stricter, a permission or a key that ends, and the owner's private look at a copy
        opened = {r.path for r in app.door.rows if r.perm == OPEN}
        self.assertEqual(opened, {"/api/session", "/connect/youtube/callback", "/api/login", "/api/setup"})


class Roles(Served):
    """Every address, asked by every role of two workspaces and by a stranger. The handlers are replaced by a probe, so only the door is measured."""

    def test_every_row_every_role_two_workspaces(self):
        self.step_up()
        other = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second desk", "UTC")
        webs = {"owner": self.web}
        for r in PEOPLE:
            self.person(r)
            webs[r] = self.browser(r)
        for w in webs.values():
            self.again(w)
        d = self.app.door
        d.rows = [dataclasses.replace(r, handler=lambda q: {"reached": True}) for r in d.rows]
        fill = lambda p, ws: p.replace("{ws}", ws).replace("{id}", "x1").replace("{name}", "x2").replace("{key}", "x3~trial")
        n, bad = 0, []

        def look(who, w, r, ws, want):
            nonlocal n
            n += 1
            s, b, _ = w.ask(r.method, fill(r.path, ws))
            got = "reached" if s == 200 and isinstance(b, dict) and b.get("reached") else b.get("error") if isinstance(b, dict) else s
            if got != want:
                bad.append(f"{who} {r.method} {r.path}: {got}, expected {want}")
        rows = [r for r in d.rows if r.perm in ALL_PERMS]
        for r in rows:
            for role, w in webs.items():
                look(role, w, r, self.ws, "reached" if r.perm in ROLES[role] else "role")
                if role != "owner":  # the owner opened both; everybody else belongs to one
                    look(f"{role} in the other workspace", w, r, other, "denied")
                look(f"{role} in a workspace that does not exist", w, r, "ws_none", "denied")
            look("stranger", self.browser(), r, self.ws, "signed_out")
        for r in d.rows:
            if r.perm == SIGNED_IN:
                look("stranger", self.browser(), r, self.ws, "signed_out")
        self.assertEqual(bad, [])
        self.assertGreater(len(rows), 70)
        self.assertGreaterEqual(n, len(rows) * 8)

    def test_a_service_can_never_sign_in(self):
        svc = self.core.auth.service(self.ws)
        self.assertNotIn(svc, (None, ""))
        p = self.core.store.one("SELECT kind,name,login,pw_hash FROM principal WHERE id=?", svc)
        self.assertEqual((p["kind"], p["login"], p["pw_hash"]), ("service", None, None))
        for name in (svc, p["name"], "service", "worker"):
            self.assertEqual(self.browser().post("/api/login", {"login": name, "phrase": PASS})[0], 403, name)
        web = self.browser()  # without a name it is the only person, and a service is no person
        self.assertEqual(web.post("/api/login", {"phrase": PASS})[0], 200)
        self.assertEqual({s["principal_id"] for s in self.core.store.all("SELECT principal_id FROM session")}, {self.owner})

    def test_the_passphrase_is_asked_again_for_what_matters(self):
        s, b, _ = self.do("resume", {"epoch": 0})
        self.assertEqual((s, b["error"]), (403, "step_up"))
        self.clock.advance(31 * MINUTE)
        self.again()
        self.assertNotEqual(self.do("resume", {"epoch": 0})[1].get("error"), "step_up")
        self.clock.advance(31 * MINUTE)
        self.assertEqual(self.do("resume", {"epoch": 0})[1]["error"], "step_up")

    def test_a_removed_person_is_out_at_once(self):
        pid = self.person("operator")
        w = self.browser("operator")
        self.assertEqual(w.get(f"{self.W}/state")[0], 200)
        self.again()
        self.assertEqual(self.do("member.disable", {"id": pid})[0], 200)
        self.assertEqual(w.get(f"{self.W}/state")[1]["error"], "signed_out")
        self.assertEqual(self.browser().post("/api/login", {"login": "operator", "phrase": PASS})[0], 403)

    def test_signing_someone_out_everywhere(self):
        pid = self.person("operator")
        a, b = self.browser("operator", "laptop"), self.browser("operator", "phone")
        self.again()
        self.assertEqual(self.do("member.signout", {"id": pid})[0], 200)
        self.assertEqual({x.get(f"{self.W}/state")[1]["error"] for x in (a, b)}, {"signed_out"})
        self.browser("operator")  # the account itself still works


class Attacks(Served):
    def test_another_web_site_cannot_use_our_session(self):
        body = {"reason": "x"}
        stop = f"{self.W}/do/stop.all"
        for name, h, code in (("no origin", {"Origin": None}, "origin"), ("foreign origin", {"Origin": "https://evil.example"}, "origin"), ("null origin", {"Origin": "null"}, "origin"), ("look-alike", {"Origin": f"http://127.0.0.1:{self.port}.evil.example"}, "origin"),
                              ("cross-site hint", {"Sec-Fetch-Site": "cross-site"}, "origin"), ("same-site only", {"Sec-Fetch-Site": "same-site"}, "origin"), ("no write token", {"X-Attn-Token": None}, "write_token"), ("wrong write token", {"X-Attn-Token": "0" * 43}, "write_token")):
            s, b, _ = self.web.post(stop, body, headers=h)
            self.assertEqual((s, b["error"]), (403, code), name)
        self.assertEqual(self.core.stop.state(self.ws, [])["stopped"], False)
        self.assertEqual(self.web.post(stop, body)[0], 200)

    def test_a_name_that_points_to_this_computer_is_not_this_computer(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1", f"0.0.0.0:{self.port}", ""):
            for path in ("/", "/api/session", f"{self.W}/state"):
                s, b, _ = self.web.get(path, headers={"Host": host})
                self.assertEqual((s, b["error"]), (403, "host"), f"{host} {path}")
        self.assertEqual(self.web.get("/api/session", headers={"Host": "localhost:8728"})[0], 200)  # through the gateway

    def test_strange_requests_get_a_plain_answer(self):
        stop = f"{self.W}/do/stop.all"
        self.assertEqual(self.web.post(stop, raw=b"reason=x", headers={"Content-Type": "text/plain"})[0], 422)
        self.assertEqual(self.web.post(stop, raw=b"[1,2]")[0], 422)
        self.assertEqual(self.web.post(stop, raw=b"{\"a\":")[0], 400)
        self.assertEqual(self.web.post(stop, raw=b"\xff\xfe{}")[0], 400)
        self.assertEqual(self.web.post(stop, raw=b" ", headers={"Content-Length": str(3 << 20)})[0], 422)
        self.assertEqual(self.web.post(stop, raw=b"{}", headers={"Transfer-Encoding": "chunked", "Content-Length": None})[0], 422)
        self.assertEqual(self.web.get("/api/nothing")[0], 404)
        self.assertEqual(self.web.get(stop)[0], 404)
        self.assertFalse(self.core.stop.state(self.ws, [])["stopped"])

    def test_files_stay_inside_the_web_folder(self):
        for p in ("/../attn/core.py", "/%2e%2e/attn/core.py", "/..%2f..%2fetc/passwd", "/vendor/../../attn/core.py", "/style.css/../../attn/core.py", "//etc/passwd.txt"):
            s, b, _ = self.web.get(p)
            self.assertTrue(s == 404 or b == (ROOT / "web" / "index.html").read_bytes(), p)  # an unknown address shows the app, never a file from outside

    def test_a_crash_tells_the_page_nothing_private(self):
        with mock.patch.object(state, "build", side_effect=RuntimeError("secret /root/path")), mock.patch("sys.stderr"):
            s, b, _ = self.web.get(f"{self.W}/state")
        self.assertEqual((s, b["error"]), (500, "internal"))
        self.assertNotIn("secret", json.dumps(b))

    def test_headers_protect_every_answer(self):
        for p in ("/api/session", f"{self.W}/state", "/"):
            h = self.web.get(p)[2]
            self.assertIn("default-src 'none'", h["Content-Security-Policy"], p)
            self.assertNotIn("unsafe", h["Content-Security-Policy"], p)
            self.assertEqual((h["X-Content-Type-Options"], h["Referrer-Policy"]), ("nosniff", "no-referrer"), p)
        c = self.browser().post("/api/login", {"login": "owner", "phrase": PASS})[2]["Set-Cookie"]
        for w in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(w, c)

    def test_guessing_a_passphrase_gets_slow(self):
        w, seen = self.browser(), []
        for i in range(12):
            seen.append(w.post("/api/login", {"login": "owner", "phrase": f"wrong phrase number {i}"})[1]["error"])
        self.assertNotEqual(seen[-1], seen[0], "after many tries the answer has to change to a wait")

    def test_no_secret_is_ever_readable(self):
        """Every page the owner can open, searched for keys, tokens and passphrases."""
        e = self.make()
        oid = self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", self.ws)
        self.core.vault.put_secret(self.ws, "youtube:x", json.dumps({"refresh_token": "SECRET-REFRESH-TOKEN"}))
        with self.core.store.tx() as c:
            aid = accounts.create(c, self.clock.now(), self.ws, self.owner, platform="youtube", label="Mine", environment="live", adapter="youtube", endpoint="", langs=["en"])
        self.again()
        r = self.do("account.connect", {"id": aid, "client_id": "123-abc.apps.googleusercontent.com", "client_secret": "SECRET-CLIENT-SECRET"})
        self.assertEqual(r[0], 200)
        self.assertNotIn("SECRET", json.dumps(r[1]))
        hidden = ["SECRET-REFRESH-TOKEN", "SECRET-CLIENT-SECRET", PASS, self.web.token, self.core.vault.master_file.read_bytes().hex(), self.sess["token"]]
        args, n = {"story": e["story_id"], "edition": e["id"], "job": self.core.store.val("SELECT id FROM job LIMIT 1"), "trace": e["trace_id"]}, 0
        for row in self.app.door.rows:
            if row.method != "GET" or row.path.endswith("/events"):
                continue
            kind = row.path.split("/")[4] if row.path.startswith("/api/w/") else ""
            p = row.path.replace("{ws}", self.ws).replace("{id}", args.get(kind, "x"))
            for q in ([p.replace("{name}", a) for a in actions.ACTS] if "{name}" in p and kind == "form" else [p.replace("{name}", "quality.json")]):
                s, b, h = self.web.get(q + (f"?id={oid}" if kind == "form" else ""))
                t = json.dumps(b) if isinstance(b, dict) else b.decode("utf-8", "replace")
                n += 1
                for x in hidden:
                    self.assertNotIn(x, t, q)
                if row.path != "/api/session":
                    self.assertNotIn(self.web.csrf, t, q)
        self.assertGreater(n, 60)


class FirstStart(CoreCase):
    def setUp(self) -> None:
        import shutil
        import tempfile
        from pathlib import Path
        from attn.core import Core
        from attn.kernel.clock import FakeClock
        from tests.support import T0
        self.home = Path(tempfile.mkdtemp(prefix="attn-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.core = Core(self.home, FakeClock(T0), kdf_n=2 ** 10)
        self.addCleanup(self.core.close)
        self.app = App(self.core, 0, 8728)
        threading.Thread(target=self.app.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)
        self.web = Web(self.app.server_address[1])

    GOOD = {"workspace": "My desk", "tz": "Asia/Seoul", "name": "Kase", "login": "owner", "phrase": "four quiet green rivers", "again": "four quiet green rivers"}

    def test_the_owner_is_created_once(self):
        s, b, _ = self.web.get("/api/session")
        self.assertEqual((b["setup"], b["signed_in"]), (True, False))
        self.assertEqual(self.web.post("/api/setup", {**self.GOOD, "again": "other"})[0], 422)
        self.assertEqual(self.web.post("/api/setup", {**self.GOOD, "phrase": "short", "again": "short"})[0], 422)
        self.assertEqual(self.web.post("/api/setup", {**self.GOOD, "tz": "Mars/Base"})[0], 422)
        self.assertTrue(self.web.get("/api/session")[1]["setup"], "a refused form must leave nothing behind")
        s, b, h = self.web.post("/api/setup", self.GOOD)
        self.assertEqual(s, 200, b)
        self.web.token, self.web.csrf = h["Set-Cookie"].split("attn=")[1].split(";")[0], b["csrf"]
        me = self.web.get("/api/session")[1]
        self.assertEqual((me["setup"], me["signed_in"], me["workspaces"][0]["role"]), (False, True, "owner"))
        w = self.web.get(f"/api/w/{b['workspace']}/state")[1]
        self.assertEqual([(a["adapter"], a["mode"]) for a in w["accounts"]], [(k, "review") for k in ("export", "hand", "hand", "hand", "hand")], "the four networks are there from the first minute")
        self.assertEqual([x["limit"] for x in w["money"]["budgets"]], [0])
        self.assertTrue(self.web.get(f"/api/w/{b['workspace']}/recovery")[1]["backup"]["protected"])
        s, b, _ = Web(self.web.port).post("/api/setup", {**self.GOOD, "login": "intruder"})
        self.assertEqual((s, b["error"]), (409, "already"))

    PHRASE = "four quiet green rivers"

    def begin(self, **more) -> str:
        s, b, h = self.web.post("/api/setup", {"name": " Mai ", "phrase": self.PHRASE, "tz": "Asia/Ho_Chi_Minh", **more})
        self.assertEqual(s, 200, b)
        self.web.token, self.web.csrf = h["Set-Cookie"].split("attn=")[1].split(";")[0], b["csrf"]
        return b["workspace"]

    def enter(self, phrase: str, **who) -> tuple[int, dict]:
        return Web(self.web.port).post("/api/login", {**who, "phrase": phrase})[:2]

    def invite(self, ws: str, name: str, **more) -> tuple[int, dict]:
        self.assertEqual(self.web.post("/api/step_up", {"phrase": self.PHRASE})[0], 200)
        return self.web.post(f"/api/w/{ws}/do/member.add", {"name": name, "phrase": "another four long words", "role": "operator", **more})[:2]

    def test_a_name_and_a_password_are_enough(self):
        for wrong, field in (({"name": ""}, "name"), ({"phrase": ""}, "phrase"), ({"phrase": "short"}, "phrase")):
            s, b, _ = self.web.post("/api/setup", {"name": "Mai", "phrase": self.PHRASE, "tz": "UTC", **wrong})
            self.assertEqual((s, b["detail"].get("field")), (422, field), "the page puts the cursor there")
        self.begin()
        me = self.web.get("/api/session")[1]
        self.assertEqual((me["name"], me["workspaces"][0]["name"], me["workspaces"][0]["tz"]), ("Mai", "Mai’s desk", "Asia/Ho_Chi_Minh"))
        self.assertTrue(Web(self.web.port).get("/api/session")[1]["one"], "with one person the password alone is asked for")
        for who in ({}, {"login": "Mai"}, {"login": " mai "}):
            self.assertEqual(self.enter(self.PHRASE, **who)[0], 200, who)
        for who in ({}, {"login": "Mai"}, {"login": "Somebody"}):
            s, b = self.enter("something else entirely", **who)
            self.assertEqual((s, b["error"], b["message"]), (403, "bad_login", "That is not the right password." if not who else "The name or the password is wrong."), who)

    def test_with_two_people_the_name_is_needed(self):
        ws = self.begin()
        self.assertEqual(self.invite(ws, "Jun Ho")[0], 200, "no sign-in name has to be made up")
        self.assertFalse(Web(self.web.port).get("/api/session")[1]["one"])
        s, b = self.enter(self.PHRASE)
        self.assertEqual((s, b["error"], b["detail"]["field"]), (422, "missing", "login"))
        self.assertEqual([self.enter(self.PHRASE, login="mai")[0], self.enter("another four long words", login="jun ho")[0], self.enter("another four long words", login="mai")[0]], [200, 200, 403])
        s, b = self.invite(ws, "Mai")
        self.assertEqual((s, b["error"]), (409, "taken"), b)
        jun = next(m["id"] for m in self.web.get(f"/api/w/{ws}/people")[1]["members"] if m["name"] == "Jun Ho")
        self.assertEqual(self.web.post(f"/api/w/{ws}/do/member.disable", {"id": jun})[0], 200)
        self.assertTrue(Web(self.web.port).get("/api/session")[1]["one"], "alone again")
        self.assertEqual(self.enter(self.PHRASE)[0], 200)

    def test_a_name_that_fits_two_people_opens_nothing(self):
        ws = self.begin(name="Kim", login="kim-a")
        self.assertEqual(self.enter(self.PHRASE, login="Kim")[0], 200, "the name is enough while only one person has it")
        self.assertEqual(self.invite(ws, "Kim", login="kim-b")[0], 200)
        self.assertEqual([self.enter(p, login=n)[0] for p, n in ((self.PHRASE, "Kim"), ("another four long words", "Kim"), (self.PHRASE, "kim-a"), ("another four long words", "kim-b"))], [403, 403, 200, 200])

    def test_ten_people_press_setup_together(self):
        out = []
        ts = [threading.Thread(target=lambda i=i: out.append(Web(self.web.port).post("/api/setup", {**self.GOOD, "login": f"owner{i}"})[0])) for i in range(10)]
        [t.start() for t in ts], [t.join() for t in ts]
        self.assertEqual((out.count(200), self.core.store.val("SELECT count(*) FROM workspace")), (1, 1), out)


class StopNow(Served):
    def test_stop_is_acknowledged_and_seen_everywhere(self):
        phone, t = self.browser("owner", "phone"), time.monotonic()
        s, b, _ = phone.post(f"{self.W}/do/stop.all", {"reason": "something looks wrong"})
        self.assertEqual(s, 200, b)
        self.assertLess(time.monotonic() - t, 2)
        self.assertGreaterEqual(b["committed_at"], b["received_at"])
        x = self.web.get(f"{self.W}/state")[1]["stop"]
        sc = x["scopes"][f"ws:{self.ws}"]
        self.assertTrue(x["stopped"] and sc["stopped"])
        self.assertEqual(sc["reason"], "something looks wrong")

    def test_stop_answers_in_time_while_the_app_is_busy(self):
        busy, on = [self.browser("owner", f"d{i}") for i in range(6)], [True]
        def pull(w):
            while on[0]:
                w.get(f"{self.W}/state")
        ts = [threading.Thread(target=pull, args=(w,), daemon=True) for w in busy]
        [t.start() for t in ts]
        time.sleep(0.3)
        took = []
        for _ in range(5):
            t = time.monotonic()
            self.assertEqual(self.do("stop.all")[0], 200)
            took.append(time.monotonic() - t)
        on[0] = False
        [t.join(5) for t in ts]
        self.assertLess(max(took), 2, took)

    def test_an_old_screen_cannot_resume(self):
        sc = f"ws:{self.ws}"
        old = self.web.get(f"{self.W}/state")[1]["stop"]["scopes"][sc]["epoch"]
        self.do("stop.all")
        self.browser("owner", "phone").post(f"{self.W}/do/stop.all", {})
        self.again()
        s, b, _ = self.do("resume", {"scope": sc, "epoch": old})
        self.assertEqual(s, 409, b)
        now = self.web.get(f"{self.W}/state")[1]["stop"]["scopes"][sc]["epoch"]
        self.assertEqual(self.do("resume", {"scope": sc, "epoch": now})[0], 200)
        self.assertFalse(self.web.get(f"{self.W}/state")[1]["stop"]["stopped"])

    def test_a_reviewer_may_stop_but_not_resume(self):
        self.person("reviewer")
        w = self.browser("reviewer")
        self.assertEqual(self.do("stop.all", web=w)[0], 200)
        self.assertEqual(self.do("resume", {"epoch": 1}, web=w)[1]["error"], "role")
        self.person("readonly")
        self.assertEqual(self.do("stop.all", web=self.browser("readonly"))[1]["error"], "role")

    def test_pausing_one_channel_leaves_the_other(self):
        a, b = self.account(label="One"), self.account(label="Two")
        self.assertEqual(self.do("stop.channel", {"id": a})[0], 200)
        sc = self.web.get(f"{self.W}/state")[1]["stop"]["scopes"]
        self.assertEqual((sc[f"ch:{a}"]["stopped"], sc[f"ch:{b}"]["stopped"]), (True, False))


class Feed(Served):
    def open_feed(self, web: Web, after: int = 0, last: int | None = None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)
        c.request("GET", f"{self.W}/events?after={after}", headers={"Host": f"127.0.0.1:{self.port}", "Cookie": f"attn={web.token}", **({"Last-Event-ID": str(last)} if last is not None else {})})
        r = c.getresponse()
        self.addCleanup(c.close)
        self.assertEqual(r.status, 200)
        return r

    def read(self, r, want: str, s: float = 8):
        ev, out, end = None, [], time.monotonic() + s
        while time.monotonic() < end:
            line = r.fp.readline().decode().rstrip("\n")
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                out.append((ev, json.loads(line[6:])))
                if ev == want:
                    return out
        self.fail(f"no {want} in {s} s: {out}")

    def test_a_change_reaches_an_open_page_within_two_seconds(self):
        head = self.web.get(f"{self.W}/state")[1]["cursor"]
        r = self.open_feed(self.web, head)
        self.read(r, "hello")
        took = []
        for i in range(5):
            t = time.monotonic()
            self.browser("owner", "phone").post(f"{self.W}/do/stop.all", {"reason": f"n{i}"})
            t2 = time.monotonic()
            self.read(r, "change")
            took.append((round(time.monotonic() - t2, 3), round(time.monotonic() - t, 3)))
        self.assertLess(max(x[0] for x in took), 2, took)

    def test_a_page_that_was_away_gets_what_it_missed_once(self):
        head = self.web.get(f"{self.W}/state")[1]["cursor"]
        self.do("stop.all")
        a = self.read(self.open_feed(self.web, head), "change")
        seq = a[-1][1]["seq"]
        self.account(label="Later")
        b = [d for e, d in self.read(self.open_feed(self.web, head, last=seq), "change") if e == "change"]
        self.assertTrue(all(d["seq"] > seq for d in b), b)

    def test_a_page_that_was_away_too_long_loads_everything_again(self):
        self.do("stop.all")
        with self.core.store.tx() as c:
            c.execute("DELETE FROM event WHERE seq<=(SELECT MAX(seq) FROM event)-1")
        self.read(self.open_feed(self.web, 1), "resync")

    def test_the_feed_ends_with_the_session(self):
        r = self.open_feed(self.web, self.web.get(f"{self.W}/state")[1]["cursor"])
        self.read(r, "hello")
        self.assertEqual(self.web.post("/api/logout")[0], 200)
        self.read(r, "signed_out")

    def test_another_workspace_stays_silent(self):
        self.step_up()
        other = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second desk", "UTC")
        r = self.open_feed(self.web, self.web.get(f"{self.W}/state")[1]["cursor"])
        self.read(r, "hello")
        self.core.stop.stop(f"ws:{other}", self.owner, "desk", "other", self.clock.now())
        self.do("stop.all", {"reason": "mine"})
        got = [d for e, d in self.read(r, "change") if e == "change"]
        self.assertTrue(got)
        self.assertNotIn(other, json.dumps(got))


class Screens(Served):
    def test_one_picture_answers_every_screen(self):
        e = self.make()
        s = self.web.get(f"{self.W}/state")[1]
        st = next(x for x in s["stories"] if x["id"] == e["story_id"])
        self.assertEqual(st["editions"]["en"]["id"], e["id"])
        self.assertEqual(set(s["home"]), {"rising", "ships", "decide", "change"})
        for k in ("rising", "ships", "decide", "change"):
            self.assertTrue(s["home"][k]["title"] and s["home"][k]["text"], k)
        known = json.dumps({k: v for k, v in s.items() if k != "home"})
        for k, v in s["home"].items():
            for i in v["ids"]:
                self.assertIn(i, known, f"{k} counts something no screen can show")
        self.assertEqual(s["home"]["decide"]["n"], len(s["inbox"]))
        self.assertIn("No audience numbers", s["home"]["change"]["text"])

    def test_settings_show_what_can_be_changed_there(self):
        b = self.web.get(f"{self.W}/settings")[1]
        self.assertEqual(b["staffing"], {"v": {"minutes_a_day": 60, "decision_age_hours": 12, "interventions_per_100": 150}, "version": 0, "by": None, "at": None})
        self.assertEqual(b["workflow"], {"version": 1, "draft": False})
        self.assertEqual(set(b), {"staffing", "workflow"}, "rules are shown in words on their own page, never as raw entries here")
        s, r, _ = self.do("setting.set", {"k": "staffing", "version": 0, "v.minutes_a_day": 45, "v.decision_age_hours": 6, "v.interventions_per_100": 100})
        self.assertEqual(s, 200, r)
        b = self.web.get(f"{self.W}/settings")[1]
        self.assertEqual((b["staffing"]["v"]["minutes_a_day"], b["staffing"]["version"], b["staffing"]["by"]), (45, 1, "Owner"))

    def test_every_page_opens_with_and_without_content(self):
        def sweep(ids):
            for r in self.app.door.rows:
                if r.method == "GET" and r.perm in ALL_PERMS and not r.path.endswith("/events") and "{name}" not in r.path:
                    kind = [*r.path.split("/"), "", ""][4]
                    if ("{id}" in r.path or "{key}" in r.path) and kind not in ids:
                        self.assertEqual(self.web.get(r.path.replace("{ws}", self.ws).replace("{id}", "nothing").replace("{key}", "nothing"))[0], 404, r.path)
                        continue
                    s, b, _ = self.web.get(r.path.replace("{ws}", self.ws).replace("{id}", ids.get(kind, "")))
                    self.assertEqual(s, 200, f"{r.path}: {b}")
        sweep({})
        e = self.make()
        self.pass_review(e)
        exp = self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", self.ws)
        self.grant("publish", exp, environment="live")
        o = self.approve(self.edition(), exp)
        self.drain()
        sweep({"story": e["story_id"], "edition": e["id"], "op": o["id"], "job": self.core.store.val("SELECT id FROM job LIMIT 1"), "trace": e["trace_id"]})
        t = self.web.get(f"{self.W}/trace/{e['trace_id']}")[1]
        self.assertTrue(t["sources"] and t["editions"] and t["deliveries"])
        self.assertIn("audience numbers", t["missing"])

    def test_video_can_be_played_from_any_point(self):
        e = self.make()
        p = f"{self.W}/file/{e['id']}/video.mp4"
        s, whole, h = self.web.get(p)
        self.assertEqual((s, h["Content-Type"], h["Accept-Ranges"]), (200, "video/mp4", "bytes"))
        for rng, want in (("bytes=0-99", whole[:100]), ("bytes=1000-", whole[1000:]), ("bytes=-50", whole[-50:]), (f"bytes=5-{len(whole) * 2}", whole[5:])):
            s, b, h = self.web.get(p, headers={"Range": rng})
            self.assertEqual((s, b), (206, want), rng)
        self.assertEqual(self.web.get(p, headers={"Range": f"bytes={len(whole)}-"})[0], 416)
        s, _, h = self.web.get(p + "?download=1")
        self.assertIn("NOT APPROVED", h["Content-Disposition"])
        self.assertEqual(self.web.get(f"{self.W}/file/{e['id']}/plan.json")[0], 404)

    def test_the_past_is_what_was_shown_not_a_reconstruction(self):
        self.make()
        self.assertEqual(state.remember(self.core), 1)
        t0 = self.clock.now()
        self.assertEqual(state.remember(self.core), 0, "nothing new, nothing stored")
        self.clock.advance(11 * MINUTE)
        self.do("stop.all")
        self.assertEqual(state.remember(self.core), 1)
        at = self.web.get(f"{self.W}/moments")[1]["at"]
        self.assertEqual(at[0], t0)
        old, new = self.web.get(f"{self.W}/state?at={at[0] + 5}")[1], self.web.get(f"{self.W}/state?at={at[1]}")[1]
        self.assertEqual((old["live"], old["stop"]["stopped"], new["stop"]["stopped"]), (False, False, True))
        self.assertIsNone(old["cursor"])
        self.assertEqual(self.web.get(f"{self.W}/state?at=5")[0], 404)
        self.clock.advance(8 * DAY)
        self.do("stop.all")
        state.remember(self.core)
        self.assertEqual(len(self.web.get(f"{self.W}/moments")[1]["at"]), 1, "older than a week is deleted")

    def test_seven_eligible_means_seven(self):
        now = self.clock.now()
        with self.core.store.tx() as c:
            for i in range(7):
                c.execute("INSERT INTO opportunity(id,workspace_id,slot_at,window,platform,category,lang,market,rank,key,title,score,why,coverage,event_at,expires_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (f"oy{i}", self.ws, now, "day", "news", "space", "en", "US", i + 1, f"k{i}", f"Topic {i}", 5 - i / 10, "{}", "{}", now, now + DAY, now))
        r = self.web.get(f"{self.W}/rising?window=day")[1]
        self.assertEqual((len(r["items"]), [x["rank"] for x in r["items"]]), (7, list(range(1, 8))))
        self.assertEqual(self.web.get(f"{self.W}/rising?window=day&category=sport")[1]["items"], [])
        self.assertEqual(self.web.get(f"{self.W}/rising?window=century")[0], 422)
        self.assertIn("does not measure the whole world", r["note"])
        self.assertTrue(r["not_read"], "platforms we may not read are listed as gaps")

    def test_the_picture_says_what_the_person_who_looks_may_do(self):
        me = lambda web: web.get(f"{self.W}/state")[1]["me"]
        self.person("reviewer")
        r = self.browser("reviewer")
        self.assertEqual((me(r)["role"], me(r)["langs"], me(r)["can"]), ("reviewer", ["en"], sorted(ROLES["reviewer"])))
        self.assertEqual(self.do("member.langs", {"langs": ["en", "ko"]}, r)[0], 200)
        self.assertEqual((me(r)["langs"], "ko" in me(self.web)["langs"]), (["en", "ko"], False), "without signing in again, and only for them")
        state.remember(self.core)
        at = self.web.get(f"{self.W}/moments")[1]["at"]
        self.assertIsNone(self.web.get(f"{self.W}/state?at={at[0]}")[1]["me"], "a stored picture gives nobody anything")

    def test_a_rising_topic_leads_to_the_story_made_of_it(self):
        now, get = self.clock.now(), lambda: {x["key"].split(".")[1]: x["story"] for x in self.web.get(f"{self.W}/rising?window=day&lang=vi")[1]["items"]}
        up = hourly.primary_events(self.core, self.ws, now)
        with self.core.store.tx() as c:
            rank.official(self.core, c, self.ws, "official", "NOAA", now, up["official"])
            rank.official(self.core, c, self.ws, "sky", "Computed", now, up["sky"])
        self.assertEqual(set(get().values()), {None}, "nothing is made of it yet")
        self.refresh()
        s = self.story("storm")
        self.assertEqual(get()["watch"], {"id": s["id"], "title": s["title"], "state": "verified"})
        self.assertEqual(get()["moon"]["id"], self.story("moon")["id"])
        with self.core.store.tx() as c:
            c.execute("UPDATE opportunity SET event_at=event_at-? WHERE key LIKE 'noaa.watch.%'", (30 * DAY,))
        self.assertIsNone(get()["watch"], "a storm of last month is another storm")
        with self.core.store.tx() as c:
            stories.withdraw(self.core, c, self.ws, self.story("moon")["id"], self.owner, "Not for us.")
        self.assertIsNone(get()["moon"], "a story that was dropped is not offered")


class Buttons(Served):
    def test_every_button_has_a_form_the_page_can_draw(self):
        e = self.make()
        exp = self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND adapter='export'", self.ws)
        pick = {"edition": f"id={e['id']}", "account": f"id={exp}", "grant": f"id={exp}", "right": "id=" + self.core.store.val("SELECT id FROM right_ LIMIT 1"), "budget": "id=" + self.core.store.val("SELECT id FROM budget LIMIT 1"), "workflow": "kind=storm&lang=en"}
        pick["proof"] = "ref=A06.f"
        pick["change"] = "id=" + Center(self.core).ask(self.ws, self.owner, "Show me how many editions there are for each language.")
        with self.core.store.tx() as c:
            pick["proposal"] = "id=" + ins(c, "proposal", id=new_id("pr"), workspace_id=self.ws, feature_id="tally", edition_id=e["id"], edition_version=e["version"], edits={"title": "Another title"}, reason="Shorter", state="open", created_at=self.clock.now())
        d = self.core.home / "work" / "uploads"
        d.mkdir(parents=True, exist_ok=True)
        (d / "in").write_bytes(b"film" * 99)
        pick["film"] = "id=" + clips.take(self.core, self.ws, self.owner, d / "in", "surf.mp4", mine=True)["film"]
        with mock.patch.object(studio, "worker", Cutter()):
            self.run_jobs("clip.find", "edition.render")
        pick["clip"] = "id=" + self.core.store.val("SELECT e.id FROM edition e JOIN story s ON s.id=e.story_id WHERE s.kind='clip' LIMIT 1")
        e = self.core.store.one("SELECT id,digest FROM edition WHERE id=?", pick["clip"][3:])
        with self.core.store.tx() as c:
            pick["op"] = pick["post"] = "id=" + hand.give(self.core, c, self.ws, e["id"], e["digest"], hand.places(c, self.ws)[0]["id"], [hand.places(c, self.ws)[0]["id"]], self.owner)["id"]
            look = lists.clip("nasa", "x1", "https://images.nasa.gov/details/x1", "A walk on the Moon") | {"reuse": "check", "note": "A brand can be seen."}
            pick["line"] = "id=" + ins(c, "account", id=new_id("ac"), workspace_id=self.ws, platform="telegram", environment="live", adapter="telegram", external_id="@clips", label="Clips", status="connected", created_at=self.clock.now())
            pick["viral"] = "id=" + board.put(self.core, c, self.ws, sources.get(c, self.ws, "nasa"), look, self.clock.now())
        rel = Releases(self.home, base(self.home / "installed"), self.clock.now)
        rel.start()
        up = Updates(self.core)
        up.trust(self.sess["token"], PASS, self.ws, "maker", "Maker", PUB.public.hex(), 30)
        pick["update"] = "id=" + up.take(self.ws, self.owner, package(rel, self.clock.now(), self.home / "new.attnpkg"))["change"]
        with self.core.store.tx() as c:
            set_meta(c, "newer", '{"version":"9.0.0"}')
        kinds = set(re.findall(r'case "([a-z]+)":', (ROOT / "web/js/forms.js").read_text().split("export function field(")[1].split("export function")[0])) | {"text"}
        self.assertGreater(len(kinds), 12, "the page's own list")
        for n, a in actions.ACTS.items():
            s, f, _ = self.web.get(f"{self.W}/form/{n}?{pick.get('film' if n == 'clip.new' else n.split('.')[0], '')}")
            self.assertEqual(s, 200, f"{n}: {f}")
            self.assertTrue(f["label"][0].isupper() and len(f["label"]) <= 48, n)
            self.assertIn(a.perm, ALL_PERMS)
            self.assertEqual(a.fields is None, f["fields"] == [], n)
            names = [x["name"] for x in f["fields"]]
            self.assertEqual(len(names), len(set(names)), n)
            for x in f["fields"]:
                self.assertIn(x["type"], kinds, n)
                self.assertTrue(x["label"] or x["type"] == "hidden", n)
                self.assertFalse(x["type"] == "link" and x.get("hint"), f"{n}.{x['name']}: a link is there to be opened, not to be typed")
                if x["type"] in ("choice", "choices"):
                    self.assertTrue(x["options"] and all(o["label"] for o in x["options"]), f"{n}.{x['name']}")
            if a.danger:
                self.assertTrue(a.text or a.fields, f"{n} is dangerous and explains nothing")

    def test_a_disabled_button_says_why(self):
        self.person("readonly")
        w = self.browser("readonly")
        c = {x["name"]: x for x in w.get(f"{self.W}/commands")[1]["actions"]}
        self.assertIn("This needs Owner", c["resume"]["why"])
        self.assertIn("This needs Operator or Owner", c["edition.edit"]["why"])
        self.assertEqual(set(c), set(actions.ACTS))
        f = w.get(f"{self.W}/form/resume")[1]
        self.assertEqual((f["allowed"], f["fields"]), (False, []))
        self.assertTrue(all(x["why"] == "" for x in self.web.get(f"{self.W}/commands")[1]["actions"]))

    def test_a_double_click_acts_once(self):
        b = {"kind": "revenue", "amount": "12.50", "currency": "USD", "note": "sponsor", "number": "A-1", "request_id": "click-0001"}
        self.again()
        x, y = self.do("money.add", b), self.do("money.add", b)
        self.assertEqual((x[0], x[1]), (y[0], y[1]))
        z = self.do("money.add", {**b, "request_id": "click-0002"})
        self.assertEqual((z[1]["recorded"], z[1]["said"]), (False, "This number was already recorded. Nothing changed."))
        self.assertEqual(self.core.store.val("SELECT SUM(micro) FROM money WHERE kind='revenue'"), 12_500_000)
        m = self.web.get(f"{self.W}/money")[1]["statement"]
        self.assertEqual((m["revenue"], m["profit"]), (12_500_000, 12_500_000))

    def test_unknown_revenue_is_not_zero(self):
        m = self.web.get(f"{self.W}/money")[1]["statement"]
        self.assertEqual((m["revenue"], m["contribution"], m["profit"]), (None, None, None))
        self.assertIn("unknown, not zero", m["note"])

    def test_amounts_are_exact(self):
        self.assertEqual([actions.micro(x) for x in ("0.1", "19.99", "1,250.000001", " 3 ")], [100_000, 19_990_000, 1_250_000_001, 3_000_000])
        for bad in ("", "abc", "1e400", "nan", "inf", "99999999999"):
            with self.assertRaises(actions.Invalid, msg=bad):
                actions.micro(bad)

    def test_the_spending_limit_needs_the_newest_page(self):
        self.again()
        b = self.web.get(f"{self.W}/state")[1]["money"]["budgets"][0]
        self.assertEqual(self.do("costs.choose", {"to": "both", "version": b["version"], "limit": "25", "phrase": PASS})[0], 200)
        s, x, _ = self.do("costs.choose", {"to": "both", "version": b["version"], "limit": "99", "phrase": PASS})
        self.assertEqual(s, 409, x)
        self.assertEqual(self.web.get(f"{self.W}/state")[1]["money"]["budgets"][0]["limit"], 25_000_000)


class Journey(Served, _Platform):
    """From connecting a channel to a confirmed post, using only the app. The channel is the practice platform."""

    def test_connecting_a_channel(self):
        self.again()
        with self.core.store.tx() as c:
            self.core.store.put_setting(c, self.ws, "practice_url", self.url, 0, self.owner)
        s, a, _ = self.do("account.add", {"platform": "youtube", "label": "Second practice channel", "environment": "test", "langs": ["en"], "tz": "Asia/Seoul"})
        self.assertEqual(s, 200, a)
        s, b, _ = self.do("account.connect", {"id": a["account"], "client_id": "practice-client", "client_secret": "practice-secret"})
        self.assertEqual(s, 200, b)
        self.assertTrue(b["go"].startswith(self.url))
        back = allow(b["go"], "deny")
        s, page, _ = self.browser().get("/connect/youtube/callback?" + urllib.parse.urlencode(back))
        self.assertIn(b"Not connected", page)
        b = self.do("account.connect", {"id": a["account"], "client_id": "practice-client", "client_secret": "practice-secret"})[1]
        back = allow(b["go"])
        s, page, _ = self.browser().get("/connect/youtube/callback?" + urllib.parse.urlencode({**back, "state": back["state"][:-3] + "abc"}))
        self.assertIn(b"Not connected", page, "a forged return")
        s, page, _ = self.browser().get("/connect/youtube/callback?" + urllib.parse.urlencode({"state": "<script>alert(1)</script>", "error": "<img src=x>"}))
        self.assertNotIn(b"<script>", page)
        self.assertNotIn(b"<img", page)

    def test_the_same_return_cannot_be_used_twice(self):
        self.again()
        b = self.do("account.connect", {"id": self.acc, "client_id": "practice-client", "client_secret": "practice-secret"})[1]
        back = urllib.parse.urlencode(allow(b["go"]))
        self.assertIn(b"is connected", self.browser().get("/connect/youtube/callback?" + back)[1])
        self.assertIn(b"Not connected", self.browser().get("/connect/youtube/callback?" + back)[1])

    def test_correct_review_approve_deliver(self):
        e = self.make()
        d = self.web.get(f"{self.W}/edition/{e['id']}")[1]
        f = {x["name"]: x for x in self.web.get(f"{self.W}/form/edition.edit?id={e['id']}")[1]["fields"]}
        self.assertIn("title", f)
        s, b, _ = self.do("edition.edit", {"id": e["id"], "version": d["version"], "title": "Will you see the aurora on Wednesday night?"})
        self.assertEqual(s, 200, b)
        self.assertEqual(self.do("edition.edit", {"id": e["id"], "version": d["version"], "title": "Second try from an old page"})[0], 409)
        self.run_jobs("edition.render")
        n = self.web.get(f"{self.W}/edition/{b['edition']}")[1]
        self.assertEqual((n["state"], n["meta"]["title"], n["revision"]), ("review", "Will you see the aurora on Wednesday night?", d["revision"] + 1))
        self.assertEqual(self.do("edition.edit", {"id": n["id"], "version": n["version"], "title": n["script"]["title"]})[0], 422, "a change that changes nothing")
        score = {f"score.{k}": 4 for k in SCORES}
        s, r, _ = self.do("edition.review", {"id": n["id"], "digest": d["digest"], "verdict": "pass", **score})
        self.assertEqual(s, 409, f"scores for another file: {r}")
        self.assertEqual(self.do("edition.review", {"id": n["id"], "digest": n["digest"], "verdict": "pass", **{**score, "score.accuracy": 9}})[0], 422)
        s, r, _ = self.do("edition.review", {"id": n["id"], "digest": n["digest"], "verdict": "pass", **score})
        self.assertEqual(s, 200, r)
        to = [o for x in self.web.get(f"{self.W}/form/edition.approve?id={n['id']}")[1]["fields"] if x["name"] == "account" for o in x["options"]]
        exp = next(o for o in to if not o["disabled"] and o["value"] == self.acc)
        n = self.web.get(f"{self.W}/edition/{n['id']}")[1]
        s, o, _ = self.do("edition.approve", {"id": n["id"], "digest": n["digest"], "account": exp["value"], "visibility": "private"})
        self.assertEqual(s, 200, o)
        self.drain()
        x = self.web.get(f"{self.W}/op/{o['op']['id']}")[1]
        self.assertEqual(x["state"], "held", "nobody signed an authorization yet")
        self.assertTrue(x["hold_reason"])
        self.again()
        s, g, _ = self.do("grant.issue", {"account": exp["value"], "action": "publish", "principal": self.owner, "visibility": ["private"], "languages": ["en"], "per_day": 1, "total": 1, "days": 1, "phrase": PASS})
        self.assertEqual(s, 200, g)
        self.assertEqual(self.do("op.retry", {"id": o["op"]["id"]})[0], 200)
        self.drain()
        x = self.web.get(f"{self.W}/op/{o['op']['id']}")[1]
        self.assertNotIn(x["state"], ("held", "failed", "planned"), x["hold_reason"])
        self.assertTrue(x["receipts"])

    def test_wrong_claim_freezes_what_uses_it(self):
        e = self.make()
        s = self.web.get(f"{self.W}/story/{e['story_id']}")[1]
        used = {d["ref"] for d in self.web.get(f"{self.W}/edition/{e['id']}")[1]["depends_on"] if d["kind"] == "claim"}
        c = next(x for x in s["claims"] if x["id"] in used)
        r = self.do("claim.correct", {"id": c["id"], "status": "refuted", "why": "The page was corrected."})
        self.assertEqual(r[0], 200, r[1])
        self.assertEqual(self.web.get(f"{self.W}/edition/{e['id']}")[1]["state"], "held")

    def test_reading_a_page_is_recorded_as_a_persons_word(self):
        e = self.make()
        s = self.web.get(f"{self.W}/story/{e['story_id']}")[1]
        c = next(x for x in s["claims"] if x["only_summary"])
        url = c["evidence"][0]["url"]
        self.assertEqual(self.do("claim.confirm", {"id": c["id"], "url": url, "says": "ok"})[0], 422)
        self.assertEqual(self.do("claim.confirm", {"id": c["id"], "url": "https://other.example/", "says": "The page says exactly this about it."})[0], 404)
        self.assertEqual(self.do("claim.confirm", {"id": c["id"], "url": url, "says": "The page says exactly this about it."})[0], 200)
        c = next(x for x in self.web.get(f"{self.W}/story/{e['story_id']}")[1]["claims"] if x["id"] == c["id"])
        self.assertFalse(c["only_summary"])


class ReadOnly(Served):
    def test_nothing_changes_while_recovering(self):
        with self.core.store.tx() as c:
            c.execute("INSERT INTO meta VALUES('mode','recovering') ON CONFLICT(k) DO UPDATE SET v=excluded.v")
        self.again()
        can = {r.name for r in self.app.door.rows if r.method == "POST" and r.recovery}
        self.assertEqual(can, {"/api/login", "/api/logout", "/api/step_up", "/api/session/end", f"/api/w/{{ws}}/touch", "stop.all", "stop.channel", "grant.revoke", "recovery.look", "recovery.settle", "recovery.history", "recovery.finish"})
        before = self.core.store.val("SELECT count(*) FROM audit")
        for r in self.app.door.rows:
            if r.method == "POST" and not r.recovery:
                s, b, _ = self.web.post(r.path.replace("{ws}", self.ws).replace("{key}", "x"))
                self.assertEqual((s, b["error"]), (409, "recovering"), r.name)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit"), before)
        self.assertEqual(self.web.get(f"{self.W}/state")[1]["mode"], "recovering")
        self.assertEqual(self.do("stop.all")[0], 200)


__all__ = ["Attacks", "views"]
