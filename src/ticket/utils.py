"""Shared stdlib-only helper functions."""

import datetime
import re
from typing import Any, Dict, Optional, Sequence

from .errors import ValidationError

_DURATION_RE = re.compile(r"^(\d+)([smhd]?)$")
_DURATION_MULTIPLIERS = {
    "": 1,
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
}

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


def parse_duration_seconds(raw: str) -> int:
    """Parse a positive duration string like '30s', '15m', '2h', '1d', or '60'."""
    text = raw.strip().lower()
    match = _DURATION_RE.match(text)
    if not match:
        raise ValidationError(
            f"Invalid duration: {raw}",
            hint="Use a positive duration such as 30s, 15m, 2h, or 1d.",
            retryable=False,
        )
    amount = int(match.group(1))
    unit = match.group(2)
    seconds = amount * _DURATION_MULTIPLIERS[unit]
    if seconds <= 0:
        raise ValidationError("Duration must be greater than zero.", retryable=False)
    return seconds


def utc_plus_seconds(seconds: int) -> str:
    """Return current UTC timestamp plus seconds in YYYY-MM-DDTHH:MM:SSZ format."""
    target = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
        seconds=seconds
    )
    return target.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_lease_expired(lease_until: Optional[str]) -> bool:
    """Return True if lease_until timestamp is in the past or equal to now."""
    if not lease_until:
        return False
    return lease_until <= utc_now()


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
