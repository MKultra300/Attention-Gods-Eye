"""Trusted desktop entry point. The local OS account controls the operator role."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import fcntl
import os
import subprocess
import threading
import time
import json
from control import Desk, source_digest
from server import host, supervise, run_audits, run_renders


def serve(base):
    with (base / "service.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        desk = Desk(base)
        http = host(desk, 0)
        done = threading.Event()
        for task, arg in [(supervise, base), (run_audits, desk), (run_renders, desk)]:
            threading.Thread(target=task, args=(arg, done), daemon=True).start()
        status = base / "desktop.json"
        tmp = status.with_suffix(".pending")
        tmp.write_text(
            json.dumps({"port": http.server_port, "revision": source_digest()})
        )
        tmp.replace(status)
        try:
            http.serve_forever()
        finally:
            done.set()
            http.server_close()
            status.unlink(missing_ok=True)


def current(base):
    with (base / "service.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                status = json.loads((base / "desktop.json").read_text())
            except (FileNotFoundError, ValueError):
                return None
            if status["revision"] != source_digest():
                raise RuntimeError("Version conflict")
            return status["port"]
        (base / "desktop.json").unlink(missing_ok=True)
        return None


def open_studio(base, opener):
    base.mkdir(exist_ok=True, mode=0o700, parents=True)
    if base.is_symlink() or base.stat().st_uid != os.getuid():
        raise PermissionError("Private folder required")
    base.chmod(0o700)
    with (base / "start.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        port = current(base)
        if not port:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(ROOT / "desktop.py"),
                    "--serve",
                    str(base),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                cwd=ROOT,
                close_fds=True,
            )
            for _ in range(100):
                time.sleep(0.08)
                port = current(base)
                if port:
                    break
                if proc.poll() is not None:
                    break
        if not port:
            raise RuntimeError("Local service unavailable")
        desk = Desk(base)
        # The handoff expires in 60s, is single-use and never enters process arguments or HTTP logs.
        ticket = desk.launch_ticket((base / "studio-operator.key").read_text())
        opener(f"http://127.0.0.1:{port}/#open={ticket}")
        return port


def mac_open(url):
    # The URL consists solely of loopback, numeric port and a URL-safe random value.
    import re

    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/#open=[a-zA-Z0-9_-]{43}", url):
        raise ValueError("Unexpected desktop handoff")
    subprocess.run(
        ["/usr/bin/osascript", "-"],
        input=f'open location "{url}"\n',
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=20,
    )


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        serve(Path(sys.argv[2]))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "ATTENTION Gods Eye"
        try:
            open_studio(base, mac_open)
        except Exception:
            subprocess.run(
                [
                    "/usr/bin/osascript",
                    "-e",
                    'display alert "ATTENTION could not open" message "Keep the app on your Desktop. If the app changed, restart your Mac and reopen it. Your studio records remain in Library → Application Support → ATTENTION Gods Eye."',
                ]
            )
    else:
        raise SystemExit("Use server.py on this platform.")
