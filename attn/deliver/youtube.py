"""YouTube Data API v3 over its resumable upload protocol. The same code talks to the live service and to the test one.

Facts this relies on: a resumable session makes at most one video; a video exists only after its last byte arrived; the
session can be asked how much it has. So every upload is started once, resumed, and looked up before anything is repeated.
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

from ..kernel.errors import Denied, Invalid, NeedsDecision, Permanent, Transient
from .net import Http, NoAnswer

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl", "https://www.googleapis.com/auth/yt-analytics.readonly"]
CHUNK = 8 << 20  # a multiple of 256 KiB, as the protocol requires
WAIT = {"quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}


class YouTube:
    name = "youtube"

    def __init__(self, core, account: dict, http: Http | None = None) -> None:
        self.core, self.a = core, account
        self.test = account["environment"] == "test"
        self.http = http or Http(account["endpoint"])
        self.auth = self.http if self.test else Http("https://oauth2.googleapis.com")
        self.stats = self.http if self.test else Http("https://youtubeanalytics.googleapis.com")
        self._token = None

    # keys --------------------------------------------------------------------------------------------
    @property
    def _key(self) -> str:
        return f"youtube:{self.a['id']}"

    def token(self, fresh: bool = False) -> str:
        if self._token and not fresh:
            return self._token
        k = json.loads(self.core.vault.get_secret(self.a["workspace_id"], self._key))
        r = self.auth("POST", "/token", {"Content-Type": "application/x-www-form-urlencoded"},
                      urlencode({"grant_type": "refresh_token", "refresh_token": k["refresh_token"], "client_id": k["client_id"], "client_secret": k.get("client_secret", "")}).encode())
        if r.status == 400 and r.reason() == "invalid_grant":
            raise Denied("The account’s permission was withdrawn at YouTube. Connect it again.", "consent_revoked")
        if r.status != 200:
            raise Transient("YouTube’s sign-in service did not answer properly.", "provider:youtube")
        self._token = r.json()["access_token"]
        return self._token

    def call(self, method: str, url: str, headers: dict | None = None, body=None, timeout: float | None = None, http: Http | None = None):
        h = http or self.http
        r = h(method, url, {"Authorization": f"Bearer {self.token()}", **(headers or {})}, body, timeout)
        if r.status == 401:
            r = h(method, url, {"Authorization": f"Bearer {self.token(True)}", **(headers or {})}, body, timeout)
            if r.status == 401:
                raise Denied("YouTube no longer accepts this account’s permission. Connect it again.", "consent_revoked")
        if r.status == 403 and r.reason() in WAIT:
            raise NeedsDecision("YouTube’s quota for today is used up. This continues after midnight Pacific time.", "provider:youtube:quota")
        if r.status == 429 or r.status >= 500:
            raise Transient(f"YouTube is busy ({r.status}).", "provider:youtube")
        return r

    def _ok(self, r, what: str) -> dict:
        if r.status not in (200, 201, 204):
            raise Permanent(f"YouTube refused to {what}: {r.reason()}.", "provider:youtube:refused")
        return r.json()

    # connecting ------------------------------------------------------------------------------------------
    @staticmethod
    def consent_url(endpoint: str, test: bool, client_id: str, redirect: str, state: str, verifier: str) -> str:
        import base64
        import hashlib
        base = f"{endpoint}/o/oauth2/v2/auth" if test else "https://accounts.google.com/o/oauth2/v2/auth"
        return base + "?" + urlencode({"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
                                       "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(), "code_challenge_method": "S256"})

    def finish_connect(self, code: str, client: dict, redirect: str, verifier: str) -> dict:
        """Swap the one-time code for a key, then ask YouTube which channel it belongs to. The answer, not the form, decides."""
        r = self.auth("POST", "/token", {"Content-Type": "application/x-www-form-urlencoded"}, urlencode({"grant_type": "authorization_code", "code": code, "client_id": client["client_id"],
                      "client_secret": client.get("client_secret", ""), "redirect_uri": redirect, "code_verifier": verifier}).encode())
        d = r.json()
        if r.status != 200 or not d.get("refresh_token"):
            raise Invalid("YouTube did not confirm the connection. Start again.", "connect_failed")
        missing = [s for s in SCOPES[:2] if s not in d.get("scope", "").split()]
        if missing:
            raise Invalid("The upload permission was not ticked. Start again and allow both permissions.", "scope_missing")
        self.core.vault.put_secret(self.a["workspace_id"], self._key, json.dumps({**client, "refresh_token": d["refresh_token"]}))
        self._token = d["access_token"]
        ch = self._ok(self.call("GET", "/youtube/v3/channels?part=id,snippet,contentDetails,status&mine=true"), "show the channel").get("items", [])
        if len(ch) != 1:
            raise Invalid("This sign-in has no YouTube channel.", "no_channel")
        return {"channel": ch[0]["id"], "title": ch[0]["snippet"]["title"], "uploads": ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]}

    def disconnect(self) -> bool:
        """Revoke at the platform and forget the key here."""
        try:
            k = json.loads(self.core.vault.get_secret(self.a["workspace_id"], self._key))
            r = self.auth("POST", "/revoke", {"Content-Type": "application/x-www-form-urlencoded"}, urlencode({"token": k["refresh_token"]}).encode())
            return r.status == 200
        except (NoAnswer, Exception):
            return False
        finally:
            self.core.vault.delete_secret(self.a["workspace_id"], self._key)

    # publishing ---------------------------------------------------------------------------------------------
    @staticmethod
    def tag(op_id: str) -> str:
        return "attn-" + op_id[3:19]

    @staticmethod
    def film(digest: str) -> str:
        """The second mark: which exact edition this is, readable even by an installation that lost the operation."""
        return "attn-e" + digest[:15]

    def describe(self, op: dict, e, meta: dict) -> dict:
        """Always uploads as private and always says it: a missing value could mean public."""
        return {"snippet": {"title": meta["title"], "description": meta["description"], "tags": [*meta["tags"][:12], self.tag(op["id"]), self.film(op["digest"])], "categoryId": meta["category"], "defaultLanguage": e["lang"], "defaultAudioLanguage": e["lang"]},
                "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": bool(meta["disclosures"].get("ai_voice")), "license": "youtube", "embeddable": True}}

    def begin(self, op: dict, e, meta: dict, size: int) -> str:
        """Open an upload session. No video exists yet and none will unless the last byte is sent."""
        r = self.call("POST", "/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status&notifySubscribers=false", {"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, self.describe(op, e, meta))
        self._ok(r, "accept the upload")
        u = r.headers.get("Location")
        if not u:
            raise Transient("YouTube did not open an upload session.", "provider:youtube")
        return u

    def ask(self, session: str, size: int) -> dict:
        """How much of this upload has arrived? done | partial | gone"""
        r = self.call("PUT", session, {"Content-Range": f"bytes */{size}", "Content-Length": "0"}, b"")
        if r.status in (200, 201):
            return {"state": "done", "post": r.json()["id"]}
        if r.status == 308:
            m = re.match(r"bytes=0-(\d+)", r.headers.get("Range") or "")
            return {"state": "partial", "next": int(m[1]) + 1 if m else 0}
        if r.status in (404, 410):
            return {"state": "gone"}
        raise Permanent(f"YouTube refused the upload: {r.reason()}.", "provider:youtube:refused")

    def send(self, session: str, path: Path, start: int, size: int, before) -> dict:
        """Send the rest in pieces. `before(last)` runs ahead of each piece and may refuse; the last piece is what creates the video."""
        with open(path, "rb") as f:
            f.seek(start)
            while start < size:
                b = f.read(min(CHUNK, size - start))
                end = start + len(b)
                before(end == size)
                r = self.call("PUT", session, {"Content-Range": f"bytes {start}-{end - 1}/{size}", "Content-Type": "video/mp4"}, b, timeout=120)
                if r.status in (200, 201):
                    return {"state": "done", "post": r.json()["id"]}
                if r.status in (404, 410):
                    return {"state": "gone"}
                if r.status != 308:
                    raise Permanent(f"YouTube refused the upload: {r.reason()}.", "provider:youtube:refused")
                m = re.match(r"bytes=0-(\d+)", r.headers.get("Range") or "")
                start = int(m[1]) + 1 if m else 0
                f.seek(start)
        return {"state": "partial", "next": start}

    def find(self, op_id: str) -> dict | None:
        """Look through the channel's newest uploads for the mark this operation leaves on its video."""
        return next((v for v in self.recent() if self.tag(op_id) in v["marks"]), None)

    def recent(self) -> list[dict]:
        """The channel's newest 50 uploads, private ones included."""
        items = self._ok(self.call("GET", f"/youtube/v3/playlistItems?part=contentDetails&maxResults=50&playlistId={quote('UU' + self.a['external_id'][2:])}"), "list uploads").get("items", [])
        return [self._view(v) for v in self._list([i["contentDetails"]["videoId"] for i in items])]

    def _list(self, ids: list[str]) -> list[dict]:
        return self._ok(self.call("GET", f"/youtube/v3/videos?part=id,snippet,status,processingDetails,contentDetails,statistics&id={quote(','.join(ids))}"), "show the post").get("items", []) if ids else []

    def _view(self, v: dict) -> dict:
        s, p = v["status"], v.get("processingDetails", {}).get("processingStatus")
        state = "failed" if s["uploadStatus"] in ("failed", "rejected", "deleted") else "ready" if s["uploadStatus"] == "processed" or p == "succeeded" else "processing"
        return {"post": v["id"], "account": v["snippet"]["channelId"], "title": v["snippet"]["title"], "visibility": s["privacyStatus"], "publish_at": s.get("publishAt"), "state": state, "why": s.get("failureReason") or s.get("rejectionReason") or "",
                "synthetic": s.get("containsSyntheticMedia"), "kids": s.get("selfDeclaredMadeForKids"), "marked": any(t.startswith("attn-") for t in v["snippet"].get("tags") or []), "marks": [t for t in v["snippet"].get("tags") or [] if t.startswith("attn-")], "published_at": v["snippet"].get("publishedAt")}

    def look(self, post: str) -> dict | None:
        v = self._list([post])
        return self._view(v[0]) if v else None

    def show(self, post: str, visibility: str, meta: dict, publish_at: int | None = None) -> None:
        """Change who can see it. YouTube replaces the whole status part, so every field is sent."""
        st = {"privacyStatus": "private" if publish_at else visibility, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": bool(meta["disclosures"].get("ai_voice")), "license": "youtube", "embeddable": True}
        if publish_at:
            st["publishAt"] = datetime.fromtimestamp(publish_at / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self._ok(self.call("PUT", "/youtube/v3/videos?part=status", None, {"id": post, "status": st}), "change the visibility")

    def cover(self, post: str, path: Path) -> bool:
        r = self.call("POST", f"/upload/youtube/v3/thumbnails/set?videoId={quote(post)}", {"Content-Type": "image/jpeg"}, path.read_bytes())
        return r.status in (200, 201)

    def subtitles(self, post: str, path: Path, lang: str) -> bool:
        b, mark = path.read_bytes(), secrets.token_hex(12)
        head = json.dumps({"snippet": {"videoId": post, "language": lang, "name": "", "isDraft": False}})
        body = f"--{mark}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{head}\r\n--{mark}\r\nContent-Type: application/octet-stream\r\n\r\n".encode() + b + f"\r\n--{mark}--".encode()
        r = self.call("POST", "/upload/youtube/v3/captions?uploadType=multipart&part=snippet", {"Content-Type": f"multipart/related; boundary={mark}"}, body)
        return r.status in (200, 201)

    def remove(self, post: str) -> None:
        r = self.call("DELETE", f"/youtube/v3/videos?id={quote(post)}")
        if r.status not in (200, 204, 404):
            raise Permanent(f"YouTube refused to delete the post: {r.reason()}.", "provider:youtube:refused")

    def link(self, post: str) -> str:
        return f"{self.a['endpoint']}/watch?v={post}" if self.test else f"https://www.youtube.com/shorts/{post}"

    # measuring ----------------------------------------------------------------------------------------------
    def numbers(self, post: str, start: str, end: str) -> list[dict]:
        """Daily numbers for one post. YouTube fills them in late and corrects them, so callers store revisions."""
        q = urlencode({"ids": "channel==MINE", "startDate": start, "endDate": end, "dimensions": "day", "filters": f"video=={post}", "metrics": "views,engagedViews,averageViewPercentage,averageViewDuration,subscribersGained,subscribersLost,likes,comments,shares"})
        d = self._ok(self.call("GET", f"/v2/reports?{q}", http=self.stats), "show the numbers")
        cols = [h["name"] for h in d.get("columnHeaders", [])]
        return [dict(zip(cols, r)) for r in d.get("rows", [])]


__all__ = ["YouTube", "SCOPES", "NoAnswer"]
