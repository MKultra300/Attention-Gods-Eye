"""Turns an hour of world headlines into counted topics per language. Deterministic: the same files always give the same counts."""
from __future__ import annotations

import gzip
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

from ..data.quarantine import clean
from ..kernel.clock import HOUR, MINUTE

LANGS = ("en", "ko", "vi", "ja", "hi")
STOP = {
    "en": set("a an the and or but if then than that this these those of in on at to for from by with without into over under after before as is are was were be been being it its he she they we you i his her their our your my "
              "not no yes new news says say said will would can could may might must should has have had do does did how why what when where who which all more most one two three first last amid against about up down out off "
              "vs via per just now today day week year years time live update updates report reports top best get gets here there it's he's s t re ll ve us".split()),
    "vi": set("và của là ở trong một các những có từ đến cho với không sẽ thì mà để bị được rất hơn vào khi này đó nào gì ra lên về tại do người ngày năm sau trước trên dưới nhiều mới nhất như vì sao thế khiến phải đã đang cũng".split()),
    "hi": set("का की के में से और या पर है हैं को ने यह वह एक तक भी नहीं इस उस था थे थी हो होगा होगी गया गई गए कर करने किया क्या कैसे क्यों कब साथ बाद पहले लिए अब जानें देखें बड़ी बड़ा".split()),
    "ko": set("오늘 내일 올해 지난 위해 대한 통해 관련 이후 이번 최대 최고 첫 또 더 속보 단독 종합 포토 영상 사진 기자 뉴스 있다 없다 한다 했다 된다 것".split()),
    "ja": set("今日 明日 今年 最新 速報 写真 動画 画像 記事 新聞 日本経済新聞 毎日新聞 ニュース 発表 開始 公開 紹介 解説 詳細 一覧".split())}
KO_TAIL = re.compile(r"(에서는|에서도|으로는|에게서|이라고|라고|에서|에게|으로|까지|부터|보다|처럼|이나|하고|하는|한다|했다|된다|은|는|이|가|을|를|의|에|로|와|과|도|만)$")
CATEGORY = {  # small, readable word lists; anything unmatched is "other"
    "space": "aurora auroras northern-lights solar sunspot geomagnetic nasa spacex supermoon full-moon meteor meteors comet asteroid eclipse galaxy telescope astronaut astronauts satellite satellites jupiter solstice stargazers space-station "
             "오로라 태양 흑점 달 보름달 슈퍼문 유성우 혜성 소행성 일식 월식 우주 위성 로켓 화성 누리호 천문 "
             "cực-quang mặt-trăng siêu-trăng mặt-trời sao-băng sao-chổi nhật-thực nguyệt-thực vũ-trụ vệ-tinh tên-lửa thiên-văn hành-tinh "
             "オーロラ 満月 スーパームーン 太陽 流星群 彗星 小惑星 日食 月食 宇宙 衛星 ロケット 火星 天文 惑星 "
             "चंद्रमा चाँद चांद पूर्णिमा सुपरमून सूरज सूर्य उल्का धूमकेतु ग्रहण अंतरिक्ष इसरो उपग्रह रॉकेट मंगल खगोल",
    "weather": "storm storms blizzard snow snowfall hurricane typhoon cyclone flood floods flooding heatwave weather tornado tornadoes rain wildfire wildfires earthquake volcano tsunami "
               "태풍 폭설 한파 눈 비 폭우 홍수 지진 날씨 기온 화산 대설 bão mưa lũ động-đất thời-tiết rét không-khí-lạnh nắng-nóng núi-lửa ngập "
               "台風 大雪 寒波 地震 天気 豪雨 気温 噴火 津波 雪 तूफान बारिश बाढ़ भूकंप ठंड मौसम कोहरा बर्फबारी शीतलहर",
    "science": "scientists study researchers research physics fossil dinosaur species ocean climate biology chemistry discovery archaeologists quantum "
               "연구 과학 연구팀 화석 기후 발견 nghiên-cứu khoa-học hóa-thạch khí-hậu phát-hiện 研究 科学 化石 気候 発見 वैज्ञानिक शोध अध्ययन जलवायु खोज",
    "technology": "ai artificial-intelligence chip chips robot robots software apple google microsoft openai nvidia iphone android quantum-computer 인공지능 반도체 로봇 삼성전자 애플 trí-tuệ-nhân-tạo công-nghệ robot chip 人工知能 半導体 ロボット एआई तकनीक स्मार्टफोन रोबोट",
    "sport": "match cup league goal nfl nba football soccer cricket olympic tennis coach player win wins final 축구 야구 경기 감독 선수 리그 bóng-đá trận-đấu cầu-thủ hlv 野球 サッカー 試合 選手 監督 क्रिकेट मैच टीम खिलाड़ी आईपीएल",
    "politics": "president minister election government parliament senate trump congress vote court party 대통령 국회 선거 장관 탄핵 정부 의원 chính-phủ bầu-cử tổng-thống quốc-hội 首相 選挙 政府 国会 大臣 चुनाव सरकार मंत्री प्रधानमंत्री भाजपा कांग्रेस",
    "harm": "killed dead death murder shooting attack war bomb rape abuse suicide crash victims injured arrested missile strike 사망 살인 숨져 전쟁 공격 체포 사고 tử-vong giết tai-nạn chiến-tranh bắt-giữ 死亡 殺人 事故 逮捕 戦争 मौत हत्या हमला युद्ध गिरफ्तार हादसा"}
LEX = {w.replace("-", " "): k for k, v in CATEGORY.items() for w in v.split()}
QUESTIONS = {  # which everyday question do the headlines leave open
    "when": r"\b(tonight|tomorrow|today|when|\d{1,2} ?(am|pm|a\.m\.|p\.m\.))\b|오늘|내일|언제|밤|tối nay|ngày mai|khi nào|hôm nay|今夜|明日|いつ|आज|कल|कब",
    "where": r"\b(where|states?|map|near|across|in (the )?[A-Z])|어디|지역|ở đâu|tại|どこ|各地|कहाँ|कहां|में",
    "how likely": r"\b(chance|likely|odds|percent|%|forecast)|가능성|확률|khả năng|確率|可能性|संभावना",
    "why": r"\b(why|because|cause[sd]?|explain)|왜|이유|vì sao|nguyên nhân|なぜ|理由|क्यों|कारण"}


def parse(body: bytes) -> list[dict]:
    """One monitor file: gzip of one JSON object per line."""
    out = []
    for line in gzip.decompress(body).decode("utf-8", "replace").splitlines():
        try:
            r = json.loads(line)
            out.append({"at": int(datetime.fromisoformat(r["date"].replace("Z", "+00:00")).timestamp() * 1000), "url": r["url"], "domain": r["domain"].lower(), "title": r["title"], "lang": r["lang"]})
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def file_names(hour: int) -> list[str]:
    return [datetime.fromtimestamp((hour + m * MINUTE) / 1000, timezone.utc).strftime("%Y%m%d%H%M00.gal.json.gz") for m in range(60)]


def terms(title: str, lang: str) -> set[str]:
    t = re.split(r"\s[|\-–—:]\s(?=[^|\-–—]{2,28}$)", title)[0]  # drop the outlet's name at the end
    if lang == "ja":
        return {w for w in re.findall(r"[\u4e00-\u9fff々]{2,6}|[ァ-ヴー]{3,}|[A-Za-z][A-Za-z0-9]{1,}", t) if w not in STOP["ja"]}
    if lang == "ko":
        w = [KO_TAIL.sub("", x) if len(x) > 2 else x for x in re.findall(r"[가-힣]{2,}|[A-Za-z][A-Za-z0-9]{1,}", t)]
        w = [x for x in w if len(x) >= 2 and x not in STOP["ko"]]
        return set(w) | {f"{a} {b}" for a, b in zip(w, w[1:])}
    w = [x.lower() for x in re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", t)] if lang != "hi" else re.findall(r"[\u0900-\u097f]+", t)
    keep = [x if x not in STOP[lang] and len(x) > 1 else "" for x in w]
    two = {f"{a} {b}" for a, b in zip(keep, keep[1:]) if a and b}
    if lang == "vi":
        return two | {f"{a} {b} {c}" for a, b, c in zip(keep, keep[1:], keep[2:]) if a and b and c}
    return two | {x for x in keep if len(x) > 2}


def category(title: str, lang: str) -> str:
    """Whole words only. Korean words are compared without their endings; Japanese needs at least two characters."""
    low = " " + re.sub(r"[^\w\u0900-\u097f]+", " ", title.lower()) + " "
    if lang == "ko":
        words = {KO_TAIL.sub("", w) if len(w) > 2 else w for w in low.split()} | set(low.split())
        found = [k for w, k in LEX.items() if w in words]
    elif lang == "ja":
        found = [k for w, k in LEX.items() if (len(w) > 1 and w in low if not w.isascii() else f" {w} " in low)]
    else:
        found = [k for w, k in LEX.items() if f" {w} " in low]
    hits = Counter(found)
    if hits["harm"]:
        return "harm"  # tragedies are never raw material for a hook
    return hits.most_common(1)[0][0] if hits else "other"


def norm(title: str) -> str:
    return re.sub(r"[\W_]+", "", title.lower())[:60]


def count(rows: list[dict], lang: str, keep: int = 260, min_domains: int = 3) -> list[dict]:
    """Topics of one hour in one language: how many separate reports, how many outlets, and the most typical headline.

    A headline that a chain of papers copies counts at most twice, otherwise one press release would look like a wave."""
    seen, arts = set(), []
    for r in rows:
        k = (r["domain"], norm(r["title"]))
        if r["lang"] != lang or len(r["title"]) < 8 or k in seen:
            continue
        seen.add(k)
        arts.append(r)
    where, words, head = defaultdict(list), [terms(r["title"], lang) for r in arts], [norm(r["title"]) for r in arts]
    for i, ts in enumerate(words):
        for t in ts:
            where[t].append(i)
    scored = []
    for t, ix in where.items():
        if len({arts[i]["domain"] for i in ix}) >= min_domains:
            copies = Counter(head[i] for i in ix)
            scored.append((sum(min(2, n) for n in copies.values()) * (1 + 0.35 * t.count(" ")), t, ix, copies))
    scored.sort(key=lambda q: (-q[0], q[1]))
    out, used = [], []
    for _, t, ix, copies in scored[:keep * 6]:
        s = set(ix)
        twin = next((o for o, os_ in used if len(s & os_) >= 0.6 * min(len(s), len(os_))), None)
        if twin is not None:  # the same articles under another word
            twin["also"].append(t) if len(twin["also"]) < 8 else None
            continue
        ix = sorted(ix, key=lambda i: (arts[i]["at"], arts[i]["url"]))
        one, reports = list({head[i]: i for i in reversed(ix)}.values()), sum(min(2, n) for n in copies.values())
        mates = Counter()
        for i in one:
            for m in set(words[i]):
                if m != t and t not in m.split() and m not in t.split():
                    mates[m] += min(2, copies[head[i]])
        if (mates.most_common(1)[0][1] if mates else 0) < 0.4 * reports:
            continue  # a common word, not a topic: its headlines have nothing else in common
        cats = Counter(category(arts[i]["title"], lang) for i in one)
        cat = "harm" if cats["harm"] * 4 > len(one) else next((k for k, n in cats.most_common() if k not in ("other", "harm") and n * 2 >= len(one)), "other")
        fit = [i for i in sorted(one) if category(arts[i]["title"], lang) == cat] or sorted(one)
        best = max(fit, key=lambda i: sum(mates[m] for m in set(words[i])) / (4 + len(set(words[i]))))
        tt = [clean(arts[i]["title"], 160) for i in ix[:12]]
        o = {"key": t, "articles": len(ix), "domains": reports, "outlets": len({arts[i]["domain"] for i in ix}), "headlines": len(copies), "first_at": arts[ix[0]]["at"], "also": [],
             "category": cat,
             "title": clean(arts[best]["title"], 160)[0], "url": arts[best]["url"], "domain": arts[best]["domain"], "flagged": any(f for _, f in tt),
             "open": [q for q, p in QUESTIONS.items() if not any(re.search(p, x, re.I) for x, _ in tt)]}
        out.append(o)
        used.append((o, s))
        if len(out) >= keep:
            break
    return out


def momentum(now_rate: float, base_rate: float) -> float:
    """How many doublings above normal, softened so that tiny counts do not look like explosions."""
    return math.log2((now_rate + 1.5) / (base_rate + 1.5))


def hour_of(ms: int) -> int:
    return ms // HOUR * HOUR
