"""A test YouTube on this computer. It speaks the same addresses and upload protocol as the real one, keeps its own posts,
and can be told to fail in the ways networks and platforms really fail. Nothing here ever reaches the internet, and
everything it answers is labelled as a test.
"""
from __future__ import annotations

import base64
import calendar
import hashlib
import html
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from ..brand import NAME
from ..kernel.files import save_json

FAULTS = {"begin_503": "Refuse to open a session (server busy)", "begin_lost": "Open a session but lose the answer", "chunk_503": "Refuse one piece (server busy)", "chunk_drop": "Lose the connection during a piece",
          "final_lost": "Accept the last byte, create the video, lose the answer", "session_gone": "Forget the session after the video was made", "quota": "Say the daily quota is used up", "revoked": "Say the permission was withdrawn",
          "show_lost": "Change the visibility but lose the answer", "show_503": "Refuse the visibility change (server busy)", "process_fail": "Reject the video during processing", "look_503": "Refuse status questions (server busy)",
          "wrong_visibility": "Report a different visibility than requested", "duplicate_event": "Send the same event twice"}


class State:
    def __init__(self, folder: Path, title: str = "Sky, checked (test channel)", process_s: float = 0.0, now=time.time) -> None:
        self.dir, self.lock, self.process_s, self.now = Path(folder), threading.RLock(), process_s, now
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / "state.json"
        self.d = json.loads(self.file.read_text()) if self.file.exists() else {"channel": "UCtest" + secrets.token_hex(9), "title": title, "videos": {}, "sessions": {}, "refresh": {}, "access": {}, "codes": {}, "faults": {}, "log": [], "events": []}
        self.pause = threading.Event()  # tests can hold the next piece here to act in the middle of an upload
        self.pause.set()
        self.waiting = threading.Event()

    def save(self) -> None:
        save_json(self.file, self.d, 0o600)

    def fault(self, name: str) -> bool:
        with self.lock:
            n = self.d["faults"].get(name, 0)
            if n:
                self.d["faults"][name] = n - 1
                self.save()
            return bool(n)

    def note(self, what: str, **k) -> None:
        self.d["log"].append({"at": self.now(), "what": what, **k})
        self.d["log"] = self.d["log"][-500:]

    def make(self, sid: str) -> dict:
        s = self.d["sessions"][sid]
        vid = secrets.token_urlsafe(8)[:11]
        self.d["videos"][vid] = {"id": vid, "snippet": {**s["meta"]["snippet"], "channelId": self.d["channel"], "channelTitle": self.d["title"], "publishedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now()))},
                                 "status": {**{"privacyStatus": "public"}, **s["meta"]["status"], "uploadStatus": "uploaded"}, "made": self.now(), "n": len(self.d["videos"]), "size": s["size"], "sha256": hashlib.sha256((self.dir / f"{sid}.part").read_bytes()).hexdigest(), "thumb": False, "captions": [], "views": []}
        (self.dir / f"{sid}.part").rename(self.dir / f"{vid}.mp4")
        s["video"] = vid
        self.note("video", id=vid, visibility=self.d["videos"][vid]["status"]["privacyStatus"])
        self.d["events"].append({"id": secrets.token_hex(6), "video": vid, "kind": "created"})
        self.save()
        return self.d["videos"][vid]

    def view(self, v: dict) -> dict:
        st = dict(v["status"])
        if st["uploadStatus"] == "uploaded" and self.now() - v["made"] >= self.process_s:
            st["uploadStatus"] = v["status"]["uploadStatus"] = "rejected" if self.fault("process_fail") else "processed"
            if st["uploadStatus"] == "rejected":
                st["rejectionReason"] = v["status"]["rejectionReason"] = "inappropriate"
            self.save()
        at = st.get("publishAt")
        if at and st["privacyStatus"] == "private" and self.now() >= calendar.timegm(time.strptime(at[:19], "%Y-%m-%dT%H:%M:%S")):
            st["privacyStatus"] = v["status"]["privacyStatus"] = "public"
            v["status"].pop("publishAt")
            st.pop("publishAt")
            self.note("published_by_schedule", id=v["id"])
            self.save()
        return {"kind": "youtube#video", "id": v["id"], "snippet": v["snippet"], "status": st, "processingDetails": {"processingStatus": "succeeded" if st["uploadStatus"] == "processed" else "processing"},
                "statistics": {}, "contentDetails": {}, "practiceVideo": True}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    st: State

    def log_message(self, *a) -> None:
        pass

    def out(self, code: int, body=None, headers: dict | None = None, kind="application/json") -> None:
        b = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def err(self, code: int, reason: str) -> None:
        self.out(code, {"error": {"code": code, "message": reason, "errors": [{"reason": reason}]}})

    def drop(self) -> None:
        self.close_connection = True
        self.connection.shutdown(2)

    def body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def who(self) -> bool:
        t = (self.headers.get("Authorization") or "")[7:]
        ok = self.st.d["access"].get(t)
        if self.st.fault("revoked"):
            self.st.d["access"].clear()
            self.st.d["refresh"].clear()
            self.st.save()
            ok = None
        if not ok:
            self.err(401, "authError")
        return bool(ok)

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (ConnectionError, OSError, ValueError):
            self.close_connection = True

    def route(self) -> None:
        u, q = urlsplit(self.path), {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        st, m, p = self.st, self.command, u.path
        if p == "/_test/state":
            return self.out(200, {k: st.d[k] for k in ("channel", "title", "videos", "faults", "log", "events")} | {"sessions": {k: {"got": v["got"], "size": v["size"], "video": v.get("video")} for k, v in st.d["sessions"].items()}})
        if p == "/_test/fault" and m == "POST":
            b = json.loads(self.body())
            if b["name"] not in FAULTS:
                return self.err(400, "unknownFault")
            st.d["faults"][b["name"]] = int(b.get("times", 1))
            st.save()
            return self.out(200, st.d["faults"])
        if p == "/o/oauth2/v2/auth":
            return self.consent(q)
        if p == "/_test/consent" and m == "POST":
            b = {k: v[0] for k, v in parse_qs(self.body().decode()).items()}
            if b.get("answer") != "allow":
                return self.out(302, None, {"Location": b["redirect_uri"] + "?" + urlencode({"error": "access_denied", "state": b["state"]})})
            code = secrets.token_urlsafe(16)
            st.d["codes"][code] = {"redirect": b["redirect_uri"], "challenge": b["code_challenge"], "scope": b["scope"], "client": b["client_id"]}
            st.save()
            return self.out(302, None, {"Location": b["redirect_uri"] + "?" + urlencode({"code": code, "state": b["state"]})})
        if p == "/token" and m == "POST":
            return self.token({k: v[0] for k, v in parse_qs(self.body().decode()).items()})
        if p == "/revoke" and m == "POST":
            t = parse_qs(self.body().decode()).get("token", [""])[0]
            ok = st.d["refresh"].pop(t, None)
            st.d["access"].clear()
            st.save()
            return self.out(200 if ok else 400, {})
        w = re.fullmatch(r"/(watch|shorts/([\w-]+))", p)
        if w:
            return self.watch(w[2] or q.get("v", ""))
        if p.startswith("/_test/file/"):
            v = st.d["videos"].get(p.rsplit("/", 1)[1])
            return self.out(200, (st.dir / f"{v['id']}.mp4").read_bytes(), {"Accept-Ranges": "none"}, "video/mp4") if v else self.err(404, "notFound")
        if not self.who():
            self.body() if m in ("POST", "PUT") and int(self.headers.get("Content-Length") or 0) < 1 << 26 else None
            return None
        if p == "/youtube/v3/channels":
            return self.out(200, {"items": [{"id": st.d["channel"], "snippet": {"title": st.d["title"]}, "contentDetails": {"relatedPlaylists": {"uploads": "UU" + st.d["channel"][2:]}}, "status": {}}]})
        if p == "/upload/youtube/v3/videos" and m == "POST":
            return self.begin(q)
        if p.startswith("/upload/session/") and m == "PUT":
            return self.piece(p.rsplit("/", 1)[1])
        if p == "/upload/youtube/v3/thumbnails/set":
            self.body()
            v = st.d["videos"].get(q.get("videoId", ""))
            if v:
                v["thumb"] = True
                st.save()
            return self.out(200, {"items": []}) if v else self.err(404, "videoNotFound")
        if p == "/upload/youtube/v3/captions":
            b = self.body()
            h = json.loads(re.search(rb"\{.*?\}\}", b, re.S)[0])
            v = st.d["videos"].get(h["snippet"]["videoId"])
            if v:
                v["captions"].append(h["snippet"]["language"])
                st.save()
            return self.out(200, {}) if v else self.err(404, "videoNotFound")
        if p == "/youtube/v3/playlistItems":
            if st.fault("look_503"):
                return self.err(503, "backendError")
            vs = sorted(st.d["videos"].values(), key=lambda v: (-v["made"], -v["n"]))[:50]
            return self.out(200, {"items": [{"contentDetails": {"videoId": v["id"]}} for v in vs]})
        if p == "/youtube/v3/videos" and m == "GET":
            if st.fault("look_503"):
                return self.err(503, "backendError")
            vs = [st.view(st.d["videos"][i]) for i in q.get("id", "").split(",") if i in st.d["videos"]]
            if vs and st.fault("wrong_visibility"):
                vs[0]["status"]["privacyStatus"] = "public"
            return self.out(200, {"items": vs})
        if p == "/youtube/v3/videos" and m == "PUT":
            b = json.loads(self.body())
            v = st.d["videos"].get(b["id"])
            if v is None:
                return self.err(404, "videoNotFound")
            if st.fault("show_503"):
                return self.err(503, "backendError")
            with st.lock:
                keep = {k: v["status"][k] for k in ("uploadStatus", "rejectionReason") if k in v["status"]}
                v["status"] = {**{"privacyStatus": "public"}, **b["status"], **keep}  # like the real one: the whole part is replaced
                st.note("status", id=v["id"], visibility=v["status"]["privacyStatus"], publish_at=v["status"].get("publishAt"))
                st.save()
            if st.fault("show_lost"):
                return self.drop()
            return self.out(200, st.view(v))
        if p == "/youtube/v3/videos" and m == "DELETE":
            v = st.d["videos"].pop(q.get("id", ""), None)
            st.note("deleted", id=q.get("id"))
            st.save()
            return self.out(204) if v else self.err(404, "videoNotFound")
        if p == "/v2/reports":
            vid = q.get("filters", "").split("==")[-1]
            v = st.d["videos"].get(vid)
            cols = ["day", *q["metrics"].split(",")]
            rows = [[r.get(k, 0) for k in cols] for r in (v or {}).get("views", []) if q["startDate"] <= r["day"] <= q["endDate"]]
            return self.out(200, {"columnHeaders": [{"name": k} for k in cols], "rows": rows})
        return self.err(404, "notFound")

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = route

    def begin(self, q: dict) -> None:
        st, meta = self.st, json.loads(self.body())
        if q.get("uploadType") != "resumable" or not meta.get("snippet", {}).get("title"):
            return self.err(400, "invalidTitle")
        if st.fault("quota"):
            return self.err(403, "quotaExceeded")
        if st.fault("begin_503"):
            return self.err(503, "backendError")
        with st.lock:
            sid = secrets.token_urlsafe(24)
            st.d["sessions"][sid] = {"meta": meta, "size": int(self.headers["X-Upload-Content-Length"]), "got": 0}
            (st.dir / f"{sid}.part").write_bytes(b"")
            st.note("session", id=sid[:6])
            st.save()
        if st.fault("begin_lost"):
            return self.drop()
        return self.out(200, None, {"Location": f"http://{self.headers['Host']}/upload/session/{sid}"})

    def piece(self, sid: str) -> None:
        st, s = self.st, self.st.d["sessions"].get(sid)
        data = self.body()
        if s is None or (s.get("video") and st.fault("session_gone")):
            if s is not None:
                st.d["sessions"].pop(sid)
                st.save()
            return self.err(404, "sessionNotFound")
        if s.get("video"):
            return self.out(200, st.view(st.d["videos"][s["video"]]))
        m = re.fullmatch(r"bytes (?:(\d+)-(\d+)|\*)/(\d+)", self.headers.get("Content-Range") or "")
        if not m or int(m[3]) != s["size"]:
            return self.err(400, "badRange")
        have = {"Range": f"bytes=0-{s['got'] - 1}"} if s["got"] else {}
        if m[1] is None:
            return self.out(308, None, have)
        if st.fault("chunk_503"):
            return self.err(503, "backendError")
        if not st.pause.is_set():
            st.waiting.set()
            st.pause.wait(30)
        with st.lock:
            if int(m[1]) != s["got"]:
                return self.out(308, None, have)
            with open(st.dir / f"{sid}.part", "ab") as f:
                f.write(data)
            s["got"] += len(data)
            st.save()
            if st.fault("chunk_drop") and s["got"] < s["size"]:
                return self.drop()
            if s["got"] < s["size"]:
                return self.out(308, None, {"Range": f"bytes=0-{s['got'] - 1}"})
            v = st.make(sid)
        if st.fault("final_lost"):
            return self.drop()
        return self.out(200, st.view(v))

    def token(self, b: dict) -> None:
        st = self.st
        with st.lock:
            if b.get("grant_type") == "authorization_code":
                c = st.d["codes"].pop(b.get("code", ""), None)
                ch = base64.urlsafe_b64encode(hashlib.sha256(b.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
                if not c or c["redirect"] != b.get("redirect_uri") or c["challenge"] != ch or c["client"] != b.get("client_id"):
                    return self.out(400, {"error": "invalid_grant"})
                r = "rt-" + secrets.token_urlsafe(24)
                st.d["refresh"][r] = {"scope": c["scope"]}
            else:
                r = b.get("refresh_token", "")
                if r not in st.d["refresh"]:
                    return self.out(400, {"error": "invalid_grant"})
            a = "at-" + secrets.token_urlsafe(24)
            st.d["access"][a] = {"until": self.st.now() + 3600}
            st.save()
        return self.out(200, {"access_token": a, "expires_in": 3600, "token_type": "Bearer", "scope": st.d["refresh"][r]["scope"], **({"refresh_token": r} if b.get("grant_type") == "authorization_code" else {})})

    def consent(self, q: dict) -> None:
        f = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(q.get(k, ""))}">' for k in ("redirect_uri", "state", "code_challenge", "scope", "client_id"))
        s = "".join(f"<li>{html.escape(x.rsplit('/', 1)[1])}</li>" for x in q.get("scope", "").split())
        self.out(200, f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Test YouTube permission</title>
<style>body{{font:18px system-ui;max-width:32rem;margin:10vh auto;padding:0 1rem}}button{{font:inherit;padding:.6rem 1.2rem;margin-right:.6rem}}</style>
<h1>Test YouTube</h1><p>This is a practice platform on your computer. Nothing here reaches the internet.</p><p>{NAME} asks to manage <b>{html.escape(self.st.d['title'])}</b>:</p><ul>{s}</ul>
<form method=post action="/_test/consent">{f}<button name=answer value=allow>Allow</button><button name=answer value=deny>Deny</button></form></html>""".encode(), kind="text/html; charset=utf-8")

    def watch(self, vid: str) -> None:
        v = self.st.d["videos"].get(vid)
        if v is None:
            return self.out(404, b"<h1>This test post does not exist</h1>", kind="text/html; charset=utf-8")
        s = self.st.view(v)["status"]
        self.out(200, f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width"><title>{html.escape(v['snippet']['title'])}</title>
<style>body{{font:16px system-ui;background:#111;color:#eee;display:grid;place-items:center;gap:1rem;padding:1rem}}video{{height:80vh;border-radius:12px}}p{{white-space:pre-wrap;max-width:36rem}}</style>
<b>TEST POST · {html.escape(s['privacyStatus'])}{' · scheduled ' + html.escape(s['publishAt']) if s.get('publishAt') else ''}</b><video controls playsinline src="/_test/file/{vid}"></video><h1>{html.escape(v['snippet']['title'])}</h1><p>{html.escape(v['snippet']['description'])}</p></html>""".encode(), kind="text/html; charset=utf-8")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        TCPServer.server_bind(self)  # HTTPServer would ask the network for the name of this computer, which can take many seconds on a Mac
        self.server_name, self.server_port = self.server_address[:2]


def serve(folder: Path, port: int = 0, **k) -> tuple[ThreadingHTTPServer, State]:
    st = State(folder, **k)
    return Server(("127.0.0.1", port), type("H", (Handler,), {"st": st})), st


def start(folder: Path, port: int = 0, **k) -> tuple[str, State, ThreadingHTTPServer]:
    srv, st = serve(folder, port, **k)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", st, srv
