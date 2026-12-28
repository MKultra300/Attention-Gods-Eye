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
# Untested here: there was no Mac to try it on. The test of the doors in cage.py decides on every machine.
MAC = ('(version 1)(deny default)(allow process-exec (literal "{py}"))(allow sysctl-read)(allow mach-lookup (global-name "com.apple.system.logger"))(allow file-read-metadata)'
       '(allow file-read* (subpath "{lib}")(subpath "/usr/lib")(subpath "/System/Library")(subpath "/Library/Frameworks/Python.framework")(subpath "/usr/share/zoneinfo")(literal "/dev/null")(literal "/dev/urandom")(literal "{cage}")(subpath "{feature}")(subpath "{bench}"))'
       '(allow file-write* (subpath "{bench}")(literal "/dev/null"))(deny network*)(deny process-fork)(deny signal (target others))')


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


def _command(feature: Path, bench: Path, wall: float, leave: str) -> list[str]:
    cmd = [sys.executable, "-I", "-S", str(CAGE), str(feature), str(bench), str(int(wall) + 2), str(MEMORY), *([leave] if leave else [])]
    if sys.platform == "darwin":
        import sysconfig
        p = MAC.format(py=os.path.realpath(sys.executable), lib=sysconfig.get_path("stdlib"), cage=CAGE, feature=os.path.realpath(feature), bench=os.path.realpath(bench))
        cmd = ["/usr/bin/sandbox-exec", "-p", p, *cmd]
    return cmd


def call(feature: Path, do: str, data: dict, reply: Callable[[str, dict], Any], *, wall: float = 10.0, now: int | None = None, asks: int = ASKS, _leave_open: str = "") -> Result:
    """Run one function of the added code. `reply(name, args)` answers its questions or raises Refuse."""
    stay()
    t0, asked, late, r = time.monotonic(), 0, threading.Event(), None
    with tempfile.TemporaryDirectory(prefix="attn-cage-", ignore_cleanup_errors=True) as t:
        bench = Path(t) / "bench"
        bench.mkdir()
        with open(Path(t) / "log", "w+b") as log:
            p = subprocess.Popen(_command(Path(feature).resolve(), bench, wall, _leave_open), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=bench, env={}, start_new_session=True, close_fds=True)

            def end() -> None:
                late.set()
                kill(p)
            timer = threading.Timer(wall, end)
            timer.start()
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
                    r = Result(False, why="The box is not closed on this computer, so added code does not run here" + (f" ({', '.join(map(str, m['open']))})." if m.get("open") else "."))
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
                kill(p)
                p.wait(10)
                p.stdout.close()
                try:
                    p.stdin.close()
                except OSError:
                    pass
            if late.is_set() and not r.ok:
                r = Result(False, why="It took too long and was ended.")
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
        _tight = {"ok": r.ok, "checks": r.value or [], "why": r.why, "ms": r.ms}
    return _tight
