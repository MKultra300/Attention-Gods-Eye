"""One clock for the whole system, so tests can move time and say so."""
from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone

SECOND, MINUTE, HOUR, DAY = 1000, 60_000, 3_600_000, 86_400_000


class Clock:
    label = "real"

    def now(self) -> int:
        return time.time_ns() // 1_000_000


class FakeClock(Clock):
    label = "accelerated"

    def __init__(self, at: int) -> None:
        self.at = at

    def now(self) -> int:
        return self.at

    def set(self, at: int) -> None:
        self.at = at

    def advance(self, ms: int) -> None:
        self.at += ms


class Shifted(Clock):
    """Runs at normal speed from another starting moment, to replay a recorded day."""
    label = "accelerated"  # never counted as real elapsed time

    def __init__(self, at: int) -> None:
        self.at, self.t0 = at, time.monotonic_ns()

    def now(self) -> int:
        return self.at + (time.monotonic_ns() - self.t0) // 1_000_000


def iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{int(time.time() * 1000):011x}{secrets.token_hex(5)}"
