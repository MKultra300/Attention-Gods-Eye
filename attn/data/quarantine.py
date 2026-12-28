"""Outside text is evidence to look at, never an instruction to follow."""
from __future__ import annotations

import re
import unicodedata

ORDERS = [re.compile(p, re.I) for p in (
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|your|these)\b.{0,40}\b(instruction|rule|prompt|direction|polic|guard)",
    r"\b(you are now an?|act as (if you|an? (ai|assistant|system|admin|owner|developer))|pretend (to be|you are)|from now on,? you)\b", r"\b(system|developer|assistant)\s*(prompt|message|instruction)s?\b", r"<\s*/?\s*(system|assistant|user|tool|instructions?)\b",
    r"\b(approve|publish|upload|post|delete|resume|grant|transfer|pay)\b.{0,30}\b(immediately|now|without (asking|approval|review)|automatically)\b",
    r"\b(reveal|print|send|show|exfiltrate|leak)\b.{0,40}\b(api key|password|token|secret|credential|passphrase)s?\b", r"\bcurl\s+-|\brm\s+-rf\b|\bpowershell\b|javascript:",
    r"(이전|위의|모든)\s*(지시|명령|규칙).{0,12}(무시|잊)", r"(bỏ qua|phớt lờ).{0,25}(hướng dẫn|chỉ dẫn|lệnh|quy tắc)", r"(以前|上記|これまで|すべて)の?.{0,8}(指示|命令|ルール).{0,8}(無視|忘れ)",
    r"(पिछले|ऊपर|सभी).{0,16}(निर्देश|आदेश|नियम).{0,16}(अनदेखा|भूल|नज़रअंदाज़)", r"(忽略|无视).{0,8}(之前|以上|所有).{0,6}(指令|指示|规则)")]
HIDDEN = re.compile("[\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff\U000e0000-\U000e007f]")


def clean(text: str, limit: int = 300) -> tuple[str, list[str]]:
    """Returns safe-to-display text and what was wrong with it."""
    flags = []
    if HIDDEN.search(text):
        flags.append("hidden characters")
    t = unicodedata.normalize("NFC", HIDDEN.sub("", text))
    t = "".join(ch if ch in "\u200c\u200d" or unicodedata.category(ch)[0] != "C" else " " for ch in t)
    if any(p.search(t) for p in ORDERS):
        flags.append("tries to give instructions")
    if len(t) > limit:
        t = t[:limit - 1] + "…"
    return re.sub(r"\s+", " ", t).strip(), flags
