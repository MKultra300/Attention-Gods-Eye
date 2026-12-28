"""Core side of production: create an edition revision, hand the plan to the media worker, judge the result, seal it with a digest."""
from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from ..data import assets, records
from ..kernel import audit, events
from ..kernel.files import stable, digest
from ..kernel.clock import new_id
from ..kernel.db import J, ins
from ..kernel.errors import Conflict, Invalid, NotFound, Permanent, StaleLease, Transient, Wait
from ..kernel.incidents import close_item, open_item
from ..kernel.jobs import OFF, stay
from ..kernel.words import cut
from ..story import check, claims as C, write
from ..story.numbers import NAMES

ROOT = Path(__file__).resolve().parents[2]
KEEP = {"video.mp4": "video", "cover.jpg": "cover", "subtitles.srt": "subtitles", "qc.json": "qc", "render.json": "render", "timeline.json": "timeline"}
LIVE_STATES = ("draft", "queued", "rendering", "held", "review", "approved")


DONE = {"finished": True}  # the handler closed its own job together with its result


@functools.lru_cache
def engine() -> str:
    """Identifies the exact media code and libraries. A file made by another engine is never reused."""
    h = hashlib.sha256()
    for p in sorted((ROOT / "attn" / "produce").glob("*.py")) + sorted((ROOT / "packaging").glob("requirements-media*.txt")):
        h.update(p.name.encode() + b"\0" + p.read_bytes())
    h.update(Path(os.environ.get("ATTN_MODELS", "")).name.encode())
    return h.hexdigest()[:16]


NEEDS = {"find": ("voices",), "render": ("speak", "listen")}  # a narrated film is listened to again when it is finished


def python() -> str:
    return os.environ.get("ATTN_MEDIA_PYTHON") or str(ROOT / ".venv-media" / "bin" / "python")


def cache(core) -> Path:
    """Drawn plates and spoken sentences, so that a small change does not start from nothing. Emptied when a source is revoked."""
    return Path(os.environ.get("ATTN_MEDIA_CACHE") or core.home / "cache")


def worker(args: list[str], cwd: Path, limit_s: int, alive=lambda: True, keep: Path | None = None) -> dict:
    """Run the media worker in its own process group with no secrets in its environment. Stop it when the lease is gone or the app is switched off."""
    from .. import parts
    parts.need(*NEEDS.get(args[0], ()))
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "ATTN_MODELS", "ATTN_MEDIA_CACHE", "ATTN_RENDER_WORKERS", "LD_LIBRARY_PATH")}
    env.update(PYTHONPATH=str(ROOT), ATTN_PARENT=str(os.getpid()))
    if keep:
        env["ATTN_MEDIA_CACHE"] = str(keep)
    try:
        p = subprocess.Popen([python(), "-m", "attn.produce", *args], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, text=True)
    except FileNotFoundError as e:
        raise Permanent("The media engine is not installed on this computer.", "media:engine") from e
    t0 = time.monotonic()
    while True:
        try:
            out, err = p.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            late = time.monotonic() - t0 > limit_s
            if OFF.is_set() or late or not alive():
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                stay()
                raise Transient("Rendering took too long and was stopped." if late else "Rendering was handed to another worker.", "media:slow") from None
    if p.returncode:
        text = err.strip().splitlines()[-1][:300] if err.strip() else f"exit code {p.returncode}"
        raise (Transient if p.returncode in (-9, -15) or "No space" in err or "Cannot allocate" in err else Permanent)(f"The media engine stopped: {text}", "media:engine")
    return json.loads([x for x in out.splitlines() if x.startswith("{")][-1]) if "{" in out else {}


def create(core, c, ws: str, story_id: str, lang: str, actor: str, *, edits: dict | None = None, voice: str | None = None, reason: str = "new", expect: int | None = None, of: str | None = None, priority: int = 50) -> str:
    """A new revision of one language. The previous one keeps its files and history, but loses any approval.
    `of` and `expect` name the revision and its version a person looked at; when there is a newer one, nothing is overwritten."""
    st = c.execute("SELECT * FROM story WHERE id=? AND workspace_id=?", (story_id, ws)).fetchone()
    if st is None:
        raise NotFound("No such story.")
    now = core.clock.now()
    old = c.execute("SELECT * FROM edition WHERE story_id=? AND lang=? ORDER BY revision DESC LIMIT 1", (story_id, lang)).fetchone()
    if expect is not None and (old["version"] if old else 0) != expect or of is not None and (old is None or old["id"] != of):
        raise Conflict("Someone changed this edition while you were editing. Your text is kept; compare it with the new version.", current=old["version"] if old else 0)
    if edits is None and old:
        edits = json.loads(old["script"]).get("edits", {})
    if st["kind"] == "clip":
        from .. import clips
        clips.valid(c, st, lang, edits or {})
        speaker = clips.voice(c, ws, st, voice)
    else:
        if edits:
            write.valid_edits(st["kind"], lang, edits)
        if edits is None:
            from .. import flow
            edits = flow.settings(c, ws)["kinds"].get(st["kind"], {}).get("texts", {}).get(lang, {})
        v = voice or (json.loads(old["voice"])["asset"] if old and old["voice"] else assets.default_voice(c, ws, lang))
        a = assets.get(c, ws, v)
        if a is None or a["kind"] != "voice":
            raise Invalid("Choose a voice from the list.")
        speaker = {"asset": v, "sid": json.loads(a["generation"])["sid"]}
    eid = ins(c, "edition", id=new_id("ed"), workspace_id=ws, story_id=story_id, lang=lang, revision=(old["revision"] + 1) if old else 1, state="queued", script={"kind": st["kind"], "edits": edits or {}}, meta={}, files={}, qc={},
              voice=speaker, supersedes=old["id"] if old else None, trace_id=st["trace_id"], created_at=now, updated_at=now)
    if old:
        from ..deliver import ops
        if old["state"] in LIVE_STATES:
            c.execute("UPDATE edition SET state='superseded',hold_reason=?,version=version+1,updated_at=? WHERE id=?", (f"Replaced: {reason}", now, old["id"]))
        c.execute("UPDATE approval SET revoked_at=?,revoke_reason=? WHERE edition_id=? AND revoked_at IS NULL", (now, f"replaced: {reason}"[:200], old["id"]))
        ops.release_edition(core, c, ws, old["id"], f"A newer version replaced this one: {reason}", actor)
    core.jobs.enqueue(c, ws, "edition.render", f"render:{eid}", {"edition_id": eid}, priority=priority, trace_id=st["trace_id"])
    audit.append(c, now, ws, actor, "edition.created", eid, {"story": story_id, "lang": lang, "reason": reason})
    events.emit(c, now, ws, "editions", eid, {"lang": lang, "state": "queued"})
    return eid


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def put_blob(core, src: Path) -> dict:
    """Store a file under its own digest. A damaged copy that is already there gets replaced."""
    d = sha_file(src)
    dst = core.blobs / d[:2] / d
    if not dst.exists() or sha_file(dst) != d:
        dst.parent.mkdir(exist_ok=True)
        tmp = dst.with_suffix(".tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    return {"sha256": d, "bytes": dst.stat().st_size}


def blob(core, sha: str) -> Path:
    if len(sha) != 64 or not all(x in "0123456789abcdef" for x in sha):
        raise Invalid("Not a file reference.")
    p = core.blobs / sha[:2] / sha
    if not p.is_file():
        raise NotFound("This file is no longer stored.")
    return p


def digest_of(files: dict, meta: dict, lang: str, deps: list, voice: dict) -> str:
    return digest(stable({"schema": "attn.edition.v1", "files": {k: v["sha256"] for k, v in files.items() if k in ("video", "cover", "subtitles")}, "meta": meta, "lang": lang, "deps": deps, "voice": voice}).decode())


def verify(core, c, e) -> str | None:
    """Re-read the exact final files. Returns what is wrong, or None."""
    files, meta = json.loads(e["files"]), json.loads(e["meta"])
    deps = [[r["kind"], r["ref"], r["ref_revision"]] for r in c.execute("SELECT kind,ref,ref_revision FROM edition_dep WHERE edition_id=? ORDER BY kind,ref", (e["id"],))]
    if digest_of(files, meta, e["lang"], deps, json.loads(e["voice"])) != e["digest"]:
        return "The edition's description or sources changed after it was sealed."
    for k in ("video", "cover", "subtitles"):
        if k not in files:
            return f"The {k} is missing."
        if sha_file(blob(core, files[k]["sha256"])) != files[k]["sha256"]:
            return f"The {k} file changed after it was sealed."
    return None


def released(c, ws, lang, story_id, since) -> list[dict]:
    """Titles and covers already out in this language, to catch repetition."""
    q = c.execute("SELECT DISTINCT e.id,e.meta,e.story_id FROM edition e JOIN op o ON o.edition_id=e.id WHERE e.workspace_id=? AND e.lang=? AND e.story_id<>? AND o.kind='publish' AND o.state IN ('scheduled','told','private','unlisted','public','uploaded','processing') AND o.created_at>?",
                  (ws, lang, story_id, since))
    return [{"story": r["story_id"], "title": json.loads(r["meta"]).get("title", ""), "cover": json.loads(r["meta"]).get("cover", "")} for r in q]


def reusable(core, e, plan_id: str) -> dict | None:
    """Files of an earlier revision made from the identical plan by the identical engine, if every byte is still right.
    A correction of the title or description then takes a moment and cannot change the approved picture or voice."""
    for r in core.store.all("SELECT files FROM edition WHERE story_id=? AND lang=? AND id<>? AND digest IS NOT NULL AND json_extract(qc,'$.plan')=? ORDER BY revision DESC LIMIT 3", e["story_id"], e["lang"], e["id"], plan_id):
        files = json.loads(r["files"])
        try:
            if set(files) >= set(KEEP.values()) and all(sha_file(blob(core, f["sha256"])) == f["sha256"] for f in files.values()):
                return files
        except (NotFound, OSError):
            continue
    return None


def _sky(core, e, st, voice: dict, edits: dict, now: int) -> tuple[dict, list, list]:
    """A film about the sky: its text, what is wrong with it, and what it rests on."""
    s, ws = core.store, e["workspace_id"]
    claims = C.of_story(s.c, st["id"])
    for v in claims.values():
        v["evidence"] = [dict(r) for r in s.all("SELECT origin,url,stance FROM evidence WHERE claim_id=? AND claim_revision=? ORDER BY origin,url", v["id"], v["revision"])]
    try:
        b = write.build(st["kind"], e["lang"], claims, int(digest(st["slug"])[:6], 16), voice, edits)
    except KeyError as x:
        return {}, [{"code": "text.unknown_fact", "level": "critical", "detail": f"The text uses a fact this story does not have: {x}.", "at": None}], []
    deps = [["claim", claims[k]["id"], claims[k]["revision"]] for k in b["claims"]] + [["asset", a["id"], 1] for a in assets.used_by(s.c, ws, b["plan"], voice)] + \
           [["source", x, 1] for x in sorted({r[0] for k in b["claims"] for r in s.all("SELECT DISTINCT source_id FROM evidence WHERE claim_id=? AND source_id IS NOT NULL AND claim_revision=?", claims[k]["id"], claims[k]["revision"])})]
    return b, check.script(b, claims, now, released(s.c, ws, e["lang"], st["id"], now - 30 * 86_400_000)), deps


def render(core, job) -> dict:
    """The `edition.render` job."""
    from .. import clips
    ws, eid = job["workspace_id"], job["payload"]["edition_id"]
    s = core.store
    e = s.one("SELECT * FROM edition WHERE id=? AND workspace_id=?", eid, ws)
    if e is None or e["state"] not in ("queued", "rendering"):
        return {"skipped": e["state"] if e else "gone"}
    st = s.one("SELECT * FROM story WHERE id=?", e["story_id"])
    now, voice, clip = core.clock.now(), json.loads(e["voice"]), st["kind"] == "clip"
    if clip:
        b, pre = clips.build(core, s.c, e, st)
        deps = clips.deps(s.c, b)
    else:
        b, pre, deps = _sky(core, e, st, voice, json.loads(e["script"]).get("edits"), now)
    if check.verdict(pre) in ("hold", "blocked"):
        return hold(core, job, e, pre, b or None, check.verdict(pre))
    with s.tx() as c:
        c.execute("UPDATE edition SET state='rendering',script=?,meta=?,version=version+1,updated_at=? WHERE id=? AND state='queued'", (J(b["script"]), J(b["meta"]), now, eid))
        events.emit(c, now, ws, "editions", eid, {"state": "rendering"})
    work = core.home / "work" / f"{eid}-{job['fence']}"
    shutil.rmtree(work, ignore_errors=True)
    (work / "out").mkdir(parents=True)
    alive = lambda: s.val("SELECT fence FROM job WHERE id=? AND state='leased'", job["id"]) == job["fence"]
    t0 = time.monotonic()
    plan_id = digest(stable({"plan": b["plan"], "engine": engine()}))[:32]
    files = reusable(core, e, plan_id)
    reused = files is not None
    try:
        if reused:
            t1 = t2 = time.monotonic()
            qc = json.loads(blob(core, files["qc"]["sha256"]).read_text("utf-8"))
        else:
            if clip:
                try:
                    clips.make(core, s.c, b, work, alive)
                except clips.Unreadable as x:
                    return hold(core, job, e, [{"code": "film.unreadable", "level": "critical", "detail": x.message, "at": None}], b, "blocked")
                t1 = t2 = time.monotonic()
            else:
                for p in b["plan"]["plates"].values():
                    if "record" in p:
                        (work / p["fits"]).write_bytes(records.read(core, p["record"]))
                (work / "plan.json").write_text(json.dumps(b["plan"], ensure_ascii=False), "utf-8")
                worker(["render", str(work / "plan.json"), str(work / "out")], ROOT, 1500, alive, cache(core))
                t1 = time.monotonic()
                worker(["inspect", str(work / "plan.json"), str(work / "out")], ROOT, 900, alive)
                t2 = time.monotonic()
            qc = json.loads((work / "out" / "qc.json").read_text("utf-8"))
            files = {name: put_blob(core, work / "out" / f) for f, name in KEEP.items()}
        found = pre + ([dict(x) for x in qc["findings"]] if clip else check.media(qc, b))
    except Wait:
        with s.tx() as c:
            c.execute("UPDATE edition SET state='queued',version=version+1,updated_at=? WHERE id=? AND state='rendering'", (core.clock.now(), eid))
            events.emit(c, core.clock.now(), ws, "editions", eid, {"state": "queued"})
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    v = check.verdict(found)
    deps = sorted(deps)
    dg = digest_of(files, b["meta"], e["lang"], deps, voice)
    summary = {"verdict": v, "findings": found, "container": qc["container"], "sound": qc["sound"], "cover": qc["cover"], "ear": qc.get("ear"), "checks": check.VERSION, "heard": qc.get("heard", []), "plan": plan_id, "engine": engine(), "reused": reused,
               "seconds": {"render": round(t1 - t0, 1), "inspect": round(t2 - t1, 1)}}
    with s.tx() as c:
        now = core.clock.now()
        if c.execute("SELECT state FROM edition WHERE id=?", (eid,)).fetchone()[0] != "rendering":  # replaced or withdrawn meanwhile
            core.jobs.complete(job["id"], job["fence"], {"skipped": "replaced"}, c)
            return DONE
        c.execute("DELETE FROM edition_dep WHERE edition_id=?", (eid,))
        c.executemany("INSERT INTO edition_dep VALUES(?,?,?,?)", [(eid, *d) for d in deps])
        state = "review" if v in ("clean", "look") else "held"
        why = "" if state == "review" else "; ".join(x["detail"] for x in found if x["level"] == "critical")[:400]
        c.execute("UPDATE edition SET state=?,hold_reason=?,digest=?,files=?,qc=?,meta=?,script=?,duration_ms=?,render_ms=?,version=version+1,updated_at=? WHERE id=?",
                  (state, why, dg, J(files), J(summary), J(b["meta"]), J(b["script"]), round(qc["container"].get("duration", 0) * 1000), round((t2 - t0) * 1000), now, eid))
        ins(c, "review", id=new_id("rv"), workspace_id=ws, edition_id=eid, digest=dg, reviewer=check.VERSION, reviewer_kind="machine", lang=e["lang"], verdict={"clean": "pass", "look": "look", "blocked": "fail", "hold": "fail"}[v], scores={}, note=f"{len(found)} findings", at=now)
        if state == "held":
            open_item(c, now, ws, f"edition:{e['story_id']}:{e['lang']}", "edition", "edition", eid, f"Blocked by checks: {cut(b['meta']['title'], 90)}", why, f"The {NAMES[e['lang']]} edition cannot be approved. Other languages continue.", {"label": "Open the edition", "view": "edition", "ref": eid}, "high", st["expires_at"])
        else:
            close_item(c, now, ws, f"edition:{e['story_id']}:{e['lang']}", "Made again without critical findings.", "system")
        audit.append(c, now, ws, "worker", "edition.rendered", eid, {"digest": dg, "verdict": v, "lang": e["lang"]})
        events.emit(c, now, ws, "editions", eid, {"state": state, "lang": e["lang"]})
        core.jobs.complete(job["id"], job["fence"], {"digest": dg, "state": state}, c)
        if state == "review" and not clip:  # a person looks at every clip
            from ..deliver import desk
            desk.autopilot(core, c, ws, eid)
    return DONE


def hold(core, job, e, findings, b, v) -> dict:
    """Stop before rendering. A person decides, or the next refresh releases it."""
    ws, now = job["workspace_id"], core.clock.now()
    why = "; ".join(x["detail"] for x in findings if x["level"] in ("hold", "critical"))[:400]
    with core.store.tx() as c:
        c.execute("UPDATE edition SET state='held',hold_reason=?,qc=?,version=version+1,updated_at=? WHERE id=?", (why, J({"verdict": v, "findings": findings, "checks": check.VERSION}), now, e["id"]))
        if b:
            c.execute("UPDATE edition SET script=?,meta=? WHERE id=?", (J(b["script"]), J(b["meta"]), e["id"]))
        if v != "hold":  # a story on hold has its own line; one per language would only repeat it
            open_item(c, now, ws, f"edition:{e['story_id']}:{e['lang']}", "edition", "edition", e["id"], f"Blocked by checks: {cut((b or {}).get('meta', {}).get('title', 'new edition'), 90)}", why, f"The {NAMES[e['lang']]} edition is not made. Other languages continue.", {"label": "Correct the text", "view": "edition", "ref": e["id"]}, "high")
        audit.append(c, now, ws, "worker", "edition.held", e["id"], {"why": why, "lang": e["lang"]})
        events.emit(c, now, ws, "editions", e["id"], {"state": "held", "lang": e["lang"]})
        core.jobs.complete(job["id"], job["fence"], {"state": "held"}, c)
    return DONE


__all__ = ["create", "render", "blob", "verify", "digest_of", "worker", "StaleLease"]
