"""Shared stdlib-only helper functions."""

import datetime
from typing import Any, Dict, Optional, Sequence

from .errors import ValidationError

_ENUM_ERROR_CODES = {
    "status": "invalid_status",
    "priority": "invalid_priority",
    "type": "invalid_type",
}


def utc_now() -> str:
    """Return current UTC timestamp in YYYY-MM-DDTHH:MM:SSZ format."""
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def row_to_dict(row: Any) -> Optional[Dict[str, Any]]:
    """Convert a sqlite3.Row to a plain dictionary."""
    if row is None:
        return None
    return dict(row)


def validate_enum(value: str, allowed: Sequence[str], name: str) -> str:
    """Validate that value is present in allowed values."""
    if value not in allowed:
        code = _ENUM_ERROR_CODES.get(name, "validation_error")
        raise ValidationError(
            f"Invalid {name}: {value}",
            code=code,
            allowed_values=list(allowed),
            hint=f"Use one of the allowed {name} values.",
            retryable=False,
        )
    return value


def require_non_empty(value: Optional[str], name: str) -> str:
    """Validate that value is a non-empty, non-whitespace string."""
    if value is None or not str(value).strip():
        raise ValidationError(
            f"{name} must not be empty.",
            retryable=False,
        )
    return str(value).strip()
