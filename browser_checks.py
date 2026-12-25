"""Real local browser journeys, isolated databases. No provider calls or persistent accounts."""

import argparse
import json
import time
import threading
import shutil
import tempfile
import platform
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from server import host, Desk, now


def wait_until(page, script):
    deadline = time.monotonic() + 8
    while not page.evaluate(script):
        if time.monotonic() > deadline:
            raise AssertionError(script)
        page.wait_for_timeout(50)


def run(out, perf=False):
    out.mkdir(parents=True, exist_ok=True)
    from control import source_digest

    report = {
        "revision": source_digest(),
        "mode": "controlled local browser, isolated state, no human participant",
        "started": now(),
        "os": platform.platform(),
    }
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        d = Desk(folder)
        server = host(d, 0)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        url = "http://127.0.0.1:" + str(server.server_port)
        browser = p.chromium.launch(
            executable_path=shutil.which("chromium"), args=["--disable-gpu"]
        )
        report["chromium"] = browser.version
        errors = []

        def start(role="operator"):
            page = browser.new_page(
                viewport={"width": 1440, "height": 960}, reduced_motion="reduce"
            )
            page.set_default_timeout(5500)
            page.on("pageerror", lambda e: errors.append(str(e)[:150]))
            page.goto(url)
            page.select_option("#login [name=role]", role)
            page.set_input_files("#pick", Path(folder) / ("studio-" + role + ".key"))
            wait_until(
                page, "document.querySelector('#login [name=key]').value.length>10"
            )
            page.click("#login button")
            page.wait_for_selector("#world canvas")
            return page

        a = start()
        a.wait_for_timeout(650)
        a.screenshot(path=out / "overview.png", full_page=True)
        owner = start("owner")

        def goto(page, name):
            page.locator("nav [data-page=" + name + "]").click()

        def issue(page, action):
            page.locator('main [data-act="' + action + '"]').first.click()

        for w in [320, 390, 768, 1024, 1280, 1440]:
            a.set_viewport_size(dict(width=w, height=844))
            a.wait_for_timeout(160)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth"), w
            if w == 390:
                a.screenshot(path=out / "mobile.png", full_page=True)
        report["widths"] = [320, 390, 768, 1024, 1280, 1440]
        a.set_viewport_size(dict(width=1440, height=960))
        issue(a, "2d")
        a.reload()
        a.wait_for_selector(".maptable")
        a.click(".maptable [data-edition=vi]")
        expect(a.locator("video")).to_have_attribute("src", "/media/vi.mp4")
        for lang in ["vi", "ja", "hi", "ko", "en"]:
            a.click("main [data-edition=" + lang + "]")
            wait_until(a, "document.querySelector('video').readyState>=1")
            assert a.evaluate("document.querySelector('video').duration") == 37
            a.evaluate("document.querySelector('video').play()")
            wait_until(a, "document.querySelector('video').currentTime>0.15")
        a.evaluate("document.querySelector('video').pause()")
        a.screenshot(path=out / "studio.png", full_page=True)
        a.click('[data-jump="31"]')
        wait_until(a, "document.querySelector('video').currentTime>=30.95")
        report["five_players_and_cue_seek"] = True
        a.click("main [data-edition=ko]")
        issue(a, "hold")
        expect(a.locator(".preview .pill").first).to_have_text("Held")
        issue(a, "correct")
        a.fill("#dialogform input", "댈러스의 개기일식")
        a.click("#dialogform button")
        expect(a.locator(".preview .pill").first).to_have_text("Recheck")
        issue(a, "integrity")
        expect(a.locator("#modal")).to_contain_text("Korean · Matched")
        a.keyboard.press("Escape")
        assert list(
            a.evaluate("fetch('/state').then(r=>r.json()).then(s=>s.edits)")
        ) == ["ko"]
        report["korean_title_isolation"] = True
        goto(a, "discover")
        issue(a, "test")
        expect(a.locator("main details")).to_have_count(7)
        a.select_option("[data-filter=platform]", "Facebook")
        expect(a.locator("main details")).to_have_count(0)
        a.reload()
        expect(a.locator("[data-filter=platform]")).to_have_value("Facebook")
        goto(a, "flow")
        a.click("#route button")
        a.wait_for_selector("[data-act=reject]")
        issue(a, "reject")
        a.wait_for_selector("[data-act=reject]", state="detached")
        goto(a, "changes")
        a.click("#trial button")
        a.wait_for_selector("[data-act=reject]")
        goto(owner, "changes")
        owner.wait_for_selector("[data-act=apply]")
        expect(owner.locator("main")).to_contain_text("Preview captions")
        issue(owner, "apply")
        owner.fill("#dialogform input", (Path(folder) / "studio-owner.key").read_text())
        owner.click("#dialogform button")
        owner.wait_for_selector("[data-act=undo]:enabled")
        issue(owner, "undo")
        owner.fill("#dialogform input", (Path(folder) / "studio-owner.key").read_text())
        owner.click("#dialogform button")
        owner.wait_for_selector("[data-act=undo]:disabled")
        issue(owner, "rehearse")
        expect(owner.locator("#modal")).to_contain_text('"tamperingRejected": true')
        owner.keyboard.press("Escape")
        report["config_rejection_trial_approval_undo_rehearsal"] = True
        for op in ["enable", "queue", "disable", "enable", "remove"]:
            issue(owner, "audit-" + op)
            owner.fill(
                "#dialogform [name=key]",
                (Path(folder) / "studio-owner.key").read_text(),
            )
            owner.click("#dialogform button")
            owner.wait_for_selector("#modal", state="hidden")
        audit = owner.evaluate("fetch('/state').then(r=>r.json()).then(s=>s.audit)")
        assert audit["removed"] and audit["pending"] == 0 and len(audit["jobs"]) == 5
        report["queue_lifecycle_controls"] = True
        a.reload()
        a.wait_for_selector("[data-act=undo]:disabled")
        goto(a, "system")
        issue(a, "backup")
        a.wait_for_selector("#modal[open]")
        a.keyboard.press("Escape")
        a.goto(url + "/recover")
        a.click("#view")
        expect(a.locator("#result")).to_contain_text("댈러스")
        a.goto(url)
        a.wait_for_selector("#pause:enabled")
        a.click("#pause")
        expect(a.locator("#pause")).to_contain_text("Paused")
        start_time = time.monotonic()
        a.click("#stop")
        a.wait_for_selector("#stop:disabled")
        report["stop_ms"] = round((time.monotonic() - start_time) * 1000, 2)
        owner.wait_for_selector("#stop:disabled")
        report["other_tab_ms"] = round((time.monotonic() - start_time) * 1000, 2)
        assert max(report["stop_ms"], report["other_tab_ms"]) <= 2000
        a.reload()
        a.wait_for_selector("#stop:disabled")
        for name in ["inbox", "delivery", "results", "guide", "proof"]:
            goto(a, name)
        issue(a, "checks")
        expect(a.locator("main")).to_contain_text("Restart preserves Stop")
        with a.expect_download() as save:
            a.click('a[href="/proof"]')
        raw = save.value.path().read_bytes()
        assert (
            b".key" not in raw
            and (Path(folder) / "studio-owner.key").read_bytes() not in raw
        )
        obj = json.loads(raw)
        assert (
            obj["checksCurrent"]
            and len(obj["coverage"]) == 27
            and len(obj["routes"]) == 25
            and all(v == "HOLD" for v in obj["gates"].values())
        )
        report["proof_download"] = True
        a.context.set_offline(True)
        expect(a.locator("#alert")).to_contain_text("Offline")
        a.context.set_offline(False)
        expect(a.locator("#alert")).to_contain_text("Stop committed")
        report["offline_and_reconnect"] = True
        assert not errors, errors
        if perf:
            owner.close()
            goto(a, "home")
            issue(a, "3d")
            a.wait_for_timeout(800)
            stats = a.evaluate("""async()=>{
            const canvas=document.querySelector('canvas'),bins=Array(60).fill(0)
            let start=performance.now(),n=0
            canvas.dispatchEvent(new KeyboardEvent('keydown',{key:'Home'}))
            await new Promise(done=>requestAnimationFrame(function frame(t){
              const index=Math.floor((t-start)/1000);if(index>=60){done();return}
              if(index>=0)bins[index]++
              if(n++%5===0)canvas.dispatchEvent(new KeyboardEvent('keydown',{key:n%20<10?'ArrowRight':'ArrowLeft'}))
              requestAnimationFrame(frame)
            }))
            return bins
            }""")
            report["non_reference_software_rendering"] = {
                "counts": stats,
                "passed_intervals": sum(v >= 30 for v in stats),
                "method": "rAF, 60 wall seconds, 10 degree keyboard rotation every fifth callback, no GPU",
            }
        browser.close()
        server.shutdown()
        server.server_close()
    report["finished"] = now()
    (out / "browser.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path(".runtime/browser"))
    parser.add_argument("--perf", action="store_true")
    args = parser.parse_args()
    run(args.out, args.perf)
