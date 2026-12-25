"""Verify the desktop service and handoff with the current Python and Chromium."""

import json
import subprocess
import tempfile
import shutil
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
from desktop import open_studio
from control import now, source_digest


def exercise():
    result = dict(
        time=now(),
        revision=source_digest(),
        mode="Isolated desktop service on Linux, system Python. No macOS execution.",
    )
    child = []
    spawn = subprocess.Popen

    def tracked(*args, **kwargs):
        proc = spawn(*args, **kwargs)
        child.append(proc)
        return proc

    with tempfile.TemporaryDirectory() as td, sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=shutil.which("chromium"), args=["--disable-gpu"]
        )
        page = browser.new_page()
        page.set_default_timeout(7000)
        base = Path(td) / "Application Support" / "ATTENTION Gods Eye"

        def launch():
            paths = []
            with patch("desktop.subprocess.Popen", tracked):
                port = open_studio(base, paths.append)
            try:
                page.goto(paths[0], wait_until="commit")
            except Exception:
                raise RuntimeError("Browser handoff failed") from None
            try:
                page.wait_for_url("http://127.0.0.1:" + str(port) + "/")
            except Exception:
                raise RuntimeError("Handoff did not clear") from None
            page.wait_for_selector("#world canvas")
            assert str(port) in page.url and "#" not in page.url
            expect(page.locator(".user")).to_contain_text("operator")
            return port

        try:
            port = launch()
            assert launch() == port and len(child) == 1
            result["one_service_and_reopen"] = True
            page.click("nav [data-page=studio]")
            expect(page.locator("video")).to_have_attribute("src", "/media/en.mp4")
            if page.locator("main [data-act=render]:enabled").count():
                page.click("[data-act=render]")
                page.wait_for_selector('a[href="/preview/en.mp4"]', timeout=205000)
                response = page.request.get(page.url + "preview/en.mp4")
                assert response.ok and len(response.body()) > 100000
                result["rebuilt_english_bytes"] = len(response.body())
            page.click("#stop")
            page.wait_for_selector("#stop:disabled")
            child[0].terminate()
            child[0].wait(6)
            page.goto("about:blank")
            launch()
            page.wait_for_selector("#stop:disabled")
            assert len(child) == 2
            result["stop_after_restart"] = True
            result["finished"] = now()
        finally:
            for proc in child:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(6)
            browser.close()
    return result


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2))
