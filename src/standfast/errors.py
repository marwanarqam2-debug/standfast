"""Typed errors with stable codes and the documented exit-code contract.

Exit codes are part of the public interface:

* ``0`` -- the command answered successfully.
* ``1`` -- a negative or partial answer: the request was well formed, but
  the answer is no (unknown record, stock conflict, illegal state change).
* ``2`` -- unusable input or environment: validation failures, a missing
  or corrupt database, a refused argument.

Every failure the CLI can produce on purpose is a :class:`StandfastError`
carrying a stable machine-readable ``code``. Callers and scripts should
branch on the code, never on the message text.
"""

from __future__ import annotations


class StandfastError(Exception):
    """Base class for every deliberate Standfast failure."""

    code = "standfast_error"
    exit_code = 2

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


class ValidationError(StandfastError):
    """Input that cannot be accepted as given. Never silently corrected."""

    code = "validation_error"
    exit_code = 2


class DatabaseError(StandfastError):
    """The database or environment is unusable (missing, corrupt, locked)."""

    code = "database_error"
    exit_code = 2


class NotFoundError(StandfastError):
    """A referenced record does not exist."""

    code = "not_found"
    exit_code = 1


class ConflictError(StandfastError):
    """The request conflicts with current state, e.g. insufficient stock."""

    code = "conflict"
    exit_code = 1


class StateError(StandfastError):
    """A state transition the lifecycle does not allow."""

    code = "invalid_state"
    exit_code = 1
