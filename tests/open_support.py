"""The open networks on this computer: Telegram, Discord, Bluesky, Mastodon, X, Buffer and a service that passes posts on. They keep what they were given, check
keys and signatures, and fail on demand: before they have the post, after they have it, or for good."""
from __future__ import annotations

import base64
import hmac
import http.server
import json
import re
import socket
import threading
from datetime import datetime, timezone
from unittest import mock
from urllib.parse import quote, unquote

BOT, HOOK = "123456789:AAE-practice_key_of_a_bot_0123456789", ("4711", "a-practice-webhook-token_0123456789")
APP, TOKEN = "abcd-efgh-ijkl-mnop", "a-practice-mastodon-token"
X = {"app": "practiceAppKey0123456789", "app2": "practiceAppSecret0123456789012345678901234567890", "me": "4711-practiceAccessToken0123456789", "me2": "practiceAccessSecret01234567890123456789"}
KEY = "practice-buffer-key_0123456789"
CHANNELS = [{"id": "ch-x", "service": "twitter", "type": "profile", "name": "daily_clips", "displayName": "@daily_clips"}, {"id": "ch-f", "service": "facebook", "type": "page", "name": "Daily Clips", "displayName": "Daily Clips"},
            {"id": "ch-i", "service": "instagram", "type": "business", "name": "daily_clips", "displayName": "daily_clips"}, {"id": "ch-g", "service": "facebook", "type": "group", "name": "Our group", "displayName": "Our group"}]


class Networks(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Answer)
        self.shut = 0
        self.posts, self.asked, self.faults, self.rights = [], [], [], {"status": "administrator", "can_post_messages": True}
        self.once: dict[str, dict] = {}  # what a network that knows its own marks would not take twice
        self.good = {BOT, HOOK[1], APP, TOKEN, X["me"], KEY}
        self.channels, self.plan, self.fate = [{**c, "isDisconnected": False, "isLocked": False} for c in CHANNELS], 3, ["sending", "sent"]  # what somebody has at Buffer, how many channels the plan takes, and what becomes of a post there
        self.shut_for = 0  # so many seconds nobody answers any more, because too much was asked already
        self.held: list[dict] = []  # what Buffer has taken, with what became of it so far
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def of(self, kind: str) -> list[dict]:
        return [p for k, p in self.posts if k == kind]

    def close(self) -> None:
        self.shutdown()
        self.server_close()


class Answer(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a) -> None:
        pass

    def say(self, code: int, body: dict | None = None, **head) -> None:
        b = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(b)), **{k.replace("_", "-"): str(v) for k, v in head.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def cut(self) -> None:
        """The line breaks before the answer is there."""
        self.close_connection = True
        self.connection.shutdown(socket.SHUT_RDWR)

    def take(self, kind: str, post: dict, answer, mark: str = "") -> None:
        """A post arrives. A fault is (when, what): "before" it counts or "after" it, and either "cut" or an answer (code, body, headers)."""
        s = self.server
        when, what = s.faults.pop(0) if s.faults else ("", None)
        if when == "before":
            return self.cut() if what == "cut" else self.say(what[0], what[1], **(what[2] if len(what) > 2 else {}))
        old = s.once.get(mark) if mark else None
        if old is None:
            s.posts.append((kind, {**post, "_head": {k.lower(): v for k, v in self.headers.items()}}))
            old = answer(len(s.posts))
            if mark:
                s.once[mark] = old
        if when == "after":
            return self.cut() if what == "cut" else self.say(what[0], what[1])
        self.say(200, old) if old is not None else self.say(204)

    def body(self) -> dict:
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def signed(self, way: str, at: str) -> str:
        """Checks a signature the way X describes it, and says whose it is."""
        o = {unquote(k): unquote(v) for k, v in re.findall(r'([\w%.~-]+)="([^"]*)"', self.headers.get("Authorization") or "")}
        got, q = o.pop("oauth_signature", ""), lambda t: quote(t, safe="")
        base = f"{way}&{q(self.server.base + at)}&{q('&'.join(f'{q(k)}={q(o[k])}' for k in sorted(o)))}"
        want = base64.b64encode(hmac.digest(f"{q(X['app2'])}&{q(X['me2'])}".encode(), base.encode(), "sha1")).decode()
        return o.get("oauth_token", "") if got == want and o.get("oauth_consumer_key") == X["app"] and o.get("oauth_signature_method") == "HMAC-SHA1" else ""

    def buffer(self, b: dict) -> None:
        """Every question goes to one address. A post is taken at once and is out a little later."""
        s, i = self.server, (b.get("variables") or {}).get("input") or {}
        say = lambda **d: self.say(200, {"data": d})
        if "createPost(" in b["query"]:
            def made(n: int) -> dict:
                p = {"id": f"p{n}", "text": i["text"], "channel": i["channelId"], "createdAt": datetime.now(timezone.utc).isoformat(), "fate": list(s.fate)}
                s.held.append(p)
                return {"data": {"createPost": {"__typename": "PostActionSuccess", "post": self.fared(p)}}}
            return self.take("buffer", i, made)
        if "posts(" in b["query"]:
            f = i["filter"]
            return say(posts={"edges": [{"node": self.fared(p)} for p in reversed(s.held) if p["channel"] in f["channelIds"]]})
        if "channels(" in b["query"]:
            return say(channels=s.channels if i["organizationId"] == "org" else [])
        return say(account={"id": "me", "organizations": [{"id": "org", "name": "Mine", "limits": {"channels": s.plan}}]})

    def fared(self, p: dict) -> dict:
        state = p["fate"].pop(0) if len(p["fate"]) > 1 else p["fate"][0]
        return {"id": p["id"], "text": p["text"], "status": state, "error": {"message": "The channel has to be connected again."} if state == "error" else None, "externalLink": f"https://x.com/daily_clips/status/{p['id'][1:]}" if state == "sent" else None}

    def handle_one(self, way: str) -> None:
        s, at, b, auth = self.server, self.path, self.body() if way == "POST" else {}, (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        s.asked.append(f"{way} {at}")
        if s.shut_for:
            return self.say(429, {}, Retry_After=s.shut_for)
        if at == "/" and way == "POST":
            return self.buffer(b) if auth in s.good else self.say(401, {"errors": [{"message": "Not authorized", "extensions": {"code": "UNAUTHORIZED"}}]})
        if at.startswith("/2/"):
            if self.signed(way, at) not in s.good:
                return self.say(401, {"title": "Unauthorized", "type": "about:blank", "status": 401, "detail": "Unauthorized"})
            if at == "/2/users/me":
                return self.say(200, {"data": {"id": "4711", "name": "Daily Clips", "username": "daily_clips"}})
            return self.take("x", b, lambda n: {"data": {"id": str(1000 + n), "text": b["text"]}})
        if at.startswith("/bot"):
            key, what = at[4:].split("/", 1)
            bad = lambda code, text, **p: self.say(code, {"ok": False, "error_code": code, "description": text, **({"parameters": p} if p else {})})
            if key not in s.good:
                return bad(401, "Unauthorized")
            if what == "getMe":
                return self.say(200, {"ok": True, "result": {"id": 77, "is_bot": True, "username": "my_clips_bot"}})
            if b.get("chat_id") not in ("@world_clips", "-1001", -1001):
                return bad(400, "Bad Request: chat not found")
            if what == "getChat":
                return self.say(200, {"ok": True, "result": {"id": -1001, "type": "channel", "title": "World Clips", "username": "world_clips"}})
            if what == "getChatMember":
                return self.say(200, {"ok": True, "result": {"user": {"id": 77}, **s.rights}})
            if what == "sendMessage":
                return self.take("telegram", b, lambda n: {"ok": True, "result": {"message_id": n, "chat": {"id": -1001}}})
        if at.startswith(f"/api/webhooks/{HOOK[0]}/"):
            token = at.split("/")[4].split("?")[0]
            if token not in s.good:
                return self.say(404, {"message": "Unknown Webhook", "code": 10015})
            if way == "GET":
                return self.say(200, {"id": HOOK[0], "name": "Clips", "channel_id": "55", "guild_id": "66", "token": token})
            return self.take("discord", b, lambda n: {"id": str(900 + n), "channel_id": "55"} if "wait=true" in at else None)
        if at == "/xrpc/com.atproto.server.createSession":
            if s.shut:  # the door has a fault, not the post
                return self.say(s.shut, {})
            if b.get("password") not in s.good:
                return self.say(401, {"error": "AuthenticationRequired", "message": "Invalid identifier or password"})
            return self.say(200, {"did": "did:plc:me", "handle": "me.bsky.social", "accessJwt": "short-lived", "refreshJwt": "r"})
        if at == "/xrpc/com.atproto.repo.putRecord" and auth == "short-lived":
            uri = f"at://{b['repo']}/{b['collection']}/{b['rkey']}"
            return self.take("bluesky", b, lambda n: {"uri": uri, "cid": "x"}, uri + json.dumps(b["record"], sort_keys=True))
        if at == "/api/v2/instance":
            return self.say(200, {"configuration": {"statuses": {"max_characters": 500, "characters_reserved_per_url": 23}}})
        if at.startswith("/api/v1/"):
            if auth not in s.good:
                return self.say(401, {"error": "The access token is invalid"})
            if at.endswith("verify_credentials"):
                return self.say(200, {"id": "9", "username": "me", "acct": "me", "url": "https://social.example/@me"})
            return self.take("mastodon", b, lambda n: {"id": str(n), "url": f"https://social.example/@me/{n}"}, self.headers.get("Idempotency-Key") or "")
        if at.startswith("/hook/"):
            return self.take("service", b, lambda n: {"status": "success"})
        self.say(404, {"error": "nothing here"})

    def do_GET(self) -> None:
        self.handle_one("GET")

    def do_POST(self) -> None:
        self.handle_one("POST")


def networks(case) -> Networks:
    """The app talks to these instead of the real ones for as long as the test runs."""
    from attn.deliver import open as nets
    n = Networks()
    case.addCleanup(n.close)
    p = mock.patch.dict(nets.AT, {k: n.base for k in nets.AT})
    p.start()
    case.addCleanup(p.stop)
    return n


FORMS = {"telegram": {"key": BOT, "to": "@world_clips"}, "discord": {"address": f"https://discord.com/api/webhooks/{HOOK[0]}/{HOOK[1]}"}, "bluesky": {"name": "me.bsky.social", "key": APP}, "mastodon": {"server": "social.example", "key": TOKEN}}
PRICED = {"x": X}  # each post there costs money
MANY = {"buffer": {"key": KEY}}  # one key, several places
