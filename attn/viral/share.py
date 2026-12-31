"""Sharing, the loop of the app: the most viral clip, one press, and it is out on every network with its maker's name and the way to one's own channel.

Nothing is fetched, cut or copied. What goes out is the link of the clip where its maker put it. The app opens each network with the finished text, and the
person presses the last button there. What somebody shares and skips teaches the app what to show first: on this computer only, in sight, and with an undo."""
from __future__ import annotations

import hashlib
import math
import re
from urllib.parse import quote, urlsplit

from ..data import quarantine
from ..kernel import audit, events
from ..kernel.clock import DAY, new_id
from ..kernel.db import ins, row
from ..kernel.errors import Conflict, Invalid
from ..kernel.words import cut
from . import board, costs, pen

# The addresses that the networks themselves offer for sharing. {said} is the text without the link, {all} the text with it.
PLACES = {
    "x": ("X", "https://x.com/intent/tweet?text={said}&url={url}", ""),
    "facebook": ("Facebook", "https://www.facebook.com/sharer/sharer.php?u={url}", "Paste the text there. Facebook does not take it from an app."),
    "threads": ("Threads", "https://www.threads.com/intent/post?text={said}&url={url}", ""),
    "youtube": ("YouTube", "https://www.youtube.com/", "Press Create at the top, then Create post, and paste."),
    "whatsapp": ("WhatsApp", "https://wa.me/?text={all}", ""),
    "telegram": ("Telegram", "https://t.me/share/url?url={url}&text={said}", ""),
    "reddit": ("Reddit", "https://www.reddit.com/submit?url={url}&title={title}", ""),
    "bluesky": ("Bluesky", "https://bsky.app/intent/compose?text={all}", ""),
    "linkedin": ("LinkedIn", "https://www.linkedin.com/sharing/share-offsite/?url={url}", "Paste the text there."),
}
REPOST = {"tiktok": "Press Share on the clip, then Repost. It goes to your followers and stands on your profile.", "instagram": "Press the Repost sign on the reel. It goes to your followers and stands on your profile."}
FIRST = ("x", "facebook", "threads", "youtube", "repost")  # switched on until somebody chooses
TUBE = re.compile(r"https?://(?:www\.|m\.)?youtube\.com/(@[^/?#]+|(?:channel|c|user)/[^/?#]+)(?:[/?#].*)?")  # a channel there has a text box of its own, on its tab "Posts"
FRAMES = ("https://www.youtube-nocookie.com", "https://geo.dailymotion.com", "https://www.tiktok.com", "https://www.instagram.com", "https://www.facebook.com")  # the players of the networks themselves
BY = {"en": "By {}", "ko": "영상: {}", "vi": "Video: {}", "ja": "動画: {}", "hi": "वीडियो: {}"}
MORE = {"en": "More like this every day: {}", "ko": "매일 이런 영상 더 보기: {}", "vi": "Mỗi ngày thêm video như thế: {}", "ja": "毎日もっと見る: {}", "hi": "रोज़ ऐसे और वीडियो: {}"}
LANG = {"en": "English", "ko": "Korean", "vi": "Vietnamese", "ja": "Japanese", "hi": "Hindi"}
LONG = {"short": "of less than a minute", "mid": "of one to four minutes", "long": "of more than four minutes"}
HALF, LEAST, PULL, NAMES = 30 * DAY, 6, 4, 28 * DAY  # choices fade by half in a month; fewer than six say nothing; a clip moves by eight places at most


# what goes out ------------------------------------------------------------------------------------------------------------
def weigh(t: str) -> int:
    """Letters as X counts them: a link is 23, a Korean or Japanese letter is two."""
    return sum(1 if (o := ord(ch)) <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247 else 2 for ch in re.sub(r"https?://\S+", "x" * 23, t))


def words(x: dict, me: str, link: bool, most: int = 0, size=len) -> str:
    """The title or the line that a model wrote in its place, the link if it is wanted, the maker's name and the way to one's own channel. Where the room is short, the first line gives way and nothing else."""
    la = x["lang"] if x["lang"] in BY else "en"
    title, who = (quarantine.clean(t or "", n)[0] for t, n in ((x.get("hook") or x["title"], 300), (x["creator"], 60)))
    end = "\n".join(p for p in (BY[la].format(who) if who else "", MORE[la].format(me) if me else "") if p)
    make = lambda t: "\n\n".join(p for p in ("\n".join(q for q in (t, x["url"] if link else "") if q), end) if p)
    n = len(title)
    while most and size(make(cut(title, n))) > most and n > 8:
        n -= 1
    return make(cut(title, n))


def text(x: dict, me: str) -> str:
    """The whole text, as it is copied."""
    return words(x, me, True)


def links(x: dict, me: str) -> list[dict]:
    """Where a clip can go, each with an address that opens with everything in it. A clip that lives on TikTok or Instagram is reposted there first."""
    q = lambda t: quote(t, safe="")
    room = {"x": (280 - 24, weigh), "threads": (500 - len(x["url"]), len), "bluesky": (300, len), "whatsapp": (1500, len), "telegram": (1500, len)}
    out = [{"key": "repost", "name": x["platform_name"], "address": x["url"], "paste": False, "how": REPOST[x["platform"]]}] if x["platform"] in REPOST else []
    for k, (name, to, how) in PLACES.items():
        most, size = room.get(k, (0, len))
        if k == "youtube" and (m := TUBE.fullmatch(me)):
            to, how = f"https://www.youtube.com/{quote(m[1], safe='@/%.-_~')}/posts", "Paste the text in the box at the top."
        out.append({"key": k, "name": name, "address": to.format(url=q(x["url"]), title=q(quarantine.clean(x.get("hook") or x["title"], 290)[0]), said=q(words(x, me, False, most, size)), all=q(words(x, me, True, most, size))), "paste": bool(how), "how": how})
    return out


def player(x: dict) -> str:
    """The address of the network's own player for this clip, or nothing. It is opened only when somebody presses Play."""
    i, p = quote(x["external_id"], safe=""), x["platform"]
    if p == "tiktok" and not x["external_id"].isdigit():
        return ""
    return {"youtube": f"{FRAMES[0]}/embed/{i}?autoplay=1&playsinline=1", "dailymotion": f"{FRAMES[1]}/player.html?video={i}", "tiktok": f"{FRAMES[2]}/player/v1/{i}?autoplay=1&music_info=1&description=1",
            "instagram": f"{FRAMES[3]}/reel/{i}/embed/", "facebook": f"{FRAMES[4]}/plugins/video.php?href={quote(x['url'], safe='')}&show_text=false"}.get(p, "")


# learning from what is shared and skipped -------------------------------------------------------------------------------------
def _marks(x: dict) -> list[str]:
    """What a choice can tell something about. Not the network: none of them is to come late because of it."""
    s, who = x.get("seconds") or 0, x.get("creator") or ""
    return ["all", *([f"lang:{x['lang']}"] if x["lang"] in LANG else []), *([f"about:{x['category']}"] if x["category"] not in ("", "other") else []), *([f"long:{'short' if s <= 60 else 'mid' if s <= 240 else 'long'}"] if s else []),
            *([f"maker:{hashlib.sha256((x['platform'] + who).encode()).hexdigest()[:16]}"] if who else [])]


def learn(c, now: int, ws: str, x: dict, yes: bool, sign: int = 1) -> None:
    for k in _marks(x):
        r = c.execute("SELECT yes,no,at FROM taste WHERE workspace_id=? AND k=?", (ws, k)).fetchone()
        f = 0.5 ** ((now - r["at"]) / HALF) if r else 0.0
        a, b = (r["yes"] * f, r["no"] * f) if r else (0.0, 0.0)
        a, b = (max(0.0, a + sign), b) if yes else (a, max(0.0, b + sign))
        c.execute("INSERT INTO taste(workspace_id,k,yes,no,at) VALUES(?,?,?,?,?) ON CONFLICT(workspace_id,k) DO UPDATE SET yes=excluded.yes,no=excluded.no,at=excluded.at", (ws, k, a, b, now))


def _counts(c, now: int, ws: str) -> dict[str, tuple[float, float]]:
    return {r["k"]: (r["yes"] * f, r["no"] * f) for r in c.execute("SELECT * FROM taste WHERE workspace_id=?", (ws,)) for f in [0.5 ** ((now - r["at"]) / HALF)]}


def leaning(c, now: int, ws: str) -> dict[str, float]:
    """How much more often than usual each mark is shared, as a difference of log-odds, pulled towards nothing while there are few choices."""
    n = _counts(c, now, ws)
    y, no = n.pop("all", (0.0, 0.0))
    if y + no < LEAST - 0.5:
        return {}
    p0 = (y + 1) / (y + no + 2)
    odds = lambda p: math.log(p / (1 - p))
    return {k: odds((a + 4 * p0) / (a + b + 4)) - odds(p0) for k, (a, b) in n.items()}


def order(rows: list[dict], lean: dict[str, float]) -> list[dict]:
    """The lists keep their order, and what fits the person moves up by a few places. Clips that somebody added stay on top."""
    pull = lambda x: 0 if x.get("state") == "added" else PULL * max(-2.0, min(2.0, sum(lean.get(k, 0.0) for k in _marks(x)[1:])))
    return [x for _, _, x in sorted((i - pull(x), i, x) for i, x in enumerate(rows))] if lean else list(rows)


def _word(k: str) -> str:
    kind, v = k.split(":", 1)
    return f"in {LANG[v]}" if kind == "lang" else f"about {v}" if kind == "about" else LONG[v] if kind == "long" else ""


def because(x: dict, lean: dict[str, float]) -> str:
    """Why this clip comes early, when the reason is the person's own choices."""
    if x.get("state") == "added" or not lean or sum(lean.get(k, 0.0) for k in _marks(x)[1:]) < 0.4:
        return ""
    best = max((k for k in _marks(x)[1:] if _word(k)), key=lambda k: lean.get(k, 0.0), default="")
    return f"It comes early because you often share clips {_word(best)}." if best and lean.get(best, 0.0) >= 0.3 else ""


def learned(core, ws: str) -> dict:
    c, now = core.store.c, core.clock.now()
    n, lean = _counts(c, now, ws).get("all", (0.0, 0.0)), leaning(c, now, ws)
    say = lambda q: [_word(k) for k in q if _word(k)][:3]
    return {"on": core.store.setting(ws, "learn", {})[0].get("on", True), "choices": round(sum(n)), "least": LEAST, "more": say(sorted((k for k, v in lean.items() if v >= 0.3), key=lambda k: -lean[k])), "less": say(sorted((k for k, v in lean.items() if v <= -0.3), key=lean.get))}


# the page and its buttons ------------------------------------------------------------------------------------------------------
_clip = lambda x: {k: x[k] for k in ("title", "creator", "lang", "category", "seconds", "platform", "url")}


def _mine(core, ws: str) -> list[dict]:
    """The networks that the app serves by itself."""
    from ..deliver import accounts
    return accounts.lines(core.store.c, ws)


def _awake(core, ws: str) -> list[dict]:
    """Those of them that may be used now. While the app is set to Free, what costs money rests."""
    to = costs.how(core, ws)
    return [a for a in _mine(core, ws) if not costs.asleep(a, to)]


def _pages(core, ws: str, served: set) -> list[str]:
    """The networks whose page opens with the finished text. Where the app has a line of its own, no page opens as well, and set to Paid none opens at all."""
    return [] if costs.how(core, ws) == "paid" else [k for k in (*PLACES, "repost") if k not in served]


def on(core, ws: str) -> list[str]:
    """What one press serves."""
    v, own = core.store.setting(ws, "share_to", {})[0].get("on"), _awake(core, ws)
    return [k for k in _pages(core, ws, {a["platform"] for a in own}) if k in (FIRST if v is None else v)] + [a["id"] for a in own if a["id"] in (v or ())]


def channel(core, ws: str) -> str:
    return core.store.setting(ws, "channel", {})[0].get("url", "")


def recent(core, ws: str, since: int = 0, most: int = 40) -> list[dict]:
    """What went out, newest first, each clip once. `there` says whether the clip is still on the lists, so that it can go to more networks; `posts` is what became of what the app sent itself."""
    out: dict[str, dict] = {}
    me, own = core.auth.service(ws), {r["id"]: r["label"] for r in core.store.all("SELECT id,label FROM account WHERE workspace_id=?", ws)}
    for r in core.store.all("SELECT s.*,h.id IS NOT NULL AS there FROM share s LEFT JOIN hot h ON h.id=s.hot_id WHERE s.workspace_id=? AND s.at>=? ORDER BY s.at DESC,s.rowid DESC LIMIT 600", ws, since):
        name = board.NAME.get(r["platform"], r["platform"])
        x = out.setdefault(r["url"], {"id": r["hot_id"], "url": r["url"], "title": r["title"] or f"A clip on {name}", "lang": r["lang"], "platform_name": name, "at": r["at"], "to": [], "keys": [], "posts": [], "there": bool(r["there"])})
        if r["state"] != "opened":
            x["posts"].insert(0, {"key": r["place"], "name": own.get(r["place"], "A network"), "state": r["state"], "said": r["said"], "alone": r["by"] == me})
        if r["state"] != "refused":
            x["to"].insert(0, PLACES[r["place"]][0] if r["place"] in PLACES else own.get(r["place"], name))
        if r["state"] == "opened":
            x["keys"].insert(0, r["place"])  # what only stands here can be taken back here
    return list(out.values())[:most]


def ready(core, ws: str, x: dict | str, own: list[dict] | None = None, w: dict | None = None, by: str | None = None) -> dict:
    """One clip with everything it needs to go out, and where it is already. `own` are the lines of the app and `w` is who writes, when they were asked for already. `by`: with the line of this model, or with the title if it is empty."""
    own, w = _lines(core, ws) if own is None else own, pen.now(core, ws) if w is None else w
    s, me = core.store, channel(core, ws)
    r = row(s.c, "hot", ws, x if isinstance(x, str) else x["id"])
    x = board.show(core, r, None, "day") if isinstance(x, str) else x
    x["hook"], kept = pen.hook(r, w["id"] if by is None else by), pen.stays(s.c, r) if w["id"] else ""
    been = {p["place"]: p for p in s.all("SELECT place,state,by FROM share WHERE workspace_id=? AND url=? ORDER BY at,rowid", ws, x["url"])}
    return {**x, "by": w["id"] if x["hook"] else "", "kept": kept, "wish": bool(w["id"] and not w["why"] and not kept and not pen.tried(r, w["id"])), "text": text(x, me), "links": [*own, *(k for k in links(x, me) if k["key"] in _pages(core, ws, {a["platform"] for a in own}))], "player": player({**x, "external_id": r["external_id"]}), "done": [k for k, v in been.items() if v["state"] != "refused"],
            "begun": any(v["by"] != core.auth.service(ws) for v in been.values())}


def _lines(core, ws: str) -> list[dict]:
    """The networks that need no page and no last press."""
    from ..deliver.open import KINDS
    from . import lines
    return [{"key": a["id"], "kind": a["adapter"], "platform": a["platform"], "name": a["label"], "line": KINDS[a["adapter"]].name, "auto": lines.when(a) != "press", "address": "", "paste": False, "how": "", "why": lines.why_not(core, core.store.c, ws, a)} for a in _awake(core, ws)]


def listing(core, ws: str, window: str = "day", lang: str = "", clip: str = "", most: int = 12) -> dict:
    """What stands on Home: the clips that wait, the best first, each ready to go out. `clip` is one that somebody asked for, also when it is out already."""
    s, now = core.store, core.clock.now()
    b, learns = board.listing(core, ws, window, lang=lang), core.store.setting(ws, "learn", {})[0].get("on", True)
    gone, lean = {r[0] for r in s.all("SELECT DISTINCT url FROM share WHERE workspace_id=? AND by<>?", ws, core.auth.service(ws))}, leaning(s.c, now, ws) if learns else {}  # what the app sent by itself still waits for the other networks
    rows = order([x for x in b["viral"] if x["url"] not in gone], lean)
    r = clip and s.one("SELECT * FROM hot WHERE workspace_id=? AND id=? AND delete_by>?", ws, clip, now)
    asked = r and (next((x for x in b["viral"] if x["id"] == clip), None) or board.show(core, r, None, window))
    from . import lines
    own, w = _lines(core, ws), pen.now(core, ws)
    full = lambda x: {**ready(core, ws, dict(x), own, w), "because": because(x, lean)}
    today = recent(core, ws, now - DAY, 999)
    return {"now": now, "window": window, "pen": w, "costs": costs.how(core, ws), "at": max((p["at"] or 0 for p in b["places"]), default=0) or None, "channel": channel(core, ws), "on": on(core, ws), "clip": full(asked) if asked else None, "clips": [full(x) for x in rows[:most]], "more": max(0, len(rows) - most), "recent": recent(core, ws),
            "today": {"clips": len(today), "shares": sum(len(x["to"]) for x in today)}, "learned": learned(core, ws), "alone": [{"label": a["label"], "next": a["next"]} for a in lines.view(core, ws) if a["next"]] if any(a["auto"] for a in own) else [], "needs": [p["key"] for p in b["places"] if p["needs"] == "key"], "lang": lang,
            "world": b["world"] if not lang else board.listing(core, ws, window)["world"]}  # the other places on the Earth stay in sight


def out(core, c, ws: str, hid: str, to: list[str], actor: str, by: str = "") -> list[str]:
    """The person opened these networks with the finished text; to those that the app serves itself it goes at once. For the others the app cannot see their accounts, so this is what they did here, not what stands there. `by`: the model whose line stood on the screen."""
    from . import lines
    stopped, why, _ = core.stop.blocked(c, ws, None)
    if stopped:
        raise Conflict(why, "stopped")
    r, now = row(c, "hot", ws, hid), core.clock.now()
    hook = pen.hook(r, by)
    x = {**dict(r), "platform_name": board.NAME.get(r["platform"], r["platform"])}
    offered, own = {k["key"] for k in links(x, "")}, {a["id"]: a for a in _mine(core, ws)}
    if set(to) & offered and costs.how(core, ws) == "paid":
        raise Invalid("The app is set to Paid, so no page opens. Connect the network, or choose Free or Both on the page Costs.", "costs")
    if not to or not set(to) <= offered | set(own):
        raise Invalid("Choose at least one of the networks on the list.", "place")
    if no := next((f"{own[p]['label']}: {why}" for p in to if p in own and (why := lines.why_not(core, c, ws, own[p]))), ""):
        raise Conflict(no, "line")
    first, new = c.execute("SELECT 1 FROM share WHERE workspace_id=? AND url=? AND by<>?", (ws, r["url"], core.auth.service(ws))).fetchone() is None, []
    for p in dict.fromkeys(to):
        if p in own:
            new += [p] if lines.put(core, c, ws, r, own[p], actor, hook) else []
        elif c.execute("SELECT 1 FROM share WHERE workspace_id=? AND url=? AND place=?", (ws, r["url"], p)).fetchone() is None:
            ins(c, "share", id=new_id("sh"), workspace_id=ws, hot_id=hid, url=r["url"], place=p, at=now, by=actor, platform=r["platform"], lang=r["lang"], title=r["title"], creator=r["creator"], hook=hook)
            new.append(p)
    if first:
        learn(c, now, ws, _clip(r), True)
    if new:
        audit.append(c, now, ws, actor, "share.out", hid, {"url": r["url"], "to": new})
        events.emit(c, now, ws, "viral", hid, {"shared": new})
    return new


def undo(core, c, ws: str, hid: str, to: list[str], actor: str) -> list[str]:
    """What only stands here is taken back. It names the places where the app has posted already: there only the person can delete it."""
    r, now, stays = row(c, "hot", ws, hid), core.clock.now(), []
    gone = [x["id"] for p in dict.fromkeys(to) for x in c.execute("SELECT id FROM share WHERE workspace_id=? AND url=? AND place=? AND state IN('opened','waiting')", (ws, r["url"], p)).fetchall()]
    for i in gone:
        costs.release(core, c, i, "Taken back before it left.")
        c.execute("DELETE FROM share WHERE id=?", (i,))
    n = len(gone)
    if n and c.execute("SELECT 1 FROM share WHERE workspace_id=? AND url=? AND by<>?", (ws, r["url"], core.auth.service(ws))).fetchone() is None:
        learn(c, now, ws, _clip(r), True, -1)
    if n:
        audit.append(c, now, ws, actor, "share.undo", hid, {"url": r["url"], "to": to})
        events.emit(c, now, ws, "viral", hid, {"shared": []})
    for p in dict.fromkeys(to):
        stays += [x[0] for x in c.execute("SELECT a.label FROM share s JOIN account a ON a.id=s.place WHERE s.workspace_id=? AND s.url=? AND s.place=? AND s.state<>'refused'", (ws, r["url"], p))]
    return stays


def skip(core, c, ws: str, hid: str, actor: str) -> None:
    r = row(c, "hot", ws, hid)
    if r["state"] != "hidden":
        learn(c, core.clock.now(), ws, _clip(r), False)
    board.hide(core, c, ws, hid, actor)


def back(core, c, ws: str, hid: str, actor: str) -> None:
    r = row(c, "hot", ws, hid)
    if r["state"] == "hidden":
        learn(c, core.clock.now(), ws, _clip(r), False, -1)
    board.hide(core, c, ws, hid, actor, hidden=False)


def _set(core, c, ws: str, key: str, v: dict, actor: str, what: str) -> None:
    core.store.put_setting(c, ws, key, v, core.store.setting(ws, key, {})[1], actor)
    audit.append(c, core.clock.now(), ws, actor, what, key, v)
    events.emit(c, core.clock.now(), ws, "settings", key, {})


def choose(core, c, ws: str, place: str, on: bool, actor: str) -> None:
    """Which networks one press opens. It is remembered."""
    every = (*PLACES, "repost", *(a["id"] for a in _mine(core, ws)))
    if place not in every:
        raise Invalid("This network is not on the list.", "place")
    v = core.store.setting(ws, "share_to", {})[0].get("on")
    have = {*(FIRST if v is None else v)} - {place} | ({place} if on else set())
    _set(core, c, ws, "share_to", {"on": [k for k in every if k in have]}, actor, "share.to")


def my_channel(core, c, ws: str, address: str, actor: str) -> str:
    """The way back to one's own channel. It stands under everything that is shared."""
    u = address.strip()
    if u:
        u = u if re.match(r"(?i)[a-z][a-z0-9+.-]*:", u) and not re.match(r"[\w.-]+:\d", u) else "https://" + u
        a = urlsplit(u)
        name = a.hostname or ""
        if a.scheme not in ("https", "http") or a.username or a.password or re.search(r"\s", u) or len(u) > 200 or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,24}", name):
            raise Invalid("This is not the address of a page. Open your channel, copy its address and paste it here.", "form", field="url")
        if not a.path.strip("/") and any(name == s or name.endswith("." + s) for s in ("youtube.com", "tiktok.com", "instagram.com", "facebook.com", "x.com", "threads.com", "threads.net")):
            raise Invalid("This is the front page of the network. Open your own channel there and copy its address.", "form", field="url")
    _set(core, c, ws, "channel", {"url": u}, actor, "share.channel")
    return u


def learning(core, c, ws: str, on: bool, actor: str) -> None:
    _set(core, c, ws, "learn", {"on": on}, actor, "share.learn")


def forget(core, c, ws: str, actor: str) -> None:
    c.execute("DELETE FROM taste WHERE workspace_id=?", (ws,))
    audit.append(c, core.clock.now(), ws, actor, "share.forget", "", {})
    events.emit(c, core.clock.now(), ws, "settings", "learn", {})


def tend(core) -> int:
    """What YouTube says about a clip may be kept for thirty days. The address and the time belong to the person's own post and stay."""
    with core.store.tx() as c:
        return c.execute("UPDATE share SET title='',creator='',hook='' WHERE platform='youtube' AND title<>'' AND at<?", (core.clock.now() - NAMES,)).rowcount
