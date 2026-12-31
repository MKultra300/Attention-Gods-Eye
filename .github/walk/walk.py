"""walk.py <driver> <app> <folder> <chrome|safari|webkit>: the first minutes of a new owner, in the browser that the driver speaks for.
It presses and types as a person does, takes a picture of every step, and fails when something does not come, a page shows a fault, or Share does not open every network."""
from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import subprocess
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

    def tabs(self) -> list[str]:
        """What Chrome opened besides the app: in this window, or in the Chrome that a person uses, by its own history."""
        mine, out = ask("GET", self.at + "/window"), []
        for x in ask("GET", self.at + "/window/handles"):
            if x != mine:
                ask("POST", self.at + "/window", {"handle": x})
                out.append(ask("GET", self.at + "/url"))
        ask("POST", self.at + "/window", {"handle": mine})
        f = Path.home() / "Library/Application Support/Google/Chrome/Default/History"
        if f.exists():
            c = sqlite3.connect(shutil.copy(f, OUT / "history.db"))
            out += [u for (u,) in c.execute("SELECT url FROM urls")]
            c.close()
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
    was = w.js("return document.querySelector('.sharing h2').textContent")
    w.press("Share", ".sharing")
    if sys.platform == "darwin" and sys.argv[4] == "chrome":  # the computer opens them, all with one press
        want, seen, t = {"x.com", "facebook.com", "threads.com", "youtube.com"}, {}, time.monotonic()
        said = w.until("an answer to Share", "return [...document.querySelectorAll('.toast')].map((t) => t.innerText).find((t) => t.startsWith('Open now'))")
        say(f"Share says after {time.monotonic() - t:.1f} s:", said.replace("\n", " ")[:200])
        while want - set(seen) and time.monotonic() - t < 75:  # Chrome writes down where it was only every ten seconds or so
            time.sleep(1)
            for x in {u.split("/")[2].removeprefix("www.") for u in w.tabs() if u.startswith("https://")} & want - set(seen):
                seen[x] = time.monotonic() - t
        subprocess.run(["screencapture", "-x", OUT / "screen.png"], check=False)
        say("Share opened in Chrome:", ", ".join(f"{k} (written down after {v:.0f} s)" for k, v in seen.items()) or "nothing")
        if want - set(seen):
            faults.append(f"Share did not open {', '.join(sorted(want - set(seen)))}")
    if os.environ.get("AGAIN"):  # an experiment: the same press again and again, Chrome closed before each
        def osa(s):
            try:
                r = subprocess.run(["osascript", "-e", f'with timeout of 6 seconds\ntell application "Google Chrome" to {s}\nend timeout'], capture_output=True, text=True, timeout=12)
                return (r.stdout or r.stderr).strip()[:900]
            except subprocess.TimeoutExpired:
                return "no answer"
        hist = Path.home() / "Library/Application Support/Google/Chrome/Default/History"
        for k in range(int(os.environ["AGAIN"])):
            warm = k % 3 == 2
            if not warm:
                subprocess.run(["pkill", "-x", "Google Chrome"]); time.sleep(4)
            Path("/tmp/open.log").write_text(""); w.cdp("Page.bringToFront"); w.press("Share", ".sharing"); t0, t = time.time(), time.monotonic()
            time.sleep(0.5)
            w.until("an answer to Share", "return [...document.querySelectorAll('.toast')].map((t) => t.innerText).find((t) => t.startsWith('Open now'))", s=30); took = time.monotonic() - t
            time.sleep(24)
            shutil.copy(hist, OUT / "h.db"); c = sqlite3.connect(OUT / "h.db")
            new = [(round(v / 1e6 - 11644473600 - t0, 1), u.split("/")[2]) for u, v in c.execute("SELECT urls.url, visits.visit_time FROM visits JOIN urls ON urls.id = visits.url ORDER BY visits.visit_time") if v / 1e6 - 11644473600 > t0]; c.close()
            say(f"again {k} {'warm' if warm else 'cold'}: an answer after {took:.1f} s; open: {Path('/tmp/open.log').read_text().strip()[:500]}")
            say("   history:", new)
            say("   tabs:", osa("get URL of every tab of every window"))
            subprocess.run(["/usr/bin/open", "-b", "com.google.Chrome"]); time.sleep(1.5); subprocess.run(["screencapture", "-x", OUT / f"again-{k}.png"], check=False)
            w.js("document.querySelectorAll('.toast button').forEach((b) => { if (b.getAttribute('aria-label') || b.innerText.trim() === '×') b.click(); }); return 1"); time.sleep(6)
    if sys.argv[4] == "chrome":
        w.cdp("Page.bringToFront")  # a page behind another one does not draw itself
    if sys.platform != "darwin" or sys.argv[4] != "chrome":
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
