"""Twenty matched preview encodes. Only local files, no approvals or publishing."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from statistics import median
import json
import math
import re
import resource
import subprocess
import time

ROOT = Path(__file__).resolve().parent
LANGS = ("en", "ko", "vi", "ja", "hi")
PRESETS = ("veryfast", "ultrafast")
FF = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-threads", "2", "-filter_threads", "1"]
GATES = {"ssim_min": 0.95, "ssim_delta_max": 0.02, "seconds_max": 30,
         "cpu_seconds_max": 40, "max_bytes": 8_000_000}
RESULT = ROOT/"benchmark.json"


def file_hash(f):
    return sha256(f.read_bytes()).hexdigest()


def run(args):
    return subprocess.run(args, check=True, capture_output=True, text=True)


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_stime + usage.ru_utime


def stats(data):
    # Nearest-rank p95 for the 20-case samples.
    return {"median": round(median(data), 4), "p95": round(sorted(data)[math.ceil(.95*len(data))-1], 4)}


def check_source(src, known_digest):
    if src.is_symlink() or file_hash(src) != known_digest:
        raise ValueError("source changed")


def trial(case, preset, source, tmp):
    w, h, fps = case["width"], case["height"], case["fps"]
    vid = tmp / f"{preset}.mp4"
    raw = ["-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", str(fps), "-i", str(source)]
    args = FF + raw + ["-an", "-c:v", "libx264", "-threads", "2", "-preset", preset,
                       "-crf", "18", "-movflags", "+faststart", str(vid)]
    before, wall = cpu(), time.perf_counter()
    run(args)
    elapsed, used = time.perf_counter() - wall, cpu() - before
    probe = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(vid)]).stdout)
    stream, = probe["streams"]
    if (stream["codec_name"], stream["pix_fmt"], stream["width"], stream["height"],
        int(stream["nb_frames"]), float(stream["duration"])) != ("h264","yuv420p",w,h,37*fps,37.0):
        raise ValueError("incompatible output")
    q = run(FF + raw + ["-threads", "2", "-i", str(vid), "-filter_complex_threads", "1",
                       "-lavfi", "[0:v][1:v]ssim", "-f", "null", "-"])
    score = float(re.findall(r"All:([0-9.]+)", q.stderr)[-1])
    return dict(encode_seconds=round(elapsed,4), cpu_seconds=round(used,4), bytes=vid.stat().st_size,
                frames=int(stream["nb_frames"]), ssim=score, sha256=file_hash(vid),
                preview_seconds=round(case["prepare_seconds"]+elapsed,4),
                total_cpu_seconds=round(case["prepare_cpu_seconds"] + used,4))


def gate(row):
    if row["ssim"] < GATES["ssim_min"] or row["bytes"] > GATES["max_bytes"]:
        raise ValueError("quality or size gate")
    if row["preview_seconds"] > GATES["seconds_max"] or row["total_cpu_seconds"] > GATES["cpu_seconds_max"]:
        raise ValueError("latency or compute gate")


def benchmark():
    check = run(["ffmpeg","-version"]).stdout.splitlines()[0]
    cases = []
    data = dict(timestamp=datetime.now(timezone.utc).isoformat(), ffmpeg=check,
                cpu=re.search(r"model name\s+: (.+)",Path("/proc/cpuinfo").read_text()).group(1),
                quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), duration=37,
                scope="Five silent editions of one story × four preview profiles. Each source is decoded and resized once per pair. Each preset receives identical raw frames. Time to preview includes that same preparation and one encode. Verification is separate. Local shared cloud CPU, no delivery or approval.",
                limits=GATES, approval_wait_seconds=None, external_delivery_seconds=None,
                cost_per_approved_edition=None, currency=None, status="RUNNING", cases=cases,
                summary={}, failures=[])
    try:
        for lang in LANGS:
            src = ROOT/f"{lang}.mp4"
            digest = file_hash(src)
            for w, h in [(270,480),(360,640)]:
                for fps in (8,12):
                    check_source(src, digest)
                    case = dict(lang=lang, width=w, height=h, fps=fps, input_sha256=digest)
                    cases.append(case)
                    with TemporaryDirectory(prefix="eclipse-") as folder:
                        tmp = Path(folder)
                        source = tmp/"source.yuv"
                        before, wall = cpu(), time.perf_counter()
                        run(FF+["-i",str(src), "-vf",f"fps={fps},scale={w}:{h}:flags=lanczos",
                                "-threads","1","-f","rawvideo","-pix_fmt","yuv420p",str(source)])
                        case.update(prepare_seconds=round(time.perf_counter()-wall,4),
                                    prepare_cpu_seconds=round(cpu()-before,4), raw_sha256=file_hash(source))
                        if source.stat().st_size != 37*fps*w*h*3//2:
                            raise ValueError("missing input frames")
                        for preset in PRESETS[::1 if len(cases)%2 else -1]:
                            row = case[preset] = trial(case,preset,source,tmp)
                            gate(row)
                            check_source(src, digest)
                            check_source(source, case["raw_sha256"])
                        if case["veryfast"]["ssim"]-case["ultrafast"]["ssim"] > GATES["ssim_delta_max"]:
                            raise ValueError("quality regression")
                    print(f"{len(cases)}/20 {lang} {w} {fps}",flush=True)
        for preset in PRESETS:
            data["summary"][preset] = {field: stats([c[preset][field] for c in cases])
                for field in ("preview_seconds", "encode_seconds", "total_cpu_seconds", "bytes", "ssim")}
        data["status"]="LOCAL_CHECKS_PASSED"
    except Exception as exc:
        data["failures"].append({"case":len(cases), "reason":str(exc)})
        data["status"]="HALTED"
        raise
    finally:
        RESULT.write_text(json.dumps(data,indent=2)+"\n")


if __name__ == "__main__":
    benchmark()
