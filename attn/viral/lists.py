"""One function for each place that says what people watch. Each asks an official interface, and turns the answer into the same shape.

`ask(address, headers)` returns the body or None (not there), and raises Transient or Permanent. Outside text is cleaned here and never followed."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from statistics import median
from typing import Callable
from urllib.parse import quote, unquote, urlencode, urlsplit

from ..data import quarantine
from ..kernel.clock import DAY, HOUR
from ..kernel.errors import AttnError, NotFound, Permanent, Transient
from . import licence

Ask = Callable[..., "bytes | None"]
WINDOWS = {"hour": HOUR, "day": DAY, "week": 7 * DAY, "month": 30 * DAY}
LAND = {"en": "US", "ko": "KR", "vi": "VN", "ja": "JP", "hi": "IN"}
SHORT, LONG = 5, 3 * 3600  # seconds: what is worth cutting, and what is still quick to listen to
FULL_HD, HEAVY = 1200, 400 << 20

text = lambda t, n=200: quarantine.clean(html.unescape(re.sub(r"<[^>]*>", " ", str(t or ""))), n)[0]
stamp = lambda s: int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
iso = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clip(platform: str, id: str, url: str, title: str, **k) -> dict:
    return {"platform": platform, "id": id, "url": url, "title": text(title, 160) or "Without a title", "creator": "", "creator_url": "", "lang": "", "seconds": 0, "published_at": None, "reuse": "theirs", "note": "", "category": "",
            "licence": None, "file": {}, "numbers": {}, "place": {}, "thumb": "", **k}


def body(b: bytes | None, where: str) -> dict:
    try:
        d = json.loads(b or b"")
    except ValueError:
        raise Transient(f"{where} gave an answer that cannot be read.", f"source:{where}") from None
    if not isinstance(d, dict) or d.get("error"):
        e = d.get("error") if isinstance(d, dict) else None
        raise Transient(f"{where} is busy. Try again in a minute." if "busy" in str(e) else f"{where} refused: {text(e.get('message') or e.get('info') if isinstance(e, dict) else e, 120)}", f"source:{where}")
    return d


# Dailymotion counts every hour, day, week and month by itself ------------------------------------------------------------------------
DM = "id,title,url,views_total,views_last_hour,views_last_day,views_last_week,views_last_month,duration,created_time,owner.screenname,owner.url,language,explicit,private,thumbnail_240_url"


WRITING = (("ko", "가-힣"), ("ja", "ぁ-ゖァ-ヺ"), ("hi", "\u0900-\u097f"), ("ru", "\u0400-\u04ff"), ("ar", "\u0600-\u06ff"), ("th", "\u0e00-\u0e7f"), ("zh", "\u4e00-\u9fff"), ("vi", "ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ"))
SPEECH = {k: set(v.split()) for k, v in {
    "en": "the a an of to in and is are for on with at from his her this that what how why after by you your it he she they be has have not new was will its who when", "fr": "le la les l d des du de une est et pour dans que qu qui sur avec au aux en ce cette il elle son sa ses pas plus leur s saison épisode bande annonce vostfr",
    "es": "el los las una del de y con para que en se su es al lo por más la fue así temporada capítulo tráiler oficial español subtitulado", "pt": "o os as uma do da dos das de para com não que em é um na no série temporada capítulo dublado legendado", "it": "il lo gli di che per con una del della dei è la nel sono", "de": "der die das und ist nicht mit für von den dem ein eine auf im zu aus sind",
    "id": "yang dan di untuk dengan ini dari itu bikin tidak ke", "tr": "ve bir bu için ile çok nasıl", "nl": "de het een van en is op voor met niet zijn", "pl": "w z na i nie się jest do że"}.items()}

OWN = (("pt", "ãõ"), ("de", "äöß"), ("es", "ñ¿¡"), ("tr", "ğış"), ("pl", "łąęż"), ("fr", "êèàùœîûç"))  # letters that give a language away


def tongue(title: str, said: str) -> str:
    """Many people leave their channel on English. A title that is plainly written in something else is believed more than the label."""
    if said not in ("en", ""):
        return said
    letters = re.findall(r"[^\W\d_]", title)
    for la, own in WRITING:
        if len(re.findall(f"[{own}]", title.lower())) >= max(3 if la != "vi" else 2, len(letters) // 6):
            return la
    seen = set(re.findall(r"[^\W\d_]+", title.lower()))
    most = max(SPEECH, key=lambda la: (len(seen & SPEECH[la]), la == "en"))
    if len(seen & SPEECH[most]) >= 2:
        return most
    if not seen & SPEECH["en"] and len([x for x in letters if x > "\x7f"]) >= 2:  # not one English small word, and accents all over
        return next((la for la, own in OWN if len(re.findall(f"[{own}]", title.lower())) >= (2 if la == "fr" else 1)), said)
    return said


def dailymotion(ask: Ask, now: int, langs: list[str], full: bool, early=None) -> dict:
    """The most watched of the last two days in every language, and from time to time the best of the month. `early` gets the clips of the first answer while the others are still asked for."""
    s = lambda ms: (now - ms) // 1000
    asks = [{"sort": "visited", "languages": la, "created_after": s(2 * DAY)} for la in langs] + [{"sort": "trending"}] + ([{"sort": "visited", "languages": la, "created_after": s(30 * DAY)} for la in langs] if full else [])
    clips, notes, got = {}, [], 0
    for q in asks:
        try:
            d = body(ask("https://api.dailymotion.com/videos?" + urlencode({"fields": DM, "limit": 100, **q})), "Dailymotion")
        except (Transient, Permanent) as e:
            notes.append(e.message)
            continue
        got += 1
        for x in d.get("list", []):
            if x.get("explicit") or x.get("private") or not x.get("duration") or not re.fullmatch(r"\w{4,20}", x["id"]):
                continue
            clips[x["id"]] = clip("dailymotion", x["id"], f"https://www.dailymotion.com/video/{x['id']}", x["title"], creator=text(x.get("owner.screenname"), 80), creator_url=text(x.get("owner.url"), 200), lang=tongue(x["title"], x.get("language") or "")[:2], seconds=x["duration"],
                                  published_at=x["created_time"] * 1000, thumb=x.get("thumbnail_240_url") or "", numbers={**{w: x.get(f"views_last_{w}") or 0 for w in WINDOWS}, "total": x.get("views_total") or 0})
        if early and clips:
            early(list(clips.values()))
            early = None
    note = " ".join(dict.fromkeys(notes))
    if not got:
        raise Transient(note, "source:dailymotion")
    return {"clips": list(clips.values()), "expected": len(asks), "got": got, "note": note}


# YouTube: its own order, its own numbers, nothing computed from them. Its rules want exactly that. ---------------------------------------
def turn(read: dict[str, int], now: int, langs: list[str], n: int = 3) -> list[tuple[str, str]]:
    """Which searches this hour pays for. A day has a hundred. The first language is read most often, the others take turns so that no list goes stale, and some searches are left for the person."""
    if not read:  # the first time every tab gets something at once
        return [("day", la) for la in langs] + [(w, langs[0]) for w in ("hour", "week", "month")]
    every = {"hour": (HOUR, 5), "day": (3 * HOUR, 3), "week": (DAY, 1.5), "month": (DAY, 1.5)}  # for the first language, and how much rarer for the others
    late = {(w, la): (now - read.get(f"{w}:{la}", 0)) / (ev if la == langs[0] else ev * rare) for w, (ev, rare) in every.items() for la in langs}
    return [k for k, v in sorted(late.items(), key=lambda x: (x[0] != ("hour", langs[0]), -x[1], list(every).index(x[0][0]), langs.index(x[0][1]))) if v >= 1][:n]


def seconds(iso8601: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso8601 or "")
    return sum(int(v or 0) * k for v, k in zip(m.groups(), (86400, 3600, 60, 1))) if m else 0


def youtube(ask: Ask, now: int, wanted: list[tuple[str, str]], words: str = "") -> dict:
    base, order, got, note = "https://www.googleapis.com/youtube/v3/", {}, 0, ""
    for w, la in wanted:
        q = {"part": "snippet", "type": "video", "order": "viewCount", "publishedAfter": iso(now - WINDOWS[w]), "regionCode": LAND.get(la, "US"), "relevanceLanguage": la, "videoDuration": "short", "safeSearch": "moderate", "maxResults": 50, **({"q": words} if words else {})}
        try:
            d = body(ask(base + "search?" + urlencode(q)), "YouTube")
        except Transient as e:
            note = e.message
            continue
        got += 1
        order[f"{w}:{la}"] = [x["id"]["videoId"] for x in d.get("items", []) if x.get("id", {}).get("videoId")]
    if wanted and not got:
        raise Transient(note, "source:youtube_trends")
    ids, clips = list(dict.fromkeys(i for q in order.values() for i in q)), []
    for k in range(0, len(ids), 50):
        for x in body(ask(base + "videos?" + urlencode({"part": "snippet,contentDetails,statistics,status", "id": ",".join(ids[k:k + 50]), "maxResults": 50})), "YouTube").get("items", []):
            s, n = x["snippet"], seconds(x["contentDetails"]["duration"])
            if not n or s.get("liveBroadcastContent", "none") != "none" or not re.fullmatch(r"[\w-]{11}", x["id"]):
                continue
            free = x.get("status", {}).get("license") == "creativeCommon"
            clips.append(clip("youtube", x["id"], f"https://www.youtube.com/watch?v={x['id']}", s["title"], creator=text(s["channelTitle"], 80), creator_url=f"https://www.youtube.com/channel/{s['channelId']}", lang=(s.get("defaultAudioLanguage") or s.get("defaultLanguage") or "")[:2],
                              seconds=n, published_at=stamp(s["publishedAt"]), thumb=f"https://i.ytimg.com/vi/{x['id']}/mqdefault.jpg", numbers={"total": int(x["statistics"]["viewCount"])} if x.get("statistics", {}).get("viewCount") else {},
                              place={w: q.index(x["id"]) + 1 for w, q in order.items() if x["id"] in q}, delete_by=now + 29 * DAY,
                              note="Its maker chose a Creative Commons licence, so it may be used with credit. YouTube lets only the maker download it: ask for the file." if free else ""))
    return {"clips": sorted(clips, key=lambda x: min(x["place"].values())), "expected": len(wanted), "got": got, "note": note, "lists": list(order)}


# Wikimedia Commons: free by rule, checked by a community --------------------------------------------------------------------------------
TOP = "https://wikimedia.org/api/rest_v1/metrics/mediarequests/top/all-referers/video/"
API = "https://commons.wikimedia.org/w/api.php?"
ABOUT = {"action": "query", "format": "json", "formatversion": 2, "prop": "videoinfo", "viprop": "url|size|sha1|mime|extmetadata|derivatives|timestamp", "viurlwidth": 320}
ALSO = {"personality": "People can be recognised in it", "trademark": "It shows a trade mark", "insignia": "It shows an official sign", "currency": "It shows money", "costume": "It shows a costume or a character", "communist": "It shows a sign that is forbidden in some countries", "nazi": "It shows a sign that is forbidden in some countries"}
LOOK = ((re.compile(r"(?i)unidentified music"), "The music in it is not named and may belong to somebody else"), (re.compile(r"(?i)licen[sc]e review needed"), "It was copied from another site, and nobody at Commons has confirmed its licence yet"),
        (re.compile(r"PD[ -]US[ -](?:expired|no notice|not renewed|no renewal|1\d\d\d)|PD-1923"), "It is free in the United States because of its age, and other countries can count differently"))
GRIM = re.compile(r"(?i)\b(?:wars?|warfare|bomb(?:s|ed|ings?|ers?|er aviation)?|missiles?|air ?strikes?|terror\w*|massacres?|genocide|holocaust|hostages?|killings?|killed|murders?|shootings?|assassinations?|deaths?|dead|funerals?|remembrance|memorial (?:service|event)s?|victims?|crash(?:es)?|"
                  r"accidents?|disasters?|rapes?|abuse|suicides?|invasion|troops|riots?)\b")


def _file(v: dict) -> dict | None:
    """The original when it is light, else the copy that fits a phone."""
    ok, ext = v.get("url", "").startswith("https://upload.wikimedia.org/"), PurePosixPath(unquote(urlsplit(v.get("url", "")).path)).suffix.lower()
    if ok and ext in (".webm", ".mp4", ".mpg", ".mpeg") and v["size"] <= HEAVY:
        return {"at": v["url"].split("?")[0], "ext": ext, "bytes": v["size"], "sha1": v.get("sha1", "")}
    d = [x for x in v.get("derivatives", []) if x.get("transcodekey", "") and re.fullmatch(r"\d+p\..*\.webm", x["transcodekey"]) and x["src"].startswith("https://upload.wikimedia.org/") and (x.get("height") or 0) <= FULL_HD]
    if d and (best := max(d, key=lambda x: x["height"]))["height"] >= 480:
        return {"at": best["src"].split("?")[0], "ext": ".webm", "bytes": int((best.get("bandwidth") or 0) / 8 * v.get("duration", 0)), "sha1": ""}
    return {"at": v["url"].split("?")[0], "ext": ext, "bytes": v["size"], "sha1": v.get("sha1", "")} if ok and v["size"] <= 4 * HEAVY and ext in (".webm", ".mp4", ".mpg", ".mpeg", ".ogv", ".ogg") else None


def about_what(title: str, groups: list[str]) -> str:
    """What a film of Commons is about. Titles come in every language, the names of its groups in English."""
    from ..discover import topics
    t = f"{title}. {'. '.join(groups)}".replace("_", " ")
    return "harm" if GRIM.search(t) else topics.category(t, "en")


def _commons(d: dict) -> list[dict]:
    out = []
    for p in d.get("query", {}).get("pages", []):
        v = (p.get("videoinfo") or [{}])[0]
        m, name = {k: str(x.get("value", "")) for k, x in v.get("extmetadata", {}).items()}, p.get("title", "").strip().removeprefix("File:")
        lic, f = licence.read(m.get("License", "")) or licence.read("", m.get("LicenseShortName", "")), _file(v) if v.get("url") else None
        groups = [g for g in m.get("Categories", "").split("|") if g]
        if not lic or not f or not SHORT <= v.get("duration", 0) <= LONG or m.get("NonFree") or not licence.decent(name, [*groups, m.get("ImageDescription", "")]):
            continue
        stop = ([w for k, w in ALSO.items() if k in m.get("Restrictions", "").lower()] or (["Commons names a restriction"] if m.get("Restrictions") else [])) + [w for k, w in LOOK if any(k.search(g) for g in groups)]
        out.append(clip("commons", name.replace(" ", "_"), "https://commons.wikimedia.org/wiki/File:" + quote(name.replace(" ", "_")), PurePosixPath(name.replace("_", " ").replace("/", " ")).stem, creator=text(m.get("Attribution") or m.get("Artist"), 80), seconds=round(v["duration"], 1),
                        published_at=stamp(v["timestamp"]) if v.get("timestamp") else None, licence=lic, file=f, category=about_what(name, groups), thumb=(v.get("thumburl") or "").split("?")[0].replace("//thumb.wikimedia.org/", "//upload.wikimedia.org/"), reuse="check" if stop else "free", note=f"{'. '.join(stop)}. Look at its page first." if stop else ""))
    return out


def _pages(ask: Ask, names: list[str]):
    """Details in as few questions as an address can carry."""
    now, size = [], 0
    for n in [*names, ""]:
        k = len(quote("|File:" + n))
        if now and (not n or size + k > 6000 or len(now) == 50):
            yield body(ask(API + urlencode({**ABOUT, "redirects": 1, "titles": "|".join("File:" + x for x in now)})), "Wikimedia Commons")
            now, size = [], 0
        now.append(n)
        size += k


def about(ask: Ask, names: list[str]) -> list[dict]:
    return [x for d in _pages(ask, names) for x in _commons(d)]


def gone(ask: Ask, names: list[str]) -> dict[str, str]:
    """Which of these films may not be used any more, and why. A film that moved to another name is still there."""
    out, tidy = {}, lambda t: t.removeprefix("File:").replace(" ", "_")
    for d in _pages(ask, names):
        q = d.get("query", {})
        moved = {tidy(x["to"]): tidy(x["from"]) for x in q.get("redirects", [])}
        for p in q.get("pages", []):
            n = tidy(p.get("title", ""))
            n, v = moved.get(n, n), (p.get("videoinfo") or [{}])[0]
            m = {k: str(x.get("value", "")) for k, x in v.get("extmetadata", {}).items()}
            if n in names and p.get("missing"):
                out[n] = "has deleted this film."
            elif n in names and m and not (licence.read(m.get("License", "")) or licence.read("", m.get("LicenseShortName", ""))):
                out[n] = "does not name a free licence for this film any more."
    return out


def commons(ask: Ask, now: int, have: dict[int, dict[str, int]], back: int = 7, most: int = 60) -> dict:
    """What was opened most yesterday, and most of all what was opened more than usual. `have` holds the days that are known."""
    days, last, new, got, note = dict(have), None, {}, 0, ""
    for k in range(1, back + 3):
        day = now // DAY * DAY - k * DAY
        if last is not None and k > back + (now // DAY * DAY - last) // DAY:
            break
        if day not in days:
            try:
                b = ask(f"{TOP}{datetime.fromtimestamp(day / 1000, timezone.utc):%Y/%m/%d}")
            except (Transient, Permanent) as e:
                note = e.message
                if last is None:
                    raise
                break
            if b is None:
                continue
            files = body(b, "Wikimedia")["items"][0]["files"]
            days[day] = new[day] = {unquote(PurePosixPath(x["file_path"]).name): x["requests"] for x in files if re.match(r"/wikipedia/commons/\w/\w\w/", x["file_path"])}
            got += 1
        last = last if last is not None else day
    if last is None:
        raise Transient("Wikimedia has not counted these days yet.", "source:commons")
    before = [d for d in sorted(days, reverse=True) if d < last][:back]
    floor = {d: min(days[d].values(), default=0) for d in before}  # only the thousand most opened files of a day are named: the others were opened less often than the last of them
    usual = lambda n: round(median([days[d].get(n, floor[d]) for d in before])) if len(before) >= 3 else None
    top = [(n, v, usual(n)) for n, v in days[last].items() if licence.decent(n)]
    grown = sorted((x for x in top if x[2] is not None), key=lambda x: -x[1] / max(x[2], 1))[:most // 2]
    pick = list(dict.fromkeys(n for n, *_ in grown + sorted(top, key=lambda x: -x[1])))[:most]
    of = {n: (v, u) for n, v, u in top}
    clips = [{**x, "of": last, "numbers": {"day": of[x["id"]][0], "usual": of[x["id"]][1], "least": any(x["id"] not in days[d] for d in before)}} for x in about(ask, pick) if x["id"] in of]
    return {"clips": clips, "days": new, "expected": 1, "got": 1, "note": note, "lists": []}


def find_commons(ask: Ask, words: str) -> list[dict]:
    return _commons(body(ask(API + urlencode({**ABOUT, "generator": "search", "gsrsearch": f"filetype:video {words}", "gsrnamespace": 6, "gsrlimit": 24})), "Wikimedia Commons"))


# NASA ---------------------------------------------------------------------------------------------------------------------------------------
CENTRE = {"ARC": "Ames Research Center", "AFRC": "Armstrong Flight Research Center", "GRC": "Glenn Research Center", "GSFC": "Goddard Space Flight Center", "JSC": "Johnson Space Center", "KSC": "Kennedy Space Center", "LARC": "Langley Research Center",
          "MSFC": "Marshall Space Flight Center", "MAF": "Michoud Assembly Facility", "SSC": "Stennis Space Center"}
PHRASES = re.compile(r"(?i)universal production music|killer tracks|getty|shutterstock|storyblocks|pond5|adobe stock|istock|©[^.\n]{0,40}|\(c\)\s*\d{4}[^.\n]{0,40}|\bcopyright\b[^.\n]{0,40}|all rights reserved|\bmusic(?: \w+)?\s*:[^.\n]{0,60}|\bmusic (?:by|from|courtesy)\b[^.\n]{0,40}|\bsoundtrack\b")
NAMED = re.compile(r"(?i:\bcredits?\s*:|\bcourtesy(?:\s+of)?\b|\b(?:footage|video|images?|animations?)\s+(?:from|by|provided by|courtesy of)\b|\bprovided by\b)\s*:?\s*([A-Z][\w’'./&-]*(?: [A-Z][\w’'./&-]*){0,4})")
PARTNER = re.compile(r"\b(?:SpaceX|Blue Origin|Boeing|ESA|JAXA|Roscosmos|Axiom|Rocket Lab|Northrop Grumman|Lockheed Martin|Sierra Space|ISRO|CSA)\b")


def others(t: str) -> str:
    """The words with which a text names somebody else's work, or nothing."""
    if m := PHRASES.search(t or ""):
        return text(m[0], 80)
    return next((text(m[0], 80) for m in NAMED.finditer(t or "") if not m[1].upper().startswith("NASA") or PARTNER.search(m[1])), "")


def _nasa(items: list[dict], place: str = "") -> list[dict]:
    out = []
    for x in items:
        d = x["data"][0]
        if d.get("media_type") != "video":
            continue
        title = re.sub(r"(?i)[\s_-]*(?:\b(?:\d{3,4}p|4k|uhd|hd)\b|[-–|]\s*(?:horizontal|vertical)(?: (?:video|version))?|\b(?:horizontal|vertical) (?:video|version))\s*$", "", re.sub(r"[_\s]+", " ", d["title"]).strip()).strip() or d["title"]
        who = others(d.get("description", "")) or (m[0] if (m := PARTNER.search(d["title"])) else "")
        pic = next((q["href"] for k in ("~small.jpg", "~thumb.jpg", "~medium.jpg") for q in x.get("links", []) if q.get("href", "").endswith(k)), "")
        out.append(clip("nasa", d["nasa_id"], "https://images.nasa.gov/details/" + quote(d["nasa_id"]), title, creator="NASA " + CENTRE[d["center"].upper()] if d.get("center", "").upper() in CENTRE else "NASA/JPL-Caltech" if d.get("center") == "JPL" else "NASA",
                        lang="en", published_at=stamp(d["date_created"]) if d.get("date_created") else None, licence=licence.read("pd"), thumb="https://" + quote(unquote(pic.split("://", 1)[-1])) if pic else "", reuse="check" if who else "free",
                        note=f"NASA’s own text or title names somebody else: “{who}”. Watch it first, and use it only when picture and sound are NASA’s own." if who else "", place={place: 0} if place else {}))
    return out


def nasa(ask: Ask, now: int) -> dict:
    clips, got, note = {}, [], ""
    for name, place in (("recent", "new"), ("popular", "top")):
        try:
            q = _nasa(body(ask(f"https://images-assets.nasa.gov/{name}.json"), "NASA")["collection"]["items"], place)
        except (Transient, Permanent) as e:
            note = e.message
            continue
        got.append(place)
        for i, x in enumerate(sorted(q, key=lambda x: -(x["published_at"] or 0)) if place == "new" else q):
            old = clips.get(x["id"])
            clips[x["id"]] = {**x, "place": {**(old["place"] if old else {}), place: i + 1}}
    if not got:
        raise Transient(note, "source:nasa")
    return {"clips": list(clips.values()), "expected": 2, "got": len(got), "note": note, "lists": got}


def find_nasa(ask: Ask, words: str, one: str = "") -> list[dict]:
    q = {"nasa_id": one} if one else {"media_type": "video", "q": words, "page_size": 24}
    return _nasa(body(ask("https://images-api.nasa.gov/search?" + urlencode(q)), "NASA")["collection"]["items"])


# a video server that speaks PeerTube ----------------------------------------------------------------------------------------------------------
def tube(ask: Ask, now: int, host: str, platform: str) -> dict:
    d, out = body(ask(f"https://{host}/api/v1/videos?" + urlencode({"sort": "-trending", "count": 50, "isLocal": "true", "nsfw": "false"})), host), []
    for x in d.get("data", []):
        page = f"https://{host}/w/{x.get('shortUUID') or x['uuid']}"
        lic = {1: licence.said("by", page), 2: licence.said("by-sa", page), 7: licence.read("cc0")}.get((x.get("licence") or {}).get("id"))
        if not lic or x.get("nsfw") or x.get("isLive") or not SHORT <= x["duration"] <= LONG or not licence.decent(x["name"]):
            continue
        out.append(clip(platform, x["uuid"], page, x["name"], creator=text(x["account"]["displayName"], 80), creator_url=x["account"].get("url") or "", lang=((x.get("language") or {}).get("id") or "")[:2], seconds=x["duration"], published_at=stamp(x["publishedAt"]), licence=lic, reuse="free",
                        numbers={"total": x.get("views") or 0}, thumb=f"https://{host}{x['thumbnailPath']}" if x.get("thumbnailPath") else "", place={"top": len(out) + 1}))
    return {"clips": out, "expected": 1, "got": 1, "note": "", "lists": ["top"]}


def files(ask: Ask, x: dict) -> list[dict]:
    """Where the film itself lies, the best for a phone first. Looked up when somebody wants it, because such addresses change."""
    if x["platform"] == "nasa":
        b = ask(f"https://images-assets.nasa.gov/video/{quote(x['id'])}/collection.json")
        if b is None:
            raise NotFound("NASA does not offer this film any more.")
        got = {}
        for u in json.loads(b):
            m = re.search(r"~(orig|large|medium)(\.\w+)$", u)
            if m and m[2].lower() in (".mp4", ".mov", ".m4v"):
                got[m[1]] = {"at": "https://" + quote(unquote(u.split("://", 1)[-1])), "ext": m[2].lower(), "bytes": 0, "sha1": ""}
        out = [got[k] for k in ("large", "medium", "orig") if k in got]
    elif x["platform"] == "blender":
        b = ask(f"https://video.blender.org/api/v1/videos/{quote(x['id'])}")
        if b is None:
            raise NotFound("This film is not offered any more.")
        d = json.loads(b)
        fs = [f for f in d.get("files", []) if f.get("fileDownloadUrl", "").startswith("https://video.blender.org/")] if d.get("downloadEnabled") else []
        fs.sort(key=lambda f: (f["resolution"]["id"] > FULL_HD, -f["resolution"]["id"] if f["resolution"]["id"] <= FULL_HD else f["resolution"]["id"]))
        out = [{"at": f["fileDownloadUrl"], "ext": PurePosixPath(urlsplit(f["fileDownloadUrl"]).path).suffix.lower() or ".mp4", "bytes": f.get("size") or 0, "sha1": ""} for f in fs]
    else:
        out = [x["file"]] if x.get("file", {}).get("at") else []
    if not out:
        raise AttnError("Its page does not offer the film for download.", "no_file")
    return out


# addresses people paste ---------------------------------------------------------------------------------------------------------------------------
PASTE = [("tiktok", r"(?:www\.|m\.)?tiktok\.com/(@[\w.-]+)/(?:video|photo)/(\d{6,25})", "https://www.tiktok.com/{0}/video/{1}"), ("tiktok", r"(vm|vt)\.tiktok\.com/(\w{4,20})", "https://{0}.tiktok.com/{1}/"),
         ("instagram", r"(?:www\.)?instagram\.com/(?:([\w.]+)/)?(?:reels?|p)/([\w-]{5,40})", "https://www.instagram.com/reel/{1}/"), ("facebook", r"(?:www\.|m\.|web\.)?facebook\.com/()reel/(\d{5,25})", "https://www.facebook.com/reel/{1}"),
         ("facebook", r"(?:www\.|m\.|web\.)?facebook\.com/()watch/?\?(?:.*&)?v=(\d{5,25})", "https://www.facebook.com/watch/?v={1}"), ("facebook", r"(?:www\.|m\.|web\.)?facebook\.com/([\w.]+)/videos/(?:[\w.-]+/)?(\d{5,25})", "https://www.facebook.com/{0}/videos/{1}"),
         ("facebook", r"()fb\.watch/([\w-]{4,30})", "https://fb.watch/{1}/"), ("youtube", r"(?:www\.|m\.)?youtube\.com/()shorts/([\w-]{11})", "https://www.youtube.com/shorts/{1}"),
         ("youtube", r"(?:www\.|m\.|music\.)?youtube\.com/()watch\?(?:.*&)?v=([\w-]{11})", "https://www.youtube.com/watch?v={1}"), ("youtube", r"()youtu\.be/([\w-]{11})", "https://www.youtube.com/watch?v={1}"),
         ("dailymotion", r"(?:www\.)?dailymotion\.com/()video/(\w{4,20})", "https://www.dailymotion.com/video/{1}"), ("dailymotion", r"()dai\.ly/(\w{4,20})", "https://www.dailymotion.com/video/{1}")]


def address(t: str) -> dict | None:
    """The clip behind an address somebody pasted, or None when this is no address. Nothing is opened here."""
    t = t.strip()
    if re.search(r"\s", t) and len(u := re.findall(r"(?i)https?://\S+", t)) == 1:
        t = u[0]  # a share button that adds words of its own
    if re.search(r"\s", t) or not re.match(r"(?i)(https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}(?:[/?#]|$)", t):
        return None
    rest = re.sub(r"(?i)^https?://", "", t)
    for platform, p, to in PASTE:
        if m := re.match(p + r"(?![\w-])", rest, re.I):
            who = m[1] or ""
            return {"platform": platform, "id": m[2], "url": to.format(m[1], m[2]), "creator": who if who.startswith("@") else f"@{who}" if platform == "instagram" and who else ""}
    return {"platform": "web", "id": rest[:300], "url": "https://" + rest[:600], "creator": ""}
