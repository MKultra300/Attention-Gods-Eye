"""put.py <folder with app/>: the installer's own way to write the app into this Mac's folder of apps and to tell the Mac about it."""
import platform
import plistlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from gateway import install  # noqa: E402


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True)
    print(str(a[0]).rsplit("/", 1)[-1], "answered", r.returncode, (r.stdout + r.stderr)[:300])
    if r.returncode:
        raise SystemExit("the Mac refused it")
    return r.returncode, r.stdout


there = Path(sys.argv[1])
m = install.Mac(install.Place(there, there / "home", Path.home()), run)
if platform.machine() == "x86_64":  # the app itself wants an Apple chip; without these lines an Intel Mac shows its icon as any other
    files, info = m.files(), m.bundle / "Contents/Info.plist"
    few = {k: v for k, v in plistlib.loads(files[info][0]).items() if k not in ("LSArchitecturePriority", "LSRequiresNativeExecution")}
    m.files = lambda: {**files, info: (plistlib.dumps(few), 0o644)}
m.put()
print(m.bundle)
