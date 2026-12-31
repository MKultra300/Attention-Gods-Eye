"""Anthropic and OpenAI on this computer. Each looks at its own kind of head, checks the key and the model, keeps what it was given, answers in the form of the real
one, and fails on demand: before it has the question, after it has it, or for good."""
from __future__ import annotations

import http.server
import json
import re
import threading
import time
from unittest import mock
from urllib.parse import unquote

from attn import work
from attn.deliver import ai
from attn.viral import costs, pen, share
from tests.line_support import LineCase
from tests.support import PASS

KEYS = {"claude": "sk-ant-api03-practice_key_0123456789abcdefABCDEF", "gpt": "sk-proj-practice_key_0123456789abcdefABCDEF"}
LINE = "Nobody expected this move"
LINES = {"English": LINE, "Korean": "아무도 예상 못 한 순간", "Japanese": "誰も予想しなかった瞬間", "Vietnamese": "Không ai ngờ tới khoảnh khắc này", "Hindi": "किसी ने यह पल नहीं सोचा था"}
OPUS, SOL, DOLLAR = "claude-opus-5-6", "gpt-6.2-sol", 1_000_000


class Minds(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Answer)
        self.asked: list[dict] = []  # every question that arrived: whose door, which way, its head and its body
        self.faults: list = []  # for the next questions: "lost" (it has the question and says nothing), or (status, body)
        self.pause = 0.0  # so many seconds it thinks
        self.line, self.used, self.stop, self.gone = None, (420, 60), "", set()  # what it writes, or a good line in the language that it is told, what it counts, why it stops early, models that this key cannot use
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def at(self) -> dict:
        return {"claude": f"http://127.0.0.1:{self.server_port}", "gpt": f"http://127.0.0.1:{self.server_port}/v1"}

    def questions(self) -> list[dict]:
        """What was to be written, without the looks at a model."""
        return [a for a in self.asked if a["way"] == "POST"]

    def close(self) -> None:
        self.shutdown()
        self.server_close()


class Answer(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a) -> None:
        pass

    def say(self, code: int, body: dict) -> None:
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _in(self, way: str) -> None:
        s: Minds = self.server
        head = {k.lower(): v for k, v in self.headers.items()}
        body = json.loads(self.rfile.read(int(head.get("content-length") or 0)) or b"{}")
        who = "claude" if "anthropic-version" in head else "gpt"
        s.asked.append({"who": who, "way": way, "path": self.path, "head": head, "body": body})
        if s.faults and (way == "POST" or s.faults[0] == "lost" or s.faults[0][0] in (401, 503)):
            f = s.faults.pop(0)
            if f == "lost":
                self.close_connection = True
                return self.connection.close()
            return self.say(*f)
        key = head.get("x-api-key") or head.get("authorization", "").removeprefix("Bearer ")
        if key != KEYS[who]:
            return self.say(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}, "request_id": "req_1"} if who == "claude" else
                            {"error": {"message": f"Incorrect API key provided: {key[:8]}***{key[-4:]}. You can find your API key at https://platform.openai.com/account/api-keys.", "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}})
        model = unquote(self.path.rsplit("/", 1)[1]) if way == "GET" else body.get("model")
        if model in s.gone:
            return self.say(404, {"type": "error", "error": {"type": "not_found_error", "message": f"model: {model}"}, "request_id": "req_2"} if who == "claude" else
                            {"error": {"message": f"The model '{model}' does not exist or you do not have access to it.", "type": "invalid_request_error", "param": "model", "code": "model_not_found"}})
        if way == "GET":
            return self.say(200, {"id": model, "type": "model", "display_name": model, "created_at": "2026-12-01T00:00:00Z", "max_input_tokens": 1000000, "max_tokens": 128000} if who == "claude" else {"id": model, "object": "model", "created": 1796000000, "owned_by": "system"})
        if wrong := (claude if who == "claude" else gpt)(self.path, body):
            return self.say(400, {"type": "error", "error": {"type": "invalid_request_error", "message": wrong}, "request_id": "req_3"} if who == "claude" else {"error": {"message": wrong, "type": "invalid_request_error", "param": None, "code": None}})
        time.sleep(s.pause)
        n, m = s.used
        told = re.search(r"<language>(\w+)<", str(body))
        line = s.line if s.line is not None else LINES.get(told and told[1], LINE)
        if who == "claude":
            form = "format" in (body.get("output_config") or {})
            text = json.dumps({"line": line}, ensure_ascii=False) if form else line
            return self.say(200, {"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [{"type": "thinking", "thinking": "", "signature": "x"}, *([] if s.stop == "refusal" else [{"type": "text", "text": text, "citations": None}])],
                                  "stop_reason": s.stop or "end_turn", "stop_sequence": None, "usage": {"input_tokens": n, "output_tokens": m, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "service_tier": "standard"}})
        form = ((body.get("text") or {}).get("format") or {}).get("type") == "json_schema"
        text = json.dumps({"line": line}, ensure_ascii=False) if form else line
        said = {"type": "refusal", "refusal": "I can’t help with that."} if s.stop == "refusal" else {"type": "output_text", "text": text, "annotations": [], "logprobs": []}
        early = s.stop == "max_tokens"
        self.say(200, {"id": "resp_1", "object": "response", "created_at": 1798250400, "status": "incomplete" if early else "completed", "error": None, "incomplete_details": {"reason": "max_output_tokens"} if early else None, "model": model, "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
                       "output": [{"id": "rs_1", "type": "reasoning", "summary": []}, *([] if early else [{"id": "msg_1", "type": "message", "role": "assistant", "status": "completed", "content": [said]}])],
                       "usage": {"input_tokens": n, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}, "output_tokens": m, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": n + m}})

    def do_GET(self) -> None:
        self._in("GET")

    def do_POST(self) -> None:
        self._in("POST")


FORM = {"type": "object", "properties": {"line": {"type": "string"}}, "required": ["line"], "additionalProperties": False}


def claude(path: str, b: dict) -> str:
    """What the Messages API of Anthropic would turn down."""
    o, old = b.get("output_config") or {}, b.get("model") == "claude-haiku-4-5"
    return ("not the place for messages" if path != "/v1/messages" else "max_tokens: Field required" if not b.get("max_tokens") else "This model does not support the effort parameter." if old and "effort" in o
            else "effort: not a level" if not old and o.get("effort") not in ("low", "medium", "high", "xhigh", "max") else "output_config.format: another form" if o.get("format", {}) != {"type": "json_schema", "schema": FORM}
            else f"{', '.join(x)}: Extra inputs are not permitted" if (x := sorted(set(b) - {"model", "max_tokens", "system", "messages", "output_config"})) else "" if [m["role"] for m in b["messages"]] == ["user"] else "messages: must begin and end with the user")


def gpt(path: str, b: dict) -> str:
    """What the Responses API of OpenAI would turn down."""
    m, f, e = b.get("model", ""), (b.get("text") or {}).get("format"), (b.get("reasoning") or {}).get("effort")
    pro = m.endswith("-pro")
    return ("not the place for responses" if path != "/v1/responses" else f"Unsupported value: '{e}' is not supported with the '{m}' model." if e not in (("medium", "high", "xhigh") if pro else ("low", "medium", "high"))
            else "Unsupported parameter: text.format is not supported with this model." if f and re.fullmatch(r"gpt-5\.[45]-pro", m) else "text.format: another form" if f and f != {"type": "json_schema", "name": "line", "strict": True, "schema": FORM}
            else "store: the question would be kept" if b.get("store") is not False else "")


def minds(test) -> Minds:
    """Both companies for one test, and the app's two doors lead to them."""
    s = Minds()
    test.addCleanup(s.close)
    p = mock.patch.dict(ai.AT, s.at)
    p.start()
    test.addCleanup(p.stop)
    return s



class PenCase(LineCase):
    """One workspace with full lists, and both companies on this computer."""

    def setUp(self) -> None:
        super().setUp()
        self.s = minds(self)

    def pick(self, to: str = OPUS, phrase: str = PASS, limit: int | None = 5 * DOLLAR, key: str | None = None) -> dict:
        return pen.choose(self.core, self.sess["token"], phrase, self.ws, to, KEYS[ai.model(to)["maker"]] if key is None and to != "app" else key or "", limit)

    def wish(self, *ids) -> int:
        with self.core.store.tx() as c:
            return pen.wish(self.core, c, self.ws, list(ids))

    def write(self) -> list[str]:
        """What the worker does with the clips that wait for a line."""
        done = []
        while s := work.one(self.core, "data", ["share.words"]):
            done.append(s)
            assert len(done) < 30, "the queue does not drain"
        return done

    def asked(self, n: int = 0) -> dict:
        """The clip at this place, after a model was asked about it."""
        x = self.best(n)
        self.wish(x["id"])
        self.write()
        return self.show(x["id"])

    def good(self, x: dict) -> str:
        """What the stand-in writes about this clip."""
        return LINES[share.LANG.get(x["lang"], "English")]

    def show(self, hid: str) -> dict:
        return share.listing(self.core, self.ws, clip=hid)["clip"]

    def change(self, hid: str, **f) -> None:
        with self.core.store.tx() as c:
            c.execute(f"UPDATE hot SET {','.join(f'{k}=?' for k in f)} WHERE id=?", (*f.values(), hid))

    def practice(self) -> str:
        self.step_up()
        return self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Try it", "UTC", practice=True)

    def purse(self) -> dict:
        with self.core.store.tx() as c:
            return costs.purse(self.core, c, self.ws)

    def notes(self) -> list:
        return self.core.store.all("SELECT * FROM inbox WHERE workspace_id=? AND resolved_at IS NULL AND dedupe='ai:rest'", self.ws)
