"""A changed program needs a higher number: an installation only takes over a program whose number is higher than its own.

    python3 checks/number.py [the commit to compare with, HEAD~1 without one]"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


ABOUT = ("VERSION", "checks/evidence.json", "docs/PLAN.md")  # these say something about the program and are not it


def parts() -> tuple[str, ...]:
    """What gateway/releases.py counts as the program, read without starting it: this check runs with any Python."""
    for n in ast.parse((ROOT / "gateway/releases.py").read_text("utf-8")).body:
        if isinstance(n, ast.Assign) and "PARTS" in [getattr(t, "id", "") for t in n.targets]:
            return ast.literal_eval(n.value)
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Tuple):
            for t, v in zip(n.targets[0].elts, n.value.elts):
                if getattr(t, "id", "") == "PARTS":
                    return ast.literal_eval(v)
    raise SystemExit("gateway/releases.py does not say what belongs to the program.")


def problem(old: str, new: str, changed: list[str], program: tuple[str, ...]) -> str:
    """Empty when all is well."""
    n = lambda v: tuple(map(int, v.split(".")))
    mine = [f for f in changed if f.split("/")[0] in program and f not in ABOUT]
    if mine and n(new) <= n(old):
        return f"{len(mine)} files of the program changed (the first: {mine[0]}), but its number is still {new}. Raise VERSION above {old}."
    return ""


def main(since: str) -> int:
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    old = git("show", f"{since}:VERSION")
    if old.returncode:
        print("There is no earlier version to compare with.")
        return 0
    why = problem(old.stdout.strip(), (ROOT / "VERSION").read_text().strip(), git("diff", "--name-only", since, "HEAD").stdout.split("\n"), parts())
    print(why or "The number fits.")
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "HEAD~1"))
