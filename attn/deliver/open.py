"""The networks that take a post from an app: Telegram, Discord, Bluesky, Mastodon, X, and services such as Buffer, Zapier, Make or IFTTT that pass it on to others.

Each one answers two questions. `look`: is this key good, and which places does it open? Nothing is posted for that. `post`: put this there. The answer is the
address of the post, or one of three ways not to have one: refused (nothing is there), later (nothing is there yet, or asking again is harmless), unclear (it may be
there, so nobody tries again by himself). A key never stands in anything that is said."""
from __future__ import annotations

import base64
import hashlib
import hmac
import math
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

from ..kernel.errors import Invalid
from ..kernel.words import cut
from .net import Http, NoAnswer, NotSent, Reply

AT = {"telegram": "https://api.telegram.org", "discord": "https://discord.com", "bluesky": "https://bsky.social", "mastodon": "https://{server}", "x": "https://api.x.com", "buffer": "https://api.buffer.com"}
NAME = r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]"
LINK = re.compile(r"https?://\S+")
CODE = re.compile(r"[a-z]{2}")


class Refused(Exception):
    """Nothing was posted. `broken`: the key itself is no good any more, so nothing will be until somebody connects again."""

    def __init__(self, text: str, broken: bool = False) -> None:
        super().__init__(text)
        self.broken = broken


class Later(Exception):
    """Ask again after so many seconds. `maybe`: the post may be there already, and this network will not take it twice."""

    def __init__(self, text: str, seconds: float = 60, maybe: bool = False) -> None:
        super().__init__(text)
        self.seconds, self.maybe = max(5, min(6 * 3600, math.ceil(seconds))), maybe


class Unclear(Exception):
    """It may be there. Only somebody who looks can say."""


def _after(r: Reply) -> float:
    """How long a network that has had enough for now wants to be left alone."""
    b = r.json()
    for v in ((b.get("parameters") or {}).get("retry_after"), b.get("retry_after"), r.headers.get("Retry-After")):
        try:
            return float(v)
        except (TypeError, ValueError):
            pass
    until = r.headers.get("ratelimit-reset") or r.headers.get("X-RateLimit-Reset") or r.headers.get("x-rate-limit-reset") or ""
    try:
        return (float(until) if until.isdigit() else datetime.fromisoformat(until).timestamp()) - time.time()
    except (TypeError, ValueError):
        return 300


def _long(s: float) -> str:
    return f"{round(s / 86_400)} days" if s > 36 * 3600 else f"{round(s / 3600)} hours"


class Network:
    name = what = ""
    steps: tuple = ()  # what a person does there before the key exists
    asks: tuple = ()  # (name, label, type, hint)
    price: tuple = ()  # what it costs, when only the person knows: (name, label, usual amount, hint)
    head: dict = {}

    def call(self, h: Http, way: str, at: str, body=None, head=None, again: bool = False) -> Reply:
        """`again`: asking once more is harmless here."""
        try:
            r = h(way, at, {**self.head, **(head or {})}, body)
        except NotSent:
            raise Later(f"There is no connection to {self.name}.") from None
        except NoAnswer:
            raise (Later(f"{self.name} did not answer.", maybe=True) if again else Unclear(f"{self.name} took it but did not answer.")) from None
        if r.status == 429:
            if (s := _after(r)) > 6 * 3600:  # longer than any post waits
                raise Refused(f"{self.name} takes nothing more for about {_long(s)}.")
            raise Later(f"{self.name} takes no more posts for the moment.", s)
        if r.status >= 500:
            text = f"{self.name} has a fault of its own ({r.status})."
            raise Later(text, 120, maybe=True) if again else Unclear(text)
        return r


class Telegram(Network):
    name, what = "Telegram", "Your channel. A bot of yours posts there."
    steps = ("Open Telegram and write to @BotFather: /newbot. Give your bot a name. BotFather answers with a key.", "Open your channel, then Administrators, Add administrator, and choose your new bot. It needs only “Post messages”.")
    asks = (("key", "The key of your bot", "secret", "It looks like 123456789:AAE…"), ("to", "Your channel", "text", "The name in its address, for example @yourchannel."))

    def look(self, f: dict) -> dict:
        key, m = f["key"], re.fullmatch(r"(?:(?:https?://)?(?:t|telegram)\.me/)?@?([A-Za-z]\w{3,31})/?|(-\d{4,20})", f["to"])
        if not re.fullmatch(r"\d{5,20}:[\w-]{30,64}", key):
            raise Invalid("This is not the key of a bot. BotFather writes it after “Use this token to access the HTTP API”.", field="key")
        if not m:
            raise Invalid("Write the name of your channel, for example @yourchannel. If it has none yet, give it one in the settings of the channel.", field="to")
        ask = lambda what, **b: self.call(Http(AT["telegram"], 20), "POST", f"/bot{key}/{what}", b).json()
        me = ask("getMe")
        if not me.get("ok"):
            raise Invalid("Telegram does not know this key. Write /mybots to BotFather, choose your bot, press API Token and copy it again.", field="key")
        bot, chat = "@" + str(me["result"].get("username", "")), ask("getChat", chat_id=int(m[2]) if m[2] else "@" + m[1])
        missing = Invalid(f"{bot} does not see this channel. Open the channel, then Administrators, Add administrator, and choose {bot}.", field="to")
        if not chat.get("ok") or chat["result"].get("type") == "private":
            raise missing
        chat = chat["result"]
        r = (ask("getChatMember", chat_id=chat["id"], user_id=me["result"]["id"]).get("result") or {})
        if r.get("status") not in ("administrator", "creator", *(("member",) if chat.get("type") != "channel" else ())):
            raise missing
        if chat.get("type") == "channel" and not r.get("can_post_messages") and r.get("status") != "creator":
            raise Invalid(f"{bot} is there but may not post. Switch on “Post messages” for it in the list of administrators.", field="to")
        return {"external": str(chat["id"]), "label": chat.get("title") or f["to"], "secret": {"key": key, "chat": chat["id"], "name": chat.get("username") or ""}}

    def post(self, k: dict, p: dict) -> str:
        r = self.call(Http(AT["telegram"], 30), "POST", f"/bot{k['key']}/sendMessage", {"chat_id": k["chat"], "text": p["words"](True, 4096), "link_preview_options": {"url": p["url"], "prefer_large_media": True}})
        b = r.json()
        if not b.get("ok"):
            why = str(b.get("description") or f"answer {r.status}")[:200]
            raise Refused(f"Telegram says: {why}.", r.status in (401, 403, 404) or bool(re.search(r"chat not found|rights|kicked|not a member|deactivated", why)))
        return f"https://t.me/{k['name']}/{b['result']['message_id']}" if k["name"] else ""


class Discord(Network):
    name, what = "Discord", "A channel on your server."
    steps = ("In Discord open the settings of the channel (the cog wheel), then Integrations, Webhooks, New Webhook.", "Press Copy Webhook URL.")
    asks = (("address", "The address that Discord copied", "secret", "Whoever knows it can post there. It stays locked on this computer."),)
    head = {"User-Agent": "DiscordBot (https://localhost, 1.0)"}  # Discord asks for this form

    def look(self, f: dict) -> dict:
        m = re.fullmatch(r"https://(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/(\d{3,24})/([\w-]{5,120})/?", f["address"])
        if not m:
            raise Invalid("This is not the address of a webhook. It stands in the settings of the channel under Integrations, Webhooks.", field="address")
        r = self.call(Http(AT["discord"], 20), "GET", f"/api/webhooks/{m[1]}/{m[2]}")
        b = r.json()
        if r.status != 200 or not b.get("channel_id"):
            raise Invalid("Discord does not know this address. Copy it again, or make a new webhook.", field="address")
        return {"external": str(b["channel_id"]), "label": b.get("name") or "Discord", "secret": {"id": m[1], "token": m[2], "guild": str(b.get("guild_id") or ""), "channel": str(b["channel_id"])}}

    def post(self, k: dict, p: dict) -> str:
        r = self.call(Http(AT["discord"], 30), "POST", f"/api/webhooks/{k['id']}/{k['token']}?wait=true", {"content": p["words"](True, 2000), "allowed_mentions": {"parse": []}})
        if r.status not in (200, 204):
            raise Refused(f"Discord says: {str(r.json().get('message') or f'answer {r.status}')[:200]}.", r.status in (401, 403, 404))
        i = r.json().get("id")
        return f"https://discord.com/channels/{k['guild']}/{k['channel']}/{i}" if i and k["guild"] else ""


class Bluesky(Network):
    name, what = "Bluesky", "Your profile."
    steps = ("In Bluesky open Settings, Privacy and Security, App Passwords, Add App Password.", "Copy the password that Bluesky shows. You can take it back there at any time.")
    asks = (("name", "Your name on Bluesky", "text", "For example yourname.bsky.social"), ("key", "The app password", "secret", "It looks like abcd-efgh-ijkl-mnop."))

    def _in(self, name: str, key: str) -> Reply:
        return self.call(Http(AT["bluesky"], 20), "POST", "/xrpc/com.atproto.server.createSession", {"identifier": name, "password": key}, again=True)

    def look(self, f: dict) -> dict:
        n = re.sub(r"^(?:https?://bsky\.app/profile/|@)", "", f["name"].lower()).strip("/")
        n = n if "." in n else f"{n}.bsky.social"
        if not re.fullmatch(NAME, n):
            raise Invalid("Write your name as Bluesky shows it, for example yourname.bsky.social.", field="name")
        if not re.fullmatch(r"[a-z0-9]{4}(?:-[a-z0-9]{4}){3}", f["key"]):
            raise Invalid("This is not an app password. Never use your normal one here: make an app password in Bluesky under Settings, Privacy and Security.", field="key")
        r = self._in(n, f["key"])
        b = r.json()
        if r.status != 200 or not b.get("did"):
            raise Invalid("Bluesky does not know this name with this app password. Look at both, or make a new app password.", field="key")
        return {"external": b["did"], "label": "@" + (b.get("handle") or n), "secret": {"name": n, "key": f["key"], "did": b["did"], "handle": b.get("handle") or n}}

    def post(self, k: dict, p: dict) -> str:
        """The record gets a mark that is made of the share itself. The same mark with the same words changes nothing, however often it is sent."""
        try:
            r = self._in(k["name"], k["key"])
        except Later as e:
            raise Later(str(e), e.seconds) from None  # signing in posts nothing
        s = r.json()
        if r.status != 200 or not s.get("accessJwt"):
            raise Refused("Bluesky does not take the app password any more.", True)
        text = p["words"](False, 300)
        rec = {"$type": "app.bsky.feed.post", "text": text, "createdAt": datetime.fromtimestamp(p["born"] / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
               "embed": {"$type": "app.bsky.embed.external", "external": {"uri": p["url"], "title": cut(p["title"], 200) or p["url"], "description": " on ".join(x for x in (p["creator"], p["platform_name"]) if x)}}}
        links = [{"index": {"byteStart": len(text[:m.start()].encode()), "byteEnd": len(text[:m.end()].encode())}, "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m[0]}]} for m in LINK.finditer(text)]
        rec |= ({"facets": links} if links else {}) | ({"langs": [p["lang"]]} if CODE.fullmatch(p["lang"] or "") else {})
        mark = _mark(p["born"], p["key"])
        r = self.call(Http(AT["bluesky"], 30), "POST", "/xrpc/com.atproto.repo.putRecord", {"repo": k["did"], "collection": "app.bsky.feed.post", "rkey": mark, "record": rec}, {"Authorization": f"Bearer {s['accessJwt']}"}, again=True)
        if r.status != 200:
            raise Refused(f"Bluesky says: {str(r.json().get('message') or f'answer {r.status}')[:200]}.", r.status in (401, 403))
        return f"https://bsky.app/profile/{k['handle']}/post/{mark}"


def _mark(born: int, key: str) -> str:
    """A record key as Bluesky wants it: the time in millionths of a second and ten bits of chance, in 13 letters. Here it always comes out the same for the same share."""
    x = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big")
    n = (born * 1000 + x % 1000) << 10 | x >> 16 & 1023
    return "".join("234567abcdefghijklmnopqrstuvwxyz"[n >> 5 * i & 31] for i in range(12, -1, -1))


class Mastodon(Network):
    name, what = "Mastodon", "Your profile, on whatever server it is."
    steps = ("On your server open Preferences, Development, New application. Give it a name and tick only “profile” and “write:statuses”.", "Open the application again and copy “Your access token”.", "If only this app posts there, switch on “This is an automated account” in your profile. Many servers ask for that.")
    asks = (("server", "The address of your server", "text", "For example mastodon.social"), ("key", "Your access token", "secret", ""))

    def look(self, f: dict) -> dict:
        m = re.fullmatch(rf"(?:https://|@?[\w.-]+@)?({NAME})(?:/.*)?", f["server"].lower())
        if not m:
            raise Invalid("Write the address of your server, for example mastodon.social.", field="server")
        h, me = Http(AT["mastodon"].format(server=m[1]), 20), {"Authorization": f"Bearer {f['key']}"}
        if not re.fullmatch(r"[\x21-\x7e]{8,400}", f["key"]):
            raise Invalid("This is not an access token. Copy it from the page of your application.", field="key")
        r = self.call(h, "GET", "/api/v1/accounts/verify_credentials", None, me, again=True)
        b = r.json()
        if r.status == 403:
            raise Invalid("This access token may not see your profile. Tick “profile” and “write:statuses” in your application, then copy the new token.", field="key")
        if r.status != 200 or not b.get("url"):
            raise Invalid(f"{m[1]} does not know this access token. Open your application there and copy “Your access token” again.", field="key")
        s = {}
        try:
            s = self.call(h, "GET", "/api/v2/instance", None, None, again=True).json()["configuration"]["statuses"]
        except (Later, KeyError, TypeError):
            pass  # an older server does not tell. Then the usual numbers count
        num = lambda k, d: s[k] if isinstance(s.get(k), int) and s[k] > 0 else d
        return {"external": b["url"], "label": f"@{b['username']}@{m[1]}", "secret": {"server": m[1], "key": f["key"], "most": num("max_characters", 500), "link": num("characters_reserved_per_url", 23)}}

    def post(self, k: dict, p: dict) -> str:
        size = lambda t: len(LINK.sub("x" * k["link"], t))
        r = self.call(Http(AT["mastodon"].format(server=k["server"]), 30), "POST", "/api/v1/statuses", {"status": p["words"](True, k["most"], size), "visibility": "public", **({"language": p["lang"]} if CODE.fullmatch(p["lang"] or "") else {})},
                      {"Authorization": f"Bearer {k['key']}", "Idempotency-Key": p["key"]}, again=True)
        if r.status != 200:
            raise Refused(f"{k['server']} says: {str(r.json().get('error') or f'answer {r.status}')[:200]}.", r.status in (401, 403))
        u = str(r.json().get("url") or "")
        return u if urlsplit(u).scheme == "https" else ""


def signature(way: str, at: str, k: dict, more: dict, nonce: str, second: int) -> str:
    """The head of a request as X wants it signed (OAuth 1.0a with HMAC-SHA1). `more` is what stands in the address. A body in JSON is not part of it."""
    q = lambda t: quote(str(t), safe="~")
    o = {"oauth_consumer_key": k["app"], "oauth_nonce": nonce, "oauth_signature_method": "HMAC-SHA1", "oauth_timestamp": second, "oauth_token": k["me"], "oauth_version": "1.0"}
    every = "&".join(f"{a}={b}" for a, b in sorted((q(a), q(b)) for a, b in {**more, **o}.items()))
    o["oauth_signature"] = base64.b64encode(hmac.digest(f"{q(k['app2'])}&{q(k['me2'])}".encode(), f"{way}&{q(at)}&{q(every)}".encode(), "sha1")).decode()
    return "OAuth " + ", ".join(f'{q(a)}="{q(b)}"' for a, b in sorted(o.items()))


class Paid(Network):
    name, what = "X", "Your account, through X’s own door for apps. X takes money for each post."
    steps = ("Sign in to console.x.com with the account that is to post there, and buy credits. There you can also set the most that you want to spend.", "Make an app there and give it “Read and write” under User authentication settings.", "Under Keys and tokens copy the API key and its secret. Then make the access token and its secret and copy both.")
    asks = (("app", "API key", "secret", ""), ("app2", "API key secret", "secret", ""), ("me", "Access token", "secret", "It begins with a number and a dash."), ("me2", "Access token secret", "secret", ""))
    price = ("price", "What X charges for a post with a link, in dollars", "0.20", "X’s price list of 29 December 2026 says $0.20. Looking at your account now costs you a cent.")

    def _ask(self, k: dict, way: str, at: str, body=None) -> Reply:
        h = Http(AT["x"], 30)
        return self.call(h, way, at, body, {"Authorization": signature(way, h.base + at, k, {}, secrets.token_hex(16), int(time.time()))}, again=way == "GET")

    def look(self, f: dict) -> dict:
        if bad := next((n for n, *_ in self.asks if not re.fullmatch(r"[\w-]{10,200}", f[n])), ""):
            raise Invalid("This is not what X shows there. Copy it again from Keys and tokens.", field=bad)
        r = self._ask(f, "GET", "/2/users/me")
        b = r.json().get("data") or {}
        if r.status == 402:
            raise Invalid("X has no credits for you yet. Buy some at console.x.com first.", field="me")
        if r.status != 200 or not b.get("username"):
            raise Invalid("X does not know these four values together. Copy them again from Keys and tokens. The access token has to belong to the same app.", field="me")
        return {"external": str(b["id"]), "label": f"X @{b['username']}", "secret": {**f, "name": b["username"]}}

    def post(self, k: dict, p: dict) -> str:
        r = self._ask(k, "POST", "/2/tweets", {"text": p["short"]})
        b = r.json()
        if r.status in (200, 201) and (b.get("data") or {}).get("id"):
            return f"https://x.com/{k['name']}/status/{b['data']['id']}"
        why = str(b.get("detail") or b.get("title") or f"answer {r.status}").rstrip(".")[:200]
        if r.status == 402:
            raise Refused("Your credits at X are used up. Buy more at console.x.com.")
        if r.status == 403 and re.search(r"oauth1 app permissions|read.only|not configured", why, re.I):
            raise Refused("This access token may only read. Give your app “Read and write” at console.x.com, then make a new access token.", True)
        raise Refused(f"X says: {why}.", r.status == 401)


class Buffer(Network):
    name, what = "X, Facebook page, LinkedIn, Threads", "All of them with one key, through Buffer. Its free plan takes three channels."
    steps = ("Make an account at buffer.com. The free plan is enough for three channels.", "Connect your channels there: X, your Facebook page, LinkedIn, Threads.", "Open publish.buffer.com/settings/api, make a key and copy it.")
    asks = (("key", "Your key from Buffer", "secret", "One key serves every channel that you have connected there."),)
    TAKES = {"twitter": ("x", "X", 280), "facebook": ("facebook", "Facebook", 5000), "linkedin": ("linkedin", "LinkedIn", 2900), "threads": ("threads", "Threads", 500), "bluesky": ("bluesky", "Bluesky", 300), "mastodon": ("mastodon", "Mastodon", 500)}

    def _ask(self, key: str, q: str, v: dict | None = None) -> dict:
        """One question to Buffer. Whatever is asked, asking again is harmless: before a post is sent a second time, somebody looks whether it is there."""
        r = self.call(Http(AT["buffer"], 30), "POST", "/", {"query": q, "variables": v or {}}, {"Authorization": f"Bearer {key}"}, again=True)
        b = r.json()
        e = (b.get("errors") or [{}])[0]
        code = str((e.get("extensions") or {}).get("code") or "")
        if r.status in (401, 403) or code in ("UNAUTHORIZED", "UNAUTHENTICATED", "FORBIDDEN"):
            raise Refused("Buffer does not take this key any more.", True)
        if "RATE_LIMIT" in code:
            raise Later("Buffer takes no more posts for the moment.", 900)
        if r.status != 200 or not b.get("data"):
            raise Refused(f"Buffer says: {str(e.get('message') or f'answer {r.status}').rstrip('.')[:200]}.")
        return b["data"]

    def look(self, f: dict) -> list[dict]:
        if not re.fullmatch(r"[\x21-\x7e]{12,400}", f["key"]):
            raise Invalid("This is not a key from Buffer. Copy it from publish.buffer.com/settings/api.", field="key")
        out = []
        try:
            for o in self._ask(f["key"], "query { account { id organizations { id name limits { channels scheduledPosts } } } }")["account"]["organizations"]:
                free = (o.get("limits") or {}).get("channels", 3) <= 3 and ((o.get("limits") or {}).get("scheduledPosts") or 0) <= 100
                for x in self._ask(f["key"], "query($input: ChannelsInput!) { channels(input: $input) { id service type name displayName isDisconnected isLocked } }", {"input": {"organizationId": o["id"]}})["channels"]:
                    if x["service"] in self.TAKES and x.get("type") != "group" and not x.get("isDisconnected") and not x.get("isLocked"):
                        at, net, _ = self.TAKES[x["service"]]
                        who = x.get("displayName") or x["name"] if at in ("facebook", "linkedin") else "@" + x["name"].lstrip("@")
                        out.append({"external": x["id"], "label": f"{net} {who}", "platform": at, "paid": not free, "secret": {"key": f["key"], "org": o["id"], "channel": x["id"], "service": x["service"]}})
        except Refused as e:
            raise Invalid("Buffer does not know this key. Copy it again from publish.buffer.com/settings/api." if e.broken else str(e), field="key") from None
        if not out:
            raise Invalid("Buffer has no channel yet that takes a link. Connect X, a Facebook page, LinkedIn or Threads there first.", field="key")
        return out

    def _found(self, k: dict, p: dict, text: str) -> dict | None:
        """The post of an earlier try. Buffer may have shortened the link in it, so the words count as well."""
        bare = lambda t: "".join(LINK.sub("", t or "").split())[:80]
        since = datetime.fromtimestamp(p["since"] / 1000 - 600, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        d = self._ask(k["key"], "query($input: PostsInput!) { posts(first: 40, input: $input) { edges { node { id text status externalLink error { message } } } } }", {"input": {"organizationId": k["org"], "filter": {"channelIds": [k["channel"]], "createdAt": {"start": since}}}})
        return next((x["node"] for x in d["posts"]["edges"] if p["url"] in (x["node"].get("text") or "") or bare(x["node"].get("text")) == bare(text)), None)

    def post(self, k: dict, p: dict) -> str:
        at, _, most = self.TAKES[k["service"]]
        text = p["short"] if at == "x" else p["words"](True, most)
        try:
            x = self._found(k, p, text) if p["again"] else None
        except Refused as e:  # no answer to the question whether the post of the first try is there
            raise Unclear(str(e)) from None
        if x is None:
            card = {"url": p["url"], "title": cut(p["title"], 200) or p["url"], "description": " on ".join(q for q in (p["creator"], p["platform_name"]) if q)}
            more = {"linkAttachment": card, **({"type": "post"} if at == "facebook" else {})}
            i = {"channelId": k["channel"], "text": text, "mode": "shareNow", "schedulingType": "automatic", **({"metadata": {at: more}} if at in ("facebook", "linkedin", "threads", "bluesky") else {})}
            b = self._ask(k["key"], "mutation($input: CreatePostInput!) { createPost(input: $input) { __typename ... on PostActionSuccess { post { id status externalLink error { message } } } " + " ".join(f"... on {e} {{ message }}" for e in ("NotFoundError", "UnauthorizedError", "UnexpectedError", "RestProxyError", "LimitReachedError", "InvalidInputError")) + " } }", {"input": i})["createPost"]
            if b.get("__typename") in ("UnexpectedError", "RestProxyError") and not p["again"]:
                raise Later("Buffer had a fault of its own.", 60, maybe=True)  # next time somebody looks first
            if not b.get("post"):
                raise Refused(f"Buffer says: {str(b.get('message') or 'it did not take the post').rstrip('.')[:200]}.", b.get("__typename") in ("UnauthorizedError", "NotFoundError"))
            x = b["post"]
        if x["status"] == "sent":
            u = str(x.get("externalLink") or "")
            return u if urlsplit(u).scheme == "https" else ""
        if x["status"] == "error":
            raise Refused(f"Buffer could not post it: {str((x.get('error') or {}).get('message') or 'no reason given').rstrip('.')[:200]}.")
        if x["status"] in ("draft", "needs_approval"):
            raise Unclear("Buffer keeps it until somebody approves it there.")
        raise Later("Buffer has it and is sending it.", min(3600, max(60, p["age"] / 1000)), maybe=True)  # Buffer counts every question, so they come less and less often


class Service(Network):
    name, what = "Other networks", "Through Zapier, Make, IFTTT or n8n: a service that passes your posts on."
    price = ("month", "What this service costs you a month, in dollars", "0", "0 on a free plan.")
    steps = ("In Zapier, Make, IFTTT or n8n make a new flow that starts with a webhook, and copy its address.", "As the second step choose the network, for example a page on Facebook, LinkedIn or X, and put the field “text” into the post. For X take the field “short”: it fits into 280 letters.", "The service passes the post on. Whether it arrived, only the service can say.")
    asks = (("address", "The address of the webhook", "secret", "Whoever knows it can post. It stays locked on this computer."), ("name", "What is behind it?", "text", "For example: My page on Facebook"))

    def look(self, f: dict) -> dict:
        u = urlsplit(f["address"])
        here = u.hostname in ("127.0.0.1", "localhost")
        if not re.fullmatch(r"[\x21-\x7e]{12,600}", f["address"]) or u.username or u.password or not (u.scheme == "https" and re.fullmatch(NAME, u.hostname or "") or here and u.scheme in ("http", "https")):
            raise Invalid("The address has to start with https:// and lead to the service. Copy it from the first step of your flow.", field="address")
        return {"external": hashlib.sha256(f["address"].encode()).hexdigest()[:32], "label": f["name"] or u.hostname, "secret": {"address": f["address"]}}

    def post(self, k: dict, p: dict) -> str:
        u, t = urlsplit(k["address"]), p["words"](True, 2000)
        r = self.call(Http(f"{u.scheme}://{u.netloc}", 30), "POST", k["address"], {"text": t, "short": p["short"], "link": p["url"], "title": p["title"], "maker": p["creator"], "network": p["platform_name"], "language": p["lang"], "channel": p["me"], "value1": t, "value2": p["url"], "value3": p["title"]})
        if not 200 <= r.status < 300:
            raise Refused(f"The service did not take it (answer {r.status}).", r.status in (401, 403, 404, 410))
        return ""


KINDS: dict[str, Network] = {"buffer": Buffer(), "telegram": Telegram(), "discord": Discord(), "bluesky": Bluesky(), "mastodon": Mastodon(), "x": Paid(), "service": Service()}
SAFE = ("bluesky", "mastodon")  # they know our mark and take the same post only once


def look(kind: str, form: dict) -> list[dict]:
    """The places behind a key: which network, its lasting name, what to call it, and what to lock away. Mostly it is one. Nothing is posted."""
    n = KINDS[kind]
    f = {k: str(form.get(k) or "").strip() for k, *_ in n.asks}
    for k, label, *_ in n.asks:
        if not f[k] and not (kind == "service" and k == "name"):
            raise Invalid(f"{label} is missing.", field=k)
    try:
        r = n.look(f)
    except (Later, Unclear):
        raise Invalid(f"{n.name} does not answer at the moment. Try again in a few minutes.", "no_answer") from None
    except Refused as e:
        raise Invalid(str(e), "no_answer") from None
    return [{"platform": kind, "paid": False, **x, "label": cut(" ".join(str(x["label"]).split()), 60)} for x in (r if isinstance(r, list) else [r])]


def post(kind: str, secret: dict, p: dict) -> str:
    """One post. `p` holds url, title, creator, platform_name, lang, me, when the share was born, its key, words(link, most, size) for the text, and `short`, which fits everywhere.
    `again` says that an earlier try, `since` then and `age` long ago, may have arrived."""
    return KINDS[kind].post(secret, p)


__all__ = ["AT", "KINDS", "SAFE", "Later", "Refused", "Unclear", "look", "post", "signature"]
