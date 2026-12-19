"""CLI parser, command handlers, and centralized error handling."""

import argparse
import json
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Sequence

from .constants import (
    DEFAULT_LEASE_DURATION,
    DEFAULT_PRIORITY,
    DEFAULT_REOPEN_STATUS,
    DEFAULT_STATUS,
    DEFAULT_TREE_DIRECTION,
    DEFAULT_TYPE,
    EXIT_GENERAL_ERROR,
    EXIT_SUCCESS,
    SCHEMA_VERSION,
    TOOL_NAME,
    VERSION,
)
from .db import (
    connect,
    ensure_initialized,
    init_database,
    is_database_initialized,
    resolve_db_path,
)
from .errors import DatabaseNotInitializedError, TicketError, ValidationError
from .formatting import (
    format_blocked,
    format_blockers,
    format_history,
    format_next_explanation,
    format_ticket_detail,
    format_ticket_list,
    format_tree,
)
from .manifest import get_manifest
from .output import (
    emit,
    emit_json,
    error_response,
    format_error_text,
    json_dumps,
    success_response,
)
from .repository import TicketRepository
from .service import TicketService


class _TicketArgumentParser(argparse.ArgumentParser):
    """ArgumentParser subclass that raises ValidationError instead of exiting."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise ValidationError(message, retryable=False)


def _parse_bool_flag(raw: Optional[str]) -> Optional[bool]:
    if raw is None:
        return None
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise ValidationError(
        f"Invalid boolean value for --blocked: {raw}",
        allowed_values=["true", "false"],
        hint="Use --blocked true or --blocked false.",
        retryable=False,
    )


@contextmanager
def _open_service(args: argparse.Namespace) -> Iterator[TicketService]:
    db_path = resolve_db_path(getattr(args, "db", None))
    if not db_path.exists():
        raise DatabaseNotInitializedError(
            "Ticket database is not initialized.",
            hint="Run: ticket init",
            retryable=False,
        )
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = connect(db_path)
        ensure_initialized(conn)
        repo = TicketRepository(conn)
        yield TicketService(repo)
    finally:
        if conn is not None:
            conn.close()


def _cmd_init(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(getattr(args, "db", None))
    info = init_database(db_path, wal=bool(getattr(args, "wal", False)))
    if info["already_existed"]:
        text = f"Ticket database already initialized at {info['path']}"
    else:
        text = f"Initialized ticket database at {info['path']}"
    emit(success_response({"database": info}), json_mode=args.json, text=text)
    return EXIT_SUCCESS


def _cmd_version(args: argparse.Namespace) -> int:
    db_path = resolve_db_path(getattr(args, "db", None))
    initialized = is_database_initialized(db_path)
    payload = success_response(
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
    state = "initialized" if initialized else "not initialized"
    text = f"{TOOL_NAME} {VERSION}\nschema {SCHEMA_VERSION}\ndatabase {db_path} {state}"
    emit(payload, json_mode=args.json, text=text)
    return EXIT_SUCCESS


def _cmd_manifest(args: argparse.Namespace) -> int:
    manifest = get_manifest()
    text = (
        f"{TOOL_NAME} {VERSION}\n\n"
        "This command exposes the machine-readable command manifest.\n\n"
        "Use:\n"
        "  ticket manifest --json"
    )
    emit(manifest, json_mode=args.json, text=text)
    return EXIT_SUCCESS


def _resolve_description(args: argparse.Namespace) -> Optional[str]:
    direct = getattr(args, "description", None)
    desc_file = getattr(args, "desc_file", None)
    desc_stdin = bool(getattr(args, "desc_stdin", False))

    provided = sum(
        1 for flag in (direct is not None, desc_file is not None, desc_stdin) if flag
    )
    if provided > 1:
        raise ValidationError(
            "Specify at most one of --description/--desc, --desc-file, or --desc-stdin.",
            retryable=False,
        )
    if desc_file is not None:
        try:
            return Path(desc_file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ValidationError(
                f"Could not read --desc-file '{desc_file}': {exc}",
                retryable=False,
            ) from exc
    if desc_stdin:
        return sys.stdin.read()
    return direct


def _cmd_create(args: argparse.Namespace) -> int:
    description = _resolve_description(args)
    with _open_service(args) as service:
        ticket = service.create_ticket(
            title=args.title,
            description=description,
            status=args.status,
            priority=args.priority,
            type_=args.type,
            assignee=args.assignee,
            actor=args.actor,
        )
    emit(
        success_response({"ticket": ticket}),
        json_mode=args.json,
        text=f"Created {ticket['key']}: {ticket['title']}",
    )
    return EXIT_SUCCESS


def _cmd_list(args: argparse.Namespace) -> int:
    blocked_filter = _parse_bool_flag(args.blocked)
    with _open_service(args) as service:
        tickets = service.list_tickets(
            status=args.status,
            priority=args.priority,
            type_=args.type,
            assignee=args.assignee,
            blocked=blocked_filter,
            label=args.label,
            limit=args.limit,
        )
    emit(
        success_response({"tickets": tickets}),
        json_mode=args.json,
        text=format_ticket_list(tickets),
    )
    return EXIT_SUCCESS


def _cmd_show(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        data = service.show_ticket(args.ticket_key)
    emit(
        success_response(data),
        json_mode=args.json,
        text=format_ticket_detail(data),
    )
    return EXIT_SUCCESS


def _cmd_update(args: argparse.Namespace) -> int:
    description = _resolve_description(args)
    with _open_service(args) as service:
        result = service.update_ticket(
            ticket_key=args.ticket_key,
            title=args.title,
            description=description,
            status=args.status,
            priority=args.priority,
            type_=args.type,
            assignee=args.assignee,
            clear_assignee=args.clear_assignee,
            actor=args.actor,
        )
    emit(
        success_response(result),
        json_mode=args.json,
        text=f"Updated {result['ticket']['key']}",
    )
    return EXIT_SUCCESS


def _cmd_comment(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        comment = service.add_comment(
            ticket_key=args.ticket_key,
            body=args.body,
            author=args.author,
            actor=args.actor,
        )
    emit(
        success_response({"comment": comment}),
        json_mode=args.json,
        text=f"Added comment to {comment['ticket_key']}",
    )
    return EXIT_SUCCESS


def _cmd_close(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        ticket = service.close_ticket(
            ticket_key=args.ticket_key,
            resolution=args.resolution,
            actor=args.actor,
        )
    emit(
        success_response({"ticket": ticket}),
        json_mode=args.json,
        text=f"Closed {ticket['key']}",
    )
    return EXIT_SUCCESS


def _cmd_reopen(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        ticket = service.reopen_ticket(
            ticket_key=args.ticket_key,
            status=args.status,
            actor=args.actor,
        )
    emit(
        success_response({"ticket": ticket}),
        json_mode=args.json,
        text=f"Reopened {ticket['key']} as {ticket['status']}",
    )
    return EXIT_SUCCESS


def _cmd_next(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        ticket = service.next_ticket(args.agent)
        explanation = service.explain_next(args.agent) if args.explain else None

    if ticket is not None:
        data = {"ticket": ticket}
        if explanation is not None:
            data["explanation"] = explanation
        text = f"{ticket['key']} {ticket['priority']} {ticket['status']} {ticket['title']}"
        emit(success_response(data), json_mode=args.json, text=text)
    else:
        data = {"ticket": None, "message": "No actionable ticket found."}
        text = "No actionable ticket found."
        if explanation is not None:
            data["explanation"] = explanation
            text = f"{text}\n{format_next_explanation(explanation)}"
        emit(success_response(data), json_mode=args.json, text=text)
    return EXIT_SUCCESS


def _cmd_claim(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        ticket = service.claim_ticket(
            ticket_key=args.ticket_key,
            agent=args.agent,
            actor=args.actor,
            lease=args.lease,
        )
    emit(
        success_response({"ticket": ticket}),
        json_mode=args.json,
        text=f"Claimed {ticket['key']} for {ticket['assignee']}",
    )
    return EXIT_SUCCESS


def _cmd_heartbeat(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        ticket = service.heartbeat_ticket(
            ticket_key=args.ticket_key,
            agent=args.agent,
            lease=args.lease,
            actor=args.actor,
        )
    emit(
        success_response({"ticket": ticket}),
        json_mode=args.json,
        text=f"Extended lease for {ticket['key']} until {ticket['lease_until']}",
    )
    return EXIT_SUCCESS


def _cmd_release(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        ticket = service.release_ticket(
            ticket_key=args.ticket_key,
            agent=args.agent,
            actor=args.actor,
        )
    emit(
        success_response({"ticket": ticket}),
        json_mode=args.json,
        text=f"Released {ticket['key']}",
    )
    return EXIT_SUCCESS


def _cmd_block(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        dependency = service.add_block(
            source_key=args.source_ticket_key,
            target_key=args.target_ticket_key,
            note=args.note,
            actor=args.actor,
        )
    emit(
        success_response({"dependency": dependency}),
        json_mode=args.json,
        text=f"{dependency['source']} now blocks {dependency['target']}",
    )
    return EXIT_SUCCESS


def _cmd_unblock(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        dependency = service.remove_block(
            source_key=args.source_ticket_key,
            target_key=args.target_ticket_key,
            actor=args.actor,
        )
    emit(
        success_response({"dependency": dependency}),
        json_mode=args.json,
        text=f"Removed dependency: {dependency['source']} no longer blocks {dependency['target']}",
    )
    return EXIT_SUCCESS


def _cmd_blockers(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        data = service.blockers(args.ticket_key)
    emit(
        success_response(data),
        json_mode=args.json,
        text=format_blockers(data),
    )
    return EXIT_SUCCESS


def _cmd_blocked(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        data = service.blocked(args.ticket_key)
    emit(
        success_response(data),
        json_mode=args.json,
        text=format_blocked(data),
    )
    return EXIT_SUCCESS


def _cmd_tree(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        data = service.tree(args.ticket_key, direction=args.direction)
    emit(
        success_response(data),
        json_mode=args.json,
        text=format_tree(data),
    )
    return EXIT_SUCCESS


def _cmd_history(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        data = service.history(args.ticket_key)
    emit(
        success_response(data),
        json_mode=args.json,
        text=format_history(data),
    )
    return EXIT_SUCCESS


def _cmd_export(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        snapshot = service.export_data()

    if args.output is not None:
        out_path = Path(args.output)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json_dumps(snapshot) + "\n", encoding="utf-8")
        except OSError as exc:
            raise ValidationError(
                f"Could not write export file '{args.output}': {exc}",
                retryable=False,
            ) from exc
        counts = {
            "tickets": len(snapshot["tickets"]),
            "comments": len(snapshot["comments"]),
            "events": len(snapshot["events"]),
            "dependencies": len(snapshot["dependencies"]),
        }
        emit(
            success_response({"output": str(out_path), "counts": counts}),
            json_mode=args.json,
            text=f"Exported {counts['tickets']} tickets to {out_path}",
        )
    else:
        emit(success_response(snapshot), json_mode=True)
    return EXIT_SUCCESS


def _cmd_import(args: argparse.Namespace) -> int:
    in_path = Path(args.file)
    try:
        raw = in_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValidationError(
            f"Could not read import file '{args.file}': {exc}",
            retryable=False,
        ) from exc
    try:
        snapshot = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"Invalid JSON in import file '{args.file}': {exc}",
            retryable=False,
        ) from exc

    with _open_service(args) as service:
        result = service.import_data(snapshot)

    counts = result["imported"]
    emit(
        success_response(result),
        json_mode=args.json,
        text=(
            f"Imported {counts['tickets']} tickets, {counts['comments']} comments, "
            f"{counts['events']} events, {counts['dependencies']} dependencies"
        ),
    )
    return EXIT_SUCCESS


def _cmd_label(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        if args.label_action == "add":
            data = service.add_label(args.ticket_key, args.name, actor=args.actor)
            text = f"Added label '{data['label']}' to {data['ticket']['key']}"
        elif args.label_action == "remove":
            data = service.remove_label(args.ticket_key, args.name, actor=args.actor)
            text = f"Removed label '{data['label']}' from {data['ticket']['key']}"
        else:
            data = service.list_labels(args.ticket_key)
            text = ", ".join(data["labels"]) if data["labels"] else "No labels."
    emit(success_response(data), json_mode=args.json, text=text)
    return EXIT_SUCCESS


def _cmd_artifact(args: argparse.Namespace) -> int:
    with _open_service(args) as service:
        if args.artifact_action == "add":
            artifact = service.add_artifact(
                args.ticket_key,
                args.path,
                kind=args.kind,
                description=args.description,
                actor=args.actor,
            )
            data = {"artifact": artifact}
            text = f"Added artifact #{artifact['id']} to {artifact['ticket_key']}"
        elif args.artifact_action == "remove":
            data = service.remove_artifact(
                args.ticket_key, args.artifact_id, actor=args.actor
            )
            text = f"Removed artifact #{args.artifact_id} from {data['ticket']['key']}"
        else:
            data = service.list_artifacts(args.ticket_key)
            if not data["artifacts"]:
                text = "No artifacts."
            else:
                text = "\n".join(
                    f"#{a['id']} {a.get('path') or '-'}" for a in data["artifacts"]
                )
    emit(success_response(data), json_mode=args.json, text=text)
    return EXIT_SUCCESS


def _add_global_options(parser: argparse.ArgumentParser, suppress_defaults: bool) -> None:
    default_none = argparse.SUPPRESS if suppress_defaults else None
    default_false = argparse.SUPPRESS if suppress_defaults else False
    parser.add_argument(
        "--db",
        default=default_none,
        help="Path to SQLite database (default: .tickets/tickets.db)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=default_false,
        help="Emit machine-readable JSON output",
    )
    parser.add_argument(
        "--actor",
        default=default_none,
        help="Actor identifier recorded in audit events",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        default=default_false,
        help="Disable colored output (plain text is default)",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build and return the top-level CLI argument parser."""
    parser = _TicketArgumentParser(
        prog=TOOL_NAME,
        description="Opinionated dependency-aware CLI ticket system for agents.",
    )
    _add_global_options(parser, suppress_defaults=False)

    sub_common = argparse.ArgumentParser(add_help=False)
    _add_global_options(sub_common, suppress_defaults=True)

    subparsers = parser.add_subparsers(
        dest="command",
        title="commands",
        metavar="<command>",
        parser_class=_TicketArgumentParser,
    )

    p_init = subparsers.add_parser(
        "init",
        parents=[sub_common],
        help="Initialize a ticket database",
        description="Create parent directory, SQLite database, and current schema.",
    )
    p_init.add_argument(
        "--wal",
        action="store_true",
        default=False,
        help="Enable SQLite WAL journal mode",
    )
    p_init.set_defaults(func=_cmd_init)

    p_version = subparsers.add_parser(
        "version",
        parents=[sub_common],
        help="Show tool version and database status",
        description="Display tool version, schema version, and database status.",
    )
    p_version.set_defaults(func=_cmd_version)

    p_manifest = subparsers.add_parser(
        "manifest",
        parents=[sub_common],
        help="Expose machine-readable command manifest",
        description="Output command contract metadata for agents (use --json).",
    )
    p_manifest.set_defaults(func=_cmd_manifest)

    p_create = subparsers.add_parser(
        "create",
        parents=[sub_common],
        help="Create a ticket",
        description="Create a new ticket with optional metadata.",
    )
    p_create.add_argument("title", help="Ticket title")
    p_create.add_argument(
        "--description",
        "--desc",
        dest="description",
        default=None,
        help="Ticket description",
    )
    p_create.add_argument(
        "--desc-file",
        dest="desc_file",
        default=None,
        help="Read ticket description from UTF-8 file",
    )
    p_create.add_argument(
        "--desc-stdin",
        dest="desc_stdin",
        action="store_true",
        default=False,
        help="Read ticket description from stdin",
    )
    p_create.add_argument(
        "--status",
        default=DEFAULT_STATUS,
        help="Initial status (open, ready, doing, blocked, review, done, cancelled)",
    )
    p_create.add_argument(
        "--priority",
        default=DEFAULT_PRIORITY,
        help="Priority (urgent, high, normal, low)",
    )
    p_create.add_argument(
        "--type",
        default=DEFAULT_TYPE,
        help="Ticket type (task, bug, request, incident, chore)",
    )
    p_create.add_argument("--assignee", default=None, help="Initial assignee")
    p_create.set_defaults(func=_cmd_create)

    p_list = subparsers.add_parser(
        "list",
        parents=[sub_common],
        help="List tickets with optional filters",
        description="List tickets sorted by priority and creation time.",
    )
    p_list.add_argument("--status", default=None, help="Filter by status")
    p_list.add_argument("--priority", default=None, help="Filter by priority")
    p_list.add_argument("--type", default=None, help="Filter by ticket type")
    p_list.add_argument("--assignee", default=None, help="Filter by assignee")
    p_list.add_argument(
        "--blocked",
        default=None,
        help="Filter by computed blocked state (true|false)",
    )
    p_list.add_argument(
        "--label",
        default=None,
        help="Filter by attached label name",
    )
    p_list.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of tickets to return",
    )
    p_list.set_defaults(func=_cmd_list)

    p_show = subparsers.add_parser(
        "show",
        parents=[sub_common],
        help="Show full ticket details",
        description="Show ticket fields, comments, blockers, blocked links, and events.",
    )
    p_show.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_show.set_defaults(func=_cmd_show)

    p_update = subparsers.add_parser(
        "update",
        parents=[sub_common],
        help="Update ticket fields",
        description="Update one or more fields on an existing ticket.",
    )
    p_update.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_update.add_argument("--title", default=None, help="New ticket title")
    p_update.add_argument(
        "--description",
        "--desc",
        dest="description",
        default=None,
        help="New ticket description",
    )
    p_update.add_argument(
        "--desc-file",
        dest="desc_file",
        default=None,
        help="Read new description from UTF-8 file",
    )
    p_update.add_argument(
        "--desc-stdin",
        dest="desc_stdin",
        action="store_true",
        default=False,
        help="Read new description from stdin",
    )
    p_update.add_argument("--status", default=None, help="New status")
    p_update.add_argument("--priority", default=None, help="New priority")
    p_update.add_argument("--type", default=None, help="New ticket type")
    p_update.add_argument("--assignee", default=None, help="New assignee")
    p_update.add_argument(
        "--clear-assignee",
        action="store_true",
        default=False,
        help="Clear current assignee",
    )
    p_update.set_defaults(func=_cmd_update)

    p_comment = subparsers.add_parser(
        "comment",
        parents=[sub_common],
        help="Add a comment to a ticket",
        description="Append an immutable comment to a ticket.",
    )
    p_comment.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_comment.add_argument("body", help="Comment body text")
    p_comment.add_argument("--author", default=None, help="Comment author")
    p_comment.set_defaults(func=_cmd_comment)

    p_close = subparsers.add_parser(
        "close",
        parents=[sub_common],
        help="Close a ticket as done",
        description="Mark a ticket done with optional resolution text.",
    )
    p_close.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_close.add_argument("--resolution", default=None, help="Resolution summary")
    p_close.set_defaults(func=_cmd_close)

    p_reopen = subparsers.add_parser(
        "reopen",
        parents=[sub_common],
        help="Reopen a closed or cancelled ticket",
        description="Reopen a done or cancelled ticket as open or ready.",
    )
    p_reopen.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_reopen.add_argument(
        "--status",
        default=DEFAULT_REOPEN_STATUS,
        help="Target status (open|ready)",
    )
    p_reopen.set_defaults(func=_cmd_reopen)

    p_next = subparsers.add_parser(
        "next",
        parents=[sub_common],
        help="Return next actionable ticket for an agent",
        description="Return highest-priority ready unblocked ticket for --agent.",
    )
    p_next.add_argument("--agent", default=None, help="Agent identifier")
    p_next.add_argument(
        "--explain",
        action="store_true",
        default=False,
        help="Include actionability summary counts",
    )
    p_next.set_defaults(func=_cmd_next)

    p_claim = subparsers.add_parser(
        "claim",
        parents=[sub_common],
        help="Claim an unblocked ticket for an agent",
        description="Atomically assign ticket to --agent and move status to doing.",
    )
    p_claim.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_claim.add_argument("--agent", default=None, help="Agent identifier")
    p_claim.add_argument(
        "--lease",
        default=None,
        help="Optional lease duration (e.g. 30s, 15m, 2h, 1d)",
    )
    p_claim.set_defaults(func=_cmd_claim)

    p_heartbeat = subparsers.add_parser(
        "heartbeat",
        parents=[sub_common],
        help="Extend an active claim lease",
        description="Renew lease_until on a ticket currently claimed by --agent.",
    )
    p_heartbeat.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_heartbeat.add_argument("--agent", default=None, help="Agent identifier")
    p_heartbeat.add_argument(
        "--lease",
        default=DEFAULT_LEASE_DURATION,
        help="Lease duration to extend by (default: 30m)",
    )
    p_heartbeat.set_defaults(func=_cmd_heartbeat)

    p_release = subparsers.add_parser(
        "release",
        parents=[sub_common],
        help="Release a claimed ticket",
        description="Clear assignee and move doing ticket back to ready.",
    )
    p_release.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_release.add_argument(
        "--agent",
        default=None,
        help="Require current assignee to match this agent",
    )
    p_release.set_defaults(func=_cmd_release)

    p_block = subparsers.add_parser(
        "block",
        parents=[sub_common],
        help="Mark one ticket as blocking another",
        description="Add a blocking dependency: source blocks target.",
    )
    p_block.add_argument("source_ticket_key", help="Blocking ticket key")
    p_block.add_argument("target_ticket_key", help="Blocked ticket key")
    p_block.add_argument("--note", default=None, help="Optional dependency note")
    p_block.set_defaults(func=_cmd_block)

    p_unblock = subparsers.add_parser(
        "unblock",
        parents=[sub_common],
        help="Remove a blocking dependency",
        description="Remove a blocking dependency: source blocks target.",
    )
    p_unblock.add_argument("source_ticket_key", help="Blocking ticket key")
    p_unblock.add_argument("target_ticket_key", help="Blocked ticket key")
    p_unblock.set_defaults(func=_cmd_unblock)

    p_blockers = subparsers.add_parser(
        "blockers",
        parents=[sub_common],
        help="List tickets blocking a ticket",
        description="List direct blocker tickets and unresolved blocker count.",
    )
    p_blockers.add_argument("ticket_key", help="Ticket key (e.g. T-2)")
    p_blockers.set_defaults(func=_cmd_blockers)

    p_blocked = subparsers.add_parser(
        "blocked",
        parents=[sub_common],
        help="List tickets blocked by a ticket",
        description="List direct downstream tickets blocked by ticket_key.",
    )
    p_blocked.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_blocked.set_defaults(func=_cmd_blocked)

    p_tree = subparsers.add_parser(
        "tree",
        parents=[sub_common],
        help="Display dependency graph as a tree",
        description="Traverse downstream (blocked) or upstream (blockers) dependencies.",
    )
    p_tree.add_argument("ticket_key", help="Root ticket key")
    p_tree.add_argument(
        "--direction",
        default=DEFAULT_TREE_DIRECTION,
        help="Traversal direction (blocked|blockers)",
    )
    p_tree.set_defaults(func=_cmd_tree)

    p_history = subparsers.add_parser(
        "history",
        parents=[sub_common],
        help="Show audit event history for a ticket",
        description="List ordered append-only events recorded for ticket_key.",
    )
    p_history.add_argument("ticket_key", help="Ticket key (e.g. T-1)")
    p_history.set_defaults(func=_cmd_history)

    p_export = subparsers.add_parser(
        "export",
        parents=[sub_common],
        help="Export database snapshot as JSON",
        description="Export tickets, comments, events, and dependencies to JSON.",
    )
    p_export.add_argument(
        "--output",
        default=None,
        help="Write export JSON to file path instead of stdout",
    )
    p_export.set_defaults(func=_cmd_export)

    p_import = subparsers.add_parser(
        "import",
        parents=[sub_common],
        help="Import database snapshot from JSON file",
        description="Atomically import tickets, comments, events, and dependencies.",
    )
    p_import.add_argument("file", help="Path to JSON export file")
    p_import.set_defaults(func=_cmd_import)

    p_label = subparsers.add_parser(
        "label",
        parents=[sub_common],
        help="Manage ticket labels",
        description="Add, remove, or list labels.",
    )
    label_sub = p_label.add_subparsers(
        dest="label_action",
        required=True,
        metavar="<action>",
        parser_class=_TicketArgumentParser,
    )
    p_label_add = label_sub.add_parser("add", parents=[sub_common], help="Add label to ticket")
    p_label_add.add_argument("ticket_key", help="Ticket key")
    p_label_add.add_argument("name", help="Label name")
    p_label_rem = label_sub.add_parser("remove", parents=[sub_common], help="Remove label from ticket")
    p_label_rem.add_argument("ticket_key", help="Ticket key")
    p_label_rem.add_argument("name", help="Label name")
    p_label_list = label_sub.add_parser("list", parents=[sub_common], help="List labels")
    p_label_list.add_argument("ticket_key", nargs="?", default=None, help="Optional ticket key")
    p_label.set_defaults(func=_cmd_label)

    p_artifact = subparsers.add_parser(
        "artifact",
        parents=[sub_common],
        help="Manage ticket artifacts",
        description="Attach, list, or remove artifact references on tickets.",
    )
    art_sub = p_artifact.add_subparsers(
        dest="artifact_action",
        required=True,
        metavar="<action>",
        parser_class=_TicketArgumentParser,
    )
    p_art_add = art_sub.add_parser("add", parents=[sub_common], help="Attach artifact to ticket")
    p_art_add.add_argument("ticket_key", help="Ticket key")
    p_art_add.add_argument("path", help="Artifact path or URI")
    p_art_add.add_argument("--kind", default=None, help="Optional artifact kind (e.g. patch, log)")
    p_art_add.add_argument("--description", "--desc", dest="description", default=None, help="Optional description")
    p_art_list = art_sub.add_parser("list", parents=[sub_common], help="List artifacts for ticket")
    p_art_list.add_argument("ticket_key", help="Ticket key")
    p_art_rem = art_sub.add_parser("remove", parents=[sub_common], help="Remove artifact from ticket")
    p_art_rem.add_argument("ticket_key", help="Ticket key")
    p_art_rem.add_argument("artifact_id", type=int, help="Artifact ID")
    p_artifact.set_defaults(func=_cmd_artifact)

    return parser


def _wants_json(argv: Sequence[str]) -> bool:
    return "--json" in argv


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint returning process exit code."""
    raw_argv: List[str] = list(sys.argv[1:] if argv is None else argv)
    json_mode = _wants_json(raw_argv)
    parser = build_parser()

    try:
        args = parser.parse_args(raw_argv)
        json_mode = bool(getattr(args, "json", json_mode))
        handler = getattr(args, "func", None)
        if handler is None:
            raise ValidationError(
                "Missing command.",
                hint="Run: ticket --help or ticket manifest --json",
                retryable=False,
            )
        return int(handler(args))
    except TicketError as exc:
        if json_mode:
            emit_json(error_response(exc))
        else:
            sys.stderr.write(format_error_text(exc) + "\n")
        return int(exc.exit_code)
    except Exception as exc:
        wrapped = TicketError(
            f"Unexpected error: {exc}",
            code="internal_error",
            exit_code=EXIT_GENERAL_ERROR,
        )
        if json_mode:
            emit_json(error_response(wrapped))
        else:
            sys.stderr.write(format_error_text(wrapped) + "\n")
        return EXIT_GENERAL_ERROR
