"""Brings the newest version of the app from the place the app came from, when the owner has said yes to it. Standard library only.

It is the installation line once more, without the terminal: the same address, the same installer, the same way back when the new version
does not answer. It runs beside the app and not inside it, because it has to go on while the app is stopped and replaced.

  python -m gateway.renew --root <program> --home <work> --id <request> --want <version>

What happens stands in <home>/gateway/renew.json, everything the installer says in <home>/gateway/log/renew.log."""
from __future__ import annotations

import argparse
import errno
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from urllib.parse import urlsplit

from . import pack, parts
from .install import Place, service
from .parts import Bad
from .releases import load, save

ROOM, FILES, TRIES, PAUSES = 400 << 20, 20_000, 4, (1, 3, 9)  # no version needs more than that, unpacked
NEEDED = ("VERSION", "install.sh", "attn/brand.py", "web/index.html", "gateway/__main__.py", "gateway/install.py")
LINE = "Run the installation line again instead: it brings the newest version over this one, and your work stays."


def source(file: Path) -> dict:
    """Where this app came from, as its own list of parts says."""
    parts.listed(file)
    return json.loads(Path(file).read_text("utf-8"))["source"]


# asking -------------------------------------------------------------------------------------------------------------------------------
def _safe(url: str) -> str:
    """Only over a closed line. A computer may talk to itself without one, which the tests do."""
    u = urlsplit(url)
    if u.scheme != "https" and not (u.scheme == "http" and u.hostname == "127.0.0.1"):
        raise Bad("The address of the newest version is not a safe one, so it was not used.")
    return url


class _Closed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, _safe(newurl))


def _open(url: str, wait: float = 20):
    """The answer, or nothing when there is no such thing at this address."""
    host = urlsplit(_safe(url)).hostname
    try:
        return urllib.request.build_opener(_Closed()).open(urllib.request.Request(url, headers={"User-Agent": "media-desk/1.0", "Accept-Encoding": "identity"}), timeout=wait)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (404, 410):
            return None
        raise Bad(f"{host} answered {e.code}.", True) from None
    except (OSError, http.client.HTTPException):
        raise Bad(f"{host} cannot be reached. Is this computer connected to the internet?", True) from None


def _text(url: str, cap: int) -> str | None:
    r = _open(url)
    if r is None:
        return None
    with r:
        try:
            return r.read(cap + 1)[:cap + 1].decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):
            raise Bad(f"The line to {urlsplit(url).hostname} broke.", True) from None


def _version(text: str) -> str:
    """Three numbers and nothing else. Empty when it is something else."""
    return text.strip() if re.fullmatch(r"\d{1,6}\.\d{1,6}\.\d{1,6}", text.strip()) else ""


def look(d: dict, have: str) -> dict:
    """The newest version there, and what is new in it for somebody who uses `have`."""
    for ref in d["refs"]:
        at = {"repo": d["repo"], "ref": ref}
        t = _text(d["version"].format(**at), 40)
        if t is None:
            continue
        if not (v := _version(t)):
            raise Bad(f"{urlsplit(d['version']).hostname} gave an answer that is no version.")
        try:
            new = _text(d["news"].format(**at), 200_000) or ""
        except Bad:
            new = ""
        return {"version": v, "ref": ref, "news": _news(new, have)}
    raise Bad("There is nothing at the address this app came from any more.")


def _news(text: str, have: str) -> list[str]:
    """The points under every version that is newer than the one in use."""
    out, on = [], False
    for line in text.splitlines():
        if m := re.fullmatch(r"##\s+(\d+\.\d+\.\d+)\s*", line):
            on = pack.version(m[1]) > pack.version(have)
        elif on and (m := re.match(r"\*\s+(\S.*)", line)):
            out.append(re.sub(r"\*\*|`", "", m[1])[:300])
    return out[:12]


# bringing -----------------------------------------------------------------------------------------------------------------------------
def tell(home: Path, aid: str, want: str, phase: str, text: str = "") -> None:
    """What the app shows meanwhile, and what it writes down afterwards."""
    save(Path(home) / "gateway/renew.json", {"id": aid, "version": want, "phase": phase, "text": text[:600], "at": time.time_ns() // 1_000_000})


def _fetch(d: dict, to: Path, pause: Callable[[float], Any]) -> None:
    """The whole program as one file. Its size is not known before, so a broken line begins again."""
    why: Bad | None = None
    for n in range(TRIES):
        if n:
            pause(PAUSES[n - 1])
        for ref in d["refs"]:
            url = d["archive"].format(repo=d["repo"], ref=ref)
            try:
                r = _open(url, 60)
                if r is None:
                    continue
                with r, open(to, "wb") as w:
                    size, have = r.headers.get("Content-Length", ""), 0
                    while b := r.read(1 << 18):
                        have += len(b)
                        if have > ROOM:
                            raise Bad("What stands at the address is too large to be this app, so it was not used.")
                        w.write(b)
                    if not size.isdigit() or have == int(size):
                        return
                    why = Bad(f"The line to {urlsplit(url).hostname} broke.", True)
            except Bad as e:
                if not e.again:
                    raise
                why = e
            except (OSError, http.client.HTTPException) as e:
                why = parts._full(e) if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EDQUOT) else Bad(f"The line to {urlsplit(url).hostname} broke.", True)
            break
        else:
            raise Bad("There is nothing at the address this app came from any more.")
    raise why or Bad("The new version did not arrive.")


def _unpack(file: Path, to: Path) -> None:
    """Files and folders only, every one inside of `to`."""
    size = n = 0
    try:
        with tarfile.open(file, "r:gz") as t:
            for m in t:
                name = PurePosixPath(*PurePosixPath(m.name).parts[1:])
                if not name.parts:
                    continue
                size, n = size + m.size, n + 1
                if not (m.isreg() or m.isdir()) or ".." in name.parts or m.name.startswith("/") or size > ROOM or n > FILES:
                    raise Bad("What arrived is not this app as it should be, so it was not used.")
                m.name = str(name)
                t.extract(m, to, filter="data")
    except (tarfile.TarError, EOFError, ValueError):
        raise Bad("What arrived is not this app as it should be, so it was not used.") from None


def _slug(folder: Path) -> str:
    m = re.search(r'^SLUG\s*=\s*"([^"]+)"', (folder / "attn/brand.py").read_text("utf-8"), re.M)
    return m[1] if m else ""


def _same(app: Path, want: str) -> str:
    """It is this app, complete, and at least the version the owner said yes to."""
    from attn.brand import SLUG
    if any(not (app / n).is_file() for n in NEEDED) or _slug(app) != SLUG:
        raise Bad("What arrived is not this app as it should be, so it was not used.")
    v = _version((app / "VERSION").read_text("utf-8", "replace")[:60])
    if not v:
        raise Bad("What arrived has no version, so it was not used.")
    if pack.version(v) < pack.version(want):
        raise Bad(f"The address still gives version {v}. Try again in some minutes.", True)
    return v


def _reason(out: str) -> str:
    """The installer puts an empty line before what the person has to know."""
    after = out.partition("\n\n")[2].strip() or out.strip()[-300:]
    return " ".join(after.split("\n\n")[0].split()) or "The installer gave up without a reason."


def bring(d: dict, root: Path, home: Path, aid: str, want: str, pause: Callable[[float], Any] = time.sleep) -> None:
    """Fetch it, look at it, and let its own installer do the rest."""
    box, log = Path(root) / ".source-new", Path(home) / "gateway/log/renew.log"
    v = want
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        tell(home, aid, want, "fetching")
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir(parents=True)
        _fetch(d, box / "program.tar.gz", pause)
        _unpack(box / "program.tar.gz", box / "program")
        v = _same(box / "program", want)
        tell(home, aid, v, "installing")
        env = {k: x for k, x in os.environ.items() if not k.startswith(("PYTHON", "ATTN_"))} | {"ATTN_ROOT": str(root)}
        r = subprocess.run(["/bin/bash", str(box / "program/install.sh"), "--no-browser"], cwd="/", env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=3600)
        with open(log, "a", encoding="utf-8") as w:
            w.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} version {v}\n{r.stdout}\n")
        tell(home, aid, v, *(("done",) if not r.returncode else ("failed", _reason(r.stdout))))
    except Bad as e:
        tell(home, aid, v, "failed", e.text)
    except (OSError, subprocess.SubprocessError) as e:
        tell(home, aid, v, "failed", f"The new version could not be put in place ({e.strerror if isinstance(e, OSError) and e.strerror else type(e).__name__}).")
    finally:
        shutil.rmtree(box, ignore_errors=True)


def ready(base: Path, home: Path, by: Callable[[Place], Any] = service) -> Callable[[str, str], str] | None:
    """How the supervisor starts all of this: (request, version) -> what is in the way. Nothing when no installer put the app here."""
    base, home = Path(base).resolve(), Path(home).resolve()
    root = base.parent
    a = load(root / "installed.json") or {}
    if a.get("schema") != "attn.installed.v1" or Path(a.get("home") or "/").resolve() != home:
        return None

    def go(aid: str, want: str) -> str:
        own = base / ".venv/bin/python"
        cmd = [str(own) if own.exists() else sys.executable, "-P", "-m", "gateway.renew", "--root", str(root), "--home", str(home), "--id", aid, "--want", want]
        (home / "gateway/log").mkdir(parents=True, exist_ok=True)
        tell(home, aid, want, "fetching")
        if by(Place(root, home, Path.home(), env=dict(os.environ))).apart(cmd, home / "gateway/log/renew.log", {"PYTHONPATH": str(base), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}):
            return ""
        why = f"This computer does not let the app renew itself. {LINE}"
        tell(home, aid, want, "failed", why)
        return why
    return go


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="renew", description="Brings the newest version of the app. The app starts this by itself.")
    for n in ("--root", "--home"):
        a.add_argument(n, type=Path, required=True)
    for n in ("--id", "--want"):
        a.add_argument(n, required=True)
    o = a.parse_args(argv)
    parts.trust()
    bring(source(Path(__file__).resolve().parents[1] / "packaging/parts.json"), o.root, o.home, o.id, o.want)
    return 0


if __name__ == "__main__":
    sys.exit(main())
