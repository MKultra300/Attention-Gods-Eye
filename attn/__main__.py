"""Command line for installers and tests. People use the app."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="attn")
    p.add_argument("--home", default=None, help="data folder (default: ATTN_HOME or ~/.attention)")
    s = p.add_subparsers(dest="cmd", required=True)
    q = s.add_parser("setup", help="create the owner and a workspace; the passphrase is read from ATTN_PASSPHRASE or typed")
    q.add_argument("--workspace", default="My desk")
    q.add_argument("--tz", default="UTC")
    q.add_argument("--name", default="Owner")
    q.add_argument("--login", default="owner")
    w = s.add_parser("work", help="run a worker")
    w.add_argument("--lane", default="all")
    v = s.add_parser("serve", help="run the app's own server; the gateway in front of it is what people open")
    v.add_argument("--port", type=int, default=8729)
    v.add_argument("--public", type=int, default=8728, help="the gateway's port, the only other address this server answers to")
    s.add_parser("status", help="schedule and queue as JSON")
    r = s.add_parser("restore", help="bring a backup back into an empty data folder; it starts read-only")
    r.add_argument("--from", dest="folder", required=True)
    r.add_argument("--stdin", action="store_true", help="read the passphrase from the standard input")
    d = s.add_parser("adopt", help="go back to the copy of the data from before an update; used by the recovery page")
    d.add_argument("--file", required=True)
    d.add_argument("--at", type=int, required=True)
    b = s.add_parser("backup", help="choose the backup folder and make the first copy")
    b.add_argument("--folder", required=True)
    a = p.parse_args(argv)
    from getpass import getpass
    phrase = lambda: sys.stdin.readline().rstrip("\n") if getattr(a, "stdin", False) else os.environ.get("ATTN_PASSPHRASE") or getpass("Passphrase: ")
    if a.cmd in ("restore", "adopt"):
        from .core import default_home
        from .kernel import backup
        from .kernel.errors import AttnError
        home = Path(a.home) if a.home else default_home()
        try:
            print(json.dumps(backup.restore(a.folder, home, phrase()) if a.cmd == "restore" else backup.adopt(home, a.file, a.at), indent=1))
        except AttnError as e:
            print(e.message, file=sys.stderr)
            return 1
        return 0
    from .core import Core, default_home
    core = Core(Path(a.home) if a.home else default_home())
    if a.cmd == "setup":
        from . import install
        ws, pid = core.auth.setup_owner(a.workspace, a.tz, a.name, a.login, phrase())
        print(json.dumps({"workspace": ws, "owner": pid, **install.workspace(core, ws)}))
        return 0
    if a.cmd == "backup":
        core.backup.protect(phrase(), a.folder, "command line")
        print(json.dumps(core.backup.make()))
        return 0
    if a.cmd == "serve":
        from .server import http
        http.serve(core, a.port, a.public)
        return 0
    if a.cmd == "work":
        from . import work
        return work.main(core, a.lane)
    out = {"jobs": core.jobs.depth(), "slots": {r["kind"]: core.slots.account(r["id"]) for r in core.store.all("SELECT * FROM schedule")}}
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
