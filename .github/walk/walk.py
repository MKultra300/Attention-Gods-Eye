"""walk.py <driver> <app> <folder> <chrome|safari|webkit>: the first minutes of a new owner, in the browser that the driver speaks for.
It presses and types as a person does, takes a picture of every step, and fails when something does not come, a page shows a fault, or Share does not open every network exactly once."""
from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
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
        if sys.argv[4] == "chrome":  # the page as it is in Chrome on a MacBook Air, whatever screen this machine has
            self.cdp("Emulation.setDeviceMetricsOverride", width=1440, height=764, deviceScaleFactor=1, mobile=False)

    def js(self, code: str, *args):
        return ask("POST", self.at + "/execute/sync", {"script": code, "args": list(args)})

    def go(self, to: str) -> None:
        ask("POST", self.at + "/url", {"url": to})

    def shot(self, name: str) -> None:
        (OUT / f"{name}.png").write_bytes(base64.b64decode(ask("GET", self.at + "/screenshot")))

    def cdp(self, cmd: str, **k) -> None:
        ask("POST", self.at + "/goog/cdp/execute", {"cmd": cmd, "params": k})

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
          .find((e) => e.offsetParent && e.innerText.trim().replace(/\\s*\\d+ (waiting|open)$/, "") === w) || null""", words, root)
        ask("POST", f"{self.at}/element/{e[KEY]}/click")

    def type(self, name: str, text: str) -> None:
        e = self.until(f"the field {name}", "return document.querySelector(`[name=\"${arguments[0]}\"]`)", name)
        ask("POST", f"{self.at}/element/{e[KEY]}/value", {"text": text})


PAGES = {"X": "https://x.com/intent/", "Facebook": "https://www.facebook.com/sharer/", "Threads": "https://www.threads.com/intent/", "YouTube": "https://www.youtube.com/@yourname"}


def opened(since: float) -> dict[str, int]:
    """How often each address that the app hands over was opened in the Chrome that a person uses, by its own history. Where a network passes on to afterwards, such as its sign-in page, does not count."""
    f, got = Path.home() / "Library/Application Support/Google/Chrome/Default/History", dict.fromkeys(PAGES, 0)
    if f.exists():
        c = sqlite3.connect(shutil.copy(f, OUT / "history.db"))
        for (u,) in c.execute("SELECT u.url FROM visits v JOIN urls u ON u.id = v.url WHERE v.from_visit = 0 AND v.visit_time > ?", (int((since + 11644473600) * 1e6),)):
            for k, start in PAGES.items():
                got[k] += u.replace("https://youtube.com/", "https://www.youtube.com/").startswith(start)
        c.close()
    return got


def chrome() -> int:
    """The process of the Chrome that a person uses."""
    return int((subprocess.run(["pgrep", "-x", "Google Chrome"], capture_output=True, text=True).stdout.split() or [0])[0])


def share(w: Web, how: str) -> None:
    """One press on Share, and every network has to open once. With a slow start, Chrome is not there yet and answers nobody for its first four seconds, as on a busy computer."""
    if slow := how == "Chrome starts slowly":
        subprocess.run(["pkill", "-x", "Google Chrome"])
        time.sleep(4)

        def hold() -> None:
            while not (p := chrome()):
                time.sleep(0.01)
            os.kill(p, signal.SIGSTOP)
            time.sleep(4)
            os.kill(p, signal.SIGCONT)
        threading.Thread(target=hold, daemon=True).start()
    since, t = time.time(), time.monotonic()
    w.press("Share", ".sharing")
    time.sleep(0.5)
    said = w.until("an answer to Share", "return [...document.querySelectorAll('.toast')].map((t) => t.innerText).filter((t) => t.startsWith('Open now')).pop()")
    say(f"{how}. Share says after {time.monotonic() - t:.1f} s:", said.replace("\n", " ")[:200])
    while not all(opened(since).values()) and time.monotonic() - t < 60:  # Chrome writes down where it was only every ten seconds or so
        time.sleep(1)
    time.sleep(12)  # a page that came twice would stand in the next lines it writes
    got = opened(since)
    say(f"{how}. Share opened in Chrome:", ", ".join(f"{k} {n} ×" for k, n in got.items()))
    subprocess.run(["screencapture", "-x", OUT / ("screen-slow.png" if slow else "screen.png")], check=False)
    if set(got.values()) != {1}:
        faults.append(f"{how}: Share did not open every network once: {got}")


HOOK = """if (window.faults) return true; window.faults = [];
addEventListener("error", (e) => { if (!/^ResizeObserver loop/.test(e.message)) window.faults.push(`${e.message} at ${(e.filename || "").split("/").pop()}:${e.lineno}`); }); // that one only says: the rest is drawn one frame later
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
    say("the eye:", w.js("""const s = document.querySelector("#stage"), c = s?.querySelector("canvas"), g = document.createElement("canvas").getContext("webgl2");
      return `${s?.dataset.kind === "globe" ? "the globe" : "the flat map, because this browser draws nothing in 3D"}, ${c?.clientWidth} × ${c?.clientHeight} in a window of ${innerWidth} × ${innerHeight}` + (g ? `, drawn by ${g.getParameter(g.RENDERER)}` : "")"""))
    w.type("url", "youtube.com/@yourname")
    w.press("Save", ".sharing")
    w.until("the channel under every share", "return document.querySelector('.sharing').innerText.includes('youtube.com/@yourname')")
    for how in ("Chrome starts slowly", "Chrome runs already") if sys.platform == "darwin" and sys.argv[4] == "chrome" else ("",):
        was = w.js("return document.querySelector('.sharing h2').textContent")
        if how:  # the computer opens them, all with one press
            share(w, how)
        else:
            w.press("Share", ".sharing")
            said = w.until("an answer to Share", "return [...document.querySelectorAll('.toast')].map((t) => t.innerText).find((t) => t.startsWith('Open now'))")
            say("Share says:", said.replace("\n", " ")[:200])
        if sys.argv[4] == "chrome":
            w.cdp("Page.bringToFront")  # a page behind another one does not draw itself
        w.until("the next clip", "return document.querySelector('.sharing h2')?.textContent !== arguments[0]", was)
    time.sleep(2)
    w.shot("shared")
    w.press("More", "#pages")
    pages = w.until("the whole menu", "const l = [...document.querySelectorAll('#pages a')].map((a) => a.getAttribute('href').slice(2)); return l.length > 9 && l")
    if asked := w.js("return [...document.querySelectorAll('#pages .n')].map((e) => e.parentElement.innerText.replace(/\\s+/g, ' '))"):
        w.js("location.hash = '#/inbox'")
        time.sleep(1.5)
        faults.append(f"a new owner is asked for something already: {asked}, {w.js('return document.querySelector(`#main`).innerText')[:300]!r}")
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
