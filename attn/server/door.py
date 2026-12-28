"""The door. Every address the app answers is one row in a table: method, path, permission, passphrase again or not, and its handler.

A row without a permission cannot be registered, so a forgotten check stops the start-up instead of opening a hole. The checks run
in one fixed order before any handler: this computer's own name, our own page, a live session, that session's write token, the role
in that workspace. The role test is generated from the same table."""
from __future__ import annotations

import hmac
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from ..kernel.authority import ALL_PERMS, ROLES, STEP_UP
from ..kernel.backup import mode
from ..kernel.errors import Conflict, Denied, Invalid, NotFound

OPEN, SIGNED_IN = "open", "signed-in"  # the only two answers besides a permission; each use is visible in the table
RECOVERING = "This installation was brought back from a backup and is read-only until the owner finishes the recovery."
REPLACED = "Another computer took over from this one. This one only shows what it knew."


@dataclass
class Ask:
    """One request after the door let it in."""
    core: Any
    method: str
    path: str
    args: dict = field(default_factory=dict)
    query: dict = field(default_factory=dict)
    body: dict = field(default_factory=dict)
    token: str | None = None
    who: dict | None = None
    ws: str | None = None
    device: str = ""
    at: int = 0  # when the request arrived, before any waiting
    stream: Any = None  # the body of an upload: size, kind and read(), not read yet when the door decides

    @property
    def actor(self) -> str:
        return self.who["principal_id"]

    def want(self, name: str, kind: type = str, default: Any = ..., most: int = 4000):
        """A field of the body with the right type, or a plain sentence saying what is missing."""
        v = self.body.get(name, None)
        if v is None or v == "":
            if default is ...:
                raise Invalid(f"Fill in “{'password' if name == 'phrase' else name.replace('_', ' ')}”.", "missing", field=name)
            return default
        if kind is int and isinstance(v, str) and re.fullmatch(r"-?\d{1,18}", v.strip()):
            v = int(v)
        if kind is bool and isinstance(v, str):
            v = v in ("true", "on", "yes", "1")
        if kind is list and isinstance(v, str):
            v = [v]
        if not isinstance(v, kind) or (kind is int and isinstance(v, bool)):
            raise Invalid(f"“{name.replace('_', ' ')}” is not in the expected form.", "form", field=name)
        if kind is str and len(v) > most:
            raise Invalid(f"“{name.replace('_', ' ')}” is too long.", "form", field=name)
        return v


@dataclass(frozen=True)
class Row:
    method: str
    path: str
    perm: str
    step_up: bool
    handler: Callable
    rx: re.Pattern
    recovery: bool  # allowed while the installation is read-only
    name: str


class Door:
    def __init__(self, core, hosts: set[str]) -> None:
        self.core, self.hosts, self.rows = core, hosts, []
        self.replies: dict[tuple, tuple] = {}  # a double click gets the first answer, not a second action

    def add(self, method: str, path: str, perm: str, handler: Callable, *, step_up: bool | None = None, recovery: bool = False, name: str = "") -> None:
        if perm not in ALL_PERMS and perm not in (OPEN, SIGNED_IN):
            raise RuntimeError(f"{method} {path} names no known permission: {perm!r}")
        if perm in (OPEN, SIGNED_IN) and "{ws}" in path:
            raise RuntimeError(f"{path} belongs to a workspace, so it needs a permission of that workspace.")
        if perm in ALL_PERMS and "{ws}" not in path:
            raise RuntimeError(f"{path} needs the workspace in its address.")
        if any(r.method == method and r.path == path for r in self.rows):
            raise RuntimeError(f"{method} {path} is registered twice.")
        rx = re.compile("^" + re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[A-Za-z0-9_.:@~-]{1,120})", re.escape(path)) + "$")
        self.rows.append(Row(method, path, perm, STEP_UP.__contains__(perm) if step_up is None else step_up, handler, rx, recovery, name or path))

    def find(self, method: str, path: str) -> tuple[Row, dict]:
        seen = False
        for r in self.rows:
            m = r.rx.match(path)
            if m:
                seen = True
                if r.method == method:
                    return r, m.groupdict()
        raise NotFound("There is nothing at this address." if not seen else "This address does not accept that.")

    def own_name(self, host: str | None) -> None:
        if (host or "").lower() not in self.hosts:
            raise Denied("This app only answers on this computer’s own address.", "host")

    def enter(self, q: Ask, *, host: str | None, origin: str | None, site: str | None, write_token: str | None) -> Any:
        """Run every check in order, then the handler."""
        self.own_name(host)
        row, q.args = self.find(q.method, q.path)
        write = q.method != "GET"
        if write:
            if origin is None or origin.lower() not in {f"http://{h}" for h in self.hosts} or site not in (None, "same-origin"):
                raise Denied("This change did not come from the app’s own page.", "origin")
        if row.perm != OPEN:
            q.who = self.core.auth.session(q.token)
            if q.who is None:
                raise Denied("Sign in first.", "signed_out")
            if write and not hmac.compare_digest(write_token or "", q.who["csrf"]):
                raise Denied("This page is out of date. Reload it and try again.", "write_token")
            if row.perm != SIGNED_IN:
                q.ws = q.args["ws"]
                q.who = self.core.auth.require(q.token, q.ws, row.perm, row.step_up if write else False)
        if write and not row.recovery:
            m = mode(self.core.store.c)
            if m != "normal":
                raise Conflict(RECOVERING if m == "recovering" else REPLACED, m)
        once = q.body.pop("request_id", None) if write else None
        key = (q.token, row.name, once) if isinstance(once, str) and 8 <= len(once) <= 80 else None
        if key and key in self.replies:
            return self.replies[key][1]
        out = row.handler(q)
        if key:
            self.replies[key] = (q.at, out)
            if len(self.replies) > 2000:
                for k in sorted(self.replies, key=lambda k: self.replies[k][0])[:500]:
                    self.replies.pop(k, None)
        return out

    def table(self) -> list[dict]:
        return [{"method": r.method, "path": r.path, "permission": r.perm, "passphrase": r.step_up, "recovery": r.recovery, "name": r.name, "roles": sorted(k for k, v in ROLES.items() if r.perm in v) if r.perm in ALL_PERMS else ["everyone"]} for r in self.rows]
