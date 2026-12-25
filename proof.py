"""Evidence inventory. A successful smoke check never promotes a release gate."""

import platform
import time
from datetime import datetime, timezone, timedelta
from control import (
    LANG,
    CHANNELS,
    MARKETS,
    ROOT,
    media_hash,
    source_digest,
    now,
    digest,
    encode,
)
import json
from tempfile import TemporaryDirectory
from pathlib import Path

# ID | name | accountable | implementation | evidence | full test result | evidence location | remaining action
SPEC = """A01|Continuity|Operations|partial|controlled|fail|evidence/continuity.json|10 missed hours in the initial observation. Move to a persistent host, restart observation and prove restore.
A02|Discovery|Research|partial|simulated|blocked|tests/test_discovery.py|Authorize each data source and replay production coverage by market.
A03|Production|Studio|partial|controlled|blocked|media/benchmark.json|Add licensed audio, test 20 distinct productions and measure true delivery and cost.
A04|Editorial integrity|Editor|partial|controlled|blocked|evidence/story.json|Obtain commercial rights, final-file review and consent per market.
A05|Dispatch safety|Engineering|partial|simulated|blocked|tests/test_safety.py|Exercise provider reconciliation in an authorized sandbox.
A06|Operator experience|Design|partial|controlled|blocked|docs/validation.md|Run five novice trials and 60-second reference hardware test.
A07|Maintenance|Release|partial|controlled|blocked|tests/test_control.py|Provide independent verified updates and test a broken UI with recovery.
A08|New code trials|Release|partial|controlled|blocked|tests/test_control.py|Commission an unseen request in a protected builder and independent tests.
A09|Provider receipts|Operations|partial|simulated|blocked|tests/test_safety.py|Reconcile account, status, visibility, post ID and analytics after authorized trial.
B01|Measured advantage|Research|partial|simulated|blocked|tests/test_discovery.py|Freeze prospective cohorts and collect 7 and 28 day equal-age evidence.
B02|Coordination|Integrator|partial|controlled|blocked|tests/test_control.py|Enforce protected merge, ownership and interruption replay outside builder.
B03|Sustained load|Operations|partial|simulated|blocked|docs/worker.md|Run 168 real slots, 167 on time and a real 30 minute double-load test.
B04|Spatial value|Design|partial|controlled|blocked|docs/validation.md|Compare incident time and errors for five novices in both views.
B05|Operator independence|Design|partial|controlled|blocked|docs/validation.md|Complete WCAG 2.2 AA and unaided usability evaluation.
B06|Fault recovery|Operations|partial|simulated|blocked|tests/test_worker.py|Authorize an alert destination and time unattended recovery.
B07|Release comparisons|Release|partial|controlled|blocked|media/benchmark.json|Compare 20 matched independent cases and rehearse signed migration rollback.
B08|Feature lifecycle|Release|partial|controlled|blocked|tests/test_audit.py|Independently test an unseen feature and host upgrade. Local caption audit is an example.
B09|Independent proof|Independent reviewer|partial|controlled|blocked|proof.py|Verify from trusted checkout with hidden tests and external release signatures.
B10|Role isolation|Security|partial|controlled|blocked|tests/test_http.py|Audit roles and routes against ASVS with independent negative tests.
B11|Emergency stop|Security|partial|controlled|blocked|evidence/first.json|Confirm multi-device and provider cancellations under load.
B12|Disaster restore|Operations|partial|controlled|blocked|tests/test_recovery_host.py|Test on a separate host with RTO 60 min and RPO 15 min.
B13|Data governance|Privacy|partial|simulated|blocked|docs/routes.md|Verify terms, permitted uses, expiry, erasure and restore suppression per route.
B14|Language review|Editorial|partial|controlled|blocked|evidence/media.json|Assign competent reviewers for all five languages and check sound and timing.
B15|Shared recall|Editor|partial|simulated|blocked|tests/test_safety.py|Trace external withdrawals and confirm corrections at the provider.
B16|Finance|Finance|partial|simulated|blocked|tests/test_safety.py|Authorize billing sources and reconcile settled invoices, revenue and overhead.
B17|Workflow changes|Operator|partial|controlled|blocked|tests/test_control.py|Verify accounts, templates and route-specific schedules before allowing writes.
B18|Operating load|Operations|partial|simulated|blocked|docs/worker.md|Record staff limits, real intervention rates, costs and decision age."""


def inventory():
    keys = "id name owner build evidence result proof next".split()
    return [dict(zip(keys, line.split("|"))) for line in SPEC.splitlines()]


def routes():
    return [
        dict(
            destination=c,
            account=None,
            market=market,
            language=code,
            visibility=None,
            owner="Owner",
            build="unbuilt",
            evidence="none",
            result="blocked",
            proof="docs/routes.md",
            termsReviewed=None,
            expires=None,
            grants={
                k: False
                for k in (
                    "access",
                    "storage",
                    "analysis",
                    "rendering",
                    "scheduling",
                    "publishing",
                    "analytics",
                )
            },
            next="Verify terms and credentials, then scope and authorize an isolated first trial.",
        )
        for c in CHANNELS
        for code, market in MARKETS.items()
    ]


def integrity():
    pinned = json.loads((ROOT / "evidence/media.json").read_text())
    return {k: media_hash(k) == pinned.get(k) for k in LANG}


def check():
    from control import Desk, validate, DEFAULT
    from discovery import demo

    def gates():
        with TemporaryDirectory() as d:
            desk = Desk(d)
            tok = desk.login(
                "lab", "operator", (Path(d) / "lab-operator.key").read_text()
            )
            desk.act(tok, {"action": "stop"})
            safe = Desk(d).read(tok)["safe"]
            return (
                safe["stopped"]
                and not safe["publishing"]
                and safe["budget"]["limit"] == 0
            )

    def bypass():
        try:
            validate({**DEFAULT, "review": False})
        except ValueError:
            return True
        return False

    def story():
        x = json.loads((ROOT / "evidence/story.json").read_text())
        return (
            225 < x["astronomy_engine_seconds"] < 240
            and abs(x["astronomy_engine_seconds"] - x["de421_dallas"]["seconds"]) < 6
        )

    rows = []
    for name, fn in [
        ("Five exact media sets", lambda: all(integrity().values())),
        ("Historical duration agreement", story),
        (
            "Seven distinct replay leads",
            lambda: len({i["id"] for i in demo()["items"]}) == 7,
        ),
        ("Restart preserves Stop and zero cap", gates),
        ("Approval bypass rejected", bypass),
        (
            "All external routes blocked",
            lambda: (
                len(routes()) == 25
                and all(not any(r["grants"].values()) for r in routes())
            ),
        ),
    ]:
        t = time.perf_counter()
        try:
            result = bool(fn())
        except Exception:
            result = False
        rows.append(
            dict(
                name=name,
                expected=True,
                actual=result,
                ms=round(1000 * (time.perf_counter() - t), 2),
            )
        )
    return dict(time=now(), revision=source_digest(), checks=rows, independent=False)


def binding(state):
    return digest(
        encode(
            [
                state["version"],
                state["config"],
                state["space"],
                state["safe"]["epoch"],
                state["edits"],
                state["audit"],
                state["renders"],
            ]
        ).encode()
    )


def report(state, observation, checks):
    at = now()
    rev = source_digest()
    valid = bool(
        checks
        and checks["revision"] == rev
        and checks.get("binding") == binding(state)
        and datetime.now(timezone.utc) - timedelta(hours=1)
        < datetime.fromisoformat(checks["time"])
        <= datetime.now(timezone.utc)
        and all(integrity().values())
    )
    files = [
        "evidence/story.json",
        "evidence/first.json",
        "evidence/media.json",
        "media/benchmark.json",
        "evidence/validation.json",
        "evidence/browser.json",
        "evidence/continuity.json",
        "evidence/accessibility.json",
        "media/cuts.json",
        "evidence/desktop.json",
        "evidence/scope.json",
    ]
    artifacts = {
        f: json.loads((ROOT / f).read_text()) for f in files if (ROOT / f).is_file()
    }
    rows = inventory()
    for row in rows:
        p = ROOT / row["proof"]
        row.update(
            asOf=at,
            expiry=None,
            expected="Full acceptance evidence including independent review",
            actual=row["result"],
            proofHash=digest(p.read_bytes()) if p.is_file() else None,
        )
    frozen = artifacts.get("evidence/validation.json", {})
    return dict(
        at=at,
        revision=rev,
        validationMatchesRevision=frozen.get("revision") == rev,
        scope="local review only",
        model=None,
        environment=[platform.system(), platform.machine(), platform.python_version()],
        gates={
            k: "HOLD" for k in ["Pilot", "Changes", "Live", "Unattended", "Advantage"]
        },
        policy="local-only/v1",
        coverage=rows,
        routes=[dict(r, asOf=at) for r in routes()],
        independent=False,
        humanReviews=[],
        checks=checks,
        checksCurrent=valid,
        rule="No authorization. Smoke results expire in one hour or on change. No affirmative acceptance evidence.",
        binding=binding(state),
        previewJobs=state["renders"],
        captionAudit=state["audit"],
        changes=state["history"],
        safety=state["safe"],
        observation={
            k: observation.get(k)
            for k in ("health", "slots", "lastRun", "gaps", "retries", "duplicates")
        },
        unavailable=[
            "External receipts",
            "Verified engagement",
            "Human recordings",
            "Real invoices",
            "Independent attestation",
        ],
        artifacts=artifacts,
    )


if __name__ == "__main__":
    result = check()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if all(r["actual"] for r in result["checks"]) else 1)
