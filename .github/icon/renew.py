"""renew.py <folder with app/> <old|new>: four copies of the app, each renewed in another way. Which of them does the Dock show with the new drawing?"""
import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from gateway import install  # noqa: E402


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True)
    print(str(a[0]).rsplit("/", 1)[-1], "answered", r.returncode, (r.stdout + r.stderr)[:300])
    return r.returncode, r.stdout


there, new = Path(sys.argv[1]), sys.argv[2] == "new"
for way in "ABCD":  # A: as it is today; B: the drawing gets a new file name; C: the whole app is put there afresh; D: both
    m = install.Mac(install.Place(there, there / "home", Path.home()), run)
    m.bundle, m.id = Path.home() / f"Applications/Eye {way}.app", f"local.eye.{way.lower()}"
    files, r = m.files(), m.bundle / "Contents/Resources"
    files.pop(m.agent)
    if new and way in "BD":
        info, b = m.bundle / "Contents/Info.plist", files.pop(r / "icon.icns")
        name = "icon-" + hashlib.sha256(b[0]).hexdigest()[:8]
        files[r / f"{name}.icns"] = b
        files[info] = (plistlib.dumps({**plistlib.loads(files[info][0]), "CFBundleIconFile": name}), 0o644)
        (r / "icon.icns").unlink()
    if new and way in "CD":
        shutil.rmtree(m.bundle)
    m.files = lambda files=files: files
    m.put()
    print(way, os.stat(m.bundle).st_ino, sorted(x.name for x in r.iterdir()))
