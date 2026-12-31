"""walk.py <driver> <app> <folder> <chrome|safari|webkit>: the first minutes of a new owner, in the browser that the driver speaks for.
It presses and types as a person does, takes a picture of every step, and fails when something does not come, a page shows a fault, or Share does not open every network."""
from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DRIVER, APP, OUT, T0 = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/"), Path(sys.argv[3]), time.monotonic()
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
KEY, NAME, PHRASE = "element-6066-11e4-a52e-4f735466cecf", "Mai", "practice only: four random words"
CHROME = {"args": ["--no-first-run", "--no-default-browser-check"], **({"binary": os.environ["CHROME"]} if "CHROME" in os.environ else {})}
WANT = {"chrome": {"browserName": "chrome", "goog:chromeOptions": CHROME}, "safari": {"browserName": "safari"},
        "webkit": {"browserName": "MiniBrowser", "webkitgtk:browserOptions": {"binary": "/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1/MiniBrowser", "args": ["--automation"]}}}[sys.argv[4]]
faults: list[str] = []


def ask(method: str, path: str, body: dict | None = None):
    q = urllib.request.Request(DRIVER + path, None if method == "GET" else json.dumps(body or {}).encode(), {"Content-Type": "application/json"}, method=method)
    try:
        with OPEN.open(q, timeout=90) as r:
            return json.loads(r.read())["value"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path[-40:]}: {json.loads(e.read())['value'].get('message', '')[:300]}") from None


def say(*a) -> None:
    print(f"{time.monotonic() - T0:6.1f} s", *a, flush=True)


class Web:
    def __init__(self) -> None:
        d = ask("POST", "/session", {"capabilities": {"alwaysMatch": WANT}})
        self.at, c = f"/session/{d['sessionId']}", d["capabilities"]
        self.name = f"{c['browserName']} {c.get('browserVersion', '')}"
        ask("POST", self.at + "/window/rect", {"x": 0, "y": 0, "width": 1280, "height": 900})

    def js(self, code: str, *args):
        return ask("POST", self.at + "/execute/sync", {"script": code, "args": list(args)})

    def go(self, to: str) -> None:
        ask("POST", self.at + "/url", {"url": to})

    def shot(self, name: str) -> None:
        (OUT / f"{name}.png").write_bytes(base64.b64decode(ask("GET", self.at + "/screenshot")))

    def front(self) -> None:
        """The app's own page again, where Chrome opened others in front of it. A page in the background does not draw itself."""
        if sys.argv[4] == "chrome":
            ask("POST", self.at + "/goog/cdp/execute", {"cmd": "Page.bringToFront", "params": {}})

    def tabs(self) -> list[str]:
        mine, out = ask("GET", self.at + "/window"), []
        for x in ask("GET", self.at + "/window/handles"):
            if x != mine:
                ask("POST", self.at + "/window", {"handle": x})
                out.append(ask("GET", self.at + "/url"))
        ask("POST", self.at + "/window", {"handle": mine})
        return out

    def until(self, what: str, code: str, *args, s: float = 20):
        end, last = time.monotonic() + s, ""
        while time.monotonic() < end:
            try:
                if x := self.js(code, *args):
                    return x
            except RuntimeError as e:
                last = str(e)
            time.sleep(0.15)
        self.shot("0-missing")
        raise SystemExit(f"Not within {s:.0f} s: {what}. {last}\nThe page says: {self.js('return document.body.innerText')[:900]}")

    def press(self, words: str, root: str = "body") -> None:
        e = self.until(f"something to press that says “{words}”", """const [w, r] = arguments; return [...document.querySelectorAll(`${r} button, ${r} a, ${r} summary`)]
          .find((e) => e.offsetParent && e.innerText.trim() === w) || null""", words, root)
        ask("POST", f"{self.at}/element/{e[KEY]}/click")

    def type(self, name: str, text: str) -> None:
        e = self.until(f"the field {name}", "return document.querySelector(`[name=\"${arguments[0]}\"]`)", name)
        ask("POST", f"{self.at}/element/{e[KEY]}/value", {"text": text})


HOOK = """if (window.faults) return true; window.faults = [];
addEventListener("error", (e) => window.faults.push(`${e.message} at ${(e.filename || "").split("/").pop()}:${e.lineno}`));
addEventListener("unhandledrejection", (e) => window.faults.push(`${e.reason?.message || e.reason}`)); return true"""
LOOK = """const r = document.documentElement, m = document.querySelector("#main"), bad = [...document.images].filter((i) => i.offsetParent && i.complete && !i.naturalWidth && i.getAttribute("src")).map((i) => i.getAttribute("src"));
return {h1: m?.querySelector("h1")?.textContent || "", wide: r.scrollWidth - r.clientWidth, words: (m?.innerText || "").length, bad, faults: window.faults || ["the page was loaded anew"], title: document.title}"""

w = Web()
say(w.name)
try:
    w.go(APP)
    w.until("the welcome", "return document.querySelector('#main h1')?.textContent === 'Welcome'")
    w.js(HOOK)
    time.sleep(2.5)
    w.shot("welcome")
    w.type("name", NAME)
    w.type("phrase", PHRASE)
    w.press("Start")
    t = time.monotonic()
    w.until("Home after the button Start", "return location.hash.startsWith('#/home') || document.querySelector('#main h1')?.textContent === 'Home'")
    say(f"Home stands there {time.monotonic() - t:.1f} s after the press")
    w.until("the first clip", "return document.querySelector('.sharing[data-role=share] h2')?.textContent", s=60)
    say(f"the first clip {time.monotonic() - t:.1f} s after the press:", w.js("return document.querySelector('.sharing h2').textContent")[:70])
    time.sleep(6)
    w.shot("home")
    say("the eye:", w.js("const c = document.querySelector('#stage canvas'); return c ? `a globe of ${c.width} × ${c.height}` : document.querySelector('#stage')?.className"))
    w.type("url", "youtube.com/@yourname")
    w.press("Save", ".sharing")
    w.until("the channel under every share", "return document.querySelector('.sharing').innerText.includes('youtube.com/@yourname')")
    was = w.js("return document.querySelector('.sharing h2').textContent")
    w.press("Share", ".sharing")
    if sys.platform == "darwin" and sys.argv[4] == "chrome":  # the computer opens them, all with one press
        time.sleep(12)
        got = sorted({x.split("/")[2].removeprefix("www.") for x in w.tabs() if x.startswith("https://")})
        say("Share opened in Chrome:", ", ".join(got) or "nothing")
        if len(got) < 4:
            faults.append(f"Share opened {len(got)} pages, not 4: {w.tabs()}")
    w.front()
    said = w.until("an answer to Share", "return [...document.querySelectorAll('.toast')].map((t) => t.innerText).find((t) => t.startsWith('Open now'))")
    say("Share says:", said.replace("\n", " ")[:200])
    w.until("the next clip", "return document.querySelector('.sharing h2')?.textContent !== arguments[0]", was)
    time.sleep(2)
    w.shot("shared")
    w.press("More", "#pages")
    pages = w.until("the whole menu", "const l = [...document.querySelectorAll('#pages a')].map((a) => a.getAttribute('href').slice(2)); return l.length > 9 && l")
    for p in pages:
        w.js("location.hash = '#/' + arguments[0]", p)
        w.until(f"the page {p}", "const m = document.querySelector('#main'); return m && !m.getAttribute('aria-busy') && m.querySelector('h1') && location.hash.startsWith('#/' + arguments[0])", p)
        time.sleep(1.2)
        d = w.js(LOOK)
        w.shot("page-" + p)
        wrong = [f"{d['wide']} points too wide"] * (d["wide"] > 1) + [f"no picture: {x}" for x in d["bad"][:3]] + d["faults"] + ["hardly any words"] * (d["words"] < 40)
        say(f"{p}: {d['h1']}, {d['words']} letters", "; ".join(wrong) or "good")
        faults += [f"{p}: {x}" for x in wrong]
finally:
    try:
        ask("DELETE", w.at)
    except (RuntimeError, OSError):
        pass
if faults:
    raise SystemExit("Faults:\n" + "\n".join(faults))
say(f"everything came, and none of {len(pages)} pages showed a fault")
