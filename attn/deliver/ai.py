"""The two companies whose models may write for this app: Anthropic and OpenAI, each asked through its own official package.

The packages build the question and read the answer. The way out is the app's own: one host, no redirects, and of the head only the key, the version and the kind of
content. What a computer has set for other programs (keys, addresses, names of organizations) does not count here. Nothing is asked twice by itself, because every
question costs money."""
from __future__ import annotations

import importlib
import json
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ..data import quarantine
from ..kernel.errors import Invalid
from .net import Http, NoAnswer, NotSent

AT = {"claude": "https://api.anthropic.com", "gpt": "https://api.openai.com/v1"}
PACKAGE = {"claude": "anthropic", "gpt": "openai"}
HEAD = ("authorization", "x-api-key", "anthropic-version", "content-type")  # of what the packages would send, this leaves
FORM = {"type": "object", "properties": {"line": {"type": "string"}}, "required": ["line"], "additionalProperties": False}
ROOM, ROOM_SLOW = 4_000, 16_000  # so many tokens an answer may take, with all the thinking before it
FRAME = 2_000  # more than the companies themselves add to a question


class Refused(Exception):
    """Somebody has to do something there first: another key, credit, another model."""


class BadKey(Refused):
    """The key itself is not taken."""


class Later(Exception):
    """Nothing was written and nothing has to be paid. It may work in a while."""


class Lost(Exception):
    """The question may have arrived, so it may have to be paid."""


@dataclass
class Answer:
    line: str
    why: str  # why there is no line
    read: int
    written: int


# the list --------------------------------------------------------------------------------------------------------------------
@cache
def book() -> dict:
    return json.loads((Path(__file__).parents[1] / "data" / "models.json").read_text("utf-8"))


def model(i: str) -> dict:
    m = next((m for m in book()["models"] if m["id"] == i), None)
    if m is None:
        raise Invalid("Choose a model from the list.", field="to")
    return m


def company(m: dict) -> str:
    return book()["makers"][m["maker"]]["company"]


def price(m: dict, read: int, written: int) -> int:
    """In millionths of a dollar. The lists name dollars for a million tokens, so a token costs as many millionths."""
    return math.ceil(round(read * m["in"] + written * m["out"], 6))


def room(m: dict) -> int:
    return ROOM_SLOW if m.get("slow") else ROOM


def most(m: dict, role: str, said: str) -> int:
    """More than this no answer can cost: a token is at least one byte, and what is written has a bound."""
    return price(m, len((role + said).encode()) + FRAME, room(m))


# asking ----------------------------------------------------------------------------------------------------------------------
def _client(m: dict, key: str, seconds: float):
    """The company's own package, and the only way out that it gets."""
    import httpx2
    p, base = importlib.import_module(PACKAGE[m["maker"]]), AT[m["maker"]]
    out = Http(base, seconds)

    class Through(httpx2.BaseTransport):
        def handle_request(self, q):
            try:
                r = out(q.method, str(q.url), {k: v for k, v in q.headers.items() if k.lower() in HEAD}, q.read() or None)
            except NoAnswer as e:  # in the words that the packages know
                raise (httpx2.ConnectError if isinstance(e, NotSent) else httpx2.ReadError)(str(e), request=q) from None
            return httpx2.Response(r.status, headers={"content-type": r.headers.get("Content-Type") or "application/json"}, content=r.body, request=q)
    kind = p.Anthropic if m["maker"] == "claude" else p.OpenAI
    return p, kind(api_key=key, base_url=base, max_retries=0, timeout=seconds, http_client=httpx2.Client(transport=Through(), trust_env=False))


def _try(m: dict, key: str, seconds: float, fn):
    try:
        p, c = _client(m, key, seconds)
    except ImportError as e:
        raise Refused(f"The part of the app that asks {company(m)} is missing on this computer. Press Update in the app.") from e
    try:
        return fn(c)
    except p.APIStatusError as e:
        raise _why(m, e) from None
    except p.APIConnectionError as e:
        name = company(m)
        raise (Later(f"{name} could not be reached.") if type(e.__cause__).__name__ == "ConnectError" else Lost(f"{name} did not answer.")) from None
    except p.APIError as e:
        raise Lost(f"The answer of {company(m)} could not be read ({type(e).__name__}).") from None


def _why(m: dict, e) -> Exception:
    """What an answer that is none means for the person."""
    name, b = company(m), e.body if isinstance(e.body, dict) else {}
    b = b["error"] if isinstance(b.get("error"), dict) else b
    text, kind = str(b.get("message") or ""), f"{b.get('type')} {b.get('code')}"
    if e.status_code == 402 or "insufficient_quota" in kind or "billing" in kind or "credit balance" in text:
        return Refused(f"There is no credit left at {name}. Add some there under Billing, then it goes on by itself.")
    if e.status_code == 401:
        return BadKey(f"{name} does not take this key. Copy it there again, or make a new one.")
    if e.status_code in (403, 404):
        return Refused(f"This key may not use {m['name']}. Choose another model, or allow this one at {name}.")
    if e.status_code in (408, 409, 429) or e.status_code >= 500:
        return Later(f"{name} has too much to do right now.")
    return Refused(f"{name} says: {quarantine.clean(text or f'answer {e.status_code}', 200)[0]}")


def look(m: dict, key: str) -> None:
    """Whether the key is good and may use this model. This question is free at both companies."""
    _try(m, key, 20, lambda c: c.models.retrieve(m["id"]))


def ask(m: dict, key: str, role: str, said: str, seconds: float) -> Answer:
    """One question, one line. What was read and written is said in any case, because it has its price also when there is no line."""
    return _try(m, key, seconds, lambda c: (_claude if m["maker"] == "claude" else _gpt)(c, m, role, said))


def _claude(c, m: dict, role: str, said: str) -> Answer:
    r = c.messages.create(model=m["id"], max_tokens=room(m), system=role, messages=[{"role": "user", "content": said}], output_config={**({"effort": m["effort"]} if m["effort"] else {}), "format": {"type": "json_schema", "schema": FORM}})
    u = r.usage
    read = u.input_tokens + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
    if r.stop_reason != "end_turn":  # also a refusal is a good answer to the question whether there is a line
        return Answer("", str(r.stop_reason), read, u.output_tokens)
    return _read(next((b.text for b in reversed(r.content) if b.type == "text"), ""), True, read, u.output_tokens)


def _gpt(c, m: dict, role: str, said: str) -> Answer:
    form = {} if m.get("plain") else {"text": {"format": {"type": "json_schema", "name": "line", "schema": FORM, "strict": True}}}
    r = c.responses.create(model=m["id"], instructions=role, input=said, max_output_tokens=room(m), reasoning={"effort": m["effort"]}, store=False, **form)
    read, written = (r.usage.input_tokens, r.usage.output_tokens) if r.usage else (0, room(m))
    if r.status != "completed" or not r.output_text:
        return Answer("", (r.incomplete_details and r.incomplete_details.reason) or ("refusal" if r.status == "completed" else str(r.status)), read, written)
    return _read(r.output_text, bool(form), read, written)


def _read(text: str, form: bool, read: int, written: int) -> Answer:
    if form:
        try:
            text = json.loads(text)["line"]
        except (ValueError, KeyError, TypeError):
            return Answer("", "no line in it", read, written)
    return Answer(str(text).strip(), "", read, written)
