"""Local-only hourly collector. No provider client, credentials or publishing path."""

import argparse
from collections import deque
from contextlib import closing
from datetime import datetime, UTC, timedelta
from hashlib import sha256
import json
from math import ceil, isfinite
from pathlib import Path
import sqlite3
import time

from discovery import _time, _iso, rank

DEFAULT_DB = ".runtime/worker.sqlite"
LOSS_SECONDS = 90
MAX_RETRIES = 3
MAX_EVENTS = 1000
MAX_BYTES = 1_048_576

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    hour INTEGER PRIMARY KEY, started TEXT NOT NULL, status TEXT NOT NULL,
    retries INTEGER NOT NULL, due TEXT, gap INTEGER NOT NULL, recovered INTEGER NOT NULL,
    incident TEXT, source TEXT, digest TEXT
);
CREATE TABLE IF NOT EXISTS pulse (
    id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL,
    heartbeat TEXT NOT NULL, duplicates INTEGER NOT NULL, stopped INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS timing (
    hour INTEGER PRIMARY KEY, first_start TEXT, outcome TEXT, recovered_after REAL
);
"""


def _open(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _now(now):
    return _time(now) if now else datetime.now(UTC)


def _read(source, at):
    if not source:
        return rank([], _iso(at)), "no_provider", None
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError("Input unavailable")
    with path.open("rb") as stream:
        payload = stream.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError("Input too large")
    request = json.loads(payload)
    if request.get("licensed") is not True or request.get("simulated") is not False:
        raise ValueError("Only licensed, non-simulated data accepted")
    rows = request["events"]
    if not isinstance(rows, list) or len(rows) > MAX_EVENTS:
        raise ValueError("Invalid event count")
    for row in rows:
        if (
            row.get("simulated", False)
            or row["source_id"].startswith("fixture-")
            or row.get("id", "").startswith("demo-")
        ):
            raise ValueError("No fixtures")
    report = rank(rows, _iso(at))
    return (
        report,
        None if report["items"] else "no_eligible_data",
        sha256(payload).hexdigest(),
    )


def _period(db, hour, length):
    """Only count observed starts. Missing intervals are never backfilled as successes."""
    start = hour - length + 1
    first = db.execute("SELECT min(hour) FROM runs").fetchone()[0]
    tracked = min(length, max(0, hour - first + 1)) if first is not None else 0
    rows = db.execute(
        "SELECT * FROM timing WHERE hour BETWEEN ? AND ?", (start, hour)
    ).fetchall()
    return dict(
        hours=length,
        observedHours=tracked,
        starts=len(rows),
        missed=tracked - len(rows),
        onTime=sum(
            _time(r["first_start"]).timestamp() - 3600 * r["hour"] <= 300 for r in rows
        ),
        successful=sum(r["outcome"] == "successful" for r in rows),
        partial=sum(r["outcome"] == "partial" for r in rows),
        failed=sum(r["outcome"] == "failed" for r in rows),
        unconfigured=sum(r["outcome"] == "unconfigured" for r in rows),
    )


def state(path=DEFAULT_DB, now=None):
    """Return aggregate telemetry plus currently authorized, unexpired results."""
    at = _now(now)
    empty = rank([], _iso(at))
    with closing(_open(path)) as db:
        db.execute("BEGIN")
        windows = [_period(db, int(at.timestamp() // 3600), n) for n in (24, 168)]
        pulse = db.execute("SELECT * FROM pulse").fetchone()
        last = db.execute("SELECT * FROM runs ORDER BY hour DESC LIMIT 1").fetchone()
        totals = db.execute("""SELECT count(*) slots, total(gap) gaps,
            total(recovered) recoveries, total(retries) retries,
            count(DISTINCT incident) incidents FROM runs""").fetchone()
    result = {
        **empty,
        **{k: int(totals[k]) for k in totals.keys()},
        "mode": pulse["mode"] if pulse else "idle",
        "lastRun": None,
        "nextRun": None,
        "heartbeat": pulse["heartbeat"] if pulse else None,
        "duplicates": 0,
        "suppressed": pulse["duplicates"] if pulse else 0,
        "queue": 0,
        "periods": windows,
        "previewP95Seconds": None,
        "posts": 0,
        "health": "starting",
        "incident": None,
    }
    if not last:
        if pulse and pulse["stopped"]:
            result["health"] = "stopped"
        return result
    next_run = datetime.fromtimestamp((last["hour"] + 1) * 3600, UTC)
    result.update(
        lastRun=last["started"],
        nextRun=last["due"] or _iso(next_run),
        health=last["status"],
        incident=last["incident"],
        queue=int(bool(last["due"])),
    )
    if pulse["stopped"]:
        result.update(health="stopped", nextRun=None, queue=0)
    elif (at - _time(pulse["heartbeat"])).total_seconds() >= LOSS_SECONDS:
        result.update(health="lost", incident="heartbeat_missing")
    elif last["status"] == "ok":
        try:
            # No payload is retained. Never show changed or expired content.
            report, _, digest = _read(last["source"], _time(last["started"]))
            if digest == last["digest"] and all(
                at < _time(i["expires_at"]) for i in report["items"]
            ):
                result.update(report)
            else:
                result.update(health="blocked", incident="source_changed_or_expired")
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            result.update(health="blocked", incident="source_unavailable")
    return result


def tick(path=DEFAULT_DB, now=None, source=None):
    """A supplied ISO timestamp is an accelerated clock. Never mix clock modes."""
    at = _now(now)
    mode = "accelerated" if now else "real"
    hour = int(at.timestamp() // 3600)
    source = str(Path(source).resolve()) if source else None
    with closing(_open(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        pulse = db.execute("SELECT * FROM pulse").fetchone()
        if (
            pulse
            and pulse["mode"] != "idle"
            and (mode != pulse["mode"] or at < _time(pulse["heartbeat"]))
        ):
            raise ValueError(
                "Use an isolated database for replay and advance time monotonically"
            )
        last = db.execute("SELECT * FROM runs ORDER BY hour DESC LIMIT 1").fetchone()
        same = bool(last and last["hour"] == hour)
        retry = same and last["due"] and at >= _time(last["due"])
        lost = (
            pulse and (at - _time(pulse["heartbeat"])).total_seconds() >= LOSS_SECONDS
        )
        if not pulse or not pulse["stopped"]:
            db.execute(
                """INSERT INTO pulse VALUES(1,?,?,?,0) ON CONFLICT(id) DO UPDATE SET
                mode=excluded.mode,heartbeat=excluded.heartbeat,duplicates=duplicates+excluded.duplicates""",
                (mode, _iso(at), int(same and not retry)),
            )
            if not same or retry:
                retries = last["retries"] + 1 if retry else 0
                gap = last["gap"] if retry else hour - last["hour"] - 1 if last else 0
                recovery = int(bool(lost or gap or (retry and last["recovered"])))
                due = digest = None
                outcome = "failed"
                try:
                    report, incident, digest = _read(source, at)
                    status = "blocked" if incident else "ok"
                    if not source:
                        outcome = "unconfigured"
                    elif not incident:
                        outcome = "partial" if report["coverage_gaps"] else "successful"
                except OSError:
                    status, incident = "blocked", "input_unavailable"
                    delay = at + timedelta(seconds=30 * 2**retries)
                    if retries < MAX_RETRIES and delay.timestamp() // 3600 == hour:
                        status, due = "retrying", _iso(delay)
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    OverflowError,
                    RecursionError,
                ):
                    status, incident = "blocked", "invalid_or_unlicensed"
                db.execute(
                    "INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        hour,
                        _iso(at),
                        status,
                        retries,
                        due,
                        gap,
                        recovery,
                        incident,
                        source,
                        digest,
                    ),
                )
                elapsed = (
                    (at - _time(pulse["heartbeat"])).total_seconds() if lost else None
                )
                db.execute(
                    """INSERT INTO timing VALUES(?,?,?,?) ON CONFLICT(hour)
                    DO UPDATE SET outcome=excluded.outcome""",
                    (hour, _iso(at), outcome, elapsed),
                )
            elif lost:
                db.execute("UPDATE runs SET recovered=1 WHERE hour=?", (hour,))
                db.execute(
                    "UPDATE timing SET recovered_after=? WHERE hour=?",
                    ((at - _time(pulse["heartbeat"])).total_seconds(), hour),
                )
    return state(path, now)


def set_stopped(path, stopped=True):
    with closing(_open(path)) as db, db:
        db.execute(
            """INSERT INTO pulse VALUES(1,'idle',?,0,?) ON CONFLICT(id)
                   DO UPDATE SET stopped=excluded.stopped""",
            (_iso(_now(None)), int(stopped)),
        )


def operator_load(editions, interventions, limits):
    """Summarize one complete operator-day. Never impute absent telemetry."""
    names = ("interventions_per_100", "operator_minutes", "oldest_decision_minutes")
    if (
        not editions
        or interventions is None
        or not limits
        or any(k not in limits for k in names)
    ):
        return {"status": "unknown"}
    if type(editions) is not int or editions <= 0:
        raise ValueError("Expected positive daily edition count")
    for value in [
        *(limits[k] for k in names),
        *(i[k] for i in interventions for k in ("work_minutes", "age_minutes")),
    ]:
        if type(value) not in (int, float) or not isfinite(value) or value < 0:
            raise ValueError("Invalid staffing data")
    values = dict(
        interventions_per_100=len(interventions) * 100 / editions,
        operator_minutes=sum(i["work_minutes"] for i in interventions),
        oldest_decision_minutes=max(
            (i["age_minutes"] for i in interventions), default=0
        ),
    )
    over = [k for k in names if values[k] > limits[k]]
    return dict(status="over" if over else "within", values=values, exceeded=over)


def replay_outage(failures, restored_at=None):
    """Group one virtual outage per dependency. No alert delivery or real retries."""
    grouped = {}
    for job, dependency in failures:
        incident = grouped.setdefault(
            dependency,
            {
                "dependency": dependency,
                "owner": "simulated operator",
                "next_action": "verify input recovery",
                "histories": {},
                "status": "open",
            },
        )
        history = incident["histories"].setdefault(job, [(0, "failed")])
        if len(history) > 1:
            continue
        at = 0
        for attempt in range(MAX_RETRIES):
            at += 30 * 2**attempt
            if restored_at is not None and at >= restored_at:
                break
            history.append((at, "retry failed"))
        else:
            history.append((at, "isolated"))
        if restored_at is not None:
            history.append((max(restored_at, at), "verified restored"))
            incident.update(status="recovered", next_action="operator review")
    return list(grouped.values())


def replay_load(rate=4):
    """Deterministic queue model in virtual seconds. Never invokes the collector or a renderer."""
    if rate not in (2, 4):
        raise ValueError("Use 2 normal or 4 stress arrivals per minute")
    waiting, running, completed = deque(), {}, []
    capacity, peak, now = 64, 0, 0
    stopped_at = None
    while now < 1800 or waiting or running:
        if now < 1800 and now % (60 // rate) == 0:
            if len(waiting) >= capacity:
                raise BufferError("Capacity exceeded")
            waiting.append(now)
        if now == 900:
            stopped_at = now
        for arrival, finish in list(running.items()):
            if finish == now:
                completed.append((arrival, now))
                del running[arrival]
        # Stop inhibits dispatch immediately. Active read-only work may finish.
        if not 900 <= now < 930:
            while len(running) < 2 and waiting:
                running[waiting.popleft()] = now + 40
        peak = max(peak, len(waiting))
        now += 1

    # One isolated dependency incident, fifty histories. Separate from throughput.
    incidents = replay_outage(
        [(job, "fixture-input") for job in range(50)], restored_at=240
    )
    durations = sorted(done - arrived for arrived, done in completed)
    return dict(
        simulated=True,
        seconds=1800,
        arrivals=rate * 30,
        rate_per_minute=rate,
        completed=len(completed),
        distinct=len({a for a, _ in completed}),
        queue_peak=peak,
        capacity=capacity,
        drained_in=max(0, now - 1801),
        p95_seconds=durations[ceil(0.95 * len(completed)) - 1],
        stop_ack_second=stopped_at,
        posts=0,
        spend_cents=0,
        incidents=incidents,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument(
        "--interval", type=int, choices=range(1, 31), default=30, metavar="1..30"
    )
    parser.add_argument("--input", help="Explicit local licensed JSON file")
    parser.add_argument("--once", action="store_true")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--stop", action="store_true")
    options.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.stop or args.resume:
        set_stopped(args.db, args.stop)
        return
    while True:
        report = tick(args.db, source=args.input)
        if args.once:
            print(
                json.dumps(
                    {
                        k: report[k]
                        for k in ("mode", "health", "slots", "lastRun", "incident")
                    }
                )
            )
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
