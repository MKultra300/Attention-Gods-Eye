"""Package verified CPython, a Zig-built arm64 launcher and the tracked local studio."""

import argparse
import plistlib
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path
import cairosvg

ROOT = Path(__file__).resolve().parents[1]
APP = "ATTENTION God’s Eye.app"


def icon():
    data = b""
    for name, size in [
        (b"icp4", 16),
        (b"icp5", 32),
        (b"icp6", 64),
        (b"ic07", 128),
        (b"ic08", 256),
        (b"ic09", 512),
        (b"ic10", 1024),
    ]:
        img = cairosvg.svg2png(
            url=str(ROOT / "deploy/attention.svg"),
            output_width=size,
            output_height=size,
        )
        data += name + struct.pack(">I", len(img) + 8) + img
    return b"icns" + struct.pack(">I", len(data) + 8) + data


def arm(binary):
    assert struct.unpack_from("<II", binary) == (0xFEEDFACF, 0x0100000C)
    offset = 32
    tags = []
    for _ in range(struct.unpack_from("<I", binary, 16)[0]):
        cmd, len_cmd = struct.unpack_from("<II", binary, offset)
        tags.append(cmd)
        offset += len_cmd
    assert 29 in tags, "Missing Mach-O code signature"


def build(output, runtime, notices, exe):
    output = output.resolve()
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        contents = folder / APP / "Contents"
        resources = contents / "Resources"
        studio = resources / "studio"
        (contents / "MacOS").mkdir(parents=True)
        (resources / "runtime/bin").mkdir(parents=True)
        shutil.copy2(exe, contents / "MacOS/Attention")
        (contents / "MacOS/Attention").chmod(0o755)
        shutil.copy2(runtime / "bin/python3.12", resources / "runtime/bin/python3.12")
        (resources / "runtime/bin/python3.12").chmod(0o755)
        shutil.copytree(
            runtime / "lib/python3.12",
            resources / "runtime/lib/python3.12",
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "site-packages",
                "ensurepip",
                "idlelib",
                "tkinter",
                "turtledemo",
                "lib-dynload",
                "config-*",
            ),
        )
        dyn = resources / "runtime/lib/python3.12/lib-dynload"
        dyn.mkdir(exist_ok=True)
        (dyn / "README.txt").write_text(
            "These Python modules are statically linked. Optional native modules are not supplied."
        )
        shutil.copytree(notices, resources / "Licenses")
        (resources / "Attention.icns").write_bytes(icon())
        version = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
        plist = {
            "CFBundleName": "ATTENTION",
            "CFBundleDisplayName": "ATTENTION God’s Eye",
            "CFBundleIdentifier": "local.attention.godseye",
            "CFBundleExecutable": "Attention",
            "CFBundlePackageType": "APPL",
            "CFBundleIconFile": "Attention.icns",
            "CFBundleVersion": "1",
            "CFBundleShortVersionString": "0.1.0",
            "CFBundleInfoDictionaryVersion": "6.0",
            "LSMinimumSystemVersion": "12.0",
            "LSArchitecturePriority": ["arm64"],
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        }
        (contents / "Info.plist").write_bytes(plistlib.dumps(plist))
        files = (
            subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
            .decode()
            .strip("\0")
            .split("\0")
        )
        for path in files:
            if not (
                path.split("/")[0] in ("docs", "evidence", "web", "tests", "media")
                or path.endswith(".py")
                and "/" not in path
                or path == "README.md"
            ):
                continue
            if path.endswith((".key", ".log", ".tmp", ".sqlite")):
                raise ValueError("Unexpected material")
            target = studio / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / path, target)
        (resources / "REVISION").write_text(version + "\n")
        shutil.copy2(ROOT / "deploy/Read Me First.txt", folder / "Read Me First.txt")
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(folder))
    verify(output)


def verify(output):
    with zipfile.ZipFile(output) as z:
        assert not z.testzip()
        names = z.namelist()
        base = APP + "/Contents/"
        assert len(names) == len(set(names))
        assert not any(
            p.endswith((".key", ".sqlite", ".pyc", ".tmp", ".log", ".env"))
            or "/.runtime/" in p
            or ".." in Path(p).parts
            for p in names
        )
        info = plistlib.loads(z.read(base + "Info.plist"))
        for name in [
            "MacOS/" + info["CFBundleExecutable"],
            "Resources/runtime/bin/python3.12",
        ]:
            assert z.getinfo(base + name).external_attr >> 16 & 0o111 == 0o111
            arm(z.read(base + name))
        assert z.read(base + "Resources/Attention.icns")[:4] == b"icns"
        for name in [
            "studio/desktop.py",
            "studio/render_queue.py",
            "studio/evidence/media.json",
            "studio/web/app.js",
            "runtime/lib/python3.12/encodings/__init__.py",
            "runtime/lib/python3.12/sqlite3/__init__.py",
            "Licenses/LICENSE.cpython.txt",
        ]:
            assert z.getinfo(base + "Resources/" + name).file_size
        assert len([n for n in names if n.endswith(".mp4")]) == 5
        print(
            "ZIP CRCs, plist, arm64 headers, Mach-O signature commands, modes, private-file exclusions and five videos checked.",
            len(names),
            "files.",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ["output", "runtime", "notices", "exe"]:
        parser.add_argument(name, type=Path)
    build(**vars(parser.parse_args()))
