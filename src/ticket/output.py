"""JSON and text output helpers."""

import json
import sys
from typing import Any, Dict, Optional, TextIO

from .errors import TOP_LEVEL_ERROR_FIELDS, TicketError


def json_dumps(obj: Any) -> str:
    """Serialize obj to formatted JSON."""
    return json.dumps(obj, indent=2, sort_keys=False)


def success_response(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build standard JSON success envelope."""
    result: Dict[str, Any] = {"ok": True}
    if data:
        result.update(data)
    return result


def error_response(exc: BaseException) -> Dict[str, Any]:
    """Build standard JSON error envelope from an exception."""
    if isinstance(exc, TicketError):
        return exc.to_envelope()

    err: Dict[str, Any] = {
        "code": getattr(exc, "code", "internal_error"),
        "message": getattr(exc, "message", str(exc)),
    }
    details = getattr(exc, "details", None)
    if isinstance(details, dict) and details:
        nested: Dict[str, Any] = {}
        for key, value in details.items():
            if key in TOP_LEVEL_ERROR_FIELDS:
                err[key] = value
            else:
                nested[key] = value
        if nested:
            err["details"] = nested

    return {
        "ok": False,
        "error": err,
    }


def emit_json(obj: Any, stream: Optional[TextIO] = None) -> None:
    """Write formatted JSON to stream (defaults to stdout)."""
    target = stream if stream is not None else sys.stdout
    target.write(json_dumps(obj) + "\n")


def emit(
    obj: Any,
    json_mode: bool = False,
    text: Optional[str] = None,
    stream: Optional[TextIO] = None,
) -> None:
    """Emit JSON in json_mode or human-readable text otherwise."""
    target = stream if stream is not None else sys.stdout
    if json_mode:
        emit_json(obj, stream=target)
    elif text is not None:
        target.write(text + "\n")
    else:
        emit_json(obj, stream=target)


def format_error_text(exc: BaseException) -> str:
    """Format an exception as concise human-readable error text."""
    message = getattr(exc, "message", str(exc))
    lines = [f"Error: {message}"]
    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        hint = details.get("hint")
        if hint:
            lines.append(f"Hint: {hint}")
    return "\n".join(lines)
