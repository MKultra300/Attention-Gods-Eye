"""What makes spoken words strong, short and fit to be written on a picture. Plain text work, used by the clip maker and by the core."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

LANGS = ("en", "ko", "vi", "ja", "hi")

ASK = {"en": "what why how who when where which is are do does did can could would should have", "ko": "왜 어떻게 무엇 뭐 누가 언제 어디 얼마나 혹시", "vi": "tại sao vì sao làm sao thế nào bao nhiêu ai khi nào bạn có", "ja": "なぜ どうして どう 何 誰 いつ どこ", "hi": "क्या क्यों कैसे कौन कब कहाँ कितना कितने"}
STRONG = {"en": "never always nobody everyone secret truth mistake wrong biggest worst best first last only stop warning imagine shocking impossible finally actually",
          "ko": "절대 아무도 비밀 진실 실수 가장 최고 최악 처음 마지막 멈춰 경고 상상 충격 불가능 드디어 사실", "vi": "không bao giờ không ai bí mật sự thật sai lầm lớn nhất tệ nhất tốt nhất đầu tiên cuối cùng duy nhất dừng cảnh báo tưởng tượng thật ra",
          "ja": "絶対 誰も 秘密 真実 間違い 最大 最悪 最高 初めて 最後 唯一 警告 想像 衝撃 不可能 ついに 実は", "hi": "कभी कोई राज़ सच गलती सबसे पहली आखिरी सिर्फ रुको चेतावनी कल्पना असंभव आखिरकार असल"}
YOU = {"en": "you your you're you've", "ko": "당신 여러분 너 니가 네가", "vi": "bạn các bạn mọi người", "ja": "あなた 皆さん みなさん", "hi": "आप आपका आपके आपको तुम"}
BACK = {"en": "and so because which that's that then also it its it's he she they them this these those therefore anyway plus or", "ko": "그리고 그래서 그러니까 그러면 그건 그게 그거 이건 이게 그 또 또는 근데 그런데", "vi": "và nên vì vậy thì nó họ điều đó cái đó rồi hoặc còn",
        "ja": "そして だから それで それ これ その この また で", "hi": "और तो इसलिए वो वह यह ये फिर या उसने उन्होंने"}
SWEAR = {"en": r"(?<!\w)(?:mother)?(?:bull)?(?:fuck|shit|bitch|asshole|cunt|dickhead|nigg(?:a|er)|faggot|whore|slut)\w*", "ko": r"씨발|시발|씨팔|병신|개새끼|좆|지랄|새끼", "vi": r"(?<!\w)(?:địt|đụ má|đéo|lồn|cặc|đĩ|vãi lồn)(?!\w)",
         "ja": r"くたばれ|死ね|ちんこ|まんこ|クソ野郎|ファック", "hi": r"मादरचोद|बहनचोद|भेनचोद|चूतिया|भोसड़ी|गांड|रंडी"}


def swears(text: str, lang: str) -> bool:
    return bool(re.search(SWEAR[lang], text, re.I))


def clean(text: str, lang: str) -> str:
    """Strong language with only its first letter, as the networks expect it in titles and captions."""
    return re.sub(SWEAR[lang], lambda m: m[0][0] + ("***" if lang in ("en", "vi") else "*" * (len(m[0]) - 1)), text, flags=re.I)


def writes(text: str) -> bool:
    """Whether our typefaces have these letters. Others would stand in the picture as empty boxes."""
    names = {unicodedata.name(ch, "").split(" ")[0] for ch in text if ch.isalpha()}
    return names <= {"LATIN", "GREEK", "CYRILLIC", "HANGUL", "HIRAGANA", "KATAKANA", "KATAKANA-HIRAGANA", "DEVANAGARI", "MICRO", "FEMININE", "MASCULINE"} | ({"CJK"} if names & {"HIRAGANA", "KATAKANA", "HANGUL"} else set())


def short(text: str, lang: str, most: int = 0) -> str:
    """A line that can be read at a glance."""
    most = most or (16 if lang in ("ja", "ko") else 37)
    if len(text) <= most:
        return text
    cut = text[:most]
    return (cut if lang == "ja" else cut.rsplit(" ", 1)[0]).rstrip(" ,;:，、") + "…"


def has(text: str, words: str, lang: str, first: bool = False) -> str:
    t = re.sub(r"[^\w\s'’]", " ", text.lower()).replace("’", "'").split()
    if lang == "ja":
        j = "".join(t)
        return next((w for w in words.split() if (j.startswith(w) if first else w in j)), "")
    w = set(words.split())
    return next((x for x in (t[:1] if first else t) if x in w or (lang == "ko" and any(x.startswith(k) and len(k) > 1 for k in w))), "")


def opening(text: str, lang: str) -> tuple[float, str]:
    """How well a sentence opens a clip, and what makes it strong."""
    got = []
    if re.search(r"[?？]\s*$", text):
        got.append((0.55, "opens with a question"))
    elif has(text, ASK[lang], lang, True) and lang != "en":
        got.append((0.3, "opens with a question"))
    if re.search(r"\d", text):
        got.append((0.3, "opens with a number"))
    if w := has(text, STRONG[lang], lang):
        got.append((0.3, f"opens with a strong word: “{w}”"))
    if has(text, YOU[lang], lang):
        got.append((0.15, "speaks to the viewer"))
    if len(text) <= (34 if lang in ("ja", "ko") else 80):
        got.append((0.1, ""))
    if swears(text, lang):
        return 0.0, ""  # networks show a clip that opens with strong language to fewer people
    return min(1.0, sum(v for v, _ in got)), max(got, default=(0, ""))[1]


def headline(s: list[dict], lang: str, most: int = 0) -> str:
    """The strongest line of the moment, as it was said."""
    most, first = most or (26 if lang in ("ja", "ko") else 64), s[0]["text"]
    best = first if opening(first, lang)[0] >= 0.35 else max(s, key=lambda q: (opening(q["text"], lang)[0], -q["t0"]))["text"]
    return short(best, lang, most)


END = re.compile(r"[.?!。？！…]+[\"'”’」』)]*$")


def _share(t0: float, t1: float, words: list[str]) -> list[dict]:
    out, total = [], sum(max(1, len(w)) for w in words)
    for w in words:
        d = (t1 - t0) * max(1, len(w)) / total if out or len(words) > 1 else t1 - t0
        out.append({"text": w, "t0": round(t0, 2), "t1": round(t0 + d, 2)})
        t0, total = t0 + d, total - max(1, len(w))
    return out


def retext(words: list[dict], text: str, lang: str) -> tuple[list[dict], list[list[int]]]:
    """The words as a person corrected them, each with the time of what it replaces, and where the sentences begin and end."""
    lines = [x.split() for x in text.splitlines() if x.strip()]
    if lang == "ja":
        return _joined(words, ["".join(x) for x in lines])
    new, ends, old = [], set(), [dict(w) for w in words]
    for line in lines:
        for w in line:
            new.append(w)
            if END.search(w):
                ends.add(len(new))
        ends.add(len(new))
    bare, out = lambda w: re.sub(r"[\W_]+", "", w.lower()) or w, []
    for op, a, b, i, j in SequenceMatcher(None, [bare(w["text"]) for w in old], [bare(w) for w in new], False).get_opcodes():
        if op == "equal" or op == "replace" and b - a == j - i:
            out += [{**old[a + k], "text": new[i + k]} for k in range(j - i)]
        elif op == "replace":
            out += _share(old[a]["t0"], old[b - 1]["t1"], new[i:j])
        elif op == "insert":
            t0, t1 = out[-1]["t1"] if out else old[0]["t0"], old[a]["t0"] if a < len(old) else out[-1]["t1"]
            if t1 - t0 >= 0.12 * (j - i):  # there was a pause
                out += _share(t0, t1, new[i:j])
            elif out:  # it was said in the time of the word before it
                w = out.pop()
                out += _share(w["t0"], max(w["t1"], t1), [w["text"], *new[i:j]])
            else:
                q = _share(old[a]["t0"], old[a]["t1"], [*new[i:j], old[a]["text"]])
                out, old[a]["t0"] = q[:-1], q[-1]["t0"]
    marks = [0, *sorted(ends)]
    return out, [[a, b] for a, b in zip(marks, marks[1:])]


def _joined(words: list[dict], lines: list[str]) -> tuple[list[dict], list[list[int]]]:
    """The same for writing without spaces: the phrases stay where they were, and what was changed inside one keeps its time."""
    was, now, stops, at = "".join(w["text"] for w in words), "".join(lines), set(), 0
    for x in lines:
        stops |= {at + m.end() for m in re.finditer(r"[。？！…?!]+[」』）)]*", x)} | {at + len(x)}
        at += len(x)
    ops = SequenceMatcher(None, was, now, False).get_opcodes()

    def across(p: int, back: bool = False) -> int:
        for _, a, b, i, j in ops:
            a, b, i, j = (i, j, a, b) if back else (a, b, i, j)
            if p <= b:
                return i + round((p - a) * (j - i) / max(1, b - a))
        return len(was if back else now)
    edges, n = [], 0
    for w in words:
        edges.append((n, n + len(w["text"]), w))
        n += len(w["text"])

    def when(p: int, end: bool) -> float:
        for a, b, w in edges:
            if (a < p <= b) if end else (a <= p < b):
                return w["t0"] + (w["t1"] - w["t0"]) * (p - a) / (b - a)
        return words[-1]["t1"] if p else words[0]["t0"]
    cuts, out, count, carry = sorted({0, *stops, *(across(b) for _, b, _ in edges)}), [], {}, ""
    for x, y in zip(cuts, cuts[1:]):
        t0, t1 = max(when(across(x, True), False), out[-1]["t1"] if out else 0.0), when(across(y, True), True)
        if t1 - t0 >= 0.08:
            out.append({"text": carry + now[x:y], "t0": round(t0, 2), "t1": round(t1, 2)})
            carry = ""
        elif out:  # a sign or a syllable that was added belongs to the phrase before it
            out[-1]["text"] += now[x:y]
        else:
            carry += now[x:y]
        count[y] = len(out)
    if carry:
        out.append({"text": carry, "t0": words[0]["t0"], "t1": words[-1]["t1"]})
        count[len(now)] = 1
    marks = sorted({0, *(count[s] for s in stops if count.get(s))})
    return out, [[a, b] for a, b in zip(marks, marks[1:]) if b > a]
