"""Local lifecycle and upgrade tests with disposable databases and actual caption files."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import json
import sqlite3
import subprocess
import sys

import audit


class CaptionAudit(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "audit.sqlite"
        self.a = audit.Audit(self.path)

    def queue(self, limit=20):
        self.a.command("lab", "enable", limit)
        return self.a.command("lab", "queue")

    def test_actual_five_editions_and_jump_targets(self):
        initial = self.queue()
        self.assertEqual(initial["pending"], 5)
        for _ in range(5):
            result = self.a.tick("lab")
        self.assertEqual(result["pending"], 0)
        self.assertEqual([j["lang"] for j in result["jobs"]], list(audit.PINS))
        self.assertEqual([j["widest"] for j in result["jobs"]], [25, 27, 27, 24, 22])
        self.assertEqual([len(j["over"]) for j in result["jobs"]], [9, 8, 7, 4, 2])
        for job in result["jobs"]:
            self.assertEqual(job["status"], "complete")
            cues = json.loads((audit.MEDIA / (job["lang"] + ".json")).read_bytes())[
                "segments"
            ]
            lookup = {cue["start"]: cue["text"].splitlines() for cue in cues}
            for hit in job["over"]:
                self.assertGreater(hit["width"], 20)
                self.assertEqual(
                    audit.columns(lookup[hit["start"]][hit["line"] - 1]), hit["width"]
                )
        self.assertEqual(result, self.a.command("lab", "queue"))
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_lifecycle_isolated_immutable_threshold(self):
        studio = self.a.state("studio")
        with self.assertRaises(ValueError):
            self.a.command("lab", "queue")
        self.queue()
        self.a.tick("lab")
        paused = self.a.command("lab", "disable")
        self.assertEqual(self.a.tick("lab"), paused)
        self.a = audit.Audit(self.path)
        self.assertEqual(self.a.state("lab"), paused)
        self.a.command("lab", "enable", 25)
        with self.assertRaises(ValueError):
            self.a.command("lab", "queue")
        self.assertEqual(self.a.state("lab")["pending"], 4)
        for _ in range(4):
            result = self.a.tick("lab")
        self.assertEqual([j["threshold"] for j in result["jobs"]], [20] * 5)
        self.a.command("lab", "queue")
        result = self.a.tick("lab")
        self.assertEqual(result["jobs"][0]["threshold"], 25)
        self.assertEqual(result["jobs"][0]["over"], [])
        removed = self.a.command("lab", "remove")
        self.assertTrue(removed["removed"])
        self.assertFalse(removed["enabled"])
        self.assertEqual(removed["pending"], 0)
        self.assertEqual([j["status"] for j in removed["jobs"]].count("cancelled"), 4)
        self.assertEqual(self.a.command("lab", "remove"), removed)
        self.assertEqual(self.a.tick("lab"), removed)
        with self.assertRaises(ValueError):
            self.a.command("lab", "queue")
        again = self.queue(25)
        self.assertEqual(again["generation"], 2)
        self.assertEqual(again["jobs"][5:], removed["jobs"])
        self.assertEqual(self.a.state("studio"), studio)

    def test_invalid_inputs(self):
        for invalid in [True, 3, "24", 65, 15.2]:
            with self.assertRaises(ValueError):
                self.a.command("studio", "enable", invalid)
        for args in [
            ("other", "enable"),
            ("studio", "publish"),
            ("studio", "disable", 22),
        ]:
            with self.assertRaises(ValueError):
                self.a.command(*args)
        self.assertFalse(self.a.state("studio")["enabled"])

    def test_real_process_crash_during_job(self):
        initial = self.queue()
        script = """
import sys, os
from audit import Audit
def crash(*args):
    os._exit(19)
service = Audit(sys.argv[1])
service._log = crash
service.tick('lab')
"""
        outcome = subprocess.run(
            [sys.executable, "-c", script, str(self.path)],
            cwd=audit.MEDIA.parent,
            timeout=10,
        )
        self.assertEqual(outcome.returncode, 19)
        self.a = audit.Audit(self.path)
        self.assertEqual(self.a.state("lab"), initial)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(self.a.tick, ["lab"] * 10))
        final = self.a.state("lab")
        self.assertEqual(final["pending"], 0)
        self.assertEqual(final["revision"], initial["revision"] + 5)
        self.assertTrue(all(j["status"] == "complete" for j in final["jobs"]))

    def test_tamper_isolated(self):
        self.queue()
        with mock.patch.object(audit, "MEDIA", self.path.parent):
            (self.path.parent / "en.json").write_text("{}")
            (self.path.parent / "en.vtt").write_text("unexpected caption")
            failed = self.a.tick("lab")
        self.assertEqual(failed["jobs"][0]["status"], "failed")
        self.assertNotIn("unexpected", json.dumps(failed))
        self.assertEqual(self.a.tick("lab")["jobs"][1]["status"], "complete")

    def test_additive_upgrade_preserves_jobs_and_no_authority_changes(self):
        old = self.path.with_name("v1.sqlite")
        with closing(sqlite3.connect(old)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            audit._migrate(db, 1)
            db.execute("INSERT INTO line_settings(space,enabled) VALUES ('lab',1)")
            db.execute("CREATE TABLE fixture_grants(role,can_publish)")
            db.execute("INSERT INTO fixture_grants VALUES('reviewer',0)")
            for lang, pin in audit.PINS.items():
                status = "complete" if lang == "en" else "queued"
                db.execute(
                    """INSERT INTO line_jobs(space,generation,threshold,lang,source,rule,status,created)
                              VALUES('lab',1,20,?,?,?,?,?)""",
                    (lang, pin, audit.RULE, status, "2026-01-01"),
                )
        migrated = audit.Audit(old)
        state = migrated.state("lab")
        self.assertEqual(state["pending"], 4)
        self.assertIsNone(state["jobs"][0]["widest"])
        self.assertEqual([j["id"] for j in state["jobs"]], list(range(1, 6)))
        for _ in range(4):
            migrated.tick("lab")
        self.assertEqual(audit.Audit(old).state("lab")["pending"], 0)
        with closing(sqlite3.connect(old)) as db, db:
            self.assertEqual(
                db.execute("SELECT * FROM fixture_grants").fetchall(), [("reviewer", 0)]
            )
            self.assertEqual(
                db.execute("SELECT version FROM line_schema").fetchone(), (2,)
            )
            db.execute("UPDATE line_schema SET version=3")
        with self.assertRaises(ValueError):
            audit.Audit(old)

    def test_workspace_owner_recheck_and_recall(self):
        from control import Desk

        base = self.path.parent / "desk"
        desk = Desk(base)
        key = (base / "studio-owner.key").read_text()
        owner = desk.login("studio", "owner", key)
        operator = desk.login(
            "studio", "operator", (base / "studio-operator.key").read_text()
        )
        rights = desk.read(owner)["allowed"]

        def command(op, actor=owner, credential=key):
            current = desk.read(actor)
            desk.act(
                actor,
                dict(
                    action="audit",
                    op=op,
                    epoch=current["safe"]["epoch"],
                    version=current["version"],
                    key=credential,
                ),
            )

        with self.assertRaises(PermissionError):
            command("enable", operator)
        with self.assertRaises(PermissionError):
            command("enable", credential="wrong")
        command("enable")
        command("queue")
        desk = Desk(base)
        current = desk.read(owner)
        self.assertEqual(current["audit"]["pending"], 5)
        self.assertEqual(desk.audit.state("lab")["pending"], 0)
        desk.act(
            operator,
            dict(
                action="recall",
                epoch=current["safe"]["epoch"],
                version=current["version"],
            ),
        )
        self.assertFalse(desk.read(owner)["audit"]["enabled"])
        with self.assertRaises(ValueError):
            command("enable")
        command("remove")
        self.assertEqual(desk.read(owner)["audit"]["pending"], 0)
        self.assertEqual(desk.read(owner)["allowed"], rights)
        self.assertFalse(desk.read(owner)["safe"]["publishing"])
