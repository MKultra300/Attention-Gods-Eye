"""Added features: from a sentence to something that runs, and every way it must not get there."""
from __future__ import annotations

import json
import os
import zipfile
from unittest import mock

from attn import tasks, work
from attn.change import box, features, sample
from attn.change.center import Center
from attn.kernel import pack
from attn.kernel.clock import DAY, MINUTE
from attn.kernel.errors import AttnError, Conflict, Denied, Invalid, NotFound
from attn.kernel.files import digest
from tests.feature_kit import CHECKS, V1, V2, about, bundle, second
from tests.support import PASS, CoreCase

ASK = "Show me how many editions there are for each language. Let me keep notes. Count them in the background."


class ChangeCase(CoreCase):
    def setUp(self) -> None:
        super().setUp()
        self.center, self.features = Center(self.core), features.Features(self.core)
        self.step_up()
        self.ed = self.edition("en")

    def edition(self, lang: str, ws: str | None = None) -> str:
        from attn.kernel.clock import new_id
        from attn.kernel.db import ins
        ws, now = ws or self.ws, self.clock.now()
        with self.core.store.tx() as c:
            s = ins(c, "story", id=new_id("st"), workspace_id=ws, slug=new_id("x"), kind="storm", title="A story", category="space", state="verified", trace_id="t", created_at=now, updated_at=now)
            return ins(c, "edition", id=new_id("ed"), workspace_id=ws, story_id=s, lang=lang, revision=1, state="review", script={"kind": "storm", "edits": {}}, meta={"title": "T"}, voice={"asset": "voice.x", "sid": 1}, created_at=now, updated_at=now)

    def refused(self, kind, f, *words) -> AttnError:
        with self.assertRaises(kind) as e:
            f()
        for w in words:
            self.assertIn(w, str(e.exception))
        return e.exception

    def member(self, role: str, ws: str | None = None) -> tuple[str, str]:
        pid = self.core.auth.add_member(self.sess["token"], ws or self.ws, role.title(), role, "another good long phrase", role, ["en"])
        return pid, self.core.auth.login(role, "another good long phrase", role)["token"]

    def ask(self) -> str:
        return self.center.ask(self.ws, self.owner, ASK)

    def tasked(self, cid: str, path):
        """The result as the notes for builders say: with the task of this request in feature.json."""
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        try:
            d = json.loads(files["feature.json"])
            files["feature.json"] = json.dumps({"task": self.center.task(self.ws, cid), **d}).encode()
        except ValueError:
            pass
        with zipfile.ZipFile(path, "w") as z:
            for n, b in files.items():
                z.writestr(n, b)
        return path

    def give(self, cid: str, path) -> dict:
        return self.center.receive(self.ws, cid, self.owner, self.tasked(cid, path))

    def built(self, path=None, cid: str | None = None) -> str:
        cid = cid or self.ask()
        r = self.give(cid, path or bundle())
        self.assertEqual(r["state"], "candidate", r)
        return cid

    def live(self, path=None, people="all", ws: str | None = None) -> str:
        cid = self.built(path)
        self.center.approve(self.sess["token"], PASS, self.ws, cid, people)
        return cid

    def call(self, name="show", data=None, key="tally", pid=None, ws=None):
        return self.features.call(ws or self.ws, pid or self.owner, key, name, data or {})

    def state(self, key="tally"):
        r = self.core.store.one("SELECT state,version,package_sha FROM feature WHERE workspace_id=? AND id=?", self.ws, key)
        return dict(r) if r else None

    def drain(self, most=50) -> list:
        out = []
        for _ in range(most):
            s = work.one(self.core, "w", ["feature.run"])
            if s is None:
                break
            out.append(s)
        return out


class Asking(ChangeCase):
    def test_a_sentence_becomes_a_plan_a_person_can_read(self):
        v = self.center.view(self.ws, self.ask())
        p = v["plan"]
        self.assertEqual(v["state"], "planned")
        self.assertEqual(p["by"], "rules")
        self.assertGreaterEqual(len(p["criteria"]), 4)
        self.assertIn("Let me keep notes.", " ".join(x["text"] for x in p["criteria"]))
        self.assertEqual({x["id"] for x in p["permissions"]}, {"editions.read", "store", "jobs"})
        for k in ("examples", "depends", "downtime_s", "cost_cap_micro", "risks", "cancel", "undo", "assignment"):
            self.assertIn(k, p)
        self.assertEqual(p["cost_cap_micro"], 0)

    def test_a_plan_can_be_changed_and_two_people_cannot_overwrite_each_other(self):
        cid = self.ask()
        v = self.center.view(self.ws, cid)
        crit = [*v["plan"]["criteria"], {"id": "mine", "text": "It says when there are none.", "how": "you"}]
        self.center.change_plan(self.ws, cid, self.owner, v["version"], {"criteria": crit})
        self.refused(Conflict, lambda: self.center.change_plan(self.ws, cid, self.owner, v["version"], {"title": "Other"}))
        self.assertEqual(self.center.view(self.ws, cid)["plan"]["criteria"][-1]["text"], "It says when there are none.")

    def test_changing_the_plan_makes_the_checked_result_stale(self):
        cid = self.built()
        v = self.center.view(self.ws, cid)
        self.center.change_plan(self.ws, cid, self.owner, v["version"], {"criteria": [{"id": "c1", "text": "Something else", "how": "machine"}]})
        self.assertEqual(self.center.view(self.ws, cid)["state"], "planned")
        self.refused(Conflict, lambda: self.center.approve(self.sess["token"], PASS, self.ws, cid, "all"), "not ready")


class Workspace(ChangeCase):
    def test_the_builder_gets_sample_data_and_no_secret_no_real_record(self):
        self.core.vault.put_secret(self.ws, "youtube", "TOP-SECRET-TOKEN")
        cid = self.ask()
        p = self.center.workspace(self.ws, cid, self.owner)
        with zipfile.ZipFile(p) as z:
            names, everything = set(z.namelist()), b"\n".join(z.read(n) for n in z.namelist())
        self.assertLessEqual({"TASK.md", "task.json", "SDK.md", "try.py", "sample.json"}, names)
        for bad in (b"TOP-SECRET", self.ws.encode(), self.owner.encode(), self.ed.encode(), str(self.home).encode(), PASS.encode()):
            self.assertNotIn(bad, everything)
        t = json.loads(zipfile.ZipFile(p).read("task.json"))
        self.assertTrue(t["base"]["version"])
        self.assertEqual(len(t["base"]["program"]), 64)
        self.assertEqual(self.center.view(self.ws, cid)["state"], "building")

    def test_the_builder_can_try_it_without_the_app(self):
        import subprocess
        import sys
        import tempfile
        cid, d = self.ask(), tempfile.mkdtemp(prefix="attn-test-ws-")
        self.addCleanup(__import__("shutil").rmtree, d, True)
        zipfile.ZipFile(self.center.workspace(self.ws, cid, self.owner)).extractall(d)
        zipfile.ZipFile(bundle()).extractall(d)
        r = subprocess.run([sys.executable, "-I", "try.py"], cwd=d, env={}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 of 3", r.stdout)

    def test_work_for_an_older_plan_is_not_taken(self):
        cid = self.ask()
        t = json.loads(zipfile.ZipFile(self.center.workspace(self.ws, cid, self.owner)).read("task.json"))
        v = self.center.view(self.ws, cid)
        self.center.change_plan(self.ws, cid, self.owner, v["version"], {"title": "New title"})
        self.refused(Conflict, lambda: self.give(cid, bundle(task=t["task"])), "earlier")

    def test_two_builders_cannot_overwrite_each_other(self):
        cid = self.ask()
        t = json.loads(zipfile.ZipFile(self.center.workspace(self.ws, cid, self.owner)).read("task.json"))["task"]
        self.give(cid, bundle(task=t))
        self.refused(Conflict, lambda: self.give(cid, bundle({"main.py": V1 + "\n# mine"}, task=t, version="1.0.1")), "someone else")

    def test_a_result_has_to_say_which_request_it_answers(self):
        cid, other = self.ask(), self.ask()
        self.refused(Conflict, lambda: self.center.receive(self.ws, cid, self.owner, bundle()), "which request")
        self.refused(Conflict, lambda: self.center.receive(self.ws, cid, self.owner, bundle(task=self.center.task(self.ws, other))), "another request")

    def test_a_result_that_comes_too_late(self):
        cid = self.ask()
        self.center.workspace(self.ws, cid, self.owner)
        self.clock.advance(4 * DAY)
        self.refused(Conflict, lambda: self.give(cid, bundle()), "ended")
        self.center.go_on(self.ws, cid, self.owner)
        self.assertEqual(self.give(cid, bundle())["state"], "candidate")

    def test_the_same_failing_result_again_and_again_is_stopped(self):
        cid, bad = self.ask(), lambda n: bundle({"main.py": V1.replace('+ 1', '+ 2') + f"\n# {n}"})
        for n in range(3):
            self.assertEqual(self.give(cid, bad(n))["state"], "failed")
        self.refused(Conflict, lambda: self.give(cid, bad(9)), "stopped")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE ref=? AND resolved_at IS NULL", cid), 1)
        self.center.go_on(self.ws, cid, self.owner)
        self.assertEqual(self.give(cid, bundle())["state"], "candidate")

    def test_identical_work_returned_twice_is_said_plainly(self):
        cid, p = self.ask(), bundle({"main.py": V1.replace('+ 1', '+ 2')})
        self.give(cid, p)
        self.refused(Conflict, lambda: self.give(cid, p), "same")


class Checks(ChangeCase):
    def fails(self, path, word: str) -> dict:
        r = self.give(self.ask(), path)
        self.assertEqual(r["state"], "failed", r)
        bad = [t for t in r["tests"] if t["result"] == "fail"]
        self.assertTrue(any(word in f"{t['id']} {t['detail']}" for t in bad), bad)
        return r

    def test_a_good_one_passes_every_group(self):
        cid = self.built()
        t = self.center.view(self.ws, cid)["evidence"]["tests"]
        self.assertEqual({x["group"] for x in t}, {"form", "dependency", "security", "permission", "examples", "recovery", "accessibility", "regression"})
        self.assertFalse([x for x in t if x["result"] == "fail"])

    def test_wrong_answers_do_not_pass(self):
        self.fails(bundle({"main.py": V1.replace('+ 1', '+ 2')}), "counts.en")

    def test_no_examples_is_a_failure_not_a_pass(self):
        self.fails(bundle(checks=[]), "examples")
        self.fails(bundle(checks=[{"criterion": "c1", "name": "nothing", "call": "show", "data": {}, "expect": []}]), "examples")

    def test_asking_for_more_than_declared(self):
        self.fails(bundle(permissions=["editions.read", "jobs"]), "permission")
        self.fails(bundle({"main.py": V1.replace('n = {}', 'n = {}; host.ask("grant.issue")')}), "grant.issue")

    def test_background_work_without_an_example_does_not_pass(self):
        self.fails(bundle(checks=CHECKS[:2]), "recovery.started")

    def test_unused_permissions_are_shown(self):
        r = self.give(self.ask(), bundle(permissions=["editions.read", "store", "jobs", "deliveries.read"]))
        self.assertTrue(any(t["result"] == "note" and "deliveries" in t["detail"] for t in r["tests"]), r["tests"])

    def test_a_feature_that_uses_forbidden_tools_is_refused(self):
        self.fails(bundle({"main.py": "import socket\n" + V1}), "socket")
        self.fails(bundle({"panel.js": 'fetch("https://example.org/x")'}), "example.org")
        self.fails(bundle({"panel.html": '<img src="//example.org/x.png" alt="x">'}), "outside")
        self.fails(bundle({"panel.js": "var a = '</script><b>'"}), "script")
        self.fails(bundle({"panel.html": "<main><h1>T</h1><button onclick='x()'>Go</button></main>"}), "never runs")
        self.fails(bundle({"panel.html": "<main><h1>T</h1><a href='javascript:x()'>Go</a></main>"}), "never runs")
        self.fails(bundle({"panel.js": 'const l = document.createElement("link"); l.rel = "preconnect";'}), "ahead")

    def test_a_panel_people_cannot_use_with_a_keyboard_or_screen_reader(self):
        self.fails(bundle({"panel.html": "<main><h1>T</h1><input id='t'><p id=out></p><button id=b>Save</button></main>"}), "label")
        self.fails(bundle({"panel.html": "<main><h1>T</h1><p id=out></p><button id=b></button></main>"}), "button")
        self.fails(bundle({"panel.html": "<main><h1>T</h1><p id=out></p><div onclick='x()'>Go</div></main>"}), "keyboard")

    def test_work_that_cannot_continue_after_a_break(self):
        bad = V1.replace('host.put("total", host.get("total", 0) + n)', 'host.put("total", host.get("total", 0) + n * (1 if len(seen) % 2 == 0 or "again" not in data else 3))').replace('return {"next": {"left": left[1:]}}', 'return {"next": {"left": left}}')
        self.fails(bundle({"main.py": bad}), "never")

    def test_a_new_version_that_cannot_finish_the_work_of_the_old_one(self):
        self.live()
        r = self.give(self.ask(), bundle({"main.py": V2.replace('left = data["left"]', 'left = data["rest"]').replace('{"left": left[1:]}', '{"rest": left[1:]}').replace('host.later({"left"', 'host.later({"rest"')}, version="1.1.0", checks=[CHECKS[0], CHECKS[2]]))
        self.assertTrue([t for t in r["tests"] if t["id"] == "recovery.upgrade" and t["result"] == "fail" and "had started" in t["detail"]], r["tests"])

    def test_answers_that_changed_are_shown_to_the_owner(self):
        self.live()
        r = self.give(self.ask(), bundle({"main.py": V2.replace("+ 1", "+ 2")}, version="1.1.0", checks=[{**CHECKS[0], "expect": [["counts.en", "==", 4]]}, CHECKS[2]]))
        self.assertEqual(r["state"], "candidate")
        self.assertTrue([t for t in r["tests"] if t["id"] == "regression.answers" and t["result"] == "note" and "counts.en is 4" in t["detail"]], r["tests"])

    def test_a_feature_with_strange_files_is_refused(self):
        self.fails(bundle({"tool.exe": "MZ"}), "tool.exe")
        self.refused(Invalid, lambda: self.give(self.ask(), bundle({"../main.py": "x"})))
        self.refused(Invalid, lambda: self.give(self.ask(), bundle({"feature.json": "{"})))
        self.refused(Invalid, lambda: self.give(self.ask(), bundle(id="Tally!")))

    def test_checks_the_builder_never_saw_decide_too(self):
        cid = self.ask()
        self.center.hidden(self.ws, cid, self.owner, [{"name": "Hindi is counted once", "call": "show", "data": {}, "expect": [["counts.hi", "==", 7]]}], by="Someone else")
        with zipfile.ZipFile(self.center.workspace(self.ws, cid, self.owner)) as z:
            self.assertNotIn(b"Hindi is counted", b"".join(z.read(n) for n in z.namelist()))
        r = self.give(cid, bundle())
        self.assertEqual(r["state"], "failed")
        self.assertTrue(any(t["group"] == "hidden" and t["result"] == "fail" for t in r["tests"]))
        self.assertNotIn("Hindi", json.dumps(self.center.for_builder(self.ws, cid)))


class HandingIn(ChangeCase):
    """What a person hands in is checked by a worker, so no page and no Stop ever waits for it."""

    def hand(self, cid: str, path=None) -> dict:
        return self.center.hand_in(self.ws, cid, self.owner, self.tasked(cid, path or bundle()))

    def state(self, cid: str) -> str:
        return self.center.view(self.ws, cid)["state"]

    def check(self):
        return work.one(self.core, "t", ["change.check"])

    def test_checked_by_a_worker(self):
        cid = self.ask()
        self.assertEqual(self.hand(cid)["state"], "checking")
        self.assertEqual(self.state(cid), "checking")
        self.assertEqual(self.check(), "done")
        self.assertEqual(self.state(cid), "candidate")
        self.assertEqual(list((self.core.home / "work").glob("returned-*")), [], "the returned file is not kept twice")

    def test_an_obvious_mistake_is_said_at_once(self):
        cid = self.ask()
        path = bundle(task="ch_other.0123456789abcdef.new")
        self.refused(Conflict, lambda: self.hand(cid, path), "another request")
        path.write_bytes(b"not a zip")
        self.refused(Invalid, lambda: self.center.hand_in(self.ws, cid, self.owner, path), "zip")
        self.assertEqual(self.state(cid), "planned")
        self.assertIsNone(self.check())

    def test_after_a_break_the_check_runs_again_and_counts_once(self):
        cid = self.ask()
        self.hand(cid)
        self.assertIsNotNone(self.core.jobs.lease("dead", ["change.check"], 90_000, None))  # this worker dies now
        self.clock.advance(100_000)
        self.core.jobs.reap()
        self.clock.advance(5 * MINUTE)
        self.assertEqual(self.check(), "done")
        v = self.center.view(self.ws, cid)
        self.assertEqual((v["state"], len(v["evidence"]["tries"])), ("candidate", 1))

    def test_cancelled_while_it_is_checked(self):
        cid = self.ask()
        self.hand(cid)
        self.center.cancel(self.ws, cid, self.owner)
        self.assertIn(self.check(), (None, "done"))
        self.assertEqual(self.state(cid), "cancelled")

    def test_the_plan_stays_as_it_is_while_a_result_is_checked(self):
        cid = self.ask()
        self.hand(cid)
        self.refused(Conflict, lambda: self.center.change_plan(self.ws, cid, self.owner, self.center.view(self.ws, cid)["version"], {"title": "Other"}), "being checked")

    def test_a_second_result_replaces_the_first(self):
        cid = self.ask()
        self.hand(cid, bundle({"main.py": "x = ("}))
        self.hand(cid, bundle())
        while self.check():
            pass
        self.assertEqual(self.state(cid), "candidate")
        self.assertEqual(len(self.center.view(self.ws, cid)["evidence"]["tries"]), 1)

    def test_the_file_is_gone(self):
        cid = self.ask()
        self.hand(cid)
        for f in (self.core.home / "work").glob("returned-*"):
            f.unlink()
        self.assertEqual(self.check(), "done")
        self.assertEqual(self.state(cid), "building")
        self.assertIn("again", json.dumps(self.center.view(self.ws, cid)["events"][-1]["detail"]))

    def test_checks_that_never_end_are_ended(self):
        from attn.change import proving
        cid = self.ask()
        with mock.patch.object(proving, "LIMIT", 0.0):
            r = self.give(cid, bundle())
        self.assertEqual(r["state"], "failed")
        self.assertIn("time.limit", [t["id"] for t in r["tests"] if t["result"] == "fail"])


class Trying(ChangeCase):
    def test_a_trial_is_seen_by_one_person_and_changes_nothing_else(self):
        cid = self.built()
        op, _ = self.member("operator")
        self.center.trial(self.sess["token"], self.ws, cid)
        self.assertEqual(self.call(key="tally~trial")["counts"], {"en": 1})
        self.refused(NotFound, lambda: self.call(key="tally~trial", pid=op))
        self.refused(NotFound, lambda: self.call())
        self.assertEqual([f["key"] for f in self.features.visible(self.ws, self.owner)], ["tally~trial"])
        self.assertEqual(self.features.visible(self.ws, op), [])

    def test_only_the_owner_may_try_what_nobody_approved(self):
        cid = self.built()
        _, tok = self.member("operator")
        self.refused(Denied, lambda: self.center.trial(tok, self.ws, cid))

    def test_a_forged_trial_does_not_run(self):
        """Somebody writes into the database that an unchecked package is on trial."""
        import tempfile
        from pathlib import Path
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        cid, now, out = self.built(), self.clock.now(), Path(tempfile.mkstemp(suffix=".attnpkg")[1])
        d = pack.write(out, {"main.py": V1.encode(), "feature.json": json.dumps(about()).encode()}, {"kind": "feature", "id": "tally", "title": "Tally", "version": "1.0.0", "number": 1, "built_at": now, "expires_at": now + DAY, "host": {"min": "0.0.1", "below": "99.0.0"}, "risk": "low", "downtime_s": 0, "permissions": [], "notes": "", "migrations": [], "publisher": "local"}, Ed25519PrivateKey.generate().sign)
        sha = digest(out.read_bytes())
        (self.core.blobs / sha[:2]).mkdir(exist_ok=True)
        (self.core.blobs / sha[:2] / sha).write_bytes(out.read_bytes())
        with self.core.store.tx() as c:
            c.execute("INSERT INTO package VALUES(?,'feature','tally','1.0.0',9,?,'{}',1)", (d, sha))
            c.execute("UPDATE change_ SET state='trial',package_sha=? WHERE id=?", (d, cid))
            c.execute("INSERT INTO feature VALUES(?,?,?,?,NULL,'trial',?,?,1,1)", (self.ws, "tally~trial", "1.0.0", d, "[]", json.dumps({"people": [self.owner], "change": cid})))
        self.refused(Conflict, lambda: self.call(key="tally~trial"), "signed")

    def test_a_trial_works_on_a_copy_of_the_data(self):
        self.live()
        self.call("note", {"text": "real"})
        cid = self.built(second())
        self.center.trial(self.sess["token"], self.ws, cid)
        self.assertEqual(self.call(key="tally~trial")["notes"], [{"text": "real", "at": 0}])
        self.call("note", {"text": "try"}, key="tally~trial")
        self.assertEqual(self.call()["notes"], ["real"])

    def test_sending_it_back_ends_the_trial_and_keeps_the_reason(self):
        cid = self.built()
        self.center.trial(self.sess["token"], self.ws, cid)
        self.center.reject(self.ws, cid, self.owner, "The numbers should be bigger.")
        self.assertEqual(self.center.view(self.ws, cid)["state"], "rejected")
        self.refused(NotFound, lambda: self.call(key="tally~trial"))
        self.refused(Conflict, lambda: self.center.approve(self.sess["token"], PASS, self.ws, cid, "all"))
        with zipfile.ZipFile(self.center.workspace(self.ws, cid, self.owner)) as z:
            self.assertIn("The numbers should be bigger.", z.read("TASK.md").decode())
            self.assertIn("now/main.py", z.namelist())
        self.assertEqual(self.give(cid, second())["state"], "candidate")


class Approving(ChangeCase):
    def test_first_some_people_then_everyone_each_with_a_signature(self):
        cid = self.built()
        op, _ = self.member("operator")
        rv, _ = self.member("reviewer")
        self.center.approve(self.sess["token"], PASS, self.ws, cid, [self.owner, op])
        self.assertEqual(self.state()["state"], "limited")
        self.assertEqual(self.call(pid=op)["counts"], {"en": 1})
        self.refused(NotFound, lambda: self.call(pid=rv))
        self.center.approve(self.sess["token"], PASS, self.ws, cid, "all")
        self.assertEqual(self.state()["state"], "enabled")
        self.assertEqual(self.call(pid=rv)["counts"], {"en": 1})
        self.assertEqual(self.center.view(self.ws, cid)["state"], "full")

    def test_wrong_passphrase_wrong_role_no_checks(self):
        cid = self.built()
        _, tok = self.member("operator")
        self.refused(Denied, lambda: self.center.approve(self.sess["token"], "wrong " + PASS, self.ws, cid, "all"))
        self.refused(Denied, lambda: self.center.approve(tok, "another good long phrase", self.ws, cid, "all"))
        self.refused(Conflict, lambda: self.center.approve(self.sess["token"], PASS, self.ws, self.ask(), "all"))
        self.assertIsNone(self.state())

    def test_another_workspace_stays_as_it_is(self):
        self.live()
        ws2 = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second", "UTC")
        ws2 = ws2[0] if isinstance(ws2, tuple) else ws2
        self.refused(NotFound, lambda: self.call(ws=ws2))
        self.assertEqual(self.features.visible(ws2, self.owner), [])
        self.assertEqual(self.core.store.val("SELECT count(*) FROM feature WHERE workspace_id=?", ws2), 0)

    def test_changed_files_do_not_run(self):
        self.live()
        self.call()
        f = next((self.home / "features").rglob("main.py"))
        os.chmod(f.parent, 0o755)
        os.chmod(f, 0o644)
        f.write_text(V1.replace("+ 1", "+ 5"))
        self.refused(Conflict, self.call, "changed")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE cause_key='feature:tally' AND state='open'"), 1)

    def test_a_row_written_past_the_owner_does_not_run(self):
        cid = self.built()
        d = self.center.view(self.ws, cid)["package"]
        with self.core.store.tx() as c:
            c.execute("INSERT INTO feature VALUES(?,?,?,?,NULL,'enabled',?,?,1,1)", (self.ws, "tally", "1.0.0", d, json.dumps(["editions.read"]), json.dumps({"people": "all", "change": cid})))
        self.refused(Conflict, self.call, "signed")

    def test_wider_rights_or_more_people_than_signed_do_not_run(self):
        op, _ = self.member("operator")
        self.live(people=[self.owner])
        with self.core.store.tx() as c:
            c.execute("UPDATE feature SET scope=json_set(scope,'$.people','all')")
        self.refused(Conflict, lambda: self.call(pid=op), "signed")
        with self.core.store.tx() as c:
            c.execute("UPDATE feature SET scope=json_set(scope,'$.people',json(?)),grants=?", (json.dumps([self.owner]), json.dumps(["editions.read", "store", "jobs", "deliveries.read"])))
        self.refused(Conflict, self.call, "signed")

    def test_an_approval_from_another_change_or_workspace_or_time(self):
        cid = self.live()
        ok = json.loads(self.core.store.val("SELECT approval FROM change_ WHERE id=?", cid))
        for bad in ({"workspace": "ws_other"}, {"package": "0" * 64}, {"until": self.clock.now() - 1}):
            with self.core.store.tx() as c:
                c.execute("UPDATE change_ SET approval=? WHERE id=?", (json.dumps({**ok, "doc": {**ok["doc"], **bad}}), cid))
            self.refused(Conflict, self.call)
        with self.core.store.tx() as c:
            c.execute("UPDATE change_ SET approval=? WHERE id=?", (json.dumps(ok), cid))
        self.call()
        self.clock.advance(400 * DAY)
        self.refused(Conflict, self.call, "ended")

    def test_a_new_passphrase_keeps_what_was_approved_or_ends_all_of_it(self):
        self.live()
        self.core.auth.change_phrase(self.sess["token"], PASS, "a new and longer passphrase")
        self.core.hand_over()
        self.call()
        self.core.auth.change_phrase(self.sess["token"], "a new and longer passphrase", "yet another long passphrase", keep_grants=False)
        self.core.hand_over()
        self.refused(Conflict, self.call, "signed")

    def test_no_box_no_added_code(self):
        self.live()
        with mock.patch.object(box, "tight", lambda again=False: {"ok": False, "checks": [], "why": "open"}):
            self.refused(Conflict, self.call, "box")
        with mock.patch.dict(os.environ, {"ATTN_SAFE": "1"}):
            self.refused(Conflict, self.call, "off")

    def test_nothing_but_the_feature_changes(self):
        def rights():
            return [[tuple(r) for r in self.core.store.all(f"SELECT * FROM {t}")] for t in ("grant_", "membership", "right_", "account", "budget", "asset", "workflow")]
        before = rights()
        self.live()
        self.call("note", {"text": "x"})
        self.assertEqual(rights(), before)


class Living(ChangeCase):
    """Stored state, background work, changes of version, off, on, gone."""

    def test_background_work_goes_step_by_step_and_survives_a_break(self):
        self.edition("hi")
        self.edition("ko")
        self.live()
        self.call("count")
        real, n = self.features.__class__.step, []

        def dies(me, *a, **k):
            r = real(me, *a, **k)
            n.append(1)
            if len(n) == 2:
                raise KeyboardInterrupt  # the program is killed after two steps
            return r
        with mock.patch.object(features.Features, "step", dies):
            with self.assertRaises(KeyboardInterrupt):
                work.one(self.core, "w", ["feature.run"])
        self.clock.advance(5 * MINUTE)
        self.core.jobs.reap()
        self.clock.advance(5 * MINUTE)
        self.assertEqual(self.drain(), ["done"])
        self.assertEqual(self.call()["total"], 3)
        seen = json.loads(self.core.store.val("SELECT v FROM feature_kv WHERE feature_id='tally' AND k='seen'"))
        self.assertEqual(seen, ["en", "hi", "ko"], "no step is lost or done twice")

    def test_a_new_version_carries_the_data_and_undo_brings_the_old_back(self):
        self.live()
        self.call("note", {"text": "one"})
        cid = self.live(second())
        self.assertEqual(self.state()["version"], "1.1.0")
        self.call("note", {"text": "two"})
        self.assertEqual([x["text"] for x in self.call()["notes"]], ["one", "two"])
        self.center.undo(self.sess["token"], self.ws, cid)
        self.assertEqual(self.state()["version"], "1.0.0")
        self.assertEqual(self.call()["notes"], ["one"])
        self.assertEqual(self.center.view(self.ws, cid)["state"], "undone")
        self.assertIn("two", json.dumps(self.features.export(self.ws, "tally~undone")))

    def test_a_failing_upgrade_leaves_the_old_version_running(self):
        self.live()
        self.call("note", {"text": "one"})
        cid = self.built(bundle({"main.py": V2 + "    if host.get('notes') and host.get('notes')[0]['text'] == 'one': raise ValueError('no')\n"}, version="1.1.0", checks=[CHECKS[0], CHECKS[2]]))
        self.refused(Conflict, lambda: self.center.approve(self.sess["token"], PASS, self.ws, cid, "all"), "stayed")
        self.assertEqual(self.state()["version"], "1.0.0")
        self.assertEqual(self.call()["notes"], ["one"])

    def test_some_people_first_when_an_older_version_is_running(self):
        op, _ = self.member("operator")
        self.live()
        self.call("note", {"text": "one"})
        cid = self.built(second())
        self.center.approve(self.sess["token"], PASS, self.ws, cid, [op])
        self.assertEqual([f["version"] for f in self.features.visible(self.ws, op)], ["1.1.0"])
        self.assertEqual([f["version"] for f in self.features.visible(self.ws, self.owner)], ["1.0.0"])
        self.center.approve(self.sess["token"], PASS, self.ws, cid, "all")
        self.assertEqual([f["version"] for f in self.features.visible(self.ws, self.owner)], ["1.1.0"])
        self.assertEqual(self.call()["notes"], [{"text": "one", "at": 0}])

    def test_what_the_first_people_entered_is_kept_apart(self):
        op, _ = self.member("operator")
        self.live()
        cid = self.built(second())
        self.center.approve(self.sess["token"], PASS, self.ws, cid, [op])
        self.call("note", {"text": "from the first group"}, key="tally~next", pid=op)
        self.center.approve(self.sess["token"], PASS, self.ws, cid, "all")
        self.assertEqual(self.call()["notes"], [])
        self.assertIn("from the first group", json.dumps(self.features.export(self.ws, "tally~group")))

    def test_off_holds_its_work_and_on_continues(self):
        self.live()
        self.call("count")
        self.features.off(self.ws, "tally", self.owner, "Too slow")
        self.assertEqual(self.drain(), [])
        self.assertEqual(self.core.store.val("SELECT state FROM job WHERE kind='feature.run'"), "held")
        self.refused(Conflict, self.call, "off")
        self.features.on(self.ws, "tally", self.owner)
        self.assertEqual(self.drain(), ["done"])
        self.assertEqual(self.call()["total"], 1)

    def test_off_in_the_middle_of_its_work(self):
        self.edition("hi")
        self.live()
        self.call("count")
        real = features.Features.step

        def off_between(me, *a, **k):
            r = real(me, *a, **k)
            self.features.off(self.ws, "tally", self.owner, "now")
            return r
        with mock.patch.object(features.Features, "step", off_between):
            work.one(self.core, "w", ["feature.run"])
        self.assertEqual(self.core.store.val("SELECT state FROM job WHERE kind='feature.run'"), "held")
        self.features.on(self.ws, "tally", self.owner)
        self.drain()
        self.assertEqual(self.call()["total"], 2)

    def test_removed_leaves_the_records_and_no_work(self):
        self.live()
        self.call("note", {"text": "one"})
        self.call("count")
        self.features.remove(self.ws, "tally", self.owner, data=False)
        self.assertEqual(self.core.store.val("SELECT state FROM job WHERE kind='feature.run'"), "cancelled")
        self.refused(NotFound, self.call)
        self.assertIn("one", json.dumps(self.features.export(self.ws, "tally")))
        self.features.remove(self.ws, "tally", self.owner, data=True)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM feature_kv"), 0)

    def test_it_comes_back_from_a_backup(self):
        from attn.kernel import backup
        self.live()
        self.call("note", {"text": "one"})
        folder = self.home.parent / (self.home.name + "-b")
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        self.core.backup.protect(PASS, folder, self.owner)
        self.core.backup.make()
        self.core.backup.flush(True)
        new = self.home.parent / (self.home.name + "-n")
        self.addCleanup(__import__("shutil").rmtree, new, True)
        backup.restore(folder, new, PASS, clock=self.clock, kdf_n=2 ** 10)
        core = self.open(new)
        with core.store.tx() as c:
            c.execute("UPDATE meta SET v='normal' WHERE k='mode'")
        self.assertEqual(features.Features(core).call(self.ws, self.owner, "tally", "show", {})["notes"], ["one"])

    def test_a_feature_that_keeps_failing_is_one_incident(self):
        self.live(bundle({"main.py": V1.replace('left = data["left"]', 'left = data["left"]\n    if host.edition(host.editions()[0]["id"])["title"] == "T": raise ValueError("broken")')}))
        self.call("count")
        self.assertEqual(self.drain(), ["failed"])
        i = self.core.store.one("SELECT * FROM incident WHERE cause_key='feature:tally'")
        self.assertEqual((i["state"], i["owner"]), ("open", "owner"))

    def test_limits_on_what_it_can_keep_and_queue(self):
        self.live(bundle({"main.py": V1.replace('    if name == "note":', '    if name == "fill":\n        for i in range(100): host.put(f"k{i}", "x" * 250_000)\n    if name == "queue":\n        for i in range(100): host.later({"left": [], "i": i})\n    if name == "note":')}))
        self.refused(Conflict, lambda: self.call("fill"), "keep")
        self.refused(Conflict, lambda: self.call("queue"), "waiting")


class Looking(ChangeCase):
    """What a feature can see is the same in the sample and in the app, and never more than allowed."""

    def test_the_sample_has_the_same_form_as_the_app(self):
        from attn.change.host import Live, Sample
        live, samp = Live(self.core, self.ws, "x", ["editions.read", "stories.read", "deliveries.read", "costs.read"]), Sample(sample.load(), ["editions.read", "stories.read", "deliveries.read", "costs.read"])
        for ask, args in (("editions.read", {}), ("stories.read", {})):
            a, b = live(ask, args)[0], samp(ask, args)[0]
            self.assertEqual(set(a), set(b), ask)
        a, b = live("edition.read", {"id": self.ed}), samp("edition.read", {"id": samp("editions.read", {})[0]["id"]})
        self.assertEqual(set(a), set(b))
        self.assertEqual(set(live("costs.read", {})), set(samp("costs.read", {})))

    def test_the_builder_tries_it_with_the_same_questions_as_in_the_app(self):
        import inspect
        from attn.change import cage, pretend
        body = lambda m: inspect.getsource(m.Host).split("Refused = Refused\n")[1]
        self.assertGreater(len(body(cage)), 1000)
        self.assertEqual(body(cage), body(pretend))

    def test_another_workspaces_edition_is_not_found(self):
        ws2 = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Second", "UTC")
        ws2 = ws2[0] if isinstance(ws2, tuple) else ws2
        other = self.edition("en", ws2)
        self.live(bundle({"main.py": V1.replace('    if name == "note":', '    if name == "peek": return host.edition(data["id"])\n    if name == "note":')}))
        self.refused(Conflict, lambda: self.call("peek", {"id": other}), "No such")

    def test_a_suggestion_waits_for_a_person(self):
        code = V1.replace('    if name == "note":', '    if name == "suggest": return host.propose(data["id"], {"title": "A better title"}, "shorter")\n    if name == "note":')
        from attn import install
        from attn.data import assets
        install.workspace(self.core, self.ws)
        with self.core.store.tx() as c:
            c.execute("UPDATE edition SET voice=?", (json.dumps({"asset": assets.default_voice(c, self.ws, "en"), "sid": 6}),))
        self.live(bundle({"main.py": code}, permissions=["editions.read", "store", "jobs", "edition.propose"]))
        r = self.call("suggest", {"id": self.ed})
        self.assertEqual(self.core.store.val("SELECT count(*) FROM edition"), 1)
        self.assertEqual(self.core.store.val("SELECT state FROM proposal WHERE id=?", r["proposal"]), "open")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE kind='proposal' AND resolved_at IS NULL"), 1)
        with self.core.store.tx() as c:
            self.center.decide(c, self.ws, r["proposal"], self.owner, True)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM edition"), 2)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM inbox WHERE kind='proposal' AND resolved_at IS NULL"), 0)


class Package(ChangeCase):
    def test_what_runs_is_signed_after_the_tests_and_says_so(self):
        cid = self.built()
        d = self.core.store.one("SELECT * FROM package WHERE digest=?", self.center.view(self.ws, cid)["package"])
        doc = json.loads(d["doc"])
        self.assertEqual((doc["kind"], doc["publisher"], doc["id"], doc["version"]), ("feature", "local", "tally", "1.0.0"))
        self.assertTrue(doc["tests"] and all(t["result"] != "fail" for t in doc["tests"]))
        self.assertEqual(len(doc["base"]["program"]), 64)
        p = pack.read(self.core.blobs / d["file"][:2] / d["file"])
        self.assertEqual(p.digest, d["digest"])
        self.assertTrue(pack.verify(bytes.fromhex(self.center.key()["public"]), pack.MARK + p.raw, p.sig))

    def test_a_package_signed_by_a_stranger(self):
        import tempfile
        from pathlib import Path
        from tools import release
        k = release.new_key(Path(tempfile.mkdtemp(prefix="attn-test-key-")) / "k")
        self.assertTrue(k is None or k)
        files = {"main.py": V1.encode(), "feature.json": json.dumps(about()).encode()}
        out = Path(tempfile.mkstemp(suffix=".attnpkg")[1])
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        sk, now = Ed25519PrivateKey.generate(), self.clock.now()
        pack.write(out, files, {"kind": "feature", "id": "tally", "title": "Tally", "version": "1.0.0", "number": 1, "built_at": now, "expires_at": now + DAY, "host": {"min": "0.0.1", "below": "99.0.0"}, "risk": "low", "downtime_s": 0, "permissions": [], "notes": "", "migrations": [], "publisher": "stranger"}, sk.sign)
        self.refused(Invalid, lambda: self.center.receive(self.ws, self.ask(), self.owner, out), "trusted")

    def test_a_package_that_pretends_to_be_ours(self):
        import tempfile
        from pathlib import Path
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        out, now = Path(tempfile.mkstemp(suffix=".attnpkg")[1]), self.clock.now()
        pack.write(out, {"main.py": V1.encode(), "feature.json": json.dumps(about()).encode()}, {"kind": "feature", "id": "tally", "title": "Tally", "version": "1.0.0", "number": 1, "built_at": now, "expires_at": now + DAY, "host": {"min": "0.0.1", "below": "99.0.0"}, "risk": "low", "downtime_s": 0, "permissions": [], "notes": "", "migrations": [], "publisher": "local"}, Ed25519PrivateKey.generate().sign)
        self.refused(Invalid, lambda: self.center.receive(self.ws, self.ask(), self.owner, out))


if __name__ == "__main__":
    import unittest
    unittest.main()
