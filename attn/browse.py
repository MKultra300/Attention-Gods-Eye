"""Opens pages in the person's own browser. A page of the app may open one tab for each press; the computer itself opens them all, and no pop-up blocker stands in between."""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time

SAFE = re.compile(r"https://[a-z0-9.-]+/[!-~]{0,8000}")  # pages of the web, nothing else, and no blank or line end in them
WAIT = 5  # seconds that a person waits at most. A browser that runs answers in a fifth of one, and Chrome starts in three
LONG = 120  # seconds after which the rest of a press is given up. Whoever comes back later does not find a heap of pages
BUSY = b"-1712"  # what a Mac says when the browser did not take the page within two seconds. The page is gone then: on a real Mac none of twelve came later (31 December 2026)
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def wsl() -> bool:
    return "microsoft" in platform.release().lower()


def way() -> list[str]:
    """The command of this computer that opens a page, or nothing: a computer without a screen, or Linux inside Windows, where the browser is outside."""
    if sys.platform == "darwin":
        return ["/usr/bin/open"]
    x = shutil.which("xdg-open") if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") else None
    return [x] if x and not wsl() else []


def _mac(cmd: list[str], urls: list[str], no: list) -> None:
    """One command for each page, one after the other, and each again until the browser has it. A browser that is busy, or only starting, takes two pages and no more.
    With one command for all of them, two of four pages never came, in five of twenty starts of Chrome on a real Mac, and nothing said which."""
    end = time.monotonic() + LONG

    def give(by: list[str], u: str) -> bool:
        """False when there is no such browser."""
        while (left := end - time.monotonic()) > 0:
            p = subprocess.Popen([*cmd, *by, u], start_new_session=True, **{**QUIET, "stderr": subprocess.PIPE})
            try:
                said = p.communicate(timeout=left)[1]
            except subprocess.TimeoutExpired:  # macOS asks something first, and nobody answers
                p.stderr.close()
                break
            if not p.returncode or BUSY not in said:
                return not p.returncode
            time.sleep(0.2)
        return True
    for by in (["-b", "com.google.Chrome"], []):  # Chrome first, where the app itself opens too (gateway/install.py), then whatever this Mac uses
        if give(by, urls[0]):
            for u in urls[1:]:
                give(by, u)
            return
    no.append(True)


def pages(urls: list[str]) -> None:
    """All of them, in this order. Raises OSError when nothing can be opened."""
    if bad := [u for u in urls if not SAFE.fullmatch(u)]:
        raise ValueError(f"This is not a page of the web: {bad[0][:80]!r}")
    if not (cmd := way()):
        raise OSError("This computer has no browser of its own here.")
    if sys.platform == "darwin":
        t = threading.Thread(target=_mac, args=(cmd, urls, no := []), daemon=True)
        t.start()
        t.join(WAIT)  # the browser may be starting, or macOS asks something first: the pages follow by themselves
        if no:
            raise OSError("No browser could be opened.")
        return
    for i, u in enumerate(urls):
        p = subprocess.Popen([*cmd, u], start_new_session=True, **QUIET)
        try:
            if p.wait(1.5 if i == 0 else 0.05):  # it answers at once when it finds no browser, and stays when it has to start one
                raise OSError("No browser could be opened.")
        except subprocess.TimeoutExpired:
            pass
