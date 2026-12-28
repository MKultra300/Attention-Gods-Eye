"""Packages: only what a trusted publisher signed gets in, byte for byte, in time, and never an older one."""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from gateway import pack

NOW, DAY = 1_798_000_000_000, 86_400_000
ROOT = Path(__file__).resolve().parents[1]


class Key:
    """A signer for tests: a publisher or an owner."""

    def __init__(self) -> None:
        self.k = Ed25519PrivateKey.generate()
        self.public = self.k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def __call__(self, b: bytes) -> bytes:
        return self.k.sign(b)


def trust(owner: Key, *publishers, version: int = 1, until: int = NOW + 90 * DAY) -> dict:
    doc = {"schema": pack.TRUST, "version": version, "at": NOW, "publishers": [{"id": i, "name": i, "public": k.public.hex(), "kinds": kinds, "until": until} for i, k, kinds in publishers]}
    return {"doc": doc, "sig": base64.b64encode(owner(pack.TRUST_MARK + pack.canon(doc))).decode()}


FILES = {"attn/a.py": b"print('a')\n", "web/index.html": b"<!doctype html>", "docs/x.md": b"# x\n"}


class PackCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="attn-pack-"))
        self.addCleanup(self.clean)
        self.owner, self.publisher, self.other = Key(), Key(), Key()
        self.trust = pack.trusted(trust(self.owner, ("studio", self.publisher, ["app", "feature"])), self.owner.public)

    def clean(self) -> None:
        for r, ds, fs in os.walk(self.dir):
            os.chmod(r, 0o700)
        shutil.rmtree(self.dir, ignore_errors=True)

    def doc(self, **kw) -> dict:
        return {"kind": "app", "id": "app", "title": "A patch", "version": "1.0.1", "number": 2, "built_at": NOW - DAY, "expires_at": NOW + 30 * DAY,
                "host": {"min": "1.0.0", "below": "2.0.0"}, "permissions": [], "migrations": [], "risk": "low", "downtime_s": 5, "notes": "Fixes a label.", "publisher": "studio", **kw}

    def make(self, files=None, sign=None, **kw) -> Path:
        p = self.dir / f"{os.urandom(4).hex()}.attnpkg"
        pack.write(p, files or FILES, self.doc(**kw), sign or self.publisher)
        return p

    def refused(self, code: str, path: Path, **kw) -> str:
        with self.assertRaises(pack.Refused) as r:
            p = pack.read(path)
            pack.check(p, trust=self.trust, now=NOW, **{"active": "1.0.0", "newest": 1, **kw})
        self.assertEqual(r.exception.code, code, r.exception.text)
        return r.exception.text

    def rezip(self, src: Path, change) -> Path:
        """The same package after somebody else worked on it."""
        with zipfile.ZipFile(src) as z:
            items = {i.filename: z.read(i) for i in z.infolist()}
        out = self.dir / f"{os.urandom(4).hex()}.attnpkg"
        change(items)
        with zipfile.ZipFile(out, "w") as z:
            for n, b in items.items():
                z.writestr(n, b)
        return out


class Good(PackCase):
    def test_a_signed_package_passes(self):
        p = pack.read(self.make())
        pack.check(p, trust=self.trust, now=NOW, active="1.0.0", newest=1)
        self.assertEqual((p.doc["version"], p.data("attn/a.py"), sorted(p.names())), ("1.0.1", FILES["attn/a.py"], sorted(FILES)))

    def test_same_content_same_name(self):
        a, b = pack.read(self.make()), pack.read(self.make(files=dict(reversed(FILES.items()))))
        self.assertEqual(a.digest, b.digest)
        self.assertNotEqual(a.digest, pack.read(self.make(notes="Something else.")).digest)

    def test_unpacked_files_are_exact_and_read_only(self):
        p = pack.read(self.make())
        p.unpack(self.dir / "out")
        for n, b in FILES.items():
            f = self.dir / "out" / n
            self.assertEqual((f.read_bytes(), stat.S_IMODE(f.stat().st_mode)), (b, 0o444))
        self.assertEqual(pack.measure(self.dir / "out"), p.doc["files"])

    def test_a_changed_folder_is_noticed(self):
        p = pack.read(self.make())
        p.unpack(self.dir / "out")
        f = self.dir / "out/attn/a.py"
        os.chmod(f, 0o644)
        f.write_bytes(b"print('b')\n")
        self.assertNotEqual(pack.measure(self.dir / "out"), p.doc["files"])

    def test_checked_without_any_installed_package(self):
        import subprocess, sys
        code = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from gateway import pack; p = pack.read({str(self.make())!r}); print(p.digest); assert 'cryptography' not in sys.modules"
        r = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True)
        self.assertEqual((r.returncode, len(r.stdout.strip())), (0, 64), r.stderr)


class Tampered(PackCase):
    def test_a_package_with_one_changed_byte_is_refused(self):
        self.refused("tampered", self.rezip(self.make(), lambda x: x.update({"files/attn/a.py": b"print('b')\n"})))

    def test_a_package_with_a_changed_list_is_refused(self):
        def more(x):
            d = json.loads(x["manifest.json"])
            d["permissions"] = ["publish"]
            x["manifest.json"] = pack.canon(d)
        self.refused("signature", self.rezip(self.make(), more))

    def test_a_package_with_an_added_file_is_refused(self):
        self.refused("tampered", self.rezip(self.make(), lambda x: x.update({"files/attn/evil.py": b"1"})))
        self.refused("tampered", self.rezip(self.make(), lambda x: x.update({"evil.py": b"1"})))

    def test_a_package_with_a_missing_file_is_refused(self):
        self.refused("tampered", self.rezip(self.make(), lambda x: x.pop("files/docs/x.md")))

    def test_a_package_without_a_signature_is_refused(self):
        self.refused("format", self.rezip(self.make(), lambda x: x.pop("signature.json")))

    def test_the_list_written_in_another_way(self):
        """Two different byte strings that mean the same list would have two names. Only one way of writing it counts."""
        self.refused("format", self.rezip(self.make(), lambda x: x.update({"manifest.json": json.dumps(json.loads(x["manifest.json"]), indent=1).encode()})))

    def test_not_a_package_at_all(self):
        p = self.dir / "x.attnpkg"
        for b in (b"", b"PK\x03\x04", os.urandom(4000)):
            p.write_bytes(b)
            self.refused("format", p)

    def test_names_that_leave_the_folder(self):
        for n in ("../up.py", "/etc/x", "a//b", "a/../b", "a/./b", "a\\b", "C:/x", "a\0b", "", "a/", ".hidden/../x", "x" * 300, "con\nx", "~/x"):
            with self.assertRaises(pack.Refused, msg=repr(n)):
                pack.write(self.dir / "n.attnpkg", {n: b"1"}, self.doc(), self.publisher)
            self.refused("format", self.raw({n: b"1"}))

    def raw(self, files: dict, **kw) -> Path:
        """A package whose signed list itself is hostile."""
        import hashlib
        doc = {**self.doc(**kw), "schema": pack.SCHEMA, "files": {n: [hashlib.sha256(b).hexdigest(), len(b)] for n, b in files.items()}}
        raw = pack.canon(doc)
        out = self.dir / f"{os.urandom(4).hex()}.attnpkg"
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", raw)
            z.writestr("signature.json", json.dumps({"alg": "ed25519", "sig": base64.b64encode(self.publisher(pack.MARK + raw)).decode()}))
            for n, b in files.items():
                z.writestr(zipfile.ZipInfo("files/" + n.replace("\0", "?")), b)
        return out

    def test_two_names_that_fall_together(self):
        self.refused("format", self.raw({"attn/A.py": b"1", "attn/a.py": b"2"}))

    def test_links_and_duplicates_in_a_package_are_refused(self):
        src = self.make()
        out = self.dir / "link.attnpkg"
        with zipfile.ZipFile(src) as z, zipfile.ZipFile(out, "w") as o:
            for i in z.infolist():
                b = z.read(i)
                if i.filename == "files/docs/x.md":
                    i = zipfile.ZipInfo(i.filename)
                    i.external_attr, b = (stat.S_IFLNK | 0o777) << 16, b"/etc/passwd"
                o.writestr(i, b)
        self.refused("tampered", out)
        twice = self.dir / "twice.attnpkg"
        import warnings
        with warnings.catch_warnings(), zipfile.ZipFile(src) as z, zipfile.ZipFile(twice, "w") as o:
            warnings.simplefilter("ignore")
            for i in z.infolist():
                o.writestr(i.filename, z.read(i))
            o.writestr("files/attn/a.py", b"second")
        self.refused("tampered", twice)

    def test_a_small_file_that_grows(self):
        """The list says 11 bytes; the archive holds 40 megabytes of zeros."""
        src, out = self.make(), self.dir / "bomb.attnpkg"
        with zipfile.ZipFile(src) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as o:
            for i in z.infolist():
                o.writestr(i.filename, bytes(40 << 20) if i.filename == "files/attn/a.py" else z.read(i))
        self.refused("tampered", out)


    def test_no_damaged_byte_slips_through(self):
        """Flip one bit anywhere, 400 times: the package is refused, or it still gives exactly the signed files."""
        import random
        src, rnd, refused = self.make().read_bytes(), random.Random(7), 0
        good = pack.read(self.make()).digest
        for _ in range(400):
            b = bytearray(src)
            b[rnd.randrange(len(b))] ^= 1 << rnd.randrange(8)
            p = self.dir / "flip.attnpkg"
            p.write_bytes(b)
            try:
                k = pack.read(p)
                pack.check(k, trust=self.trust, now=NOW, active="1.0.0", newest=1)
                self.assertEqual((k.digest, {n: k.data(n) for n in k.names()}), (good, FILES))
            except pack.Refused:
                refused += 1
        self.assertGreater(refused, 200)


class Trust(PackCase):
    def test_a_package_from_a_stranger_is_refused(self):
        self.refused("untrusted", self.make(sign=self.other, publisher="nobody"))

    def test_a_stranger_who_uses_a_known_name(self):
        self.refused("signature", self.make(sign=self.other))

    def test_a_publisher_for_features_only(self):
        self.trust = pack.trusted(trust(self.owner, ("studio", self.publisher, ["feature"])), self.owner.public)
        self.refused("untrusted", self.make())

    def test_a_publisher_whose_time_is_over(self):
        self.trust = pack.trusted(trust(self.owner, ("studio", self.publisher, ["app"]), until=NOW - 1), self.owner.public)
        self.refused("untrusted", self.make())

    def test_a_list_of_publishers_nobody_signed(self):
        t = trust(self.owner, ("studio", self.publisher, ["app"]))
        for bad in ({**t, "sig": trust(self.other)["sig"]}, {**t, "doc": {**t["doc"], "version": 9}}, {}, {"doc": t["doc"]}, None):
            with self.assertRaises(pack.Refused):
                pack.trusted(bad, self.owner.public)

    def test_an_older_list_of_publishers_does_not_come_back(self):
        """A publisher who was removed must not return because someone put the old list back."""
        with self.assertRaises(pack.Refused) as r:
            pack.trusted(trust(self.owner, ("studio", self.publisher, ["app"]), version=3), self.owner.public, at_least=4)
        self.assertEqual(r.exception.code, "obsolete")


class Fresh(PackCase):
    def test_a_package_out_of_date_is_refused(self):
        self.refused("expired", self.make(expires_at=NOW - 1))

    def test_a_package_from_the_future_is_refused(self):
        self.refused("format", self.make(built_at=NOW + 2 * DAY, expires_at=NOW + 3 * DAY))

    def test_older_than_what_ran_here(self):
        self.refused("obsolete", self.make(number=2), newest=2)
        self.refused("obsolete", self.make(number=2), newest=5)

    def test_not_for_this_version(self):
        self.refused("incompatible", self.make(host={"min": "1.2.0", "below": "2.0.0"}))
        self.refused("incompatible", self.make(host={"min": "0.1.0", "below": "1.0.0"}))

    def test_a_package_for_other_program_parts_is_refused(self):
        self.refused("incompatible", self.make(runtime="a" * 64), runtime="b" * 64)

    def test_a_package_of_the_wrong_kind_is_refused(self):
        self.refused("kind", self.make(), kind="feature")

    def test_nonsense_in_the_list(self):
        for kw in ({"version": "1.0"}, {"version": "1.0.0-beta"}, {"number": 0}, {"number": "2"}, {"number": True}, {"kind": "theme"}, {"id": "../x"}, {"host": {}}, {"permissions": "all"}, {"risk": "none"}, {"expires_at": None}, {"migrations": [{"n": 4}]}):
            self.refused("format", Tampered.raw(self, FILES, **kw))


class Same(unittest.TestCase):
    def test_the_app_uses_the_same_code(self):
        """The recovery service and the app must judge a package alike, and neither may depend on the other's files."""
        for f in ("pack.py", "sig.py", "stopfile.py", "tell.py"):
            self.assertEqual((ROOT / "gateway" / f).read_bytes(), (ROOT / "attn/kernel" / f).read_bytes(), f)


if __name__ == "__main__":
    unittest.main()
