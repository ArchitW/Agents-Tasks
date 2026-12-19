#!/usr/bin/env python3
"""Optional dependency-free MCP stdio JSON-RPC 2.0 adapter for `ticket`.

Uses only Python standard library modules and delegates all operations to
`TicketService`, `get_manifest()`, and database helpers in `ticket`.
"""

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, TextIO, Tuple

# Support direct execution from a source checkout (`python3 ticket_mcp.py`).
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
from ticket.errors import DatabaseNotInitializedError, TicketError, ValidationError  # noqa: E402
from ticket.manifest import get_manifest  # noqa: E402
from ticket.output import error_response, success_response  # noqa: E402
from ticket.repository import TicketRepository  # noqa: E402
from ticket.service import TicketService  # noqa: E402

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "ticket-mcp"

MCP_COMMAND_NAMES = (
    "version",
    "manifest",
    "create",
    "list",
    "show",
    "update",
    "comment",
    "close",
    "reopen",
    "next",
    "claim",
    "release",
    "block",
    "unblock",
    "blockers",
    "blocked",
    "tree",
    "history",
)

_SKIPPED_CLI_OPTIONS = frozenset(
    {"--json", "--db", "--no-color", "--desc-file", "--desc-stdin"}
)

HandlerFunc = Callable[[Dict[str, Any], Optional[str]], Dict[str, Any]]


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


def _require_arg(args: Dict[str, Any], name: str) -> Any:
    if name not in args or args[name] is None:
        raise ValidationError(f"Missing required argument: {name}", retryable=False)
    return args[name]


def _opt_bool(args: Dict[str, Any], name: str) -> Optional[bool]:
    val = args.get(name)
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    raise ValidationError(f"Argument '{name}' must be a boolean.", retryable=False)


def _opt_int(args: Dict[str, Any], name: str) -> Optional[int]:
    val = args.get(name)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValidationError(f"Argument '{name}' must be an integer.", retryable=False)
    return val


def _handle_version(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    db_path = resolve_db_path(db_path_arg)
    initialized = is_database_initialized(db_path)
    return success_response(
        {
            "tool": TOOL_NAME,
            "version": VERSION,
            "schema_version": SCHEMA_VERSION,
            "database": {
                "path": str(db_path),
                "initialized": initialized,
            },
        }
    )


def _handle_manifest(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    return get_manifest()


def _handle_create(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        ticket = service.create_ticket(
            title=_require_arg(args, "title"),
            description=args.get("description"),
            status=args.get("status", "open"),
            priority=args.get("priority", "normal"),
            type_=args.get("type", "task"),
            assignee=args.get("assignee"),
            actor=args.get("actor"),
        )
    return success_response({"ticket": ticket})


def _handle_list(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    blocked_filter = _opt_bool(args, "blocked")
    limit_val = _opt_int(args, "limit")
    with _open_service(db_path_arg) as service:
        tickets = service.list_tickets(
            status=args.get("status"),
            priority=args.get("priority"),
            type_=args.get("type"),
            assignee=args.get("assignee"),
            blocked=blocked_filter,
            limit=limit_val,
        )
    return success_response({"tickets": tickets})


def _handle_show(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        data = service.show_ticket(_require_arg(args, "ticket_key"))
    return success_response(data)


def _handle_update(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    clear_assignee = bool(_opt_bool(args, "clear_assignee") or False)
    with _open_service(db_path_arg) as service:
        result = service.update_ticket(
            ticket_key=_require_arg(args, "ticket_key"),
            title=args.get("title"),
            description=args.get("description"),
            status=args.get("status"),
            priority=args.get("priority"),
            type_=args.get("type"),
            assignee=args.get("assignee"),
            clear_assignee=clear_assignee,
            actor=args.get("actor"),
        )
    return success_response(result)


def _handle_comment(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        comment = service.add_comment(
            ticket_key=_require_arg(args, "ticket_key"),
            body=_require_arg(args, "body"),
            author=args.get("author"),
            actor=args.get("actor"),
        )
    return success_response({"comment": comment})


def _handle_close(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        ticket = service.close_ticket(
            ticket_key=_require_arg(args, "ticket_key"),
            resolution=args.get("resolution"),
            actor=args.get("actor"),
        )
    return success_response({"ticket": ticket})


def _handle_reopen(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        ticket = service.reopen_ticket(
            ticket_key=_require_arg(args, "ticket_key"),
            status=args.get("status", DEFAULT_REOPEN_STATUS),
            actor=args.get("actor"),
        )
    return success_response({"ticket": ticket})


def _handle_next(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    explain = bool(_opt_bool(args, "explain") or False)
    with _open_service(db_path_arg) as service:
        ticket = service.next_ticket(args.get("agent"))
        explanation = service.explain_next(args.get("agent")) if explain else None

    if ticket is not None:
        payload: Dict[str, Any] = {"ticket": ticket}
        if explanation is not None:
            payload["explanation"] = explanation
        return success_response(payload)

    payload = {"ticket": None, "message": "No actionable ticket found."}
    if explanation is not None:
        payload["explanation"] = explanation
    return success_response(payload)


def _handle_claim(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        ticket = service.claim_ticket(
            ticket_key=_require_arg(args, "ticket_key"),
            agent=args.get("agent"),
            actor=args.get("actor"),
        )
    return success_response({"ticket": ticket})


def _handle_release(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        ticket = service.release_ticket(
            ticket_key=_require_arg(args, "ticket_key"),
            agent=args.get("agent"),
            actor=args.get("actor"),
        )
    return success_response({"ticket": ticket})


def _handle_block(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        dependency = service.add_block(
            source_key=_require_arg(args, "source_ticket_key"),
            target_key=_require_arg(args, "target_ticket_key"),
            note=args.get("note"),
            actor=args.get("actor"),
        )
    return success_response({"dependency": dependency})


def _handle_unblock(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        dependency = service.remove_block(
            source_key=_require_arg(args, "source_ticket_key"),
            target_key=_require_arg(args, "target_ticket_key"),
            actor=args.get("actor"),
        )
    return success_response({"dependency": dependency})


def _handle_blockers(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        data = service.blockers(_require_arg(args, "ticket_key"))
    return success_response(data)


def _handle_blocked(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        data = service.blocked(_require_arg(args, "ticket_key"))
    return success_response(data)


def _handle_tree(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        data = service.tree(
            _require_arg(args, "ticket_key"),
            direction=args.get("direction", DEFAULT_TREE_DIRECTION),
        )
    return success_response(data)


def _handle_history(args: Dict[str, Any], db_path_arg: Optional[str]) -> Dict[str, Any]:
    with _open_service(db_path_arg) as service:
        data = service.history(_require_arg(args, "ticket_key"))
    return success_response(data)


_HANDLERS: Dict[str, HandlerFunc] = {
    "version": _handle_version,
    "manifest": _handle_manifest,
    "create": _handle_create,
    "list": _handle_list,
    "show": _handle_show,
    "update": _handle_update,
    "comment": _handle_comment,
    "close": _handle_close,
    "reopen": _handle_reopen,
    "next": _handle_next,
    "claim": _handle_claim,
    "release": _handle_release,
    "block": _handle_block,
    "unblock": _handle_unblock,
    "blockers": _handle_blockers,
    "blocked": _handle_blocked,
    "tree": _handle_tree,
    "history": _handle_history,
}


def _option_to_schema(cmd_name: str, opt: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    prop_name = opt["name"].lstrip("-").replace("-", "_")
    opt_type = opt.get("type", "string")
    required = bool(opt.get("required", False))
    description = opt.get("description", "")

    if cmd_name == "list" and prop_name == "blocked":
        schema: Dict[str, Any] = {
            "type": ["boolean", "null"],
            "description": description,
        }
        return prop_name, schema

    if opt_type == "boolean":
        schema = {"type": "boolean", "description": description}
    elif opt_type == "integer":
        schema = {
            "type": "integer" if required else ["integer", "null"],
            "description": description,
        }
    elif opt_type == "enum":
        values = list(opt.get("values", []))
        if required:
            schema = {"type": "string", "enum": values, "description": description}
        else:
            schema = {
                "type": ["string", "null"],
                "enum": values + [None],
                "description": description,
            }
    else:
        schema = {
            "type": "string" if required else ["string", "null"],
            "description": description,
        }

    if "default" in opt and opt["default"] is not None:
        schema["default"] = opt["default"]
    return prop_name, schema


def _command_to_input_schema(cmd: Dict[str, Any]) -> Dict[str, Any]:
    properties: Dict[str, Any] = {}
    required: List[str] = []
    cmd_name = cmd["name"]

    for arg in cmd.get("arguments", []):
        arg_name = arg["name"]
        properties[arg_name] = {
            "type": "string",
            "description": arg.get("description", ""),
        }
        if arg.get("required", False):
            required.append(arg_name)

    for opt in cmd.get("options", []):
        if opt["name"] in _SKIPPED_CLI_OPTIONS:
            continue
        prop_name, prop_schema = _option_to_schema(cmd_name, opt)
        properties[prop_name] = prop_schema
        if opt.get("required", False):
            required.append(prop_name)

    schema: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        schema["required"] = required
    return schema


def build_tool_registry() -> Dict[str, Dict[str, Any]]:
    """Build namespaced MCP tool definitions from the CLI manifest."""
    manifest = get_manifest()
    by_name = {cmd["name"]: cmd for cmd in manifest["commands"]}
    registry: Dict[str, Dict[str, Any]] = {}

    for cmd_name in MCP_COMMAND_NAMES:
        cmd = by_name[cmd_name]
        tool_name = f"ticket_{cmd_name}"
        registry[tool_name] = {
            "name": tool_name,
            "description": cmd["summary"],
            "inputSchema": _command_to_input_schema(cmd),
            "handler": _HANDLERS[cmd_name],
        }
    return registry


def call_tool(
    tool_name: str,
    arguments: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Invoke a registered MCP tool and return a CLI-compatible JSON envelope."""
    tools = registry if registry is not None else build_tool_registry()
    tool = tools[tool_name]
    safe_args = arguments if arguments is not None else {}
    try:
        return tool["handler"](safe_args, db_path)
    except TicketError as exc:
        return error_response(exc)
    except Exception as exc:
        return error_response(
            TicketError(
                f"Unexpected error: {exc}",
                code="internal_error",
            )
        )


def _rpc_result(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _rpc_error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": code, "message": message},
    }


MCP_RESOURCES = (
    {
        "uri": "ticket://manifest",
        "name": "manifest",
        "description": "Machine-readable CLI and tool manifest",
        "mimeType": "application/json",
    },
    {
        "uri": "ticket://list/ready",
        "name": "ready_tickets",
        "description": "List of tickets with status 'ready'",
        "mimeType": "application/json",
    },
)

MCP_PROMPTS = (
    {
        "name": "ticket_agent_workflow",
        "description": "Recommended autonomous agent ticket workflow",
        "arguments": [],
    },
    {
        "name": "ticket_triage_ticket",
        "description": "Inspect blockers, status, and priority to recommend next step",
        "arguments": [{"name": "ticket_key", "description": "Ticket key", "required": True}],
    },
    {
        "name": "ticket_close_summary",
        "description": "Draft a concise resolution summary before closing a ticket",
        "arguments": [{"name": "ticket_key", "description": "Ticket key", "required": True}],
    },
    {
        "name": "ticket_dependency_review",
        "description": "Review upstream blockers and downstream impact for a ticket",
        "arguments": [{"name": "ticket_key", "description": "Ticket key", "required": True}],
    },
)


def read_resource(uri: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Resolve a ticket:// resource URI into a JSON-serializable envelope."""
    if not isinstance(uri, str) or not uri.startswith("ticket://"):
        raise ValidationError(f"Unsupported resource URI: {uri}", retryable=False)
    target = uri[len("ticket://"):].strip("/")
    if target == "manifest":
        return get_manifest()
    if target == "list/ready":
        return call_tool("ticket_list", {"status": "ready"}, db_path=db_path)
    if target.startswith("history/"):
        key = target[len("history/"):]
        return call_tool("ticket_history", {"ticket_key": key}, db_path=db_path)
    if target.startswith("blockers/"):
        key = target[len("blockers/"):]
        return call_tool("ticket_blockers", {"ticket_key": key}, db_path=db_path)
    if target and "/" not in target:
        return call_tool("ticket_show", {"ticket_key": target}, db_path=db_path)
    raise ValidationError(f"Unknown resource URI: {uri}", retryable=False)


def get_prompt(name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build MCP prompt messages for one of the built-in ticket prompts."""
    args = arguments if isinstance(arguments, dict) else {}
    if name == "ticket_agent_workflow":
        text = (
            "Follow this loop: 1) Call ticket_manifest. 2) Call ticket_next(agent). "
            "3) Call ticket_claim(ticket_key, agent). 4) Call ticket_show(ticket_key). "
            "5) Implement and verify. 6) Call ticket_comment with progress. "
            "7) Call ticket_close with a concrete resolution."
        )
        return {
            "description": "Recommended autonomous agent ticket workflow",
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    key = args.get("ticket_key")
    if name in ("ticket_triage_ticket", "ticket_close_summary", "ticket_dependency_review"):
        if not isinstance(key, str) or not key.strip():
            raise ValidationError("Prompt requires 'ticket_key' argument.", retryable=False)
        clean_key = key.strip()
        if name == "ticket_triage_ticket":
            text = (
                f"Call ticket_show({clean_key}) and ticket_blockers({clean_key}). "
                "Assess status, priority, blockers, and recommend the next action."
            )
            desc = f"Triage {clean_key}"
        elif name == "ticket_close_summary":
            text = (
                f"Call ticket_show({clean_key}) and ticket_history({clean_key}). "
                "Draft a concise resolution summary noting verification evidence before closing."
            )
            desc = f"Close summary for {clean_key}"
        else:
            text = (
                f"Call ticket_tree({clean_key}, direction='blockers') and "
                f"ticket_tree({clean_key}, direction='blocked'). Identify bottlenecks or risks."
            )
            desc = f"Dependency review for {clean_key}"
        return {
            "description": desc,
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    raise ValidationError(f"Unknown prompt: {name}", retryable=False)


def handle_jsonrpc_message(
    request: Any,
    db_path: Optional[str] = None,
    registry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Process one decoded JSON-RPC 2.0 request and return response or None for notifications."""
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid Request")

    method = request.get("method")
    if not isinstance(method, str) or not method:
        return _rpc_error(request.get("id"), -32600, "Invalid Request: missing method")

    is_notification = "id" not in request
    msg_id = request.get("id")
    params = request.get("params")

    if method == "notifications/initialized" or is_notification:
        return None

    if method == "initialize":
        client_version = None
        if isinstance(params, dict):
            client_version = params.get("protocolVersion")
        return _rpc_result(
            msg_id,
            {
                "protocolVersion": client_version or MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                "serverInfo": {"name": SERVER_NAME, "version": VERSION},
            },
        )

    if method == "ping":
        return _rpc_result(msg_id, {})

    tools = registry if registry is not None else build_tool_registry()

    if method == "tools/list":
        return _rpc_result(
            msg_id,
            {
                "tools": [
                    {
                        "name": tool["name"],
                        "description": tool["description"],
                        "inputSchema": tool["inputSchema"],
                    }
                    for tool in tools.values()
                ]
            },
        )

    if method == "tools/call":
        if not isinstance(params, dict):
            return _rpc_error(msg_id, -32602, "Invalid params: expected object")
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or tool_name not in tools:
            return _rpc_error(msg_id, -32602, f"Unknown tool: {tool_name}")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _rpc_error(msg_id, -32602, "Invalid params: arguments must be an object")

        payload = call_tool(tool_name, arguments, db_path=db_path, registry=tools)
        return _rpc_result(
            msg_id,
            {
                "content": [{"type": "text", "text": json.dumps(payload)}],
                "structuredContent": payload,
                "isError": not bool(payload.get("ok", False)),
            },
        )

    if method == "resources/list":
        return _rpc_result(msg_id, {"resources": list(MCP_RESOURCES)})

    if method == "resources/read":
        if not isinstance(params, dict) or not isinstance(params.get("uri"), str):
            return _rpc_error(msg_id, -32602, "Invalid params: expected uri string")
        uri = params["uri"]
        try:
            payload = read_resource(uri, db_path=db_path)
        except TicketError as exc:
            return _rpc_error(msg_id, -32602, exc.message)
        return _rpc_result(
            msg_id,
            {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "application/json",
                        "text": json.dumps(payload),
                    }
                ]
            },
        )

    if method == "prompts/list":
        return _rpc_result(msg_id, {"prompts": list(MCP_PROMPTS)})

    if method == "prompts/get":
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _rpc_error(msg_id, -32602, "Invalid params: expected prompt name")
        try:
            prompt_payload = get_prompt(params["name"], params.get("arguments"))
        except TicketError as exc:
            return _rpc_error(msg_id, -32602, exc.message)
        return _rpc_result(msg_id, prompt_payload)

    return _rpc_error(msg_id, -32601, f"Method not found: {method}")


def serve_stdio(
    db_path: Optional[str] = None,
    stdin: Optional[TextIO] = None,
    stdout: Optional[TextIO] = None,
) -> int:
    """Run newline-delimited JSON-RPC 2.0 MCP server loop over stdio."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    registry = build_tool_registry()

    for line in in_stream:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            request = json.loads(stripped)
        except json.JSONDecodeError:
            out_stream.write(json.dumps(_rpc_error(None, -32700, "Parse error")) + "\n")
            out_stream.flush()
            continue

        response = handle_jsonrpc_message(request, db_path=db_path, registry=registry)
        if response is not None:
            out_stream.write(json.dumps(response) + "\n")
            out_stream.flush()
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for `python3 ticket_mcp.py`."""
    parser = argparse.ArgumentParser(
        prog="ticket_mcp.py",
        description="Optional dependency-free MCP stdio server for the ticket system.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to SQLite database (defaults to TICKET_DB or .tickets/tickets.db)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    return serve_stdio(db_path=args.db)


if __name__ == "__main__":
    raise SystemExit(main())
