"""Small helpers for text that a person reads."""
from __future__ import annotations


def cut(s: str, n: int) -> str:
    """At most n characters, ended between two words."""
    s = " ".join((s or "").split())
    if len(s) <= n:
        return s
    t = s[:n - 1]
    return (t[:t.rfind(" ")] if " " in t[n // 2:] else t).rstrip(" ,;:-–") + "…"
