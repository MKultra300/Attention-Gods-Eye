"""On a Mac at GitHub: which sandbox profile lets Python start and still keeps every door shut? Prints what each attempt said, and what the system says it refused."""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from attn.change import box  # noqa: E402

CAGE = HERE / "attn/change/cage.py"


def note(title: str, text: str) -> None:
    text = text.strip()[-3900:]
    print(f"== {title}\n{text}\n", flush=True)
    print(f"::notice title={title}::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"), flush=True)


def sh(*a, limit=60, **k) -> str:
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=limit, **k)
        return f"{r.stdout}{r.stderr}".strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"


def attempt(name: str, profile: str, feature: Path, bench: Path, python: str = sys.executable, code: list[str] | None = None) -> None:
    cmd = ["/usr/bin/sandbox-exec", "-p", profile, python, *(code or ["-I", "-S", str(CAGE), str(feature), str(bench), "12", str(768 << 20)])]
    t = time.monotonic()
    try:
        r = subprocess.run(cmd, input=b'{"do": "check"}\n', capture_output=True, timeout=20, cwd=bench, env={}, start_new_session=True)
        note(name, f"ended with {r.returncode} after {time.monotonic() - t:.2f} s\nanswer: {r.stdout.decode(errors='replace')[:900]}\nsaid: {r.stderr.decode(errors='replace')[-1600:]}")
    except subprocess.TimeoutExpired as e:
        note(name, f"no end after 20 s\nanswer: {(e.stdout or b'')[:900]!r}\nsaid: {(e.stderr or b'')[-1600:]!r}")


def main() -> int:
    py, lib = os.path.realpath(sys.executable), sysconfig.get_path("stdlib")
    root = str(Path(lib).parents[1])
    note("Mac", "\n".join([sh("sw_vers"), sh("uname", "-a"), f"python {sys.executable} -> {py}", f"stdlib {lib}", f"root {root}", f"prefix {sys.prefix} base {sys.base_prefix}", sh("otool", "-L", py), sh("codesign", "-dv", py), sh("csrutil", "status")]))
    note("Profiles", sh("ls", "/System/Library/Sandbox/Profiles") + "\n\n" + sh("cat", "/System/Library/Sandbox/Profiles/dyld-support.sb"))
    note("bsd.sb", sh("cat", "/System/Library/Sandbox/Profiles/bsd.sb"))
    note("system.sb", sh("cat", "/System/Library/Sandbox/Profiles/system.sb"))
    with tempfile.TemporaryDirectory(prefix="attn-cage-") as t:
        t = os.path.realpath(t)
        feature, bench = Path(t) / "feature", Path(t) / "bench"
        feature.mkdir()
        bench.mkdir()
        have = dict(py=py, lib=lib, cage=CAGE, feature=feature, bench=bench)
        ours = box.MAC.format(**have)
        read = f'(subpath "{root}")(subpath "/usr/lib")(subpath "/System/Library")(subpath "/usr/share/zoneinfo")(literal "/dev/null")(literal "/dev/urandom")(literal "{CAGE}")(subpath "{feature}")(subpath "{bench}")'
        own = (f'(allow process-exec (literal "{py}"))(allow sysctl-read)(allow file-read-metadata)(allow file-read* {read})(allow file-write* (subpath "{bench}")(literal "/dev/null"))')
        shut = '(deny network*)(deny process-fork)(deny signal (target others))'
        start = time.strftime("%Y-%m-%d %H:%M:%S")
        attempt("1 as it is", ours, feature, bench)
        attempt("2 as it is, only python -c", ours, feature, bench, code=["-I", "-S", "-c", "print('started')"])
        attempt("3 with maps", f'(version 1)(deny default){own}(allow file-map-executable {read}){shut}', feature, bench)
        attempt("4 with maps and /", f'(version 1)(deny default){own}(allow file-read* (literal "/"))(allow file-map-executable {read}){shut}', feature, bench)
        attempt("5 dyld-support", f'(version 1)(deny default)(import "dyld-support.sb"){own}(allow file-map-executable {read}){shut}', feature, bench)
        attempt("6 system.sb", f'(version 1)(deny default)(import "system.sb"){own}(allow file-map-executable {read}){shut}', feature, bench)
        attempt("7 bsd.sb", f'(version 1)(deny default)(import "bsd.sb"){own}(allow file-map-executable {read}){shut}', feature, bench)
        attempt("8 everything but", f'(version 1)(allow default)(deny file-read-data (literal "/")(subpath "/Users")(subpath "/private/etc"))(deny file-write*)(allow file-read* {read})(allow file-write* (subpath "{bench}")(literal "/dev/null")){shut}', feature, bench)
        attempt("9 allow default", "(version 1)(allow default)", feature, bench)
        time.sleep(2)
        log = sh("/usr/bin/log", "show", "--start", start, "--style", "compact", "--predicate", 'eventMessage CONTAINS "deny("', limit=100)
        lines = list(dict.fromkeys(x[x.find("deny("):] for x in log.splitlines() if "python" in x.lower() or "sandbox-exec" in x))
        note("Refused by the system", "\n".join(lines) or log[-1500:])
        v = {k: x for k, x in ((k, x) for k, x in vars(box).items()) if k == "MEMORY"}
        lp = ctypes.CDLL("/usr/lib/libproc.dylib")
        p = subprocess.Popen([sys.executable, "-c", "import time\nx=[bytearray(10<<20) for _ in range(20)]\ntime.sleep(5)"])
        time.sleep(1.5)
        buf = (ctypes.c_uint8 * 512)()
        r = lp.proc_pid_rusage(p.pid, 0, ctypes.byref(buf))
        words = [int.from_bytes(bytes(buf)[i:i + 8], "little") for i in range(16, 112, 8)]
        note("Memory of a program with 200 MB", json.dumps({"answer": r, "numbers": words, **v}))
        p.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
