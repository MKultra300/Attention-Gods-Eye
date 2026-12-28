"""Guide a person through giving permission at the platform and check what came back. The platform's answer decides which account this is."""
from __future__ import annotations

import json
import secrets

from ..kernel import audit
from ..kernel.files import digest
from ..kernel.clock import MINUTE
from ..kernel.db import bump
from ..kernel.errors import Conflict, Denied, Invalid
from . import accounts
from .youtube import YouTube

WAIT = 15 * MINUTE


def begin(core, ws: str, account_id: str, client_id: str, client_secret: str, redirect: str, actor: str) -> str:
    """Returns the address of the platform's own permission page. The key material waits in the vault, never in the page."""
    a = accounts.get(core.store.c, ws, account_id)
    if a["adapter"] != "youtube":
        raise Invalid("This destination needs no permission.")
    if a["environment"] == "live" and (not client_id.strip().endswith(".apps.googleusercontent.com") or not client_secret.strip()):
        raise Invalid("Paste the client ID and secret of your own Google project. The guide shows where to find them.")
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    core.vault.put_secret(ws, f"connect:{account_id}", json.dumps({"state": digest(state), "verifier": verifier, "until": core.clock.now() + WAIT, "redirect": redirect, "by": actor,
                                                                    "client": {"client_id": client_id.strip(), "client_secret": client_secret.strip()}}))
    with core.store.tx() as c:
        audit.append(c, core.clock.now(), ws, actor, "account.connect_started", account_id, {"environment": a["environment"]})
    return YouTube.consent_url(a["endpoint"], a["environment"] == "test", client_id.strip(), redirect, f"{account_id}.{state}", verifier)


def finish(core, state: str, code: str | None, error: str | None = None) -> dict:
    """The browser came back. Nothing is connected unless the answer belongs to a request we made in the last 15 minutes."""
    account_id, _, token = (state or "").partition(".")
    r = core.store.one("SELECT workspace_id FROM account WHERE id=?", account_id)
    if r is None or not token:
        raise Denied("This answer does not belong to a connection started here.", "bad_state")
    ws, name = r["workspace_id"], f"connect:{account_id}"
    if not core.vault.has_secret(ws, name):
        raise Denied("This connection was already finished or never started.", "bad_state")
    p = json.loads(core.vault.get_secret(ws, name))
    if not secrets.compare_digest(p["state"], digest(token)):
        raise Denied("This answer does not belong to a connection started here.", "bad_state")
    core.vault.delete_secret(ws, name)  # one use only, whatever happens next
    now = core.clock.now()
    if p["until"] < now:
        raise Denied("That took longer than 15 minutes. Start again.", "bad_state")
    a = accounts.get(core.store.c, ws, account_id)
    if error or not code:
        with core.store.tx() as c:
            accounts.set_status(c, now, ws, account_id, "not_connected", "Permission was not given.", p["by"])
        return {"account": account_id, "connected": False, "why": "Permission was not given at the platform. Nothing changed."}
    y, key = YouTube(core, a), f"youtube:{account_id}"
    old = core.vault.get_secret(ws, key) if core.vault.has_secret(ws, key) else None
    try:
        ch = y.finish_connect(code, p["client"], p["redirect"], p["verifier"])
        if a["external_id"] and a["external_id"] != ch["channel"]:
            raise Conflict(f"This is a different channel ({ch['title']}). Add it as a new destination instead.", "other_channel")
        taken = core.store.one("SELECT label FROM account WHERE external_id=? AND environment=? AND id<>? AND status='connected'", ch["channel"], a["environment"], account_id)
        if taken:
            raise Conflict("This channel is already connected as another destination. Two destinations for one channel would double its limits.", "same_channel")
    except (Conflict, Invalid):
        y.disconnect()
        if old:  # a wrong sign-in must not break the connection that worked
            core.vault.put_secret(ws, key, old)
        raise
    with core.store.tx() as c:
        bump(c, "account", ws, account_id, None, consent_id=None)
        accounts.set_status(c, now, ws, account_id, "connected", f"Channel: {ch['title']}", p["by"], external_id=ch["channel"])
    return {"account": account_id, "connected": True, "channel": ch["title"], "id": ch["channel"]}


def disconnect(core, ws: str, account_id: str, actor: str) -> dict:
    """Give the permission back at the platform and forget the key. Posts that are out stay out and stay listed."""
    a = accounts.get(core.store.c, ws, account_id)
    ok = YouTube(core, a).disconnect() if a["adapter"] == "youtube" else True
    with core.store.tx() as c:
        accounts.set_status(c, core.clock.now(), ws, account_id, "revoked", "Disconnected by a person." + ("" if ok else " The platform did not confirm; also remove the access in your Google account."), actor)
    return {"confirmed": ok}
