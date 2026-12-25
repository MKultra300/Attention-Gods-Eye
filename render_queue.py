"""One local preview worker. No code, filenames, text or command options from callers."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None

MEDIA = Path(__file__).resolve().parent / "media"
RENDERER = "b83cef4fbced9a6f084f0c3f0974b58a3894f5b260edf6cf543a52c91efe478a"
PINS = {
    "en": "a97934e94e0093bfff11e16641babbdccfa290d43169ff551d0cfcca3e8117ef",
    "ko": "5bfaec62236fa6842df56ca7715b585f1e9f608db984fc577d00160be6d64011",
    "vi": "b86738b3d29d44c94238282a2e73091de92f1bb912f9140b2f32eab8069c0974",
    "ja": "fbe1cd250bb06585cd3eb4c151cf24504f84d19d1df9a6183e43056b764fc55a",
    "hi": "246db9d4757de10cbc30a1479852a12026115f9f75f19721ef207b02861e8b57",
}
TIMEOUT = 180
ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
}
SCRIPT = """import runpy,sys
from pathlib import Path
runpy.run_path("render.py")["render"](sys.argv[1],Path("output"),size=(360,640),fps=12)
"""


def stamp():
    return datetime.now(UTC).isoformat()


def available():
    return bool(
        fcntl
        and all(find_spec(m) is not None for m in ("scipy", "numpy", "PIL"))
        and all(os.access("/usr/bin/" + cmd, os.X_OK) for cmd in ("ffmpeg", "ffprobe"))
        and all(
            Path("/usr/share/fonts", p).is_file()
            for p in (
                "opentype/noto/NotoSansCJK-Bold.ttc",
                "truetype/noto/NotoSans-Bold.ttf",
                "truetype/noto/NotoSansDevanagari-Bold.ttf",
            )
        )
    )


def verify(space, lang):
    if space not in ("lab", "studio") or type(lang) is not str or lang not in PINS:
        raise ValueError("Unknown preview route")
    bundle = {}
    for name, expected in [("render.py", RENDERER), (lang + ".json", PINS[lang])]:
        src = MEDIA / name
        if src.is_symlink() or not src.is_file() or src.stat().st_size > 128000:
            raise ValueError("Missing render input")
        raw = src.read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise ValueError("Render input changed")
        bundle[name] = raw
    ident = sha256(
        "|".join([space, lang, RENDERER, PINS[lang], SCRIPT]).encode()
    ).hexdigest()
    return ident, bundle


class RenderQueue:
    def __init__(self, base_directory):
        self.root = Path(base_directory)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / "previews.sqlite"
        with self.db() as db:
            db.executescript("""PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS frozen(space TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, space TEXT, lang TEXT, status TEXT,
              created TEXT, finished TEXT, attempts INTEGER, sha256 TEXT, media BLOB,
              UNIQUE(space,lang));""")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    def state(self, space):
        if space not in ("studio", "lab"):
            raise ValueError("Unknown workspace")
        with self.db() as db:
            frozen = bool(
                db.execute("SELECT 1 FROM frozen WHERE space=?", (space,)).fetchone()
            )
            jobs = [
                dict(j)
                for j in db.execute(
                    "SELECT id,lang,status,created,finished,attempts,sha256 FROM jobs WHERE space=? ORDER BY rowid",
                    (space,),
                )
            ]
        return {"available": available() and not frozen, "frozen": frozen, "jobs": jobs}

    def queue(self, space, lang):
        if not available():
            raise ValueError("Local renderer unavailable")
        ident, _ = verify(space, lang)
        with self.db() as db:
            if db.execute("SELECT 1 FROM frozen WHERE space=?", (space,)).fetchone():
                raise ValueError("Preview access revoked")
            db.execute(
                "INSERT OR IGNORE INTO jobs VALUES (?,?,?,'queued',?,NULL,0,NULL,NULL)",
                (ident, space, lang, stamp()),
            )
            row = db.execute(
                "SELECT id,status,attempts FROM jobs WHERE space=? AND lang=?",
                (space, lang),
            ).fetchone()
            if not row or row["id"] != ident:
                raise ValueError("Changed render profile")
            if row["status"] == "failed" and row["attempts"] < 4:
                db.execute(
                    "UPDATE jobs SET status='queued',finished=NULL WHERE id=?", (ident,)
                )
        return self.state(space)

    def revoke(self, space):
        if space not in ("studio", "lab"):
            raise ValueError("Unknown workspace")
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO frozen VALUES (?)", (space,))
            db.execute(
                "UPDATE jobs SET status='cancelled',finished=?,sha256=NULL,media=NULL WHERE space=? AND status!='cancelled'",
                (stamp(), space),
            )
        return self.state(space)

    def get(self, space, lang):
        ident, _ = verify(space, lang)
        with self.db() as db:
            row = db.execute(
                "SELECT media,sha256 FROM jobs WHERE id=? AND space=? AND lang=? AND status='ready' AND NOT EXISTS(SELECT 1 FROM frozen WHERE space=?)",
                (ident, space, lang, space),
            ).fetchone()
            if (
                row
                and type(row["media"]) is bytes
                and row["media"]
                and sha256(row["media"]).hexdigest() == row["sha256"]
            ):
                return row["media"]
        raise ValueError("Preview unavailable or mismatched")

    def _render(self, job):
        ident, bundle = verify(job["space"], job["lang"])
        if ident != job["id"]:
            raise ValueError("Render profile changed")
        with tempfile.TemporaryDirectory(prefix="attn-render-") as tmp:
            for name, raw in bundle.items():
                (Path(tmp) / name).write_bytes(raw)
            env = dict(ENV, HOME=tmp, TMPDIR=tmp)
            with subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", SCRIPT, job["lang"]],
                cwd=tmp,
                env=env,
                start_new_session=True,
                close_fds=True,
                # Retain this lock across abrupt loss of the supervising process.
                pass_fds=(job["lock_fd"],),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ) as child:
                deadline = time.monotonic() + TIMEOUT
                try:
                    while child.poll() is None:
                        if time.monotonic() > deadline:
                            raise TimeoutError()
                        with self.db() as db:
                            if not db.execute(
                                "SELECT 1 FROM jobs WHERE id=? AND status='rendering'",
                                (ident,),
                            ).fetchone():
                                raise ValueError("Cancelled")
                        time.sleep(0.25)
                    if child.returncode:
                        raise ValueError("Render failed")
                finally:
                    if child.poll() is None:
                        try:
                            os.killpg(child.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            video = Path(tmp) / "output" / (job["lang"] + ".mp4")
            if video.is_symlink() or not 1024 < video.stat().st_size < 12_000_000:
                raise ValueError("Invalid movie size")
            check = subprocess.run(
                [
                    "/usr/bin/ffprobe",
                    "-v",
                    "error",
                    "-count_frames",
                    "-show_entries",
                    "stream=codec_name,width,height,nb_read_frames,duration,r_frame_rate",
                    "-of",
                    "json",
                    str(video),
                ],
                cwd=tmp,
                env=env,
                timeout=20,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
            )
            if json.loads(check.stdout)["streams"] != [
                {
                    "codec_name": "h264",
                    "width": 360,
                    "height": 640,
                    "nb_read_frames": "444",
                    "duration": "37.000000",
                    "r_frame_rate": "12/1",
                }
            ]:
                raise ValueError("Unexpected preview format")
            return video.read_bytes()

    def tick(self):
        """One blocking render. An idle or competing worker returns False immediately."""
        if not available():
            return False
        with (self.root / "preview.lock").open("ab") as gate:
            try:
                fcntl.flock(gate.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            with self.db() as db:
                # Acquired process lock means an old rendering claim lost its worker.
                db.execute(
                    "UPDATE jobs SET status='failed',finished=? WHERE status='rendering' AND attempts>=4",
                    (stamp(),),
                )
                row = db.execute("""SELECT id,space,lang FROM jobs WHERE status IN ('queued','rendering')
                          AND space NOT IN (SELECT space FROM frozen) AND attempts<4 ORDER BY attempts,rowid LIMIT 1""").fetchone()
                if row is None:
                    return False
                db.execute(
                    "UPDATE jobs SET status='rendering',attempts=attempts+1 WHERE id=?",
                    (row["id"],),
                )
            try:
                body = self._render({**row, "lock_fd": gate.fileno()})
                if verify(row["space"], row["lang"])[0] != row["id"]:
                    raise ValueError("Source changed")
                values = "ready", sha256(body).hexdigest(), body
            except (
                OSError,
                sqlite3.Error,
                subprocess.SubprocessError,
                ValueError,
                TypeError,
                KeyError,
            ):
                values = "failed", None, None
            with self.db() as db:
                db.execute(
                    "UPDATE jobs SET status=?,sha256=?,media=?,finished=? WHERE id=? AND status='rendering' AND space NOT IN (SELECT space FROM frozen)",
                    (*values, stamp(), row["id"]),
                )
            return True
