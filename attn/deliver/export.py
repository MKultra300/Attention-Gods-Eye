"""A ready-to-post folder on this computer. This is the honest route when a platform has not authorized us: nothing is posted."""
from __future__ import annotations

import json
import shutil

from ..kernel.files import save_json
from ..kernel.clock import iso

GUIDE = """HOW TO POST THIS BY HAND

1. Watch video.mp4 to the end, with sound.
2. Upload video.mp4 to the platform you use, from your own signed-in app.
3. Copy the title and the description from post.txt. Keep the sources and the AI-voice line.
4. Use cover.jpg as the cover and subtitles.srt as the captions where the platform allows it.
5. {label}
6. Do not post after {until}. The story will be out of date.
{open}
Nothing in this folder has been posted. The app cannot see what you do with it: mark it as posted there if you want it tracked.
"""


class Export:
    name = "export"

    def __init__(self, core, account: dict) -> None:
        self.core, self.a = core, account

    def folder(self, op_id: str):
        return self.core.home / "exports" / op_id

    def deliver(self, op: dict, e, story, notes: list[str], sources: list[str]) -> dict:
        from ..produce import studio
        d, tmp = self.folder(op["id"]), self.folder(op["id"] + ".tmp")
        files, meta = json.loads(e["files"]), json.loads(e["meta"])
        practice = bool(self.core.store.val("SELECT practice FROM workspace WHERE id=?", op["workspace_id"]))
        if practice:
            notes = ["This package comes from a practice workspace. Its review does not count as a real language review.", *notes]
        if not (d / "manifest.json").exists():
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            for k, name in (("video", "video.mp4"), ("cover", "cover.jpg"), ("subtitles", "subtitles.srt")):
                shutil.copyfile(studio.blob(self.core, files[k]["sha256"]), tmp / name)
            (tmp / "post.txt").write_text(f"TITLE\n{meta['title']}\n\nDESCRIPTION\n{meta['description']}\n\nTAGS\n{', '.join(meta['tags'])}\n", "utf-8")
            (tmp / "READ ME FIRST.txt").write_text(GUIDE.format(label="Tick the platform’s “altered or synthetic content” box: the voice is generated.", until=iso(story["expires_at"])[:16].replace("T", " ") + " UTC" if story["expires_at"] else "the date in the story",
                                                                open="".join(f"\nBefore a public post: {n}" for n in notes) + "\n" if notes else ""), "utf-8")
            save_json(tmp / "manifest.json", {"schema": "attn.export.v1", "workspace": op["workspace_id"], "op": op["id"], "edition": e["id"], "digest": e["digest"], "lang": e["lang"], "sources": sources,
                                                      "files": {k: files[k]["sha256"] for k in ("video", "cover", "subtitles")}, "disclosures": meta["disclosures"], "made_at": iso(self.core.clock.now()), "practice": practice, "posted": False})
            if d.exists():
                shutil.rmtree(d)
            tmp.rename(d)
        return {"post": op["id"], "folder": str(d), "bytes": sum(p.stat().st_size for p in d.iterdir())}

    def remove(self, op_id: str) -> bool:
        d = self.folder(op_id)
        shutil.rmtree(d, ignore_errors=True)
        return not d.exists()

    def link(self, post: str) -> str:
        return ""
