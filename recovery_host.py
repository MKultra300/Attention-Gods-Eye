"""Standalone emergency viewer. Uses Python 3.11+ and no studio imports."""

import argparse
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

MAX_BYTES = 8 * 1024 * 1024
LIFETIME = 15 * 60


def read_file(path, limit):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Oversize input")
    return data


def inspect_snapshot(data, space, sha256, mac_key=None):
    """Authenticate a pinned export and project only non-content fields."""
    if space not in ("studio", "lab") or not re.fullmatch("[a-f0-9]{64}", sha256):
        raise ValueError("Invalid workspace or digest")
    secret = read_file(mac_key or data / "recovery.key", 32)
    if len(secret) != 32:
        raise ValueError("Invalid MAC key")
    envelope = json.loads(read_file(data / (space + ".snapshot"), MAX_BYTES))
    payload = envelope["payload"]
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    if (
        not hmac.compare_digest(
            hmac.digest(secret, canonical, "sha256").hex(), envelope["mac"]
        )
        or not hmac.compare_digest(hashlib.sha256(canonical).hexdigest(), sha256)
        or set(envelope) != {"payload", "mac"}
        or set(payload) != {"space", "at", "history", "versions", "edits"}
        or payload["space"] != space
    ):
        raise ValueError("Snapshot verification failed")
    stamp = datetime.fromisoformat(payload["at"])
    if stamp.utcoffset() is None or stamp > datetime.now(UTC):
        raise ValueError("Uncertain snapshot time")
    if any(type(payload[n]) is not list for n in ("versions", "history", "edits")):
        raise ValueError("Invalid snapshot collections")
    if not payload["versions"]:
        raise ValueError("No workflow record")
    edits = {}
    for lang, state, _title, version in payload["edits"]:
        if (
            lang not in ("en", "ko", "vi", "ja", "hi")
            or lang in edits
            or state not in ("Held", "Review", "Recheck", "Recalled")
            or type(version) is not int
            or version < 1
        ):
            raise ValueError("Unrecognized edition")
        edits[lang] = {"snapshot_status": state, "revision": version}
    return {
        "workspace": space,
        "at": stamp.isoformat(),
        "sha256": sha256,
        "workflow_versions": len(payload["versions"]),
        "editorial_events": len(payload["history"]),
        "edited_editions": edits,
        "publishing": "HOLD",
        "spending": "HOLD",
        "authority": "unknown",
        "receipts": "unreconciled",
    }


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ATTENTION emergency recovery</title>
<style>body{font:17px/1.5 system-ui;margin:3em auto;max-width:42em;background:#0d1525;color:white;padding:1em}
input,button{font:inherit;padding:.6em;max-width:90%;margin:.25em}pre{white-space:pre-wrap;overflow-wrap:anywhere}
strong{color:#ffc176}</style><main><h1>Emergency recovery</h1>
<p><strong>HOLD · Read only</strong> · The studio is disconnected. Stop and external actions are unconfirmed.</p>
<p>Check revocations, charges and provider receipts before restoring any service. Nothing can dispatch here.</p>"""
LOGIN = """<form action="/inspect" method="post" autocomplete="off">
<label>Temporary recovery access key <input type="password" name="access" required maxlength="43"></label>
<button>Verify snapshot</button></form>"""
ERRORS = (
    ValueError,
    FileNotFoundError,
    OSError,
    TypeError,
    KeyError,
    RecursionError,
    OverflowError,
)


@contextmanager
def emergency(data, space, sha256, port=3000, mac_key=None):
    """A new process lifetime gets a new restricted credential. No session state."""
    inspect_snapshot(data, space, sha256, mac_key)
    expires = time.monotonic() + LIFETIME
    token = secrets.token_urlsafe(32).encode()

    class Viewer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def send_page(self, status, content):
            body = (PAGE + content + "</main></html>").encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get_all("Host") != [address] or self.path not in (
                "/",
                "/recover",
            ):
                return self.send_page(404, "Unknown path.")
            self.send_page(200, LOGIN)

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if (
                    self.headers.get_all("Host") != [address]
                    or self.path != "/inspect"
                    or self.headers.get_all("Origin") != ["http://" + address]
                    or self.headers.get_content_type()
                    != "application/x-www-form-urlencoded"
                    or self.headers.get("Transfer-Encoding")
                    or not 1 <= n <= 128
                ):
                    return self.send_page(403, "Access denied.")
                fields = parse_qs(
                    self.rfile.read(n), strict_parsing=True, max_num_fields=1
                )
                if time.monotonic() >= expires or not hmac.compare_digest(
                    fields.get(b"access", [b""])[0], token
                ):
                    return self.send_page(403, "Invalid or expired access.")
                record = inspect_snapshot(data, space, sha256, mac_key)
            except ERRORS:
                return self.send_page(
                    409, "Cannot verify this snapshot. Keep isolated."
                )
            self.send_page(
                200,
                "<h2>Verified historical index</h2><p>All permissions remain unverified. "
                "Content and credentials are withheld.</p><pre>"
                + html.escape(json.dumps(record, indent=2))
                + "</pre>",
            )

    with ThreadingHTTPServer(("127.0.0.1", port), Viewer) as server:
        address = "127.0.0.1:" + str(server.server_port)
        with tempfile.TemporaryDirectory(prefix="attention-rescue-") as root:
            key = Path(root) / "viewer.key"
            with os.fdopen(
                os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as output:
                output.write(token)
            yield server, key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(".runtime"))
    parser.add_argument("--space", choices=["studio", "lab"], default="studio")
    parser.add_argument(
        "--sha256", required=True, help="Independently saved snapshot receipt"
    )
    parser.add_argument(
        "--mac-key", type=Path, help="Separately protected recovery.key"
    )
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    try:
        with emergency(args.data, args.space, args.sha256, args.port, args.mac_key) as (
            server,
            key,
        ):
            print(
                f"Read-only emergency viewer on loopback port {server.server_port}. "
                f"Enter the private 15-minute key from {key}. Press Ctrl+C to exit.",
                flush=True,
            )
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except ERRORS:
        parser.exit(
            1,
            "Recovery unavailable. Check port, workspace, snapshot, key and receipt. Keep isolated.\n",
        )


if __name__ == "__main__":
    main()
