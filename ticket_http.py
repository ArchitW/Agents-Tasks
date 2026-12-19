#!/usr/bin/env python3
"""Optional stdlib-only HTTP JSON API adapter for `ticket`.

Binds to 127.0.0.1 by default and delegates all operations to TicketService
with a fresh SQLite connection per request.
"""

import argparse
import json
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Sequence
from urllib.parse import parse_qs, unquote, urlparse

try:
    from ticket.constants import (
        DEFAULT_REOPEN_STATUS,
        DEFAULT_TREE_DIRECTION,
        SCHEMA_VERSION,
        TOOL_NAME,
        VERSION,
    )
except ImportError:
    _SRC_DIR = Path(__file__).resolve().parent / "src"
    if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
        sys.path.insert(0, str(_SRC_DIR))
    from ticket.constants import (  # noqa: E402
        DEFAULT_REOPEN_STATUS,
        DEFAULT_TREE_DIRECTION,
        SCHEMA_VERSION,
        TOOL_NAME,
        VERSION,
    )

from ticket.db import (  # noqa: E402
    connect,
    ensure_initialized,
    is_database_initialized,
    resolve_db_path,
)
from ticket.errors import (  # noqa: E402
    DatabaseNotInitializedError,
    NotFoundError,
    TicketError,
    ValidationError,
)
from ticket.manifest import get_manifest  # noqa: E402
from ticket.output import error_response, success_response  # noqa: E402
from ticket.repository import TicketRepository  # noqa: E402
from ticket.service import TicketService  # noqa: E402

MAX_BODY_BYTES = 1024 * 1024

_EXIT_TO_HTTP = {
    2: 400,
    3: 404,
    4: 409,
    5: 500,
    6: 409,
    7: 400,
}


@contextmanager
def _open_service(db_path_arg: Optional[str]) -> Iterator[TicketService]:
    db_path = resolve_db_path(db_path_arg)
    if not db_path.exists():
        raise DatabaseNotInitializedError(
            "Ticket database is not initialized.",
            hint="Run: ticket init",
            retryable=False,
        )
    conn = None
    try:
        conn = connect(db_path)
        ensure_initialized(conn)
        yield TicketService(TicketRepository(conn))
    finally:
        if conn is not None:
            conn.close()


def _parse_bool_param(raw: Optional[str]) -> Optional[bool]:
    if raw is None:
        return None
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise ValidationError(f"Invalid boolean parameter: {raw}", allowed_values=["true", "false"])


def _parse_int_param(raw: Optional[str]) -> Optional[int]:
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise ValidationError(f"Invalid integer parameter: {raw}") from exc


def dispatch_request(
    method: str,
    raw_path: str,
    body: Optional[Dict[str, Any]],
    db_path_arg: Optional[str] = None,
) -> Any:
    """Route an HTTP request to TicketService and return (status_code, payload)."""
    parsed = urlparse(raw_path)
    path = parsed.path.rstrip("/") or "/"
    query = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
    data = body if isinstance(body, dict) else {}

    try:
        if method == "GET" and path == "/health":
            return 200, success_response({"status": "ok"})

        if method == "GET" and path == "/version":
            db_path = resolve_db_path(db_path_arg)
            return 200, success_response(
                {
                    "tool": TOOL_NAME,
                    "version": VERSION,
                    "schema_version": SCHEMA_VERSION,
                    "database": {
                        "path": str(db_path),
                        "initialized": is_database_initialized(db_path),
                    },
                }
            )

        if method == "GET" and path == "/manifest":
            return 200, get_manifest()

        if method == "GET" and path == "/report":
            with _open_service(db_path_arg) as svc:
                return 200, success_response(svc.report())

        if method == "GET" and path == "/next":
            with _open_service(db_path_arg) as svc:
                ticket = svc.next_ticket(query.get("agent"))
                return 200, success_response({"ticket": ticket})

        if method == "GET" and path == "/search":
            with _open_service(db_path_arg) as svc:
                tickets = svc.search_tickets(
                    query.get("q", ""),
                    limit=_parse_int_param(query.get("limit")),
                )
                return 200, success_response({"tickets": tickets})

        if method == "GET" and path == "/tickets":
            with _open_service(db_path_arg) as svc:
                tickets = svc.list_tickets(
                    status=query.get("status"),
                    priority=query.get("priority"),
                    type_=query.get("type"),
                    assignee=query.get("assignee"),
                    blocked=_parse_bool_param(query.get("blocked")),
                    label=query.get("label"),
                    limit=_parse_int_param(query.get("limit")),
                )
                return 200, success_response({"tickets": tickets})

        if method == "POST" and path == "/tickets":
            with _open_service(db_path_arg) as svc:
                ticket = svc.create_ticket(
                    title=data.get("title", ""),
                    description=data.get("description"),
                    status=data.get("status", "open"),
                    priority=data.get("priority", "normal"),
                    type_=data.get("type", "task"),
                    assignee=data.get("assignee"),
                    actor=data.get("actor"),
                )
                return 201, success_response({"ticket": ticket})

        if method == "POST" and path == "/dependencies":
            with _open_service(db_path_arg) as svc:
                dep = svc.add_block(
                    source_key=data.get("source", ""),
                    target_key=data.get("target", ""),
                    note=data.get("note"),
                    actor=data.get("actor"),
                )
                return 201, success_response({"dependency": dep})

        if method == "DELETE" and path == "/dependencies":
            with _open_service(db_path_arg) as svc:
                dep = svc.remove_block(
                    source_key=data.get("source", ""),
                    target_key=data.get("target", ""),
                    actor=data.get("actor"),
                )
                return 200, success_response({"dependency": dep})

        parts = [unquote(seg) for seg in path.lstrip("/").split("/") if seg]
        if len(parts) == 2 and parts[0] == "tickets":
            key = parts[1]
            if method == "GET":
                with _open_service(db_path_arg) as svc:
                    return 200, success_response(svc.show_ticket(key))
            if method in ("PATCH", "PUT"):
                with _open_service(db_path_arg) as svc:
                    result = svc.update_ticket(
                        ticket_key=key,
                        title=data.get("title"),
                        description=data.get("description"),
                        status=data.get("status"),
                        priority=data.get("priority"),
                        type_=data.get("type"),
                        assignee=data.get("assignee"),
                        clear_assignee=bool(data.get("clear_assignee", False)),
                        actor=data.get("actor"),
                    )
                    return 200, success_response(result)

        if len(parts) == 3 and parts[0] == "tickets":
            key, action = parts[1], parts[2]
            if method == "POST" and action == "comments":
                with _open_service(db_path_arg) as svc:
                    cmt = svc.add_comment(
                        key,
                        data.get("body", ""),
                        author=data.get("author"),
                        actor=data.get("actor"),
                    )
                    return 201, success_response({"comment": cmt})
            if method == "POST" and action == "claim":
                with _open_service(db_path_arg) as svc:
                    t = svc.claim_ticket(
                        key,
                        data.get("agent"),
                        actor=data.get("actor"),
                        lease=data.get("lease"),
                    )
                    return 200, success_response({"ticket": t})
            if method == "POST" and action == "heartbeat":
                with _open_service(db_path_arg) as svc:
                    t = svc.heartbeat_ticket(
                        key,
                        data.get("agent"),
                        lease=data.get("lease", "30m"),
                        actor=data.get("actor"),
                    )
                    return 200, success_response({"ticket": t})
            if method == "POST" and action == "release":
                with _open_service(db_path_arg) as svc:
                    t = svc.release_ticket(
                        key,
                        agent=data.get("agent"),
                        actor=data.get("actor"),
                    )
                    return 200, success_response({"ticket": t})
            if method == "POST" and action == "close":
                with _open_service(db_path_arg) as svc:
                    t = svc.close_ticket(
                        key,
                        resolution=data.get("resolution"),
                        actor=data.get("actor"),
                    )
                    return 200, success_response({"ticket": t})
            if method == "POST" and action == "reopen":
                with _open_service(db_path_arg) as svc:
                    t = svc.reopen_ticket(
                        key,
                        status=data.get("status", DEFAULT_REOPEN_STATUS),
                        actor=data.get("actor"),
                    )
                    return 200, success_response({"ticket": t})
            if method == "GET" and action == "history":
                with _open_service(db_path_arg) as svc:
                    return 200, success_response(svc.history(key))
            if method == "GET" and action == "blockers":
                with _open_service(db_path_arg) as svc:
                    return 200, success_response(svc.blockers(key))
            if method == "GET" and action == "blocked":
                with _open_service(db_path_arg) as svc:
                    return 200, success_response(svc.blocked(key))
            if method == "GET" and action == "tree":
                with _open_service(db_path_arg) as svc:
                    direction = query.get("direction", DEFAULT_TREE_DIRECTION)
                    return 200, success_response(svc.tree(key, direction=direction))

        raise NotFoundError(f"Route not found: {method} {path}")
    except TicketError as exc:
        status_code = _EXIT_TO_HTTP.get(exc.exit_code, 500)
        return status_code, error_response(exc)
    except Exception as exc:
        return 500, error_response(
            TicketError(f"Unexpected error: {exc}", code="internal_error")
        )


def make_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    db_path: Optional[str] = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer serving the ticket REST API."""

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
            encoded = json.dumps(payload, indent=2).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _read_body(self) -> Optional[Dict[str, Any]]:
            length_raw = self.headers.get("Content-Length")
            if not length_raw:
                return {}
            try:
                length = int(length_raw)
            except ValueError:
                raise ValidationError("Invalid Content-Length header.")
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValidationError("Request body exceeds maximum allowed size.")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                decoded = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValidationError(f"Invalid JSON request body: {exc}") from exc
            if not isinstance(decoded, dict):
                raise ValidationError("JSON request body must be an object.")
            return decoded

        def _handle(self, method: str) -> None:
            try:
                body = self._read_body() if method in ("POST", "PATCH", "PUT", "DELETE") else None
            except TicketError as exc:
                self._send_json(400, error_response(exc))
                return
            status_code, payload = dispatch_request(method, self.path, body, db_path_arg=db_path)
            self._send_json(status_code, payload)

        def do_GET(self) -> None:  # noqa: N802
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PATCH(self) -> None:  # noqa: N802
            self._handle("PATCH")

        def do_PUT(self) -> None:  # noqa: N802
            self._handle("PUT")

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle("DELETE")

    return ThreadingHTTPServer((host, port), _Handler)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ticket_http.py",
        description="Optional stdlib-only HTTP JSON API adapter for the ticket system.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Bind port (default: 8787)")
    parser.add_argument("--db", default=None, help="Path to SQLite database")
    args = parser.parse_args(list(argv) if argv is not None else None)

    server = make_server(host=args.host, port=args.port, db_path=args.db)
    print(f"ticket HTTP API listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
