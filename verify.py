"""Safe verification in a clean checkout. Does not publish, mutate the studio or sign evidence."""

from __future__ import annotations
import argparse
import json
import platform
import subprocess
import sys
import time
import unittest
from pathlib import Path
import proof
import release
from control import now, ROOT, source_digest


def verify():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--full",
        action="store_true",
        help="Also run video, ephemeris and Chromium checks with the extras installed.",
    )
    parser.add_argument("--out", type=Path, default=ROOT / ".runtime/verification")
    opts = parser.parse_args()
    opts.out.mkdir(exist_ok=True, parents=True)
    frozen = source_digest()
    doc = dict(
        started=now(),
        revision=frozen,
        environment=[platform.system(), platform.machine(), platform.python_version()],
        mode="controlled, with separate simulated fixtures",
        policy="local-only/v1",
        independent=False,
        authorized=False,
        release="HOLD",
        expectation="No failed, skipped or empty test group. No live routes.",
        cases=[],
    )

    def case(name, fn):
        t = time.monotonic()
        try:
            actual = fn()
            ok = True
        except Exception as e:
            actual = type(e).__name__
            ok = False
        doc["cases"].append(
            dict(
                test=name,
                passed=ok,
                actual=actual,
                seconds=round(time.monotonic() - t, 3),
            )
        )
        print(name, "PASS" if ok else "FAIL", flush=True)
        return ok

    def tests(pattern):
        group = unittest.defaultTestLoader.discover(
            str(ROOT / "tests"), pattern=pattern, top_level_dir=str(ROOT)
        )
        res = unittest.TextTestRunner(verbosity=1).run(group)
        if (
            not res.wasSuccessful()
            or not res.testsRun
            or res.skipped
            or res.expectedFailures
        ):
            raise RuntimeError("Test group failed or was incomplete")
        return dict(
            passed=res.testsRun,
            skipped=len(res.skipped),
            failures=len(res.failures),
            errors=len(res.errors),
        )

    for path in sorted((ROOT / "tests").glob("test_*.py")):
        case(path.stem, lambda: tests(path.name))

    def smoke():
        s = proof.check()
        if len(s["checks"]) < 6 or not all(
            r["actual"] == r["expected"] for r in s["checks"]
        ):
            raise ValueError("Mismatch")
        return s

    case("in_app_checks", smoke)
    case("signed_release_fixture", release.rehearse)

    def script(path):
        return subprocess.check_output(
            [sys.executable, str(ROOT / path)], cwd=ROOT, timeout=240
        )

    if opts.full:

        def astronomy():
            record = json.loads(script("verify_story.py"))
            baseline = json.loads((ROOT / "evidence/story.json").read_text())
            for item in [record, baseline]:
                item.pop("computed_at")
            if record != baseline:
                raise ValueError("Reconstruction changed")
            return record["kernel_sha256"]

        def browser():
            from browser_checks import run

            run(opts.out)
            return json.loads((opts.out / "browser.json").read_text())

        case("astronomical reconstruction", astronomy)
        case("first English gate", lambda: json.loads(script("first_run.py")))
        case(
            "five films and defect seeds",
            lambda: script("media/check.py").decode()[:700],
        )
        case("browser", browser)
        from desktop_check import exercise

        case("desktop service", exercise)
    doc.update(finished=now(), full=opts.full, unchanged=frozen == source_digest())
    passed = (
        doc["unchanged"]
        and len(doc["cases"]) >= 9
        and all(c["passed"] for c in doc["cases"])
    )
    doc["machinePass"] = passed
    (opts.out / "validation.json").write_text(json.dumps(doc, indent=2) + "\n")
    print("Evidence saved under", opts.out)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(verify())
