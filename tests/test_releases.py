"""Which version runs: only with the publisher's signature and the owner's, never an older one by accident, and always with a way back."""
from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from gateway import pack, sig
from gateway.releases import PARTS, Releases, owner_card, unlock

from .test_package import DAY, NOW, Key, trust

BASE = {"VERSION": b"1.0.0\n", "attn/__init__.py": b"", "attn/app.py": b"V = '1.0.0'\n", "web/index.html": b"<html>1.0.0</html>", "docs/OPERATOR.md": b"# Guide\n"}


class ReleaseCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="attn-rel-"))
        self.addCleanup(self.clean)
        self.base, self.home = self.dir / "base", self.dir / "home"
        for n, b in BASE.items():
            (self.base / n).parent.mkdir(parents=True, exist_ok=True)
            (self.base / n).write_bytes(b)
        (self.base / "notes.txt").write_text("not part of a release")
        (self.home / "gateway").mkdir(parents=True)
        self.owner, self.publisher = Key(), Key()
        (self.home / "gateway/owner.json").write_text(json.dumps({"schema": "attn.owner.v1", "install": "in_test", "public": self.owner.public.hex(), "salt": "00" * 16, "n": 2 ** 10}))
        self.r = Releases(self.home, self.base, now=lambda: NOW)
        self.r.start()
        self.trust()

    def clean(self) -> None:
        for r, _, _ in os.walk(self.dir):
            os.chmod(r, 0o700)
        shutil.rmtree(self.dir, ignore_errors=True)

    def trust(self, **kw) -> None:
        (self.home / "releases/trust.json").write_text(json.dumps(trust(self.owner, ("studio", self.publisher, ["app"]), **kw)))

    def package(self, version="1.0.1", number=2, sign=None, files=None, **kw) -> Path:
        f = {**BASE, "VERSION": version.encode() + b"\n", "attn/app.py": f"V = '{version}'\n".encode(), **(files or {})}
        p = self.dir / f"{version}-{os.urandom(3).hex()}.attnpkg"
        pack.write(p, f, {"kind": "app", "id": "app", "title": "Update", "version": version, "number": number, "built_at": NOW - DAY, "expires_at": NOW + 30 * DAY, "host": {"min": "1.0.0", "below": "2.0.0"},
                          "permissions": [], "migrations": [], "risk": "low", "downtime_s": 5, "notes": "", "publisher": "studio", **kw}, sign or self.publisher)
        return p

    def approve(self, digest: str, key=None, **kw) -> dict:
        doc = {"schema": pack.APPROVAL, "action": "activate", "package": digest, "install": "in_test", "scope": "installation", "from": self.r.state()["active"], "at": NOW, "until": NOW + DAY, **kw}
        return {"doc": doc, "sig": base64.b64encode((key or self.owner)(pack.APPROVAL_MARK + pack.canon(doc))).decode()}

    def refused(self, code, f, *a, **kw):
        with self.assertRaises(pack.Refused) as r:
            f(*a, **kw)
        self.assertEqual(r.exception.code, code, r.exception.text)


class First(ReleaseCase):
    def test_the_first_start_keeps_a_copy_of_what_was_installed(self):
        s = self.r.state()
        self.assertEqual((self.r.info(s["active"])["version"], s["previous"], s["newest"]), ("1.0.0", None, 1))
        self.assertEqual((self.r.folder(s["active"]) / "attn/app.py").read_bytes(), BASE["attn/app.py"])
        self.assertFalse((self.r.folder(s["active"]) / "notes.txt").exists())
        self.assertEqual(self.r.start()["active"], s["active"], "a second start changes nothing")

    def test_a_changed_program_file_is_noticed(self):
        a = self.r.state()["active"]
        f = self.r.folder(a) / "attn/app.py"
        os.chmod(f, 0o644)
        f.write_text("V = 'other'\n")
        self.refused("tampered", self.r.whole, a)

    def test_a_new_installation_package_over_old_data(self):
        """The full package is installed again over existing data: the newer program starts, the older one stays as the way back."""
        (self.base / "VERSION").write_text("1.1.0\n")
        old = self.r.state()["active"]
        s = Releases(self.home, self.base, now=lambda: NOW).start()
        self.assertEqual((self.r.info(s["active"])["version"], s["previous"]), ("1.1.0", old))
        (self.base / "VERSION").write_text("1.0.5\n")
        self.assertEqual(Releases(self.home, self.base, now=lambda: NOW).start()["active"], s["active"], "an older installation package does not replace a newer version")


class Switch(ReleaseCase):
    def test_both_signatures_and_then_it_runs(self):
        d = self.r.add(self.package())["digest"]
        old = self.r.state()["active"]
        self.assertEqual(self.r.state()["active"], old, "adding is not starting")
        self.r.allow(d, self.approve(d))
        self.r.point(d, "update")
        s = self.r.state()
        self.assertEqual((s["active"], s["previous"], s["newest"], self.r.info(d)["version"]), (d, old, 2, "1.0.1"))

    def test_adding_the_same_twice(self):
        p = self.package()
        self.assertEqual(self.r.add(p), self.r.add(p))

    def test_nothing_runs_without_the_owner(self):
        d = self.r.add(self.package())["digest"]
        for a in (None, {}, self.approve(d, key=self.publisher), self.approve("0" * 64), self.approve(d, until=NOW - 1), self.approve(d, install="in_other"), self.approve(d, action="back"), {**self.approve(d), "doc": {**self.approve(d)["doc"], "until": NOW + 9 * DAY}}):
            self.refused("approval", self.r.allow, d, a)

    def test_the_approval_is_for_the_version_it_was_given_on(self):
        """Approved on 1.0.0. In the meantime 1.0.1 was started: the old approval does not count any more."""
        a, b = (self.r.add(self.package(v, n))["digest"] for v, n in (("1.0.1", 2), ("1.0.2", 3)))
        late = self.approve(b)
        self.r.allow(a, self.approve(a))
        self.r.point(a, "update")
        self.refused("approval", self.r.allow, b, late)

    def test_a_removed_publisher_stops_a_waiting_package(self):
        d = self.r.add(self.package())["digest"]
        a = self.approve(d)
        doc = {"schema": pack.TRUST, "version": 2, "at": NOW, "publishers": []}
        (self.home / "releases/trust.json").write_text(json.dumps({"doc": doc, "sig": base64.b64encode(self.owner(pack.TRUST_MARK + pack.canon(doc))).decode()}))
        self.refused("untrusted", self.r.allow, d, a)
        self.trust(version=1)
        self.refused("obsolete", self.r.allow, d, a)

    def test_files_changed_after_the_approval(self):
        d = self.r.add(self.package())["digest"]
        a, f = self.approve(d), self.r.folder(d) / "attn/app.py"
        os.chmod(f, 0o644)
        f.write_text("V = 'evil'\n")
        self.refused("tampered", self.r.allow, d, a)

    def test_data_the_old_version_cannot_read_needs_its_own_yes(self):
        """After such an update the way back loses what was done since. The owner says yes to that separately."""
        d = self.r.add(self.package(migrations=[{"n": 2, "undo": "backup"}]))["digest"]
        self.refused("one_way", self.r.allow, d, self.approve(d))
        self.r.allow(d, self.approve(d, one_way=True))
        e = self.r.add(self.package("1.0.2", 3, migrations=[{"n": 2, "undo": "code"}]))["digest"]
        self.r.allow(e, self.approve(e))

    def test_an_old_version_does_not_come_back_as_an_update(self):
        new, old = self.package("1.0.2", 3), self.package("1.0.1", 2)
        d = self.r.add(new)["digest"]
        self.r.allow(d, self.approve(d))
        self.r.point(d, "update")
        self.refused("obsolete", self.r.add, old)

    def test_it_must_hold_a_whole_program(self):
        self.refused("format", self.r.add, self.package(files={"VERSION": b"9.9.9\n"}))
        p = self.dir / "part.attnpkg"
        doc = pack.read(self.package()).doc
        pack.write(p, {"docs/x.md": b"x"}, {k: v for k, v in doc.items() if k != "files"}, self.publisher)
        self.refused("format", self.r.add, p)


class Back(ReleaseCase):
    def test_a_version_can_be_taken_back_and_used_again(self):
        a = self.r.state()["active"]
        d = self.r.add(self.package())["digest"]
        self.r.allow(d, self.approve(d))
        self.r.point(d, "update")
        self.r.point(a, "back")
        s = self.r.state()
        self.assertEqual((s["active"], s["previous"], s["newest"]), (a, d, 2), "the number never goes down")
        self.r.allow(d, self.approve(d))
        self.r.point(d, "update")
        self.assertEqual(self.r.state()["active"], d, "a version that already ran here may return with a new approval")

    def test_old_versions_are_tidied_but_never_the_way_back(self):
        seen = [self.r.state()["active"]]
        for i in range(6):
            d = self.r.add(self.package(f"1.0.{i + 1}", i + 2))["digest"]
            self.r.allow(d, self.approve(d))
            self.r.point(d, "update")
            seen.append(d)
        self.r.tidy(keep=3)
        left = {p.name for p in (self.home / "releases").iterdir() if p.is_dir()}
        self.assertIn(seen[-1], left)
        self.assertIn(seen[-2], left)
        self.assertEqual(len(left), 3)

    def test_a_damaged_pointer_is_rebuilt_from_its_copy(self):
        d = self.r.add(self.package())["digest"]
        self.r.allow(d, self.approve(d))
        self.r.point(d, "update")
        (self.home / "releases/current.json").write_text("{broken")
        self.assertEqual(Releases(self.home, self.base, now=lambda: NOW).start()["active"], d)


class Standing(ReleaseCase):
    """Small patches the owner allowed in advance."""

    def allow(self, **kw) -> None:
        doc = {"schema": pack.APPROVAL, "action": "patches", "install": "in_test", "publishers": ["studio"], "hours": [3, 5], "tz_offset_min": 0, "at": NOW, "until": NOW + 30 * DAY, **kw}
        (self.home / "releases/standing.json").write_text(json.dumps({"doc": doc, "sig": base64.b64encode(self.owner(pack.APPROVAL_MARK + pack.canon(doc))).decode()}))

    def test_a_small_patch_in_the_window(self):  # NOW is 04:26 UTC
        self.allow()
        d = self.r.add(self.package())["digest"]
        self.assertEqual(self.r.unattended(d), "")

    def test_everything_else_needs_a_person(self):
        self.allow()
        for kw, why in (({"version": "1.1.0"}, "1.1"), ({"risk": "normal"}, "risk"), ({"migrations": [{"n": 4, "undo": "code"}]}, "data"), ({"permissions": ["net"]}, "touch"), ({"downtime_s": 600}, "long")):
            d = self.r.add(self.package(**kw))["digest"]
            self.assertIn(why, self.r.unattended(d), kw)

    def test_not_outside_the_window_not_after_the_end_not_unsigned(self):
        d = self.r.add(self.package())["digest"]
        self.assertIn("in advance", self.r.unattended(d))
        self.allow(hours=[6, 8])
        self.assertIn("06:00", self.r.unattended(d))
        self.allow(until=NOW - 1)
        self.assertIn("ended", self.r.unattended(d))
        self.allow(publishers=[])
        self.assertIn("publisher", self.r.unattended(d))
        self.allow()
        s = json.loads((self.home / "releases/standing.json").read_text())
        s["doc"]["hours"] = [0, 24]
        (self.home / "releases/standing.json").write_text(json.dumps(s))
        self.assertIn("signed", self.r.unattended(d))


class Owner(ReleaseCase):
    def test_the_passphrase_opens_and_nothing_else(self):
        import hashlib
        salt = os.urandom(16)
        seed = hashlib.scrypt(b"a long passphrase", salt=salt, n=2 ** 10, r=8, p=1, dklen=32)
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        pub = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.assertEqual(sig.public(seed), pub)
        (self.home / "gateway/owner.json").write_text(json.dumps({"schema": "attn.owner.v1", "install": "in_test", "public": pub.hex(), "salt": salt.hex(), "n": 2 ** 10}))
        card = owner_card(self.home)
        self.assertTrue(unlock(card, "a long passphrase"))
        for wrong in ("", "a long passphras", "A long passphrase"):
            self.assertFalse(unlock(card, wrong))

    def test_parts_cover_the_program(self):
        root = Path(__file__).resolve().parents[1]
        for p in PARTS:
            self.assertTrue((root / p).exists(), p)


if __name__ == "__main__":
    unittest.main()
