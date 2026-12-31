"""Opens pages in the person's own browser. A page of the app may open one tab for each press; the computer itself opens them all, and no pop-up blocker stands in between."""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys

SAFE = re.compile(r"https://[a-z0-9.-]+/[!-~]{0,8000}")  # pages of the web, nothing else, and no blank or line end in them
WAIT = 5  # seconds. A browser that runs answers in a fifth of one, and Chrome starts in three
SLOW = b"-1712"  # what a Mac says when the browser was too busy to answer. The pages open all the same, and a second try would open them twice
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def wsl() -> bool:
    return "microsoft" in platform.release().lower()


def way() -> list[str]:
    """The command of this computer that opens a page, or nothing: a computer without a screen, or Linux inside Windows, where the browser is outside."""
    if sys.platform == "darwin":
        return ["/usr/bin/open"]
    x = shutil.which("xdg-open") if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") else None
    return [x] if x and not wsl() else []


def pages(urls: list[str]) -> None:
    """All of them, in this order. Raises OSError when nothing can be opened."""
    if bad := [u for u in urls if not SAFE.fullmatch(u)]:
        raise ValueError(f"This is not a page of the web: {bad[0][:80]!r}")
    if not (cmd := way()):
        raise OSError("This computer has no browser of its own here.")
    if sys.platform == "darwin":
        for by in (["-b", "com.google.Chrome"], []):  # Chrome first, where the app itself opens too (gateway/install.py), then whatever this Mac uses
            p = subprocess.Popen([*cmd, *by, *urls], start_new_session=True, **{**QUIET, "stderr": subprocess.PIPE})
            try:
                said = p.communicate(timeout=WAIT)[1]
            except subprocess.TimeoutExpired:  # the browser is starting, or macOS asks something first: the pages come after that
                p.stderr.close()
                return
            if not p.returncode or SLOW in said:
                return
        raise OSError("No browser could be opened.")
    for i, u in enumerate(urls):
        p = subprocess.Popen([*cmd, u], start_new_session=True, **QUIET)
        try:
            if p.wait(1.5 if i == 0 else 0.05):  # it answers at once when it finds no browser, and stays when it has to start one
                raise OSError("No browser could be opened.")
        except subprocess.TimeoutExpired:
            pass
