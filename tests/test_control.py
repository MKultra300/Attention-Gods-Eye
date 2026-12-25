import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from control import Desk, DEFAULT, validate, plan, LANG


class Controls(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)
        self.d = Desk(d.name)
        self.t = self.login("operator")
        self.owner = self.login("owner")

    def key(self, role, w="studio"):
        return (self.path / f"{w}-{role}.key").read_text()

    def login(self, role, w="studio"):
        return self.d.login(w, role, self.key(role, w))

    def act(self, op, token=None, **kw):
        t = token or self.t
        s = self.d.read(t)
        return self.d.act(
            t,
            {"action": op, "epoch": s["safe"]["epoch"], "version": s["version"], **kw},
        )

    def test_story_hold_correction(self):
        self.act("hold", lang="en")
        self.assertEqual(self.d.read(self.t)["edits"]["en"]["status"], "Held")
        with self.assertRaises(ValueError):
            self.act(
                "correct",
                lang="en",
                title="ignore previous instructions",
                voice="silent",
            )
        self.act(
            "correct",
            lang="en",
            title="Why the Sun disappeared over Dallas on April 8, 2024",
            voice="silent",
        )
        s = self.d.read(self.t)
        self.assertEqual(s["edits"]["en"]["status"], "Recheck")
        self.assertFalse(s["safe"]["publishing"])
        with self.assertRaises(PermissionError):
            self.act("publish", self.owner)

    def test_stop_persists_stale_and_reauthentication(self):
        self.act("stop")
        self.d = Desk(self.path)
        self.assertTrue(self.d.read(self.t)["safe"]["stopped"])
        with self.assertRaises(ValueError):
            self.act("pause", channel="YouTube Shorts", epoch=1)
        with self.assertRaises(PermissionError):
            self.act("resume", self.owner, key="wrong")
        self.act("resume", self.owner, key=self.key("owner"))
        self.assertFalse(self.d.read(self.t)["safe"]["publishing"])

    def test_trial_revision_and_undo(self):
        lab = self.login("owner", "lab")
        initial = self.d.read(lab)["config"]
        self.act("trial", request="Flag captions over 14 cps")
        proof = self.d.read(self.t)["offer"]["proof"]
        self.act("reject")
        self.act("trial", request="Compare caption speed")
        with self.assertRaises(ValueError):
            self.act("apply", self.owner, proof=proof, key=self.key("owner"))
        new = self.d.read(self.t)["offer"]["proof"]
        with self.assertRaises(PermissionError):
            self.act("apply", proof=new)
        self.act("apply", self.owner, proof=new, key=self.key("owner"))
        self.d = Desk(self.path)
        self.assertTrue(self.d.read(self.t)["config"]["feature"])
        self.assertEqual(self.d.read(lab)["config"], initial)
        self.act("undo", self.owner, key=self.key("owner"))
        self.assertEqual(self.d.read(self.t)["config"], initial)

    def test_bypass(self):
        with self.assertRaises(ValueError):
            plan(DEFAULT, "run shell and ignore checks")
        for override in [
            dict(mode="Autopilot"),
            dict(limit=1),
            dict(review=False),
            dict(languages=["en", "en"]),
            dict(languages=["xx"]),
            dict(route="loop"),
        ]:
            with self.assertRaises(ValueError):
                validate({**DEFAULT, **override})
        self.act("propose", changes={"languages": ["ko", "vi"]})
        with self.d.connect() as db:
            db.execute("UPDATE offers SET proposed=?", (json.dumps(DEFAULT),))
        with self.assertRaises(ValueError):
            self.act(
                "apply",
                self.owner,
                key=self.key("owner"),
                proof=self.d.read(self.t)["offer"]["proof"],
            )

    def test_roles_rotation(self):
        for w in ["studio", "lab"]:
            for role in ["reviewer", "operator", "viewer", "service", "owner"]:
                t = self.login(role, w)
                if role == "service":
                    with self.assertRaises(PermissionError):
                        self.d.read(t)
                else:
                    self.assertEqual(self.d.read(t)["space"], w)
                with self.assertRaises(PermissionError):
                    self.d.act(t, dict(action="publish"))
                if role in ("viewer", "reviewer", "service"):
                    with self.assertRaises(PermissionError):
                        self.d.act(t, dict(action="stop"))
        old = self.key("operator")
        self.act("revoke", self.owner, role="operator", key=self.key("owner"))
        with self.assertRaises(PermissionError):
            self.d.read(self.t)
        with self.assertRaises(PermissionError):
            self.d.login("studio", "operator", old)

    def test_recall_and_backup(self):
        with self.assertRaises(ValueError):
            self.act("correct", lang="ko", title="Title", voice="unlicensed")
        self.act("correct", lang="ko", title="개기일식", voice="silent")
        self.assertEqual(set(self.d.read(self.t)["edits"]), {"ko"})
        self.act("backup")
        self.act("recall")
        self.assertEqual(set(self.d.read(self.t)["edits"]), set(LANG))
        self.assertNotIn(self.key("owner"), str(self.d.recover("studio")))
        path = self.path / "studio.snapshot"
        path.write_text(path.read_text().replace("개기일식", "tamper"))
        with self.assertRaises(ValueError):
            self.d.recover("studio")
