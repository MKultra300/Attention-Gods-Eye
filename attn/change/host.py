"""The app's side of a feature's questions. It reads inside one workspace, writes only the feature's own entries, and turns a wish
into a suggestion for a person. All changes of one step are kept together at its end or not at all."""
from __future__ import annotations

import json
import re

from ..kernel import audit, events
from ..kernel.clock import new_id
from ..kernel.db import J, ins
from ..kernel.errors import AttnError
from ..kernel.incidents import open_item
from ..produce import studio
from ..story import claims as C, write
from ..story.lang import MARKET
from . import box
from .pretend import MOST_ROWS, NEEDS, PERMISSIONS, Rules, Sample as _Sample

__all__ = ["Live", "NEEDS", "PERMISSIONS", "Sample", "captions"]


class Sample(_Sample):
    refuse = box.Refuse


def captions(srt: str) -> list[dict]:
    """A subtitle file as a list of {start, end, text}, in seconds."""
    s = lambda t: round(sum(float(x) * k for x, k in zip(t.replace(",", ".").split(":"), (3600, 60, 1))), 3)
    out = []
    for b in re.split(r"\n\s*\n", srt.strip()):
        m = re.match(r"\s*\d+\s*\n([\d:,.]+) --> ([\d:,.]+)\s*\n(.*)", b, re.S)
        if m:
            out.append({"start": s(m[1]), "end": s(m[2]), "text": " ".join(m[3].split())})
    return out


class Live(Rules):
    refuse = box.Refuse

    def __init__(self, core, ws: str, key: str, allowed: list[str], trial: bool = False) -> None:
        super().__init__(allowed)
        self.core, self.ws, self.key, self.trial, self.seen = core, ws, key, trial, {}

    # reading -----------------------------------------------------------------------------------------------------
    def _all(self, sql: str, *a) -> list:
        return self.core.store.all(sql, *a)

    @staticmethod
    def _n(limit) -> int:
        return max(1, min(int(limit), MOST_ROWS))

    @staticmethod
    def _head(e) -> dict:
        return {"id": e["id"], "story": e["story_id"], "title": json.loads(e["meta"]).get("title", ""), "lang": e["lang"], "market": MARKET.get(e["lang"], "*"), "state": e["state"], "revision": e["revision"], "duration_ms": e["duration_ms"], "updated_at": e["updated_at"]}

    def editions_read(self, story=None, lang=None, state=None, limit=200):
        """The newest version of every language of every story."""
        return [self._head(e) for e in self._all("SELECT * FROM edition e WHERE workspace_id=? AND (?2 IS NULL OR story_id=?2) AND (?3 IS NULL OR lang=?3) AND (?4 IS NULL OR state=?4) "
                                                 "AND NOT EXISTS(SELECT 1 FROM edition n WHERE n.story_id=e.story_id AND n.lang=e.lang AND n.revision>e.revision) ORDER BY updated_at DESC,id LIMIT ?5", self.ws, story, lang, state, self._n(limit))]

    def edition_read(self, id):
        e = self.core.store.one("SELECT * FROM edition WHERE id=? AND workspace_id=?", str(id), self.ws)
        if e is None:
            raise self.refuse("No such edition.")
        script, qc, f = json.loads(e["script"]), json.loads(e["qc"]), json.loads(e["files"] or "{}").get("subtitles")
        try:
            cap = captions(studio.blob(self.core, f["sha256"]).read_text("utf-8")) if f else []
        except Exception:  # an edition without its files is still an edition
            cap = []
        read = script.get("read", [])
        return {**self._head(e), "about": json.loads(e["meta"]).get("description", "").split("\n")[0], "captions": cap, "problems": [x["detail"] for x in qc.get("findings", []) if x.get("level") in ("critical", "hold")][:10],
                "beats": [{"id": b["id"], "headline": b.get("headline", ""), "say": (read[i] if i < len(read) else "").replace(" / ", " "), "as_written": b.get("say", "")} for i, b in enumerate(script.get("beats", []))]}

    def stories_read(self, state=None, limit=200):
        out = []
        for s in self._all("SELECT * FROM story WHERE workspace_id=? AND (?2 IS NULL OR state=?2) ORDER BY created_at DESC,id LIMIT ?3", self.ws, state, self._n(limit)):
            eds = {e["lang"]: {"id": e["id"], "state": e["state"]} for e in self._all("SELECT id,lang,state FROM edition WHERE story_id=? ORDER BY revision", s["id"])}
            out.append({**{k: s[k] for k in ("id", "title", "kind", "state", "created_at", "expires_at")}, "editions": eds, "facts": [{"text": c["text"], "kind": c["kind"], "status": c["status"]} for c in C.of_story(self.core.store.c, s["id"]).values()]})
        return out

    def deliveries_read(self, state=None, limit=200):
        return [{"id": o["id"], "edition": o["edition_id"], "story": o["story_id"], "lang": o["lang"], "to": o["label"], **{k: o[k] for k in ("environment", "state", "visibility", "publish_at", "confirmed_at")}} for o in
                self._all("SELECT o.*,e.lang,e.story_id,a.label,a.environment FROM op o JOIN edition e ON e.id=o.edition_id JOIN account a ON a.id=o.account_id WHERE o.workspace_id=? AND (?2 IS NULL OR o.state=?2) ORDER BY o.publish_at DESC,o.id LIMIT ?3", self.ws, state, self._n(limit))]

    def costs_read(self):
        """Per edition, in millionths of the currency. Estimates and paid amounts stay apart."""
        rows, out = self._all("SELECT ref,currency,CASE kind WHEN 'estimate' THEN 'estimate' ELSE 'actual' END k,sum(CASE kind WHEN 'credit' THEN -abs(micro) ELSE micro END) n FROM money WHERE workspace_id=? AND ref_kind='edition' AND kind IN('estimate','actual','late_bill','credit') GROUP BY ref,currency,k", self.ws), {}
        for r in rows:
            out.setdefault(r["ref"], {"estimate": 0, "actual": 0})[r["k"]] += r["n"]
        return {"currency": rows[0]["currency"] if rows else "USD", "editions": out}

    def edition_propose(self, edition, lines, reason):
        e = self.core.store.one("SELECT script,lang FROM edition WHERE id=? AND workspace_id=?", str(edition), self.ws)
        if e is not None:
            if json.loads(e["script"])["kind"] == "clip":
                raise self.refuse("A clip is changed by a person on the page Clips, not by a suggestion.")
            try:
                write.valid_edits(json.loads(e["script"])["kind"], e["lang"], lines)
            except AttnError as x:
                raise self.refuse(f"This text cannot be used: {x.message}") from None
            except (KeyError, TypeError, ValueError, AttributeError):
                raise self.refuse("A suggestion has the form {title, beats: {name: {h, s, n}}}.") from None
        return super().edition_propose(edition, lines, reason)

    # its own entries ----------------------------------------------------------------------------------------------
    def read(self, key):
        raw = self.core.store.val("SELECT v FROM feature_kv WHERE workspace_id=? AND feature_id=? AND k=?", self.ws, self.key, key)
        self.seen[key] = raw
        return json.loads(raw) if raw is not None else None

    def sizes(self):
        return {r["k"]: r["n"] for r in self._all("SELECT k,length(CAST(v AS BLOB)) n FROM feature_kv WHERE workspace_id=? AND feature_id=?", self.ws, self.key)}

    def waiting(self):
        return self.core.store.val("SELECT count(*) FROM job WHERE workspace_id=? AND feature_id=? AND state IN('queued','held','leased')", self.ws, self.key)

    def wish_id(self):
        self.wishes[-1]["id"] = new_id("pr")
        return self.wishes[-1]["id"]

    @property
    def changed(self) -> bool:
        return bool(self.puts or self.jobs or self.wishes)

    def commit(self, c, title: str) -> bool:
        """Write everything this step did. False when somebody else changed an entry it had read: then it has to run again."""
        now = self.core.clock.now()
        for k, raw in self.seen.items():
            r = c.execute("SELECT v FROM feature_kv WHERE workspace_id=? AND feature_id=? AND k=?", (self.ws, self.key, k)).fetchone()
            if (r[0] if r else None) != raw:
                return False
        for k, v in self.puts.items():
            if v is None:
                c.execute("DELETE FROM feature_kv WHERE workspace_id=? AND feature_id=? AND k=?", (self.ws, self.key, k))
            else:
                c.execute("INSERT INTO feature_kv VALUES(?,?,?,?,?) ON CONFLICT(workspace_id,feature_id,k) DO UPDATE SET v=excluded.v,updated_at=excluded.updated_at", (self.ws, self.key, k, J(v), now))
        for j in self.jobs:
            self.core.jobs.enqueue(c, self.ws, "feature.run", f"feature:{self.ws}:{self.key}:{new_id('x')}", {"feature": self.key, "data": j["data"], "name": j["name"]}, priority=70, not_before=now + j["ms"], feature_id=self.key)
        for w in [] if self.trial else self.wishes:
            e = c.execute("SELECT version,lang,meta FROM edition WHERE id=? AND workspace_id=?", (w["edition"], self.ws)).fetchone()
            ins(c, "proposal", id=w["id"], workspace_id=self.ws, feature_id=self.key, edition_id=w["edition"], edition_version=e["version"], edits=w["lines"], reason=w["reason"], state="open", created_at=now)
            open_item(c, now, self.ws, f"proposal:{w['id']}", "proposal", "proposal", w["id"], f"{title} suggests another text", w["reason"], f"{json.loads(e['meta']).get('title', '')} ({e['lang']}). Nothing changes until you accept it.", {"label": "Look at the suggestion", "do": "proposal.decide"})
            audit.append(c, now, self.ws, f"feature:{self.key}", "edition.proposed", w["edition"], {"proposal": w["id"]})
        if self.puts or self.jobs or self.wishes:
            events.emit(c, now, self.ws, "features", self.key, {"entries": len(self.puts), "work": len(self.jobs)})
        return True
