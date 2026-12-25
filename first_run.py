"""Single edition gate. All operations are local and disposable."""

from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from control import Desk, media_hash, now, Path, json, ROOT
from safety import Simulation
import subprocess


def run():
    streams = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=width,height,codec_name,duration",
                "-of",
                "json",
                str(ROOT / "media/en.mp4"),
            ]
        )
    )["streams"]
    assert (
        len(streams) == 1
        and streams[0]["width"] < streams[0]["height"]
        and 30 <= float(streams[0]["duration"]) <= 60
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(ROOT / "media/en.mp4"),
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    with TemporaryDirectory() as tmp:
        d = Desk(tmp)
        t = d.login(
            "studio", "operator", (Path(tmp) / "studio-operator.key").read_text()
        )
        d.act(t, dict(action="hold", lang="en", epoch=1, version=1))
        assert d.read(t)["edits"]["en"]["status"] == "Held"
        d.act(
            t,
            dict(
                action="correct",
                lang="en",
                epoch=2,
                version=1,
                title="Why Dallas went dark on April 8, 2024",
                voice="silent",
            ),
        )
        d.act(
            t,
            dict(
                action="trial", epoch=3, version=1, request="Flag captions over 12 cps"
            ),
        )
        d.act(t, dict(action="backup", epoch=4, version=1))
        d.act(t, dict(action="stop"))
        d = Desk(tmp)
        s = d.read(t)
        assert s["safe"]["stopped"] and not s["safe"]["publishing"]
        assert d.recover("studio")["edits"][0][1] == "Recheck"
        sim = Simulation(str(Path(tmp) / "sim.sqlite"))
        sim.create("w", "owner", 10)
        for e in "abc":
            sim.draft("w", "owner", e, "shorts", "test", ["eclipse"])
            sim.approve("w", "owner", e, "op", 1)
        with ThreadPoolExecutor(3) as ex:
            rows = list(
                ex.map(
                    lambda e: sim.reserve(
                        "w", "op", e, e, 1, job=3, retry=1, retries=1
                    ),
                    "abc",
                )
            )
        assert sim.state("w")["budget"]["reserved"] == 8
        op = next(r["operation"] for r in rows if not r["hold"])

        def crash():
            raise TimeoutError()

        try:
            sim.dispatch("w", "op", op, 1, before_send=crash)
        except TimeoutError:
            pass
        sim.reconcile("w", "owner", op)
        sim.dispatch("w", "op", op, 1)
        return dict(
            time=now(),
            mode="controlled local + simulated only",
            english=media_hash("en"),
            streams=streams,
            actions=[x["action"] for x in s["history"]][::-1],
            stop=s["safe"]["receipts"][0],
            reserved=8,
            held=1,
            retry="crash before send, reconciled, retried in simulator",
            youtube="blocked: no account, rights sign-off, live grant or provider evidence",
        )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
