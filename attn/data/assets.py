"""Everything we put into a video besides facts: voices, music, maps, drawings, fonts. Each has an origin, terms and, where a person is involved, consent."""
from __future__ import annotations

import json

from ..kernel import audit, events
from ..kernel.clock import iso, new_id
from ..kernel.db import bump, ins
from ..kernel.errors import Invalid, NotFound

HOUSE_VOICE = "voice:house"
CATALOG = [
    dict(key=HOUSE_VOICE, kind="voice", title="House voice", origin="generated", creator="Supertonic 3 speech model, speaker 6", licence="OpenRAIL-M", licence_url="https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE",
         disclosure="AI voice", status="conditional", conditions="The model’s terms allow commercial use, but forbid impersonation and require telling listeners that the voice is generated. The owner confirms these terms before the first public post.",
         generation={"engine": "supertonic-3-int8", "sid": 6, "langs": ["en", "ko", "vi", "ja", "hi"], "archive_sha256": "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"}),
    dict(key="voice:house-2", kind="voice", title="Second house voice", origin="generated", creator="Supertonic 3 speech model, speaker 1", licence="OpenRAIL-M", licence_url="https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE",
         disclosure="AI voice", status="conditional", conditions="Same terms as the house voice.", generation={"engine": "supertonic-3-int8", "sid": 1, "langs": ["en", "ko", "vi", "ja", "hi"]}),
    dict(key="music:original", kind="music", title="Original music bed", origin="original", creator="This program: notes and sound are computed for each video", licence="Owned by the workspace", status="cleared", generation={"engine": "attn.produce.sound"}),
    dict(key="art:sky", kind="art", title="Moon, Earth, aurora and landscape drawings", origin="original", creator="This program: drawn with code for each video", licence="Owned by the workspace", status="cleared", generation={"engine": "attn.produce.plates"}),
    dict(key="map:natural-earth", kind="map", title="World map outlines", origin="public_domain", creator="Natural Earth", licence="Public domain", licence_url="https://www.naturalearthdata.com/about/terms-of-use/", status="cleared"),
    dict(key="font:ofl", kind="font", title="Be Vietnam Pro, Gothic A1, Zen Kaku Gothic New, Poppins", origin="licensed", creator="The font projects’ authors", licence="SIL Open Font License 1.1", licence_url="https://openfontlicense.org", status="cleared"),
]


def seed(core, c, ws: str) -> int:
    n = 0
    for a in CATALOG:
        if c.execute("SELECT 1 FROM asset WHERE workspace_id=? AND key=?", (ws, a["key"])).fetchone() is None:
            ins(c, "asset", id=new_id("as"), workspace_id=ws, **a)
            n += 1
    if n:
        audit.append(c, core.clock.now(), ws, "system", "assets.seeded", "catalog", {"rows": n})
    return n


def get(c, ws: str, key: str):
    return c.execute("SELECT * FROM asset WHERE workspace_id=? AND key=?", (ws, key)).fetchone()


def default_voice(c, ws: str, lang: str) -> str:
    """The voice the workflow gives to this language."""
    from .. import flow
    return flow.settings(c, ws)["langs"].get(lang, {}).get("voice", HOUSE_VOICE)


def voices(c, ws: str, lang: str) -> list[dict]:
    return [dict(r) for r in c.execute("SELECT * FROM asset WHERE workspace_id=? AND kind='voice' ORDER BY title", (ws,)) if lang in json.loads(r["generation"]).get("langs", [])]


def used_by(c, ws: str, plan: dict, voice: dict) -> list:
    kinds = {s["scene"]["kind"] for s in plan["beats"]}
    keys = [voice["asset"], "music:original", "art:sky", "font:ofl"] + (["map:natural-earth"] if "map" in kinds else [])
    out = [get(c, ws, k) for k in keys]
    if None in out:
        raise Invalid("A voice, music, map or font is not registered with its rights.")
    return out


def confirmed(c, ws: str, key: str) -> bool:
    """The owner has accepted the terms of a conditional asset."""
    return c.execute("SELECT 1 FROM right_ WHERE workspace_id=? AND subject_kind='asset' AND subject=? AND use='publishing' AND status IN('allowed','conditional') AND confirmed_by IS NOT NULL", (ws, key)).fetchone() is not None


def problem(c, now: int, ws: str, a, market: str = "*") -> tuple[str, str] | None:
    """(code, reason) when this asset may not go out."""
    if a["origin"] == "lead_only":
        return "asset.lead", f"{a['title']} is someone else’s clip. It can point to a story but may not be shown."
    if a["status"] == "blocked":
        return "asset.blocked", f"{a['title']} may not be used: {a['conditions']}"
    if a["expires_at"] is not None and a["expires_at"] <= now:
        return "asset.expired", f"The rights to {a['title']} ended on {iso(a['expires_at'])[:10]}."
    if a["territory"] != "*" and market != "*" and market not in a["territory"].split(","):
        return "asset.territory", f"The rights to {a['title']} do not cover {market}."
    if a["needs_consent"]:
        k = c.execute("SELECT * FROM consent WHERE id=? AND workspace_id=?", (a["consent_id"], ws)).fetchone() if a["consent_id"] else None
        if k is None:
            return "consent.missing", f"{a['title']}: the person has not agreed to this use."
        if k["withdrawn_at"]:
            return "consent.withdrawn", f"{a['title']}: the person withdrew their agreement on {iso(k['withdrawn_at'])[:10]}."
        if k["expires_at"] is not None and k["expires_at"] <= now:
            return "consent.expired", f"{a['title']}: the agreement ended on {iso(k['expires_at'])[:10]}."
    return None


def add(core, c, ws: str, actor: str, **f) -> str:
    """Register an asset. Unknown origins and terms are refused, not guessed."""
    if not f.get("licence") or not f.get("creator") or f.get("origin") not in ("original", "public_domain", "licensed", "generated", "lead_only"):
        raise Invalid("Say who made it, where it comes from and under which terms.")
    if f["origin"] in ("licensed", "public_domain") and not f.get("licence_url"):
        raise Invalid("Link the licence or the public-domain record.")
    aid = ins(c, "asset", id=new_id("as"), workspace_id=ws, **{"status": "conditional", **f})
    audit.append(c, core.clock.now(), ws, actor, "asset.added", aid, {"key": f["key"], "origin": f["origin"], "licence": f["licence"]})
    events.emit(c, core.clock.now(), ws, "assets", aid, {})
    return aid


def grant_consent(core, c, ws: str, actor: str, asset_key: str, scope: str, evidence: str, expires_at: int | None) -> str:
    a = get(c, ws, asset_key)
    if a is None:
        raise NotFound("No such asset.")
    if len(evidence.strip()) < 8:
        raise Invalid("Describe the signed agreement and where it is kept.")
    now = core.clock.now()
    cid = ins(c, "consent", id=new_id("cs"), workspace_id=ws, subject=asset_key, scope=scope, granted_at=now, expires_at=expires_at, evidence=evidence[:400])
    bump(c, "asset", ws, a["id"], None, consent_id=cid)
    audit.append(c, now, ws, actor, "consent.recorded", cid, {"asset": asset_key, "scope": scope, "expires_at": expires_at})
    events.emit(c, now, ws, "assets", a["id"], {"consent": True})
    return cid


def withdraw_consent(core, c, ws: str, actor: str, asset_key: str, reason: str) -> dict:
    """Stop using it everywhere: every dependent edition is found and frozen, and posts that are out are listed for withdrawal."""
    a, now = get(c, ws, asset_key), core.clock.now()
    if a is None or not a["consent_id"]:
        raise NotFound("There is no agreement to withdraw.")
    c.execute("UPDATE consent SET withdrawn_at=?,version=version+1 WHERE id=? AND withdrawn_at IS NULL", (now, a["consent_id"]))
    bump(c, "asset", ws, a["id"], None, status=a["status"])
    audit.append(c, now, ws, actor, "consent.withdrawn", a["consent_id"], {"asset": asset_key, "reason": reason[:300]})
    return _recall(core, c, ws, a, "consent", f"{a['title']}: agreement withdrawn. {reason}".strip(), actor)


def block(core, c, ws: str, actor: str, asset_key: str, reason: str) -> dict:
    """Stop using a picture, a sound, a voice or a recording, whatever its licence says. The same end as a withdrawn agreement."""
    a, now = get(c, ws, asset_key), core.clock.now()
    if a is None:
        raise NotFound("No such asset.")
    bump(c, "asset", ws, a["id"], None, status="blocked", conditions=reason[:300])
    audit.append(c, now, ws, actor, "asset.blocked", a["id"], {"asset": asset_key, "reason": reason[:300]})
    events.emit(c, now, ws, "assets", a["id"], {"blocked": True})
    return _recall(core, c, ws, a, "asset", f"{a['title']} may not be used any more. {reason}".strip(), actor)


def _recall(core, c, ws: str, a, kind: str, why: str, actor: str) -> dict:
    from ..deliver import recall
    r = recall.open_recall(core, c, ws, kind, a["key"], why, actor, assets=[a["id"]])
    if a["kind"] == "video":  # the person stands in the picture: the recording and its clips are deleted as well
        from .. import clips
        clips.forbidden(core, c, ws, a, why, [e["id"] for e in recall.dependents(c, ws, assets=[a["id"]])])
    return r
