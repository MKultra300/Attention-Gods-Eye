"""The outside of the box: starts it for one call, answers its questions, and ends it when it takes too long or talks nonsense."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..kernel.jobs import stay

CAGE = Path(__file__).with_name("cage.py")
MOST = 1 << 20
ASKS = 300
MEMORY = 768 << 20
WATCH = sys.platform == "darwin"  # macOS sets no limit to the memory of one program, so it is watched from outside
NOT = "The box is not closed on this computer, so added code does not run here"
# Python needs the names in / and to map its libraries, or it ends before it begins. Whether this really closes the box is tried in cage.py at every call.
MAC = ('(version 1)(deny default)(allow process-exec (literal {py}))(allow sysctl-read)(allow file-read-metadata)(allow file-read* (literal "/") {read})(allow file-map-executable {read})'
       '(allow file-write* (subpath {bench})(literal "/dev/null"))(deny network*)(deny process-fork)(deny signal (target others))')


class Refuse(Exception):
    """Raised by the answering side to say no. The text reaches the added code."""


@dataclass
class Result:
    ok: bool
    value: Any = None
    why: str = ""
    printed: str = ""
    ms: int = 0
    asks: int = 0
    missing: bool = False


def _never(x: str) -> None:
    raise ValueError(x)


def _profile(feature: Path, bench: Path) -> str:
    """What a Mac lets the added code do: its own files, Python's, and nothing else."""
    import sysconfig
    q = lambda p: '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
    lib = Path(os.path.realpath(sysconfig.get_path("stdlib"))).parents[1]
    see = [lib, "/usr/lib", "/System/Library", "/usr/share/zoneinfo", "/private/var/db/timezone", os.path.realpath(feature), os.path.realpath(bench)]
    read = "".join(f"(subpath {q(p)})" for p in see) + "".join(f"(literal {q(p)})" for p in (os.path.realpath(CAGE), "/dev/null", "/dev/urandom"))
    return MAC.format(py=q(os.path.realpath(sys.executable)), read=read, bench=q(os.path.realpath(bench)))


def _command(feature: Path, bench: Path, wall: float, leave: str) -> list[str]:
    cmd = [sys.executable, "-I", "-S", str(CAGE), str(feature), str(bench), str(int(wall) + 2), str(MEMORY), *([leave] if leave else [])]
    return ["/usr/bin/sandbox-exec", "-p", _profile(feature, bench), *cmd] if sys.platform == "darwin" and leave != "profile" else cmd


def weight(pid: int) -> int:
    """How much memory a program holds on a Mac, in bytes, as the Activity Monitor counts it."""
    import ctypes
    buf = (ctypes.c_uint64 * 64)()
    return buf[9] if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(pid, 0, ctypes.byref(buf)) == 0 else 0


def _watch(p, over: threading.Event, done: threading.Event) -> None:
    while not done.wait(0.05):
        if weight(p.pid) > MEMORY:
            over.set()
            return kill(p)


def call(feature: Path, do: str, data: dict, reply: Callable[[str, dict], Any], *, wall: float = 10.0, now: int | None = None, asks: int = ASKS, _leave_open: str = "") -> Result:
    """Run one function of the added code. `reply(name, args)` answers its questions or raises Refuse."""
    stay()
    t0, asked, late, over, done, r = time.monotonic(), 0, threading.Event(), threading.Event(), threading.Event(), None
    with tempfile.TemporaryDirectory(prefix="attn-cage-", ignore_cleanup_errors=True) as t:
        bench = Path(t) / "bench"
        bench.mkdir()
        with open(Path(t) / "log", "w+b") as log:
            try:
                p = subprocess.Popen(_command(Path(feature).resolve(), bench, wall, _leave_open), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=bench, env={}, start_new_session=True, close_fds=True)
            except OSError as e:
                return Result(False, why=f"{NOT} ({e.strerror or type(e).__name__}).")

            def end() -> None:
                late.set()
                kill(p)
            timer = threading.Timer(wall, end)
            timer.start()
            if WATCH:
                threading.Thread(target=_watch, args=(p, over, done), daemon=True).start()
            try:
                def say(m: dict) -> None:
                    b = json.dumps(m, ensure_ascii=False).encode() + b"\n"
                    if len(b) > MOST:
                        raise Refuse("The answer is too large. Ask for less.")
                    p.stdin.write(b)
                    p.stdin.flush()

                def hear() -> dict:
                    b = p.stdout.readline(MOST + 2)
                    if len(b) > MOST:
                        return {"fail": "It returned too much."}
                    if not b:
                        return {}
                    m = json.loads(b, parse_constant=_never)
                    if not isinstance(m, dict):
                        raise ValueError("form")
                    return m
                m = hear()
                if "closed" not in m:
                    r = Result(False, why=NOT + (f" ({', '.join(map(str, m['open']))})." if m.get("open") else "."))
                else:
                    doors = m["closed"]
                    say({"do": do, "data": data, "now": now or time.time_ns() // 1_000_000})
                    while r is None:
                        m = hear()
                        if "done" in m:
                            r = Result(True, m["done"])
                        elif "fail" in m:
                            r = Result(False, why=str(m["fail"])[:500], missing=m.get("missing") is True)
                        elif not m:
                            r = Result(do == "check", doors if do == "check" else None, "" if do == "check" else "It ended without an answer.")
                        elif isinstance(m.get("ask"), str) and isinstance(m.get("args"), dict):
                            asked += 1
                            if asked > asks:
                                r = Result(False, why=f"It asked the app more than {asks} questions in one go.")
                                break
                            try:
                                say({"answer": reply(m["ask"], m["args"])})
                            except Refuse as e:
                                say({"refuse": str(e)})
                        else:
                            raise ValueError("form")
            except (ValueError, RecursionError):
                r = Result(False, why="It did not answer in the agreed form.")
            except (BrokenPipeError, ConnectionResetError):
                r = Result(False, why="It ended without an answer.")
            finally:
                timer.cancel()
                done.set()
                kill(p)
                p.wait(10)
                p.stdout.close()
                try:
                    p.stdin.close()
                except OSError:
                    pass
            if late.is_set() and not r.ok:
                r = Result(False, why="It took too long and was ended.")
            if over.is_set() and not r.ok:
                r = Result(False, why="It used too much memory.")
            log.seek(0)
            r.printed = log.read(12_000).decode("utf-8", "replace")
    r.ms, r.asks = round((time.monotonic() - t0) * 1000), asked
    return r


def kill(p) -> None:
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


_tight: dict | None = None


def tight(again: bool = False) -> dict:
    """Can added code be locked in on this computer? Asked once per start, by trying."""
    global _tight
    if _tight is None or again:
        with tempfile.TemporaryDirectory(prefix="attn-cage-") as t:
            r = call(Path(t), "check", {}, lambda n, a: None)
        _tight = {"ok": r.ok, "checks": r.value or [], "why": r.why, "ms": r.ms, "said": r.printed[-600:]}
    return _tight
