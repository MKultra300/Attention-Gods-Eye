"""New versions of the app, prepared inside the app: taken in, rehearsed on a copy, signed, asked for, reported, taken back."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from attn import work
from attn.change import cases, rehearse
from attn.change.updates import Updates
from attn.kernel import pack
from attn.kernel.clock import DAY, HOUR, MINUTE
from attn.kernel.errors import AttnError, Conflict, Denied, Invalid
from gateway.releases import Releases, load, save
from tests.support import PASS, CoreCase
from tests.test_package import Key
from tests.test_server import Served as _Served
from tests.update_kit import PUB, base, package

FAST = ["test_kernel_safety.StopTests", "test_kernel_safety.BudgetTests"]  # shows the mechanism; `Complete` runs the whole list


class UpdateCase(CoreCase):
    short = True

    def setUp(self) -> None:
        super().setUp()
        self.rel = Releases(self.home, base(self.home / "installed"), self.clock.now)
        self.rel.start()
        self.up = Updates(self.core)
        if self.short:
            p = mock.patch.object(rehearse, "PROTECTED", FAST)
            p.start()
            self.addCleanup(p.stop)
        self.pub = PUB
        self.dir = Path(tempfile.mkdtemp(prefix="attn-new-", dir=self.home))
        f = self.rel.folder(self.rel.state()["active"])
        self.files = {n: (f / n).read_bytes() for n in ("attn/kernel/budget.py", "attn/kernel/stop.py", "attn/story/numbers.py", "attn/story/write.py")}

    def trust(self, who: str = "maker", key: Key | None = None) -> None:
        self.up.trust(self.sess["token"], PASS, self.ws, who, "Maker", (key or self.pub).public.hex(), 90)

    def package(self, version: str = "1.0.1", number: int = 2, now: int | None = None, **kw) -> Path:
        return package(self.rel, now or self.clock.now(), self.dir / f"{version}-{number}.attnpkg", version, number, **kw)

    def take(self, **kw) -> str:
        return self.up.take(self.ws, self.owner, self.package(**kw))["change"]

    def row(self, cid: str) -> dict:
        r = self.core.store.one("SELECT * FROM change_ WHERE id=?", cid)
        return {**dict(r), "plan": json.loads(r["plan"]), "evidence": json.loads(r["evidence"]), "approval": json.loads(r["approval"] or "null")}

    def rehearsed(self, **kw) -> str:
        self.trust()
        cid = self.take(**kw)
        self.up.start(self.ws, cid, self.owner)
        self.assertEqual(work.one(self.core, "t", ["update.rehearse"]), "done")
        return cid

    def results(self, cid: str) -> dict:
        return {x["id"]: x["result"] for x in self.row(cid)["evidence"]["rehearsal"]["tests"]}

    def answer(self, **last) -> None:
        """What the supervisor writes after a switch."""
        save(self.home / "gateway/state.json", {"at": self.clock.now(), "phase": "running", "last": {"at": self.clock.now(), **last}, "release": {}})


class Taken(UpdateCase):
    def test_a_package_from_somebody_unknown_waits_until_the_owner_trusts_them(self):
        p = self.package()
        cid = self.up.take(self.ws, self.owner, p)["change"]
        r = self.row(cid)
        self.assertEqual((r["state"], r["kind"], r["plan"]["to"], r["plan"]["from"]), ("stranger", "patch", "1.0.1", "1.0.0"))
        self.assertIn("maker", r["plan"]["publisher"]["id"])
        with self.assertRaises(Conflict):
            self.up.start(self.ws, cid, self.owner)
        with self.assertRaises(Denied):
            self.up.trust(self.sess["token"], "wrong wrong wrong", self.ws, "maker", "Maker", self.pub.public.hex(), 90)
        self.trust()
        self.up.again(self.ws, cid, self.owner)
        self.assertEqual(self.row(cid)["state"], "checked")
        self.assertTrue(all(x["result"] == "pass" for x in self.row(cid)["evidence"]["checks"]))

    def test_nobody_vouched_for_it_within_a_week(self):
        cid = self.up.take(self.ws, self.owner, self.package())["change"]
        self.clock.advance(6 * DAY)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], len(list((self.home / "work/strangers").glob("*")))), ("stranger", 1))
        self.clock.advance(DAY + 1)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], list((self.home / "work/strangers").glob("*"))), ("cancelled", []))
        self.assertIn("week", self.up.view(self.ws, cid)["events"][-1]["detail"]["why"])

    def test_the_wrong_key_for_a_known_name_is_refused(self):
        self.trust()
        with self.assertRaises(Invalid) as e:
            self.take(key=Key())
        self.assertEqual(e.exception.code, "signature")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM change_"), 0)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='update.refused'"), 1)

    def test_a_changed_old_or_unfit_package_is_refused_and_written_down(self):
        self.trust()
        good = self.package()
        b = bytearray(good.read_bytes())
        i = b.find(b"files/attn/tasks.py") + 60
        b[i] ^= 1
        bad = self.dir / "changed.attnpkg"
        bad.write_bytes(bytes(b))
        for path, code in ((bad, "tampered"), (self.package("0.9.0", 1, host={"min": "0.1.0", "below": "2.0.0"}), "obsolete"), (self.package("1.0.2", 3, now=self.clock.now() - 90 * DAY), "expired"), (self.package("2.0.0", 4, host={"min": "2.0.0", "below": "3.0.0"}), "incompatible"),
                           (self.package("1.0.3", 5, runtime="0" * 64), "incompatible")):
            with self.assertRaises(Invalid) as e:
                self.up.take(self.ws, self.owner, path)
            self.assertEqual(e.exception.code, code, path.name)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='update.refused'"), 5)
        self.assertEqual([x["version"] for x in self.rel.all()], ["1.0.0"])

    def test_the_same_package_twice_is_one_change(self):
        self.trust()
        a, b = self.take(), self.take()
        self.assertEqual(a, b)

    def test_nothing_happens_without_the_supervisor(self):
        p = self.package()
        for f in ("current.json", "current.copy.json"):
            (self.home / "releases" / f).unlink()
        with self.assertRaises(Conflict) as e:
            self.up.take(self.ws, self.owner, p)
        self.assertEqual(e.exception.code, "no_supervisor")


class Trust(UpdateCase):
    def test_the_list_grows_loses_and_reaches_the_supervisor(self):
        self.trust("one", Key())
        self.trust("two", Key())
        self.assertEqual({p["id"] for p in self.up.publishers()}, {"one", "two"})
        self.assertEqual(load(self.home / "releases/trust.json")["doc"]["version"], 2)
        self.up.distrust(self.sess["token"], PASS, self.ws, "one")
        self.assertEqual(set(self.rel.trust()), {"two"})

    def test_a_key_must_be_a_key(self):
        for k in ("", "zz" * 32, "ab" * 31):
            with self.assertRaises(Invalid):
                self.up.trust(self.sess["token"], PASS, self.ws, "maker", "Maker", k, 90)

    def test_small_patches_in_advance_never_from_this_computer_itself(self):
        self.trust()
        with self.assertRaises(Invalid):
            self.up.standing(self.sess["token"], PASS, self.ws, ["local"], (3, 5), 90)
        with self.assertRaises(Invalid):
            self.up.standing(self.sess["token"], PASS, self.ws, ["nobody"], (3, 5), 90)
        self.up.standing(self.sess["token"], PASS, self.ws, ["maker"], (3, 5), 90)
        self.assertEqual(self.up.allowed()["hours"], [3, 5])
        self.up.standing(self.sess["token"], PASS, self.ws, [], (3, 5), 90)
        self.assertIsNone(self.up.allowed())
        self.assertFalse((self.home / "releases/standing.json").exists())

    def test_a_restored_computer_does_not_patch_itself(self):
        """Trust in a publisher may come back with a backup. A permission to act unattended may not."""
        self.trust()
        self.up.standing(self.sess["token"], PASS, self.ws, ["maker"], (0, 24), 90)
        d = Path(tempfile.mkdtemp(prefix="attn-bk-", dir=self.dir))
        self.core.backup.protect(PASS, d)
        self.core.backup.make()
        from attn.kernel import backup
        new = self.dir / "new-home"
        backup.restore(d, new, PASS, clock=self.clock, kdf_n=2 ** 10, rehearsal=False)
        other = self.open(new)
        self.assertIsNone(Updates(other).allowed())
        self.assertEqual([p["id"] for p in Updates(other).publishers()], ["maker"])


class Rehearsing(UpdateCase):
    def seed(self) -> str:
        """Older data with something waiting."""
        a = self.account()
        self.grant(account=a)
        now = self.clock.now()
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "story.refresh", "waits", {"x": 1}, not_before=now + DAY)
        self.core.vault.put_secret(self.ws, "yt:refresh", "a very secret token")
        return a

    def test_a_good_update_passes_on_a_copy_and_touches_nothing(self):
        self.seed()
        n = self.core.store.schema_version() + 1
        before = (self.core.store.schema_version(), self.core.store.val("SELECT count(*) FROM job"))
        cid = self.rehearsed(change={f"attn/migrations/{n:04d}_more.sql": b"ALTER TABLE story ADD COLUMN mood TEXT;\n"}, migrations=[{"n": n, "undo": "code"}])
        r = self.row(cid)
        self.assertEqual(r["state"], "rehearsed", r["evidence"]["rehearsal"])
        got = self.results(cid)
        for k in ("copy.clean", "migrate", "records", "jobs", "starts", "pages", "protected", "cases.same", "cases.time", "way_back"):
            self.assertEqual(got.get(k), "pass", (k, r["evidence"]["rehearsal"]["tests"]))
        self.assertGreaterEqual(r["evidence"]["rehearsal"]["cases"]["n"], 20)
        self.assertEqual((self.core.store.schema_version(), self.core.store.val("SELECT count(*) FROM job WHERE kind<>'update.rehearse'")), before, "the data in use is untouched")
        self.assertEqual(list((self.home / "work").glob("rehearsal*")), [], "the copy is gone")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM job WHERE state='failed'"), 0)

    def test_the_copy_holds_no_secret_no_session_and_no_permission_to_act(self):
        self.seed()
        d = self.dir / "copy"
        rehearse.copy(self.core, d)
        with closing(sqlite3.connect(d / "attention.db")) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM session WHERE revoked_at IS NULL").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT count(*) FROM grant_ WHERE revoked_at IS NULL").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT count(*) FROM job").fetchone()[0], 1)
        self.assertFalse(any(b"a very secret token" in p.read_bytes() for p in d.rglob("*") if p.is_file()))
        self.assertNotEqual((d / "vault/master.key").read_bytes(), (self.home / "vault/master.key").read_bytes())

    def test_a_version_that_loses_records_is_stopped(self):
        self.seed()
        n = self.core.store.schema_version() + 1
        cid = self.rehearsed(change={f"attn/migrations/{n:04d}_tidy.sql": b"DELETE FROM job_event;\nDELETE FROM job;\nDELETE FROM grant_;\n"}, migrations=[{"n": n, "undo": "backup"}])
        r = self.row(cid)
        self.assertEqual((r["state"], self.results(cid)["records"], self.results(cid)["jobs"]), ("failed", "fail", "fail"))
        self.assertIn("grant", next(x["detail"] for x in r["evidence"]["rehearsal"]["tests"] if x["id"] == "records"))
        with self.assertRaises(Conflict):
            self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)

    def test_a_version_that_does_not_start_is_stopped(self):
        cid = self.rehearsed(change={"attn/server/http.py": b"raise RuntimeError('broken')\n"})
        self.assertEqual((self.row(cid)["state"], self.results(cid)["starts"]), ("failed", "fail"))

    def test_a_version_with_a_weaker_stop_is_caught_by_the_tests_of_the_installed_one(self):
        src = self.files["attn/kernel/stop.py"].decode()
        weak = src.replace("def blocked(", "def blocked(self, *a, **k):\n        return None\n\n    def _blocked(", 1)
        self.assertNotEqual(src, weak)
        gone = {"tests/test_kernel_safety.py": b"import unittest\nclass StopTests(unittest.TestCase):\n    def test_a(self): pass\nclass BudgetTests(unittest.TestCase):\n    def test_a(self): pass\n"}
        cid = self.rehearsed(change={"attn/kernel/stop.py": weak.encode(), **gone})
        self.assertEqual((self.row(cid)["state"], self.results(cid)["protected"]), ("failed", "fail"), "its own softened tests do not count")

    def test_a_version_that_says_other_numbers_is_stopped(self):
        src = self.files["attn/story/numbers.py"].decode()
        wrong = src.replace("def digits(x: float | int, lang: str) -> str:\n", "def digits(x: float | int, lang: str) -> str:\n    x = x + 1\n", 1)
        self.assertNotEqual(src, wrong)
        cid = self.rehearsed(change={"attn/story/numbers.py": wrong.encode()})
        self.assertEqual((self.row(cid)["state"], self.results(cid)["cases.same"]), ("failed", "fail"))
        self.assertTrue(any(x.startswith("text.") for x in self.row(cid)["evidence"]["rehearsal"]["cases"]["changed"]))

    def test_a_much_slower_version_is_stopped(self):
        src = self.files["attn/story/write.py"].decode()
        slow = src.replace("def build(", "def build(*a, **k):\n    import time\n    time.sleep(0.12)\n    return _build(*a, **k)\n\n\ndef _build(", 1)
        cid = self.rehearsed(change={"attn/story/write.py": slow.encode()})
        self.assertEqual((self.row(cid)["state"], self.results(cid)["cases.same"], self.results(cid)["cases.time"]), ("failed", "pass", "fail"))

    def test_one_busy_moment_of_the_computer_does_not_count(self):
        once = self.dir / "once"
        slow = self.files["attn/story/write.py"].decode().replace("def build(", f"def build(*a, **k):\n    import os, sys, time\n    if 'cases.py' in sys.argv[0] and not os.path.exists({str(once)!r}):\n        open({str(once)!r}, 'w').close()\n        time.sleep(1)\n    return _build(*a, **k)\n\n\ndef _build(", 1)
        cid = self.rehearsed(change={"attn/story/write.py": slow.encode()})
        self.assertTrue(once.exists())
        self.assertEqual((self.row(cid)["state"], self.results(cid)["cases.time"]), ("rehearsed", "pass"))

    def test_a_busy_minute_does_not_count_either(self):
        """The cases about safety run once in each round, so nothing in the same round can make up for a disturbance."""
        once = self.dir / "once"
        src = self.files["attn/kernel/budget.py"].decode()
        slow = src.replace("    def reserve(", f"    def reserve(self, *a, **k):\n        import os, sys, time\n        if 'cases.py' in sys.argv[0] and not os.path.exists({str(once)!r}):\n            open({str(once)!r}, 'w').close()\n            time.sleep(0.7)\n        return self._reserve(*a, **k)\n\n    def _reserve(", 1)
        self.assertNotEqual(src, slow)
        cid = self.rehearsed(change={"attn/kernel/budget.py": slow.encode()})
        self.assertTrue(once.exists())
        self.assertEqual((self.row(cid)["state"], self.results(cid)["cases.time"]), ("rehearsed", "pass"))


class Complete(UpdateCase):
    short = False

    def test_with_every_safety_test_of_the_installed_version(self):
        cid = self.rehearsed()
        t = next(x for x in self.row(cid)["evidence"]["rehearsal"]["tests"] if x["id"] == "protected")
        self.assertEqual((self.row(cid)["state"], t["result"]), ("rehearsed", "pass"), t)
        self.assertGreater(int(t["detail"].split(" ")[0]), 100, "a list that finds no tests would prove nothing")


class Cases(unittest.TestCase):
    def test_at_least_twenty_matched_cases_and_the_same_twice(self):
        a, b = cases.run(), cases.run()
        self.assertGreaterEqual(len(a), 20)
        self.assertEqual({k: v["digest"] for k, v in a.items()}, {k: v["digest"] for k, v in b.items()})
        self.assertEqual({v["group"] for v in a.values()}, {"texts", "films", "safety", "ranking"})


class Asking(UpdateCase):
    """From the signature to the supervisor's answer."""

    def ready(self, **kw) -> str:
        """A version that passed its rehearsal. The rehearsal itself is tested above."""
        self.trust()
        cid = self.take(**kw)
        with self.core.store.tx() as c:
            ev = self.row(cid)["evidence"] | {"rehearsal": {"ok": True, "at": self.clock.now(), "tests": [], "cases": {"n": 24}, "back": "code"}}
            c.execute("UPDATE change_ SET state='rehearsed',evidence=?,version=version+1 WHERE id=?", (json.dumps(ev), cid))
        return cid

    def ask(self) -> dict | None:
        return load(self.home / "gateway/ask.json")

    def test_signed_now_and_running(self):
        cid = self.ready()
        with self.assertRaises(Denied):
            self.up.approve(self.sess["token"], "wrong wrong wrong", self.ws, cid, 0)
        self.assertIsNone(self.ask())
        self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)
        a = self.ask()
        self.assertEqual((a["do"], a["package"], self.row(cid)["state"]), ("activate", self.row(cid)["package_sha"], "asked"))
        self.rel.allow(a["package"], a["approval"])  # the supervisor accepts exactly this
        self.answer(id=a["id"], ok=True, returned=False, version="1.0.1", text="Version 1.0.1 runs.", down_ms=2100)
        self.up.watch()
        r = self.row(cid)
        self.assertEqual((r["state"], r["evidence"]["outcome"]["down_ms"]), ("active", 2100))

    def test_a_one_way_change_of_the_data_needs_a_second_yes(self):
        cid = self.ready(version="1.1.0", migrations=[{"n": self.core.store.schema_version() + 1, "undo": "backup"}])
        with self.assertRaises(Invalid) as e:
            self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)
        self.assertEqual(e.exception.detail.get("field"), "one_way")
        self.assertIsNone(self.ask())
        self.up.approve(self.sess["token"], PASS, self.ws, cid, 0, one_way=True)
        self.rel.allow(self.ask()["package"], self.ask()["approval"])

    def test_at_the_time_that_was_chosen_and_not_before(self):
        cid = self.ready()
        at = self.clock.now() + 6 * HOUR
        self.up.approve(self.sess["token"], PASS, self.ws, cid, at)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], self.ask()), ("scheduled", None))
        self.clock.advance(6 * HOUR + MINUTE)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], self.ask()["package"]), ("asked", self.row(cid)["package_sha"]))
        self.rel.allow(self.ask()["package"], self.ask()["approval"])

    def test_called_off_before_its_time(self):
        cid = self.ready()
        self.up.approve(self.sess["token"], PASS, self.ws, cid, self.clock.now() + HOUR)
        self.up.cancel(self.ws, cid, self.owner)
        self.clock.advance(2 * HOUR)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], self.ask()), ("cancelled", None))

    def test_a_missed_time_asks_again_instead_of_updating_days_later(self):
        cid = self.ready()
        self.up.approve(self.sess["token"], PASS, self.ws, cid, self.clock.now() + HOUR)
        self.clock.advance(2 * DAY)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], self.ask()), ("rehearsed", None))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE dedupe=? AND resolved_at IS NULL", f"change:{cid}"), 1)

    def test_a_version_that_was_taken_back_is_one_open_incident(self):
        cid = self.ready()
        self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)
        self.answer(id=self.ask()["id"], ok=False, returned=True, version="1.0.0", why="The app did not answer.", text="Version 1.0.1 did not work: The app did not answer. Version 1.0.0 runs again and nothing was lost.")
        self.up.watch()
        self.up.watch()
        self.assertEqual(self.row(cid)["state"], "returned")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE cause_key=? AND state<>'resolved'", f"update:{cid}"), 1)

    def test_a_refusal_of_the_supervisor_is_shown(self):
        cid = self.ready()
        self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)
        self.answer(id=self.ask()["id"], do="activate", ok=False, code="tampered", text="The program files of version 1.0.1 were changed on this computer.")
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], self.row(cid)["evidence"]["outcome"]["code"]), ("refused", "tampered"))

    def test_no_answer_becomes_an_incident(self):
        cid = self.ready()
        self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)
        self.clock.advance(11 * MINUTE)
        self.up.watch()
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE cause_key=? AND state<>'resolved'", f"update:{cid}"), 1)

    def test_a_changed_active_version_ends_the_approval(self):
        """The signature names the version it was tested on."""
        cid = self.ready()
        at = self.clock.now() + HOUR
        self.up.approve(self.sess["token"], PASS, self.ws, cid, at)
        s = self.rel.state()
        other = self.rel.add(self.package("1.0.2", 3))
        self.rel.point(other["digest"], "test")
        self.clock.advance(HOUR + MINUTE)
        self.up.watch()
        self.assertEqual((self.row(cid)["state"], self.ask()), ("checked", None), "it has to be rehearsed on the version that runs now")
        self.assertNotEqual(s["active"], self.rel.state()["active"])

    def test_a_small_patch_goes_in_alone_only_when_allowed_in_advance(self):
        cid = self.ready()
        self.up.watch()
        self.assertIsNone(self.ask(), "nothing was allowed")
        h = (self.clock.now() // HOUR) % 24
        self.up.standing(self.sess["token"], PASS, self.ws, ["maker"], ((h + 2) % 23, (h + 2) % 23 + 1), 90)
        self.up.watch()
        self.assertIsNone(self.ask(), "not at this hour")
        self.up.standing(self.sess["token"], PASS, self.ws, ["maker"], (0, 24), 90)
        self.up.watch()
        self.assertEqual((self.ask()["unattended"], self.row(cid)["state"]), (True, "asked"))
        self.assertEqual(self.rel.unattended(self.ask()["package"]), "")

    def test_a_bigger_step_always_waits_for_a_person(self):
        self.up.trust(self.sess["token"], PASS, self.ws, "maker", "Maker", self.pub.public.hex(), 90)
        self.up.standing(self.sess["token"], PASS, self.ws, ["maker"], (0, 24), 90)
        for kw in ({"version": "1.1.0"}, {"version": "1.0.1", "number": 3, "risk": "normal"}):
            cid = self.ready(**kw)
            self.up.watch()
            self.assertEqual((self.row(cid)["state"], self.ask()), ("rehearsed", None), kw)

    def test_going_back_is_signed_too(self):
        cid = self.ready()
        self.up.approve(self.sess["token"], PASS, self.ws, cid, 0)
        a = self.ask()
        old = self.rel.state()["active"]
        self.rel.point(a["package"], "update")
        self.answer(id=a["id"], ok=True, version="1.0.1", text="Version 1.0.1 runs.")
        self.up.watch()
        (self.home / "gateway/ask.json").unlink()
        with self.assertRaises(Denied) as e:
            self.up.back(self.sess["token"], "wrong wrong wrong wrong", self.ws, cid)
        self.assertEqual((e.exception.code, self.row(cid)["state"]), ("bad_passphrase", "active"))
        self.up.back(self.sess["token"], PASS, self.ws, cid)
        b = self.ask()
        self.assertEqual((b["do"], b["approval"]["doc"]["package"]), ("back", old))
        self.rel.allow(old, b["approval"], action="back")
        self.answer(id=b["id"], do="back", ok=True, version="1.0.0", text="Version 1.0.0 runs again.")
        self.up.watch()
        self.assertEqual(self.row(cid)["state"], "undone")

    def test_only_the_owner_signs(self):
        cid = self.ready()
        self.step_up()
        self.core.auth.add_member(self.sess["token"], self.ws, "Op", "op", "another long passphrase", "operator", ["en"])
        s = self.core.auth.login("op", "another long passphrase", "d")
        for f in (lambda: self.up.approve(s["token"], "another long passphrase", self.ws, cid, 0), lambda: self.up.trust(s["token"], "another long passphrase", self.ws, "x", "X", Key().public.hex(), 9),
                  lambda: self.up.standing(s["token"], "another long passphrase", self.ws, ["maker"], (3, 5), 9), lambda: self.up.back(s["token"], "another long passphrase", self.ws, cid)):
            with self.assertRaises(AttnError) as e:
                f()
            self.assertIn(e.exception.code, ("role", "denied"))
        self.assertIsNone(self.ask())


class OnThePage(_Served):
    """The same through the doors of the app: forms, roles, one passphrase, and what the page is told."""

    def setUp(self) -> None:
        super().setUp()
        self.rel = Releases(self.home, base(self.home / "installed"), self.clock.now)
        self.rel.start()
        p = mock.patch.object(rehearse, "PROTECTED", FAST)
        p.start()
        self.addCleanup(p.stop)
        self.again()

    def package(self, **kw) -> bytes:
        (self.home / "work").mkdir(exist_ok=True)
        p = package(self.rel, self.clock.now(), self.home / "work/new.attnpkg", **kw)
        b = p.read_bytes()
        p.unlink()
        return b

    def ok(self, action: str, /, **body) -> dict:
        s, r, _ = self.do(action, body)
        self.assertEqual(s, 200, (action, r))
        return r

    def send(self, data: bytes, web=None) -> str:
        s, r, _ = (web or self.web).ask("POST", f"{self.W}/upload", raw=data, headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(s, 200, r)
        return r["upload"]

    def form(self, name: str, query: str = "") -> dict:
        s, f, _ = self.web.get(f"{self.W}/form/{name}?{query}")
        self.assertEqual(s, 200, (name, f))
        return {x["name"]: x for x in f["fields"]}

    def test_from_the_file_to_the_request(self):
        r = self.ok("update.take", upload=self.send(self.package()))
        cid = r["change"]
        self.assertIn("trust", r["said"])
        v = self.web.get(f"{self.W}/change/{cid}")[1]
        self.assertEqual((v["kind"], v["state"], v["label"], v["plan"]["to"]), ("patch", "stranger", "Publisher not known yet", "1.0.1"))
        f = self.form("update.trust", f"id={cid}")
        self.assertEqual((f["publisher"]["value"], f["key"]["value"]), ("maker", ""), "the key never comes from the package")
        s, r, _ = self.do("update.trust", {"publisher": "maker", "name": "Maker", "key": PUB.public.hex(), "days": 365, "phrase": "wrong wrong wrong wrong", "change": cid})
        self.assertEqual((s, r["error"]), (403, "bad_passphrase"))
        r = self.ok("update.trust", publisher="maker", name="Maker", key=PUB.public.hex(), days=365, phrase=PASS, change=cid)
        self.assertIn("checked", r["said"])
        self.assertEqual(self.ok("update.rehearse", id=cid)["state"], "rehearsing")
        self.assertEqual(work.one(self.core, "t", ["update.rehearse"]), "done")
        f = self.form("update.approve", f"id={cid}")
        self.assertIn("1.0.1", " ".join(f["sign"]["value"]))
        self.assertNotIn("one_way", f)
        r = self.ok("update.approve", id=cid, when="now", phrase=PASS)
        self.assertEqual(r["state"], "asked")
        a = load(self.home / "gateway/ask.json")
        self.rel.allow(a["package"], a["approval"])
        d = self.web.get(f"{self.W}/changes")[1]
        self.assertEqual(([c["id"] for c in d["updates"]["changes"]], [c["id"] for c in d["changes"]]), ([cid], []), "features and updates are two lists")
        self.assertEqual((d["updates"]["app"]["version"], d["updates"]["app"]["publishers"][0]["name"], d["updates"]["app"]["supervised"]), ("1.0.0", "Maker", False))
        v = self.web.get(f"{self.W}/change/{cid}")[1]
        self.assertGreaterEqual(v["evidence"]["rehearsal"]["cases"]["n"], 20)
        self.assertEqual({e["actor"] for e in v["events"]}, {"Owner"})

    def test_nothing_is_signed_with_a_wrong_or_missing_passphrase(self):
        self.ok("update.trust", publisher="maker", name="Maker", key=PUB.public.hex(), days=365, phrase=PASS)
        cid = self.ok("update.take", upload=self.send(self.package()))["change"]
        self.ok("update.rehearse", id=cid)
        work.one(self.core, "t", ["update.rehearse"])
        was = {k: self.core.store.val("SELECT v FROM meta WHERE k=?", k) for k in ("release_trust", "release_standing")}
        for n, b in (("update.trust", {"publisher": "other", "name": "Other", "key": "0" * 64, "days": 30}), ("update.distrust", {"publisher": "maker"}), ("update.standing", {"publishers": ["maker"], "hours": "3-5", "days": 30}),
                     ("update.approve", {"id": cid, "when": "now"}), ("update.back", {"id": cid})):
            self.assertEqual(self.do(n, b)[0], 422, (n, "without"))
            s, r, _ = self.do(n, {**b, "phrase": "wrong wrong wrong wrong"})
            self.assertEqual((s, r["error"]), (409, "state") if n == "update.back" else (403, "bad_passphrase"), (n, r))  # nothing is in use yet that could go back
            self.clock.advance(6 * 60_000)
        self.assertEqual({k: self.core.store.val("SELECT v FROM meta WHERE k=?", k) for k in was}, was)
        self.assertEqual(self.web.get(f"{self.W}/change/{cid}")[1]["state"], "rehearsed")
        self.assertFalse((self.home / "gateway/ask.json").exists())

    def test_an_operator_prepares_and_only_the_owner_signs(self):
        self.ok("update.trust", publisher="maker", name="Maker", key=PUB.public.hex(), days=365, phrase=PASS)
        self.person("operator")
        w = self.browser("operator")
        s, r, _ = self.do("update.take", {"upload": self.send(self.package(), w)}, w)
        self.assertEqual((s, r["state"]), (200, "checked"))
        for n, b in (("update.approve", {"id": r["change"], "when": "now", "phrase": PASS}), ("update.trust", {"publisher": "x", "name": "x", "key": "0" * 64, "days": 30, "phrase": PASS}), ("update.standing", {"publishers": ["maker"], "hours": "3-5", "days": 30, "phrase": PASS}),
                     ("update.distrust", {"publisher": "maker", "phrase": PASS}), ("update.back", {"id": r["change"], "phrase": PASS}), ("app.restart", {}), ("app.quit", {})):
            self.assertEqual(self.do(n, b, w)[0], 403, n)
        self.assertIsNone(load(self.home / "gateway/ask.json"))

    def test_patches_in_advance_and_their_end(self):
        self.ok("update.trust", publisher="maker", name="Maker", key=PUB.public.hex(), days=365, phrase=PASS)
        f = self.form("update.standing")
        self.assertEqual([o["value"] for o in f["publishers"]["options"]], ["maker"])
        self.ok("update.standing", publishers=["maker"], hours="3-5", days=90, phrase=PASS)
        self.assertEqual(self.web.get(f"{self.W}/changes")[1]["updates"]["app"]["standing"]["hours"], [3, 5])
        self.ok("update.distrust", publisher="maker", phrase=PASS)
        a = self.web.get(f"{self.W}/changes")[1]["updates"]["app"]
        self.assertEqual((a["publishers"], a["standing"]), ([], None), "who is not trusted cannot patch in advance either")

    def test_restart_asks_the_supervisor(self):
        self.assertEqual(self.do("app.restart", {})[0], 409, "nobody is there to do it")
        save(self.home / "gateway/state.json", {"at": self.clock.now(), "phase": "running", "last": {}, "release": {}})
        self.ok("app.restart")
        self.assertEqual(load(self.home / "gateway/ask.json")["do"], "restart")
        self.assertEqual(self.do("app.quit", {})[0], 409, "one thing after the other")
        (self.home / "gateway/ask.json").unlink()
        self.assertTrue(self.ok("app.quit")["off"])
        self.assertEqual(load(self.home / "gateway/ask.json")["do"], "quit")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action IN('app.restart','app.quit')"), 2)


if __name__ == "__main__":
    unittest.main()
