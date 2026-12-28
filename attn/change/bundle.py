"""What a builder hands in: a plain zip with feature.json and text files. Read with suspicion, never unpacked blindly."""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

from ..kernel import pack
from ..kernel.errors import Invalid
from .pretend import PERMISSIONS

MOST_FILES, MOST_FILE, MOST_ALL = 60, 512 << 10, 3 << 20
KIT = {"TASK.md", "SDK.md", "try.py", "sample.json", "task.json"}  # the work folder itself may come back with the feature; it is not part of it
TYPES = (".py", ".html", ".js", ".css", ".json", ".md", ".txt", ".svg", ".csv")


def read(path: Path) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/") and not i.filename.endswith((".DS_Store", ".pyc"))]
            if not infos or len(infos) > MOST_FILES + 200 or sum(i.file_size for i in infos) > MOST_ALL * 4:
                raise Invalid("This file is empty or too large for a feature.")
            names = [i.filename for i in infos]
            top = names[0].split("/")[0] + "/"
            cut = len(top) if "feature.json" not in names and all(n.startswith(top) for n in names) else 0
            out: dict[str, bytes] = {}
            for i in infos:
                n = i.filename[cut:]
                if n in KIT or n.startswith("now/"):
                    continue
                if not pack.name_ok(n):
                    raise Invalid(f"The file name “{n[:80]}” is not allowed.")
                with z.open(i) as f:
                    b = f.read(MOST_FILE + 1)
                if len(b) > MOST_FILE:
                    raise Invalid(f"“{n}” is too large. A feature is code and text, at most {MOST_FILE >> 10} KB each.")
                out[n] = b
    except Invalid:
        raise
    except pack.BROKEN as e:
        raise Invalid(f"This file cannot be read as a zip ({type(e).__name__}).") from None
    if len(out) > MOST_FILES or sum(map(len, out.values())) > MOST_ALL:
        raise Invalid("This is too large for a feature.")
    return out


def about(files: dict[str, bytes]) -> dict:
    """The description of the feature, with every field checked."""
    try:
        d = json.loads(files["feature.json"])
    except KeyError:
        raise Invalid("There is no feature.json in it. It says what the feature is and how to check it.") from None
    except (ValueError, UnicodeDecodeError):
        raise Invalid("feature.json cannot be read.") from None
    text = lambda k, n: isinstance(d.get(k), str) and 0 < len(d[k].strip()) <= n
    call = lambda c: isinstance(c, dict) and isinstance(c.get("call"), str) and isinstance(c.get("data", {}), dict)
    bad = [t for ok, t in ((isinstance(d, dict) and d.get("schema") == "attn.feature.v1", "“schema” must be attn.feature.v1"),) if not ok] or [t for ok, t in (
        (isinstance(d.get("id"), str) and re.fullmatch(r"[a-z][a-z0-9-]{1,40}", d["id"]) is not None, "“id” is a short name in small letters"), (text("title", 60), "“title” is missing"), (isinstance(d.get("version"), str) and pack.VERSION.fullmatch(d["version"]) is not None, "“version” looks like 1.0.0"),
        (text("help", 4000), "“help” says in plain words what it does"), (text("changes", 2000), "“changes” says what is new"), (isinstance(d.get("permissions"), list) and all(x in PERMISSIONS for x in d["permissions"]), "“permissions” holds only the known ones"),
        (isinstance(d.get("checks"), list) and len(d["checks"]) <= 100 and all(call(c) and all(call(x) for x in [*c.get("first", []), *([c["then"]] if c.get("then") else [])]) for c in d["checks"]), "“checks” is a list of {criterion, name, call, data, expect}"), ("main.py" in files, "main.py is missing")) if not ok]
    if bad:
        raise Invalid(f"feature.json: {bad[0]}.")
    return {**d, "permissions": sorted(set(d["permissions"]))}
