"""Structured exceptions and exit-code mappings."""

from typing import Any, Dict, Optional

from .constants import (
    EXIT_BLOCKED,
    EXIT_CONFLICT,
    EXIT_DATABASE_ERROR,
    EXIT_GENERAL_ERROR,
    EXIT_INVALID_ACTOR,
    EXIT_NOT_FOUND,
    EXIT_VALIDATION_ERROR,
)

TOP_LEVEL_ERROR_FIELDS = ("hint", "allowed_values", "retryable")


class TicketError(Exception):
    """Base error with machine-readable code and CLI exit code."""

    exit_code: int = EXIT_GENERAL_ERROR
    code: str = "error"

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        exit_code: Optional[int] = None,
        **details: Any,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if exit_code is not None:
            self.exit_code = exit_code
        self.details: Dict[str, Any] = dict(details) if details else {}

    def to_error_dict(self) -> Dict[str, Any]:
        """Convert error to the standard `error` object shape."""
        err: Dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        nested_details: Dict[str, Any] = {}
        for key, value in self.details.items():
            if key in TOP_LEVEL_ERROR_FIELDS:
                err[key] = value
            else:
                nested_details[key] = value
        if nested_details:
            err["details"] = nested_details
        return err

    def to_envelope(self) -> Dict[str, Any]:
        """Convert error to a full JSON error envelope."""
        return {
            "ok": False,
            "error": self.to_error_dict(),
        }


class ValidationError(TicketError):
    """Invalid input or field value."""

    exit_code = EXIT_VALIDATION_ERROR
    code = "validation_error"


class NotFoundError(TicketError):
    """Requested resource does not exist."""

    exit_code = EXIT_NOT_FOUND
    code = "not_found"


class ConflictError(TicketError):
    """Operation conflicts with current state."""

    exit_code = EXIT_CONFLICT
    code = "conflict"


class DatabaseError(TicketError):
    """Database connection, schema, or SQLite failure."""

    exit_code = EXIT_DATABASE_ERROR
    code = "database_error"


class BlockedError(TicketError):
    """Operation blocked by unresolved dependencies."""

    exit_code = EXIT_BLOCKED
    code = "ticket_blocked"


class InvalidActorError(TicketError):
    """Missing or invalid agent/actor."""

    exit_code = EXIT_INVALID_ACTOR
    code = "invalid_actor"


class CycleDetectedError(ConflictError):
    """Adding dependency would create a cycle."""

    code = "cycle_detected"


class DuplicateDependencyError(ConflictError):
    """Dependency link already exists."""

    code = "duplicate_dependency"


class AlreadyClaimedError(ConflictError):
    """Ticket is already assigned to another agent."""

    code = "already_claimed"


class DatabaseNotInitializedError(DatabaseError):
    """Database file or schema has not been initialized."""

    code = "database_not_initialized"
