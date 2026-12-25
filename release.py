"""Disposable signed upgrade rehearsal. No package installation or service access."""

from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import uuid4


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data):
    return sha256(data).hexdigest()


@dataclass(frozen=True)
class Signed:
    message: bytes
    signature: bytes


@dataclass(frozen=True)
class Package:
    manifest: Signed
    payload: bytes


class FixtureKey:
    """Separate disposable Ed25519 identities, both generated locally for testing."""

    def __init__(self, root, role):
        self.root = root
        self.private = root / (role + ".key")
        self.public = root / (role + ".pub")
        self.run("genpkey", "-algorithm", "ED25519", "-out", self.private)
        self.run("pkey", "-in", self.private, "-pubout", "-out", self.public)

    @staticmethod
    def run(*args):
        return subprocess.run(
            ["/usr/bin/openssl", *args], capture_output=True, timeout=10, check=True
        ).stdout

    def sign(self, data):
        msg = encode(data)
        src = self.root / "message"
        src.write_bytes(msg)
        sig = self.run("pkeyutl", "-sign", "-rawin", "-inkey", self.private, "-in", src)
        return Signed(msg, sig)

    def verify(self, signed):
        if (
            not isinstance(signed, Signed)
            or len(signed.signature) != 64
            or not 0 < len(signed.message) <= 16384
        ):
            raise ValueError("Missing or malformed signature")
        src, sig = self.root / "message", self.root / "signature"
        src.write_bytes(signed.message)
        sig.write_bytes(signed.signature)
        try:
            self.run(
                "pkeyutl",
                "-verify",
                "-rawin",
                "-pubin",
                "-inkey",
                self.public,
                "-in",
                src,
                "-sigfile",
                sig,
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError("Untrusted signature") from exc
        obj = json.loads(signed.message)
        if type(obj) is not dict or encode(obj) != signed.message:
            raise ValueError("Ambiguous metadata")
        return obj


class Rehearsal:
    """Single-user lab with pinned test keys and two disposable SQLite slots."""

    def __init__(self):
        self.temp = TemporaryDirectory(prefix="attention-upgrade-")
        self.root = Path(self.temp.name)
        self.publisher = FixtureKey(self.root, "package")
        self.reviewer = FixtureKey(self.root, "evidence")
        self.context = {
            name: digest(encode(["fixture", name]))
            for name in (
                "configuration",
                "policy",
                "inputs",
                "model",
                "environment",
                "tests",
                "expectations",
            )
        }
        self.clock = time.time
        self.controller = sqlite3.connect(self.root / "controller.db")
        self.controller.executescript("""
            CREATE TABLE control(active INTEGER, prior INTEGER, highest INTEGER, mode TEXT, review TEXT,
                                 fingerprint TEXT, deadline INTEGER);
            INSERT INTO control VALUES (1, NULL, 1, 'available', 'pending', NULL, NULL);
            CREATE TABLE spent(run TEXT PRIMARY KEY);
        """)
        with closing(self.slot(1)) as db:
            db.executescript("""
                PRAGMA user_version=1;
                CREATE TABLE records(id INTEGER PRIMARY KEY, title TEXT);
                INSERT INTO records VALUES (1, 'Archived story'), (2, 'Draft');
                CREATE TABLE jobs(id INTEGER PRIMARY KEY, state TEXT, attempts INTEGER, remote TEXT);
                INSERT INTO jobs VALUES (1,'queued',0,NULL),(2,'unknown',1,NULL),(3,'public',1,'observed');
                CREATE TABLE grants(actor TEXT);
                INSERT INTO grants VALUES ('obsolete-delegate');
            """)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.controller.close()
        self.temp.cleanup()

    def slot(self, number):
        if type(number) is not int or number < 1:
            raise ValueError("Invalid slot")
        return sqlite3.connect(self.root / f"version-{number}.sqlite")

    @staticmethod
    def snapshot(db):
        schema = db.execute("PRAGMA user_version").fetchone()[0]
        return {
            "schema": schema,
            "records": db.execute(
                "SELECT id,title FROM records ORDER BY id"
            ).fetchall(),
            "reviewed": db.execute(
                "SELECT id FROM records WHERE reviewed<>0 ORDER BY id"
            ).fetchall()
            if schema == 2
            else [],
            "jobs": db.execute("SELECT * FROM jobs ORDER BY id").fetchall(),
            "grants": db.execute("SELECT count(*) FROM grants").fetchone()[0],
        }

    def status(self):
        active, _, highest, mode, proof, fingerprint, deadline = (
            self.controller.execute("SELECT * FROM control").fetchone()
        )
        if proof == "fixture-only" and (
            self.clock() >= deadline or fingerprint != digest(encode(self.context))
        ):
            proof = "reopened"
            with self.controller:
                self.controller.execute("UPDATE control SET review=?", (proof,))
        with closing(self.slot(active)) as db:
            return {
                "active": active,
                "highestSeen": highest,
                "mode": mode,
                "fixtureProof": proof,
                "independentReview": "pending",
                "publishing": False,
                "simulated": True,
                **self.snapshot(db),
            }

    def package(self, version=2, **overrides):
        old = self.status()
        now = int(self.clock())
        payload = encode({"label": f"Preview {version}"})
        metadata = {
            "version": version,
            "base": old["active"],
            "sourceSchema": old["schema"],
            "targetSchema": 2,
            "runtime": 1,
            "scope": "offline-preview",
            "issued": now,
            "expires": now + 1200,
            "sha256": digest(payload),
        }
        return Package(self.publisher.sign({**metadata, **overrides}), payload)

    def binding(self, package):
        return {
            **self.context,
            "release": digest(package.manifest.message),
            "artifact": digest(package.payload),
        }

    def proof(self, package, **overrides):
        now = int(self.clock())
        return self.reviewer.sign(
            {
                "bindings": self.binding(package),
                "run": uuid4().hex,
                "fixture": True,
                "issued": now,
                "expires": now + 300,
                "gates": {"safe": True, "quality": True, "cost": True, "latency": True},
                **overrides,
            }
        )

    def _fresh(self, obj, ttl):
        start, end = obj.get("issued"), obj.get("expires")
        if (
            type(start) is not int
            or type(end) is not int
            or not start <= self.clock() < end
            or end - start > ttl
        ):
            raise ValueError("Stale or invalid date")

    def _validate(self, package, proof):
        old = self.status()
        if old["mode"] != "available":
            raise ValueError("Recovery required")
        meta = self.publisher.verify(package.manifest)
        self._fresh(meta, 1200)
        if (
            set(meta)
            != {
                "version",
                "base",
                "sourceSchema",
                "targetSchema",
                "runtime",
                "scope",
                "issued",
                "expires",
                "sha256",
            }
            or meta["scope"] != "offline-preview"
        ):
            raise ValueError("Scope denied")
        if len(package.payload) > 4096 or digest(package.payload) != meta["sha256"]:
            raise ValueError("Artifact mismatch")
        if any(
            type(meta[key]) is not int
            for key in ("base", "version", "sourceSchema", "targetSchema", "runtime")
        ):
            raise ValueError("Invalid release metadata")
        if not old["highestSeen"] < meta["version"] <= 2**31 - 1:
            raise ValueError("Obsolete or replayed release")
        if (
            meta["base"] != old["active"]
            or meta["runtime"] != 1
            or meta["sourceSchema"] != old["schema"]
            or meta["targetSchema"] != 2
        ):
            raise ValueError("Incompatible base, runtime or schema")
        if package.payload != encode({"label": f"Preview {meta['version']}"}):
            raise ValueError("Unsupported payload")
        evidence = self.reviewer.verify(proof)
        self._fresh(evidence, 300)
        if (
            evidence.get("fixture") is not True
            or evidence.get("bindings") != self.binding(package)
            or not isinstance(evidence.get("run"), str)
            or not evidence["run"]
        ):
            raise ValueError("Evidence belongs to another release or context")
        if self.controller.execute(
            "SELECT 1 FROM spent WHERE run=?", (evidence["run"],)
        ).fetchone():
            raise ValueError("Evidence already used")
        gates = evidence.get("gates")
        if type(gates) is not dict or any(
            gates.get(k) is not True for k in ("safe", "quality", "cost", "latency")
        ):
            raise ValueError("Safety, quality, cost or latency gate failed")
        return (
            old,
            meta["version"],
            evidence["run"],
            min(meta["expires"], evidence["expires"]),
        )

    def install(self, package, proof, *, fault=None):
        """Switch only the lab's internal slot. Package data cannot execute code."""
        with self.controller:
            self.controller.execute("UPDATE control SET review='reopened'")
        old, version, run, deadline = self._validate(package, proof)
        with self.controller:
            self.controller.execute("INSERT INTO spent VALUES (?)", (run,))
            self.controller.execute(
                "UPDATE control SET highest=?,mode='staging'", (version,)
            )
        with (
            closing(self.slot(old["active"])) as original,
            closing(self.slot(version)) as candidate,
        ):
            with original:
                original.execute("DELETE FROM grants")
            expected = self.snapshot(original)
            original.backup(candidate)
            with candidate:
                if expected["schema"] == 1:
                    candidate.execute(
                        "ALTER TABLE records ADD COLUMN reviewed INTEGER NOT NULL DEFAULT 0"
                    )
                    candidate.execute("PRAGMA user_version=2")
                if fault == "lost-record":
                    candidate.execute("DELETE FROM records WHERE id=1")
                elif fault == "changed-job":
                    candidate.execute("UPDATE jobs SET state='queued' WHERE id=3")
                elif fault == "revived-grant":
                    candidate.execute("INSERT INTO grants VALUES ('obsolete-delegate')")
            if self.snapshot(candidate) != {**expected, "schema": 2}:
                with self.controller:
                    self.controller.execute("UPDATE control SET mode='available'")
                raise ValueError("Migration changed state")
        with self.controller:
            self.controller.execute(
                "UPDATE control SET prior=active, active=?,mode='probation'", (version,)
            )
        if fault == "ambiguous-write":
            with closing(self.slot(version)) as db, db:
                db.execute("UPDATE jobs SET state='unknown',attempts=1 WHERE id=1")
        if fault in ("broken-interface", "ambiguous-write"):
            return self.recover()
        if fault == "interrupted":
            return self.status()
        with self.controller:
            self.controller.execute(
                """UPDATE control SET mode='available', review='fixture-only',
                fingerprint=?, deadline=?""",
                (digest(encode(self.context)), deadline),
            )
        return self.status()

    def recover(self):
        """A controller independent of the preview decides whether rollback is safe."""
        active, prior, mode = self.controller.execute(
            "SELECT active,prior,mode FROM control"
        ).fetchone()
        if mode != "probation":
            raise ValueError("No probationary candidate")
        with (
            closing(self.slot(prior)) as baseline,
            closing(self.slot(active)) as candidate,
        ):
            original = self.snapshot(baseline)
            current = self.snapshot(candidate)
        safe = current == {**original, "schema": 2} and not current["grants"]
        with self.controller:
            if safe:
                self.controller.execute(
                    "UPDATE control SET active=prior,prior=NULL,mode='available'"
                )
            else:
                self.controller.execute("UPDATE control SET mode='isolated'")
        return self.status()


def rehearse():
    with Rehearsal() as lab:
        initial = lab.status()
        pkg = lab.package()
        tamper = Package(pkg.manifest, pkg.payload + b"x")
        try:
            lab.install(tamper, lab.proof(pkg))
        except ValueError as exc:
            if str(exc) != "Artifact mismatch":
                raise
        else:
            raise RuntimeError("Tampering accepted")
        upgraded = lab.install(pkg, lab.proof(pkg))
        patch = lab.package(3)
        restored = lab.install(patch, lab.proof(patch), fault="broken-interface")
        unsafe = lab.package(4)
        isolated = lab.install(unsafe, lab.proof(unsafe), fault="ambiguous-write")
        if (
            upgraded["active"] != 2
            or upgraded["schema"] != 2
            or restored["active"] != 2
            or restored["jobs"] != initial["jobs"]
            or restored["records"] != initial["records"]
            or restored["grants"]
            or isolated["mode"] != "isolated"
        ):
            raise RuntimeError("Rehearsal failed")
        return {
            "simulationOnly": True,
            "tamperingRejected": True,
            "upgradedTo": upgraded["active"],
            "restoredAfterBrokenPatch": restored,
            "ambiguousWrite": isolated["mode"],
        }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["rehearse"])
    cli.parse_args()
    print(json.dumps(rehearse(), indent=2))
