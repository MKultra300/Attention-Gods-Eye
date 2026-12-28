"""Failures with a code and an HTTP status. The code decides what the screen offers next."""
from __future__ import annotations


class _Said(Exception):
    @property
    def message(self) -> str:
        return str(self)


class AttnError(_Said):
    code, status = "error", 400

    def __init__(self, message: str, code: str | None = None, **detail) -> None:
        super().__init__(message)
        self.code = code or self.code
        self.detail = detail


class Invalid(AttnError):
    code, status = "invalid", 422


class Denied(AttnError):
    code, status = "denied", 403


class NotFound(AttnError):
    code, status = "not_found", 404


class Conflict(AttnError):
    """Someone else changed it first, or the command was based on an old state."""
    code, status = "conflict", 409


class StaleLease(Conflict):
    code = "stale_lease"


class KeyDestroyed(AttnError):
    code, status = "purged", 410


# What a job handler may raise. Anything else is treated as permanent: an unknown bug is not worth three tries.
class JobError(AttnError):
    kind = "permanent"

    def __init__(self, message: str, cause: str = "", **detail) -> None:
        super().__init__(message, **detail)
        self.cause = cause


class Transient(JobError):
    kind = "transient"


class Permanent(JobError):
    kind = "permanent"


class NeedsDecision(JobError):
    kind = "hold"


class Wait(JobError):
    """Nothing is wrong, something is not here yet. The job goes back in line, uses up no try and starts at once when `cause` is there (`jobs.wake`)."""
    kind = "wait"
    seconds = 60
