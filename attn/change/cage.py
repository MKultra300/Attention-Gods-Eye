"""The inside of the box. Runs as its own program for one call: `python -I -S cage.py <feature folder> <workbench>`.

It closes the doors behind itself, tries every door once to see that it is really shut, and only then loads the added code. If one
door is open, nothing is loaded. The added code can compute, use its own small workbench, and ask the app questions over one wire.
It has no network, no files of this computer, no other programs, no environment and no signals.

Linux: no new privileges, limits, own network namespace where allowed, Landlock for files, a list of permitted system calls.
macOS: the starter wraps this program in a sandbox profile and watches its memory; the same test of the doors decides.
"""
from __future__ import annotations

import ctypes
import json
import os
import resource
import sys

MOST = 1 << 20  # bytes in one message
MB = 1 << 20

# System calls a computing Python program needs: (x86_64, aarch64). Everything else answers "not permitted".
CALLS = {"read": (0, 63), "write": (1, 64), "close": (3, 57), "fstat": (5, 80), "lseek": (8, 62), "mmap": (9, 222), "mprotect": (10, 226), "munmap": (11, 215), "brk": (12, 214), "rt_sigaction": (13, 134), "rt_sigprocmask": (14, 135),
         "rt_sigreturn": (15, 139), "pread64": (17, 67), "pwrite64": (18, 68), "readv": (19, 65), "writev": (20, 66), "sched_yield": (24, 124), "mremap": (25, 216), "madvise": (28, 233), "dup": (32, 23), "nanosleep": (35, 101), "getpid": (39, 172),
         "exit": (60, 93), "uname": (63, 160), "fcntl": (72, 25), "fsync": (74, 82), "fdatasync": (75, 83), "ftruncate": (77, 46), "getcwd": (79, 17), "umask": (95, 166), "gettimeofday": (96, 169), "getrusage": (98, 165), "sysinfo": (99, 179),
         "times": (100, 153), "getuid": (102, 174), "getgid": (104, 176), "geteuid": (107, 175), "getegid": (108, 177), "getppid": (110, 173), "sigaltstack": (131, 132), "gettid": (186, 178), "futex": (202, 98), "sched_getaffinity": (204, 123),
         "getdents64": (217, 61), "restart_syscall": (219, 128), "clock_gettime": (228, 113), "clock_getres": (229, 114), "clock_nanosleep": (230, 115), "exit_group": (231, 94), "openat": (257, 56), "mkdirat": (258, 34), "newfstatat": (262, 79),
         "unlinkat": (263, 35), "renameat": (264, 38), "readlinkat": (267, 78), "faccessat": (269, 48), "pselect6": (270, 72), "ppoll": (271, 73), "set_robust_list": (273, 99), "dup3": (292, 24), "renameat2": (316, 276), "getrandom": (318, 278),
         "statx": (332, 291), "rseq": (334, 293), "faccessat2": (439, 439),
         "open": (2, None), "stat": (4, None), "lstat": (6, None), "poll": (7, None), "access": (21, None), "select": (23, None), "dup2": (33, None), "rename": (82, None), "mkdir": (83, None), "rmdir": (84, None), "unlink": (87, None), "readlink": (89, None),
         "getrlimit": (97, None), "time": (201, None)}
ARCH = {"x86_64": (0, 0xC000003E), "aarch64": (1, 0xC00000B7)}


def limits(cpu: int, memory: int) -> None:
    for what, n in ((resource.RLIMIT_CPU, cpu), (resource.RLIMIT_AS, memory), (resource.RLIMIT_FSIZE, 4 * MB), (resource.RLIMIT_NOFILE, 40), (resource.RLIMIT_CORE, 0)):
        try:
            resource.setrlimit(what, (n, n))
        except (ValueError, OSError):  # macOS has no limit on address space: there the starter watches
            pass


def landlock(libc, read: list[str], write: list[str]) -> None:
    """Files: read the standard library and the feature, write the workbench, nothing else on this computer."""
    version = libc.syscall(444, None, 0, 1)
    if version < 1:
        raise OSError("Landlock is not available")
    every = (1 << (13 + (version >= 2) + (version >= 3))) - 1 | ((1 << 15) if version >= 5 else 0)
    attr = (ctypes.c_uint64 * 3)(every, 3 if version >= 4 else 0, 3 if version >= 6 else 0)
    fd = libc.syscall(444, ctypes.byref(attr), 24 if version >= 6 else 16 if version >= 4 else 8, 0)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "Landlock ruleset")
    look = 1 << 2 | 1 << 3
    make = look | 1 << 1 | 1 << 4 | 1 << 5 | 1 << 7 | 1 << 8 | ((1 << 14) if version >= 3 else 0)

    class Rule(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("access", ctypes.c_uint64), ("fd", ctypes.c_int32)]
    for paths, access in ((read, look), (write, make)):
        for p in paths:
            if not os.path.isdir(p):
                continue
            d = os.open(p, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
            r = libc.syscall(445, fd, 1, ctypes.byref(Rule(access, d)), 0)
            os.close(d)
            if r:
                raise OSError(ctypes.get_errno(), "Landlock rule")
    if libc.syscall(446, fd, 0):
        raise OSError(ctypes.get_errno(), "Landlock")
    os.close(fd)


def seccomp(libc) -> None:
    """System calls: the list above, from this kind of processor only. Everything else fails with "not permitted"."""
    col, arch = ARCH[os.uname().machine]
    ok = sorted(n[col] for n in CALLS.values() if n[col] is not None)
    ins = [(0x20, 0, 0, 4), (0x15, 1, 0, arch), (0x06, 0, 0, 0x80000000), (0x20, 0, 0, 0)]
    for n in ok:
        ins += [(0x15, 0, 1, n), (0x06, 0, 0, 0x7FFF0000)]
    ins.append((0x06, 0, 0, 0x00050000 | 1))

    class Ins(ctypes.Structure):
        _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8), ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]

    class Prog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_uint16), ("ins", ctypes.POINTER(Ins))]
    prog = Prog(len(ins), (Ins * len(ins))(*ins))
    if libc.prctl(22, 2, ctypes.byref(prog), 0, 0):
        raise OSError(ctypes.get_errno(), "seccomp")


def shut(feature: str, bench: str, leave: str) -> None:
    if sys.platform != "linux":
        return
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    if libc.prctl(38, 1, None, 0, 0):
        raise OSError(ctypes.get_errno(), "no new privileges")
    libc.prctl(4, 0, None, 0, 0)  # other programs of this user cannot look inside either
    libc.unshare(0x10000000 | 0x40000000 | 0x08000000 | 0x04000000)  # own user, network, message and name spaces where the system allows it; an extra wall, not the only one
    import sysconfig
    lib = sorted({sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib")})
    if leave != "landlock":
        landlock(libc, [*lib, feature, "/usr/share/zoneinfo"], [bench])
    if leave != "seccomp":
        seccomp(libc)


def closed(f) -> bool:
    """A door is closed when the system refuses. Nobody at home, or nothing there, is something else."""
    try:
        f()
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def doors(feature: str, bench: str) -> list[list]:
    """Try each door. A closed one says no."""
    import socket

    def fork() -> None:
        if os.fork() == 0:
            os._exit(0)

    def reach(family: int, at) -> None:  # Linux refuses the socket itself, macOS the way out of it
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(at)
    mac = sys.platform == "darwin"
    out = [[name, closed(f)] for name, f in (
        ("network", lambda: reach(socket.AF_INET, ("127.0.0.1", 9))),
        ("local sockets", lambda: reach(socket.AF_UNIX, "/var/run/mDNSResponder" if mac else "/run/x")),
        ("reading other files", lambda: open("/etc/passwd", "rb").close()),
        ("listing other folders", lambda: os.listdir("/Users" if mac else "/")),  # a Mac program cannot start without seeing the names in /
        ("writing beside the workbench", lambda: open(os.path.join(os.path.dirname(bench), "door"), "wb").close()),
        ("changing its own code", lambda: open(os.path.join(feature, "door"), "wb").close()),
        ("other programs", fork),
        ("signals", lambda: os.kill(os.getppid(), 0)))]
    try:
        p = os.path.join(bench, "door")
        with open(p, "w") as f:
            f.write("x")
        os.unlink(p)
        out.append(["its own workbench", True])
    except OSError:
        out.append(["its own workbench", False])
    return out


class Refused(Exception):
    """The app said no to a question."""


class Host:
    """What the added code gets to talk to. Every question goes to the app, which decides by the owner's permission."""
    Refused = Refused

    def __init__(self, say, hear, now: int) -> None:
        self._say, self._hear, self._n, self.now = say, hear, 0, now

    def ask(self, name: str, /, **args):
        self._n += 1
        self._say({"ask": name, "args": args, "n": self._n})
        r = self._hear()
        if "refuse" in r:
            raise Refused(r["refuse"])
        return r["answer"]

    # shorter names for the usual questions
    def editions(self, **f): return self.ask("editions.read", **f)
    def edition(self, id): return self.ask("edition.read", id=id)
    def stories(self, **f): return self.ask("stories.read", **f)
    def deliveries(self, **f): return self.ask("deliveries.read", **f)
    def costs(self): return self.ask("costs.read")
    def get(self, key, default=None):
        v = self.ask("store.get", key=key)
        return default if v is None else v
    def put(self, key, value): return self.ask("store.put", key=key, value=value)
    def delete(self, key): return self.ask("store.delete", key=key)
    def keys(self, prefix=""): return self.ask("store.keys", prefix=prefix)
    def later(self, data, seconds=0, name="job"): return self.ask("job.later", data=data, seconds=seconds, name=name)
    def propose(self, edition, lines, reason): return self.ask("edition.propose", edition=edition, lines=lines, reason=reason)


def reason(e: BaseException, feature: str) -> str:
    """What went wrong, with the line in the added code and without paths of this computer."""
    if isinstance(e, MemoryError):
        return "It used too much memory."
    at, t = "", e.__traceback__
    while t:
        f = t.tb_frame.f_code.co_filename
        if f.startswith(feature):
            at = f" ({os.path.relpath(f, feature)} line {t.tb_lineno})"
        t = t.tb_next
    text = str(e).replace(feature + os.sep, "").replace(feature, "")
    return f"{type(e).__name__}{': ' + text[:300] if text else ''}{at}"


def main() -> None:
    feature, bench, cpu, memory, leave = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), sys.argv[5] if len(sys.argv) > 5 else ""
    wire_in, wire_out = os.fdopen(os.dup(0), "rb"), os.dup(1)
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(2, 1)  # what the code prints goes to the log, never onto the wire
    os.close(null)

    def say(m: dict) -> None:
        b = json.dumps(m, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8", "surrogatepass") + b"\n"
        if len(b) > MOST:
            raise ValueError("That is too much for one message.")
        while b:
            b = b[os.write(wire_out, b):]

    def hear() -> dict:
        b = wire_in.readline()
        if not b:
            os._exit(4)
        return json.loads(b)
    import datetime  # noqa: F401  loaded while their libraries can still be found
    import hashlib  # noqa: F401
    import zlib  # noqa: F401
    limits(cpu, memory)
    try:
        shut(feature, bench, leave)
        seen = doors(feature, bench)
    except Exception as e:
        say({"open": [f"{type(e).__name__}: {e}"]})
        os._exit(3)
    bad = [n for n, ok in seen if not ok]
    if bad:
        say({"open": bad})
        os._exit(3)
    say({"closed": [n for n, _ in seen]})
    m = hear()
    if m.get("do") == "check":
        os._exit(0)
    sys.path[:0] = [feature]
    try:
        path = os.path.join(feature, "main.py")
        with open(path, encoding="utf-8") as f:
            code = compile(f.read(), path, "exec")
        space = {"__name__": "main", "__file__": path, "__builtins__": __builtins__}
        exec(code, space)
        do, host = m["do"], Host(say, hear, m["now"])
        fn = space.get(do)
        if not callable(fn):
            say({"fail": f"The code has no “{do}”.", "missing": True})
            os._exit(0)
        out = fn(host, **m["data"])
    except BaseException as e:
        say({"fail": reason(e, feature)})
        os._exit(0)
    try:
        say({"done": out})
    except (TypeError, ValueError, RecursionError, MemoryError) as e:
        say({"fail": "It returned too much." if "too much" in str(e) else f"It returned something the app cannot read ({type(e).__name__})."})
    os._exit(0)


if __name__ == "__main__":
    main()
