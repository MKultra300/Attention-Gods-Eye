"""Local axe-core checks against disposable authenticated pages. Supply axe.min.js from npm."""

import sys
import tempfile
import threading
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil
from server import host, Desk, now


def run(axe):
    with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
        server = host(Desk(d), 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        b = p.chromium.launch(
            executable_path=shutil.which("chromium"), args=["--disable-gpu"]
        )
        a = b.new_page(viewport={"width": 1366, "height": 900})
        a.add_init_script(path=axe)
        a.set_default_timeout(9000)
        url = "http://127.0.0.1:" + str(server.server_port)
        a.goto(url)
        a.wait_for_selector("#login button")
        report = {"time": now(), "tool": a.evaluate("axe.version"), "screens": {}}

        def screen(name):
            r = a.evaluate(
                """async()=>{const result=await axe.run({runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}});return {pass:result.passes.length,incomplete:result.incomplete.length,violations:result.violations.map(v=>[v.id,v.nodes.map(n=>[n.target,n.failureSummary])])}}"""
            )
            report["screens"][name] = r

        screen("login")
        a.fill("[name=key]", (Path(d) / "studio-operator.key").read_text())
        a.click("#login button")
        a.wait_for_selector("#world canvas")
        screen("home")
        a.click('[data-act="2d"]')
        screen("2d")
        for k in [
            "discover",
            "studio",
            "delivery",
            "results",
            "inbox",
            "flow",
            "changes",
            "proof",
            "system",
            "guide",
        ]:
            a.click("nav [data-page=" + k + "]")
            screen(k)
        a.goto(url + "/recover")
        screen("recover")
        server.shutdown()
        b.close()
        return report


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2))
