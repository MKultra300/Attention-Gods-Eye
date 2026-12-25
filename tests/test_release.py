"""Offline signed upgrade tests using fresh keys and temporary data."""

from dataclasses import replace
import json
import sqlite3
import unittest

from release import Rehearsal


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.lab = self.enterContext(Rehearsal())
        self.now = 1_800_000_000
        self.lab.clock = lambda: self.now
        self.pkg = self.lab.package()
        self.proof = self.lab.proof(self.pkg)

    def rejected(self, package, proof, reason):
        before = self.lab.status()
        with self.assertRaisesRegex(ValueError, reason):
            self.lab.install(package, proof)
        after = self.lab.status()
        self.assertEqual(after["fixtureProof"], "reopened")
        self.assertEqual(after["independentReview"], "pending")
        self.assertFalse(after["publishing"])
        for key in ["active", "highestSeen", "schema", "records", "jobs"]:
            self.assertEqual(after[key], before[key])

    def test_altered_artifact_signature_and_untrusted_publisher(self):
        self.rejected(
            replace(self.pkg, payload=self.pkg.payload + b"!"),
            self.proof,
            "Artifact mismatch",
        )
        altered = replace(self.pkg.manifest, message=self.pkg.manifest.message + b" ")
        self.rejected(replace(self.pkg, manifest=altered), self.proof, "Untrusted")
        with Rehearsal() as other:
            self.rejected(other.package(), self.proof, "Untrusted")
        wrong_role = self.lab.publisher.sign(json.loads(self.proof.message))
        self.rejected(self.pkg, wrong_role, "Untrusted")

    def test_expired_future_obsolete_incompatible_and_denied_scope(self):
        for options, reason in [
            ({"expires": self.now}, "Stale"),
            ({"issued": self.now + 15}, "Stale"),
            ({"version": 0}, "Obsolete"),
            ({"version": 1}, "Obsolete"),
            ({"base": 2}, "Incompatible"),
            ({"runtime": 2}, "Incompatible"),
            ({"sourceSchema": 2}, "Incompatible"),
            ({"targetSchema": 3}, "Incompatible"),
            ({"scope": "production"}, "Scope denied"),
        ]:
            with self.subTest(options=options):
                pkg = self.lab.package(**options)
                self.rejected(pkg, self.lab.proof(pkg), reason)

    def test_missing_modified_expired_and_wrong_release_evidence(self):
        self.rejected(self.pkg, None, "Missing")
        changed = replace(self.proof, message=self.proof.message + b" ")
        self.rejected(self.pkg, changed, "Untrusted")
        self.rejected(self.lab.package(3), self.proof, "another release")
        self.now += 301
        self.rejected(self.pkg, self.proof, "Stale")

    def test_every_context_dimension_bound(self):
        for key in self.lab.context:
            with self.subTest(key=key):
                original = self.lab.context[key]
                self.lab.context[key] = "changed"
                self.rejected(self.pkg, self.proof, "another release")
                self.lab.context[key] = original

    def test_each_gate_fails_closed(self):
        for key in ("safe", "quality", "cost", "latency"):
            gates = json.loads(self.proof.message)["gates"]
            gates[key] = False
            self.rejected(
                self.pkg, self.lab.proof(self.pkg, gates=gates), "gate failed"
            )
        self.rejected(self.pkg, self.lab.proof(self.pkg, gates={}), "gate failed")

    def test_upgrade_then_patch_proof_expiry_change_and_reuse(self):
        starting = self.lab.status()
        result = self.lab.install(self.pkg, self.proof)
        self.assertEqual(
            (result["schema"], result["active"], result["grants"]), (2, 2, 0)
        )
        self.assertEqual(result["fixtureProof"], "fixture-only")
        self.assertEqual(result["independentReview"], "pending")
        self.assertFalse(result["publishing"])
        self.assertEqual(result["records"], starting["records"])
        self.assertEqual(result["jobs"], starting["jobs"])
        self.lab.context["policy"] = "changed"
        self.assertEqual(self.lab.status()["fixtureProof"], "reopened")
        patch = self.lab.package(3)
        replay = self.lab.proof(patch, run=json.loads(self.proof.message)["run"])
        self.rejected(patch, replay, "already used")
        updated = self.lab.install(patch, self.lab.proof(patch))
        self.assertEqual(updated["active"], 3)
        self.assertEqual(updated["jobs"], starting["jobs"])
        self.now += 300
        self.assertEqual(self.lab.status()["fixtureProof"], "reopened")

    def test_failures_during_staging_leave_prior_data_and_deny_replay(self):
        starting = self.lab.status()
        for version, fault in enumerate(
            ("lost-record", "changed-job", "revived-grant"), start=2
        ):
            pkg = self.lab.package(version)
            proof = self.lab.proof(pkg)
            with self.assertRaisesRegex(ValueError, "Migration changed state"):
                self.lab.install(pkg, proof, fault=fault)
            state = self.lab.status()
            self.assertEqual(state["active"], 1)
            self.assertEqual(state["grants"], 0)
            self.assertEqual(state["jobs"], starting["jobs"])
            self.assertEqual(state["records"], starting["records"])
            self.rejected(pkg, proof, "Obsolete")

    def test_broken_interface_automatic_rollback_no_replay(self):
        before = self.lab.status()
        restored = self.lab.install(self.pkg, self.proof, fault="broken-interface")
        self.assertEqual(restored["mode"], "available")
        self.assertEqual((restored["active"], restored["highestSeen"]), (1, 2))
        self.assertEqual(restored["schema"], 1)
        self.assertEqual(restored["jobs"], before["jobs"])
        self.assertEqual(restored["grants"], 0)
        self.rejected(self.pkg, self.proof, "Obsolete")

    def test_reopen_controller_after_interruption(self):
        before = self.lab.status()
        self.assertEqual(
            self.lab.install(self.pkg, self.proof, fault="interrupted")["mode"],
            "probation",
        )
        self.lab.controller.close()
        self.lab.controller = sqlite3.connect(self.lab.root / "controller.db")
        state = self.lab.recover()
        self.assertEqual(state["active"], 1)
        self.assertEqual(state["grants"], 0)
        self.assertEqual(state["jobs"], before["jobs"])

    def test_uncertain_write_isolates_and_blocks_further_changes(self):
        state = self.lab.install(self.pkg, self.proof, fault="ambiguous-write")
        self.assertEqual(state["mode"], "isolated")
        self.assertEqual(state["jobs"][0][1:3], ("unknown", 1))
        self.assertFalse(state["publishing"])
        self.assertEqual(state["grants"], 0)
        self.rejected(self.pkg, self.proof, "Recovery required")
        with self.assertRaisesRegex(ValueError, "No probationary"):
            self.lab.recover()
