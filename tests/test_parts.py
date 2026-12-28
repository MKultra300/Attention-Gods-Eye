"""The parts that are not in the program itself: Python, the video tool, the speech models. Whatever the line does, only the listed file gets in."""
from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import re
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gateway import parts

ROOT = Path(__file__).resolve().parents[1]
BODY = bytes(range(256)) * 4000


class Shelf(ThreadingHTTPServer):
    """A download server with the faults of real ones."""
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Shelf.Reader)
        self.files, self.cut, self.deaf, self.seen, self.status = {"/a": BODY}, [], False, [], 0
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def url(self, name: str = "/a") -> str:
        return f"http://127.0.0.1:{self.server_address[1]}{name}"

    def handle_error(self, *a) -> None:
        pass

    class Reader(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a) -> None:
            pass

        def do_GET(self) -> None:
            s, b, at = self.server, self.server.files.get(self.path), 0
            s.seen.append(self.headers.get("Range"))
            if b is None or s.status:
                self.send_response(s.status or 404)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            m = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range") or "")
            if m and not s.deaf:
                at = int(m[1])
                if at >= len(b):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(b)}")
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
            self.send_response(206 if at else 200)
            if at:
                self.send_header("Content-Range", f"bytes {at}-{len(b) - 1}/{len(b)}")
            self.send_header("Content-Length", str(len(b) - at))
            self.end_headers()
            n = s.cut.pop(0) if s.cut else None
            self.wfile.write(b[at:] if n is None else b[at:at + n])
            if n is not None:
                self.close_connection = True


class Case(unittest.TestCase):
    def setUp(self) -> None:
        t = tempfile.TemporaryDirectory(prefix="attn-parts-")
        self.addCleanup(t.cleanup)
        self.dir, self.shelf, self.slept = Path(t.name), Shelf(), []
        self.addCleanup(self.shelf.server_close)
        self.addCleanup(self.shelf.shutdown)

    def part(self, body: bytes = BODY, name: str = "/a", **k) -> dict:
        self.shelf.files[name] = body
        return {"url": self.shelf.url(name), "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(), **k}

    def get(self, p: dict, **k) -> Path:
        return parts.fetch(p, self.dir / "a.bin", pause=self.slept.append, plain=True, **k)


class Fetch(Case):
    def test_a_file_arrives_and_says_how_far_it_is(self):
        said = []
        f = self.get(self.part(), on=lambda done, of: said.append((done, of)))
        self.assertEqual(f.read_bytes(), BODY)
        self.assertEqual(said[-1], (len(BODY), len(BODY)))
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.bin"], "nothing half finished stays behind")
        self.get(self.part())
        self.assertEqual(len(self.shelf.seen), 1, "what is here already is not fetched again")

    def test_a_broken_line_goes_on_where_it_stopped(self):
        self.shelf.cut = [300_000, 200_000]
        self.assertEqual(self.get(self.part()).read_bytes(), BODY)
        self.assertEqual(self.shelf.seen, [None, "bytes=300000-", "bytes=500000-"])

    def test_what_an_earlier_try_left_is_used(self):
        (self.dir / "a.bin.part").write_bytes(BODY[:700_000])
        self.assertEqual(self.get(self.part()).read_bytes(), BODY)
        self.assertEqual(self.shelf.seen, ["bytes=700000-"])

    def test_a_server_that_begins_again_is_no_trouble(self):
        (self.dir / "a.bin.part").write_bytes(BODY[:700_000])
        self.shelf.deaf = True
        self.assertEqual(self.get(self.part()).read_bytes(), BODY)

    def test_leftovers_that_are_too_long_or_wrong_are_thrown_away_once(self):
        for left in (BODY + b"more", b"x" * 700_000, b"y" * len(BODY)):
            (self.dir / "a.bin").unlink(missing_ok=True)
            (self.dir / "a.bin.part").write_bytes(left)
            self.assertEqual(self.get(self.part()).read_bytes(), BODY)

    def test_a_file_that_differs_from_the_list_never_gets_in(self):
        for body, why in ((BODY[:-1] + b"!", "differs"), (BODY + b"!", "differs"), (BODY[:-1], "differs")):
            p = {**self.part(), "url": self.shelf.url("/b")}
            self.shelf.files["/b"] = body
            with self.assertRaisesRegex(parts.Bad, why) as e:
                self.get(p)
            self.assertFalse(e.exception.again, "another try would bring the same file")
            self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_file_on_disk_that_was_changed_is_fetched_again(self):
        self.get(self.part()).write_bytes(b"z" * len(BODY))
        self.assertEqual(self.get(self.part()).read_bytes(), BODY)

    def test_no_connection_is_tried_again_and_then_said_plainly(self):
        p = self.part()
        self.shelf.shutdown()
        self.shelf.server_close()
        with self.assertRaisesRegex(parts.Bad, "internet") as e:
            self.get(p)
        self.assertTrue(e.exception.again)
        self.assertEqual(len(self.slept), parts.TRIES - 1)
        self.assertEqual(self.slept, sorted(self.slept))

    def test_a_missing_file_is_not_asked_for_again(self):
        with self.assertRaisesRegex(parts.Bad, "no longer") as e:
            self.get({**self.part(), "url": self.shelf.url("/gone")})
        self.assertFalse(e.exception.again)
        self.assertEqual((len(self.shelf.seen), self.slept), (1, []))

    def test_a_busy_server_gets_a_pause(self):
        p, self.shelf.status = self.part(), 503
        with self.assertRaisesRegex(parts.Bad, "503") as e:
            self.get(p)
        self.assertTrue(e.exception.again)
        self.assertEqual(len(self.shelf.seen), parts.TRIES)

    def test_it_can_be_called_off_and_goes_on_later(self):
        with self.assertRaises(parts.Off):
            self.get(self.part(), on=lambda done, of: done < 400_000)
        left = (self.dir / "a.bin.part").stat().st_size
        self.assertGreaterEqual(left, 400_000)
        self.assertEqual(self.get(self.part()).read_bytes(), BODY)
        self.assertEqual(self.shelf.seen[-1], f"bytes={left}-")

    def test_only_a_protected_line_counts_outside_of_tests(self):
        with self.assertRaisesRegex(parts.Bad, "https"):
            parts.fetch(self.part(), self.dir / "a.bin", pause=self.slept.append)
        self.assertEqual(self.shelf.seen, [])


class Unpack(Case):
    def pack(self, *members, how: str = "xz") -> Path:
        f = self.dir / f"p.tar.{how}"
        with tarfile.open(f, f"w:{how}") as t:
            for name, body in members:
                i = tarfile.TarInfo(name)
                if isinstance(body, bytes):
                    i.size = len(body)
                    t.addfile(i, io.BytesIO(body))
                else:
                    i.type, i.linkname = body
                    t.addfile(i)
        return f

    def test_only_the_listed_files_come_out(self):
        for how in ("xz", "bz2", "gz"):
            to = self.dir / f"to-{how}"
            parts.unpack(self.pack(("top/", (tarfile.DIRTYPE, "")), ("top/one", b"1" * 10), ("top/two", b"22"), ("top/evil.py", b"no"), how=how), {"one": 10, "two": 2}, to)
            self.assertEqual(sorted(p.name for p in to.iterdir()), ["one", "two"])
            self.assertEqual((to / "one").read_bytes(), b"1" * 10)

    def test_programs_can_be_started_and_nothing_else(self):
        to = self.dir / "to"
        parts.unpack(self.pack(("ffmpeg", b"#!/bin/sh\n"), ("list.txt", b"x")), {"ffmpeg": 10, "list.txt": 1}, to, run=("ffmpeg",))
        self.assertTrue(os.access(to / "ffmpeg", os.X_OK))
        self.assertEqual((to / "list.txt").stat().st_mode & 0o111, 0)

    def test_an_archive_cannot_write_beside_its_folder(self):
        out = self.dir / "outside"
        bad = [("../outside", b"xx"), (str(out), b"xx"), ("top/one", (tarfile.SYMTYPE, str(out))), ("top/one", (tarfile.LNKTYPE, "../outside")), ("top/one", (tarfile.CHRTYPE, ""))]
        for m in bad:
            with self.assertRaisesRegex(parts.Bad, "one") as e:
                parts.unpack(self.pack(m), {"one": 2}, self.dir / "to")
            self.assertFalse(e.exception.again)
            self.assertFalse(out.exists())
            self.assertFalse((self.dir / "to").exists(), "all or nothing")

    def test_a_file_of_the_wrong_size_or_a_broken_archive_is_refused(self):
        with self.assertRaisesRegex(parts.Bad, "one"):
            parts.unpack(self.pack(("one", b"123")), {"one": 2}, self.dir / "to")
        f = self.pack(("one", os.urandom(50_000)))
        f.write_bytes(f.read_bytes()[:20_000])
        with self.assertRaises(parts.Bad):
            parts.unpack(f, {"one": 50_000}, self.dir / "to")
        self.assertFalse((self.dir / "to").exists())

    def test_a_file_in_its_place_has_reached_the_disk(self):
        done = []
        with mock.patch.object(parts.os, "fsync", side_effect=lambda fd: done.append("disk")), mock.patch.object(parts.os, "replace", side_effect=lambda a, b, real=os.replace: done.append("place") or real(a, b)):
            parts.unpack(self.pack(("one", b"1"), ("two", b"2")), {"one": 1, "two": 1}, self.dir / "to")
        self.assertEqual(done, ["disk", "disk", "place"], "after a power cut nothing may look whole and be empty")

    def test_a_part_that_is_one_plain_file(self):
        f = self.dir / "one.onnx"
        f.write_bytes(b"12")
        parts.unpack(f, {"one.onnx": 2}, self.dir / "to")
        self.assertEqual((self.dir / "to" / "one.onnx").read_bytes(), b"12")


class Get(Case):
    """Fetched, checked, unpacked, put in place."""

    def test_a_whole_part_is_fetched_and_checked(self):
        f = Unpack.pack(self, ("m/one", b"1" * 10), ("m/two", b"22"), how="bz2")
        p = self.part(f.read_bytes(), "/m.tar.bz2", files={"one": 10, "two": 2})
        to, steps = self.dir / "models" / "m", []
        self.assertFalse(parts.there(p, to))
        parts.get(p, to, on=lambda step, done, of: steps.append(step), plain=True)
        self.assertTrue(parts.there(p, to))
        self.assertEqual(sorted(x.name for x in (self.dir / "models").iterdir()), ["m"], "neither the archive nor a half finished folder stays")
        self.assertEqual(list(dict.fromkeys(steps)), ["fetch", "check", "unpack"])
        n = len(self.shelf.seen)
        parts.get(p, to, plain=True)
        self.assertEqual(len(self.shelf.seen), n)

    def test_a_damaged_part_is_replaced(self):
        f = Unpack.pack(self, ("m/one", b"1" * 10), how="bz2")
        p, to = self.part(f.read_bytes(), "/m.tar.bz2", files={"one": 10}), self.dir / "models" / "m"
        parts.get(p, to, plain=True)
        (to / "one").write_bytes(b"1")
        self.assertFalse(parts.there(p, to))
        parts.get(p, to, plain=True)
        self.assertEqual((to / "one").read_bytes(), b"1" * 10)


    def test_too_little_space_is_said_before_anything_is_fetched(self):
        p = self.part(files={"a": len(BODY)})
        with mock.patch.object(parts.shutil, "disk_usage", return_value=SimpleNamespace(free=50 << 20)), self.assertRaisesRegex(parts.Bad, "free space") as e:
            parts.get(p, self.dir / "models" / "m", plain=True)
        self.assertTrue(e.exception.again)
        self.assertEqual(self.shelf.seen, [])

    def test_a_disk_that_fills_up_on_the_way_is_no_broken_line(self):
        real = open
        with mock.patch("builtins.open", side_effect=lambda *a, **k: Full() if a[1:2] == ("ab",) else real(*a, **k)), self.assertRaisesRegex(parts.Bad, "not enough space") as e:
            self.get(self.part())
        self.assertTrue(e.exception.again)
        self.assertEqual(len(self.shelf.seen), 1, "asking again does not make room")


class Full:
    def __enter__(self):
        return self

    def __exit__(self, *a) -> None:
        pass

    def write(self, b: bytes) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")


class Certificates(unittest.TestCase):
    """The Python we bring along looks where its builder kept them. On some systems they lie elsewhere."""

    def path(self, cafile=None, capath=None, env=None):
        with mock.patch.object(parts.ssl, "get_default_verify_paths", return_value=SimpleNamespace(cafile=cafile, capath=capath)), mock.patch.dict(os.environ, env or {}):
            if not env:
                os.environ.pop("SSL_CERT_FILE", None)
            parts.trust()
            return os.environ.get("SSL_CERT_FILE")

    def test_the_first_list_that_exists_is_used_when_none_is_found(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "ca.pem"
            f.write_text("x")
            with mock.patch.object(parts, "CERTS", (t + "/none.pem", str(f))):
                self.assertEqual(self.path(), str(f))
                self.assertEqual(self.path(capath=t), str(f), "a folder without an index holds nothing that can be found")
                (Path(t) / "0a775a30.0").write_text("x")
                self.assertIsNone(self.path(capath=t))
                self.assertIsNone(self.path(cafile="/somewhere"))
                self.assertEqual(self.path(env={"SSL_CERT_FILE": "/mine"}), "/mine")


class List(unittest.TestCase):
    """The list itself, against the code that uses the parts."""

    def setUp(self) -> None:
        self.list = parts.listed(ROOT / "packaging" / "parts.json")

    def test_every_part_is_pinned_for_every_computer(self):
        found = 0
        for k, p in self.list["programs"].items():
            self.assertEqual(sorted(p["for"]), sorted(parts.PLACES), k)
            for q in p["for"].values():
                self.pinned(q, p["version"])
                found += 1
        for p in self.list["models"].values():
            self.pinned(p, "")
            self.assertGreater(len(p["files"]), 0)
            found += 1
        self.assertEqual(found, 9)
        for p in (*self.list["programs"].values(), *self.list["models"].values()):
            self.assertTrue(p["licence"] and p["name"] and p["from"].startswith("https://"), p)

    def pinned(self, q: dict, version: str) -> None:
        self.assertRegex(q["url"], r"^https://github\.com/[\w.-]+/[\w.-]+/releases/download/")
        self.assertRegex(q["sha256"], r"^[0-9a-f]{64}$")
        self.assertGreater(q["bytes"], 100_000)
        self.assertIn(version, q["url"])

    def test_the_names_are_those_the_program_asks_for(self):
        text = {f: (ROOT / "attn/produce" / f).read_text("utf-8") for f in ("speech.py", "listen.py", "clip.py")}
        m = self.list["models"]
        self.assertIn(f'MODEL = "{m["speak"]["folder"]}"', text["speech.py"])
        self.assertIn(f'EAR = "{m["listen"]["folder"]}"', text["listen.py"])
        self.assertIn(f'"{m["voices"]["folder"]}" / "silero_vad.onnx"', text["clip.py"])
        for f in re.findall(r'd / "([\w.-]+)"', text["listen.py"]):
            self.assertIn(f, m["listen"]["files"])
        for f in re.search(r"^FILES = \((.*?)\)", text["speech.py"], re.S | re.M)[1].split(","):
            if f.strip():
                self.assertIn(f.strip().strip('"'), m["speak"]["files"])

    def test_the_copy_in_the_app_is_the_same(self):
        self.assertEqual((ROOT / "gateway/parts.py").read_bytes(), (ROOT / "attn/kernel/parts.py").read_bytes())

    def test_this_computer_is_one_of_them(self):
        self.assertIn(parts.place(), parts.PLACES)
        self.assertEqual(parts.place("Darwin", "arm64"), "mac-arm64")
        self.assertEqual(parts.place("Linux", "x86_64"), "linux-x64")
        self.assertEqual(parts.place("Linux", "aarch64"), "linux-arm64")
        with self.assertRaisesRegex(parts.Bad, "Apple"):
            parts.place("Darwin", "x86_64")
        with self.assertRaisesRegex(parts.Bad, "Windows"):
            parts.place("Windows", "AMD64")

    def test_a_list_of_another_kind_is_refused(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "parts.json"
            for x in ('{"schema": "attn.parts.v9"}', "[]", "{"):
                f.write_text(x)
                with self.assertRaises(parts.Bad):
                    parts.listed(f)
            f.write_text(json.dumps(self.list))
            self.assertEqual(parts.listed(f), self.list)


if __name__ == "__main__":
    unittest.main()
