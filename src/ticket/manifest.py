"""Machine-readable command manifest for agent discovery."""

from typing import Any, Dict, List

from .constants import (
    DEFAULT_DB_PATH,
    DEFAULT_PRIORITY,
    DEFAULT_REOPEN_STATUS,
    DEFAULT_STATUS,
    DEFAULT_TREE_DIRECTION,
    DEFAULT_TYPE,
    DESCRIPTION,
    LINK_TYPES,
    MANIFEST_VERSION,
    PRIORITIES,
    REOPEN_STATUSES,
    RESOLVED_STATUSES,
    SCHEMA_VERSION,
    STATUSES,
    TICKET_TYPES,
    TOOL_NAME,
    TREE_DIRECTIONS,
    VERSION,
)


def _opt_json() -> Dict[str, Any]:
    return {
        "name": "--json",
        "aliases": [],
        "type": "boolean",
        "required": False,
        "default": False,
        "description": "Emit JSON output",
    }


def _opt_db() -> Dict[str, Any]:
    return {
        "name": "--db",
        "aliases": [],
        "type": "path",
        "required": False,
        "default": DEFAULT_DB_PATH,
        "description": "Path to SQLite database",
    }


def _opt_actor() -> Dict[str, Any]:
    return {
        "name": "--actor",
        "aliases": [],
        "type": "string",
        "required": False,
        "default": None,
        "description": "Actor performing the command",
    }


COMMAND_SPECS: List[Dict[str, Any]] = [
    {
        "name": "init",
        "summary": "Initialize a ticket database",
        "usage": "ticket init [options]",
        "category": "system",
        "requires_database": False,
        "supports_json": True,
        "arguments": [],
        "options": [
            _opt_db(),
            {
                "name": "--wal",
                "aliases": [],
                "type": "boolean",
                "required": False,
                "default": False,
                "description": "Enable SQLite WAL journal mode",
            },
            _opt_json(),
        ],
        "examples": [
            "ticket init",
            "ticket init --db .tickets/tickets.db --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "database"],
            "description": "Returns database initialization status",
        },
        "errors": [
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database initialization failed",
            }
        ],
        "exit_codes": [0, 5],
    },
    {
        "name": "version",
        "summary": "Show tool version and database status",
        "usage": "ticket version [options]",
        "category": "system",
        "requires_database": False,
        "supports_json": True,
        "arguments": [],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket version", "ticket version --json"],
        "success_response": {
            "top_level_fields": ["ok", "tool", "version", "schema_version", "database"],
            "description": "Returns tool metadata and database initialization state",
        },
        "errors": [],
        "exit_codes": [0],
    },
    {
        "name": "manifest",
        "summary": "Expose machine-readable command manifest",
        "usage": "ticket manifest [--json]",
        "category": "discovery",
        "requires_database": False,
        "supports_json": True,
        "arguments": [],
        "options": [_opt_json()],
        "examples": ["ticket manifest --json"],
        "success_response": {
            "top_level_fields": [
                "ok",
                "tool",
                "version",
                "manifest_version",
                "schema_version",
                "commands",
                "enums",
                "exit_codes",
                "json_contract",
                "agent_protocol",
                "capabilities",
            ],
            "description": "Returns full CLI contract for agents",
        },
        "errors": [],
        "exit_codes": [0],
    },
    {
        "name": "create",
        "summary": "Create a ticket",
        "usage": "ticket create <title> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "title",
                "type": "string",
                "required": True,
                "description": "Ticket title",
            }
        ],
        "options": [
            {
                "name": "--description",
                "aliases": ["--desc"],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Ticket description",
            },
            {
                "name": "--desc-file",
                "aliases": [],
                "type": "path",
                "required": False,
                "default": None,
                "description": "Read ticket description from UTF-8 file",
            },
            {
                "name": "--desc-stdin",
                "aliases": [],
                "type": "boolean",
                "required": False,
                "default": False,
                "description": "Read ticket description from stdin",
            },
            {
                "name": "--status",
                "aliases": [],
                "type": "enum",
                "values": list(STATUSES),
                "required": False,
                "default": DEFAULT_STATUS,
                "description": "Initial ticket status",
            },
            {
                "name": "--priority",
                "aliases": [],
                "type": "enum",
                "values": list(PRIORITIES),
                "required": False,
                "default": DEFAULT_PRIORITY,
                "description": "Ticket priority",
            },
            {
                "name": "--type",
                "aliases": [],
                "type": "enum",
                "values": list(TICKET_TYPES),
                "required": False,
                "default": DEFAULT_TYPE,
                "description": "Ticket type",
            },
            {
                "name": "--assignee",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Initial assignee",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            'ticket create "Fix login bug"',
            'ticket create "Fix login bug" --type bug --priority high --status ready',
            'ticket create "Add docs" --assignee docs-agent --json',
        ],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns created ticket object",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Title is missing or invalid field value provided",
            },
            {
                "code": "invalid_status",
                "exit_code": 2,
                "description": "Status value is not supported",
            },
            {
                "code": "invalid_priority",
                "exit_code": 2,
                "description": "Priority value is not supported",
            },
            {
                "code": "invalid_type",
                "exit_code": 2,
                "description": "Type value is not supported",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 5],
    },
    {
        "name": "list",
        "summary": "List tickets with optional filters",
        "usage": "ticket list [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [
            {
                "name": "--status",
                "aliases": [],
                "type": "enum",
                "values": list(STATUSES),
                "required": False,
                "default": None,
                "description": "Filter by status",
            },
            {
                "name": "--priority",
                "aliases": [],
                "type": "enum",
                "values": list(PRIORITIES),
                "required": False,
                "default": None,
                "description": "Filter by priority",
            },
            {
                "name": "--type",
                "aliases": [],
                "type": "enum",
                "values": list(TICKET_TYPES),
                "required": False,
                "default": None,
                "description": "Filter by ticket type",
            },
            {
                "name": "--assignee",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Filter by assignee",
            },
            {
                "name": "--blocked",
                "aliases": [],
                "type": "enum",
                "values": ["true", "false"],
                "required": False,
                "default": None,
                "description": "Filter by computed blocked state",
            },
            {
                "name": "--label",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Filter by attached label name",
            },
            {
                "name": "--limit",
                "aliases": [],
                "type": "integer",
                "required": False,
                "default": None,
                "description": "Maximum number of tickets to return",
            },
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket list",
            "ticket list --status ready --blocked false --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "tickets"],
            "description": "Returns matching tickets sorted by priority and creation time",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Invalid filter value",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 5],
    },
    {
        "name": "show",
        "summary": "Show full ticket details",
        "usage": "ticket show <ticket_key> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket show T-1", "ticket show T-1 --json"],
        "success_response": {
            "top_level_fields": ["ok", "ticket", "comments", "blockers", "blocked", "events"],
            "description": "Returns full ticket details and related records",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 5],
    },
    {
        "name": "update",
        "summary": "Update ticket fields",
        "usage": "ticket update <ticket_key> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [
            {
                "name": "--title",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Updated title",
            },
            {
                "name": "--description",
                "aliases": ["--desc"],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Updated description",
            },
            {
                "name": "--desc-file",
                "aliases": [],
                "type": "path",
                "required": False,
                "default": None,
                "description": "Read updated description from UTF-8 file",
            },
            {
                "name": "--desc-stdin",
                "aliases": [],
                "type": "boolean",
                "required": False,
                "default": False,
                "description": "Read updated description from stdin",
            },
            {
                "name": "--status",
                "aliases": [],
                "type": "enum",
                "values": list(STATUSES),
                "required": False,
                "default": None,
                "description": "Updated status",
            },
            {
                "name": "--priority",
                "aliases": [],
                "type": "enum",
                "values": list(PRIORITIES),
                "required": False,
                "default": None,
                "description": "Updated priority",
            },
            {
                "name": "--type",
                "aliases": [],
                "type": "enum",
                "values": list(TICKET_TYPES),
                "required": False,
                "default": None,
                "description": "Updated type",
            },
            {
                "name": "--assignee",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Assign ticket to agent or user",
            },
            {
                "name": "--clear-assignee",
                "aliases": [],
                "type": "boolean",
                "required": False,
                "default": False,
                "description": "Clear ticket assignee",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket update T-1 --status ready",
            "ticket update T-1 --priority urgent --assignee agent-a --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "ticket", "changes"],
            "description": "Returns updated ticket and changed fields",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "No fields provided or invalid field value",
            },
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "comment",
        "summary": "Add an append-only comment to a ticket",
        "usage": "ticket comment <ticket_key> <body> [options]",
        "category": "comments",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            },
            {
                "name": "body",
                "type": "string",
                "required": True,
                "description": "Comment body text",
            },
        ],
        "options": [
            {
                "name": "--author",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Comment author",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            'ticket comment T-1 "Investigated root cause."',
            'ticket comment T-1 "Implemented fix." --author agent-a --json',
        ],
        "success_response": {
            "top_level_fields": ["ok", "comment"],
            "description": "Returns created comment object",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Comment body is empty",
            },
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "close",
        "summary": "Close a ticket as done",
        "usage": "ticket close <ticket_key> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [
            {
                "name": "--resolution",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Resolution summary",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            'ticket close T-1 --resolution "Fixed and tested."',
            'ticket close T-1 --resolution "Done." --actor agent-a --json',
        ],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns closed ticket object",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 5],
    },
    {
        "name": "reopen",
        "summary": "Reopen a closed or cancelled ticket",
        "usage": "ticket reopen <ticket_key> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [
            {
                "name": "--status",
                "aliases": [],
                "type": "enum",
                "values": list(REOPEN_STATUSES),
                "required": False,
                "default": DEFAULT_REOPEN_STATUS,
                "description": "Target status when reopening",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": ["ticket reopen T-1", "ticket reopen T-1 --status ready --json"],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns reopened ticket object",
        },
        "errors": [
            {
                "code": "invalid_status",
                "exit_code": 2,
                "description": "Invalid reopen status",
            },
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "conflict",
                "exit_code": 4,
                "description": "Ticket is not closed or cancelled",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 3, 4, 5],
    },
    {
        "name": "next",
        "summary": "Return next actionable ticket for an agent",
        "usage": "ticket next --agent <agent_id> [options]",
        "category": "agents",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [
            {
                "name": "--agent",
                "aliases": [],
                "type": "string",
                "required": True,
                "default": None,
                "description": "Agent requesting work",
            },
            {
                "name": "--explain",
                "aliases": [],
                "type": "boolean",
                "required": False,
                "default": False,
                "description": "Explain why no ticket is available",
            },
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket next --agent agent-a",
            "ticket next --agent agent-a --explain --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns next actionable ticket or null (plus message when none)",
        },
        "errors": [
            {
                "code": "invalid_actor",
                "exit_code": 7,
                "description": "Agent is missing or invalid",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 5, 7],
    },
    {
        "name": "claim",
        "summary": "Claim an unblocked ticket for an agent",
        "usage": "ticket claim <ticket_key> --agent <agent_id> [options]",
        "category": "agents",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [
            {
                "name": "--agent",
                "aliases": [],
                "type": "string",
                "required": True,
                "default": None,
                "description": "Agent claiming the ticket",
            },
            {
                "name": "--lease",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Optional lease duration (e.g. 30s, 15m, 2h, 1d)",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket claim T-1 --agent agent-a",
            "ticket claim T-1 --agent agent-a --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns claimed ticket object",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "already_claimed",
                "exit_code": 4,
                "description": "Ticket is already claimed by another agent",
            },
            {
                "code": "conflict",
                "exit_code": 4,
                "description": "Ticket is done or cancelled",
            },
            {
                "code": "ticket_blocked",
                "exit_code": 6,
                "description": "Ticket has unresolved blockers",
            },
            {
                "code": "invalid_actor",
                "exit_code": 7,
                "description": "Agent is missing or invalid",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 4, 5, 6, 7],
    },
    {
        "name": "release",
        "summary": "Release a claimed ticket",
        "usage": "ticket release <ticket_key> [options]",
        "category": "agents",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [
            {
                "name": "--agent",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Verify ticket belongs to this agent before releasing",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket release T-1",
            "ticket release T-1 --agent agent-a --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns released ticket object",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "conflict",
                "exit_code": 4,
                "description": "Agent mismatch",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 4, 5],
    },
    {
        "name": "block",
        "summary": "Mark one ticket as blocking another",
        "usage": "ticket block <source_ticket_key> <target_ticket_key> [options]",
        "category": "dependencies",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "source_ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket that blocks the target",
            },
            {
                "name": "target_ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket that is blocked",
            },
        ],
        "options": [
            {
                "name": "--note",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": None,
                "description": "Optional dependency note",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket block T-1 T-2",
            'ticket block T-1 T-2 --note "API before CLI" --json',
        ],
        "success_response": {
            "top_level_fields": ["ok", "dependency"],
            "description": "Returns created dependency object",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Source and target are the same ticket",
            },
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Source or target ticket not found",
            },
            {
                "code": "duplicate_dependency",
                "exit_code": 4,
                "description": "Dependency already exists",
            },
            {
                "code": "cycle_detected",
                "exit_code": 4,
                "description": "Dependency would create a cycle",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 3, 4, 5],
    },
    {
        "name": "unblock",
        "summary": "Remove a blocking dependency between tickets",
        "usage": "ticket unblock <source_ticket_key> <target_ticket_key> [options]",
        "category": "dependencies",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "source_ticket_key",
                "type": "string",
                "required": True,
                "description": "Blocking ticket key",
            },
            {
                "name": "target_ticket_key",
                "type": "string",
                "required": True,
                "description": "Blocked ticket key",
            },
        ],
        "options": [_opt_actor(), _opt_db(), _opt_json()],
        "examples": ["ticket unblock T-1 T-2", "ticket unblock T-1 T-2 --json"],
        "success_response": {
            "top_level_fields": ["ok", "dependency"],
            "description": "Returns removed dependency descriptor",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket or dependency not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 5],
    },
    {
        "name": "blockers",
        "summary": "List direct tickets blocking a given ticket",
        "usage": "ticket blockers <ticket_key> [options]",
        "category": "dependencies",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-2)",
            }
        ],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket blockers T-2", "ticket blockers T-2 --json"],
        "success_response": {
            "top_level_fields": [
                "ok",
                "ticket",
                "blockers",
                "blocked",
                "unresolved_blocker_count",
            ],
            "description": "Returns direct blockers and unresolved count",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 5],
    },
    {
        "name": "blocked",
        "summary": "List direct downstream tickets blocked by a given ticket",
        "usage": "ticket blocked <ticket_key> [options]",
        "category": "dependencies",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket blocked T-1", "ticket blocked T-1 --json"],
        "success_response": {
            "top_level_fields": ["ok", "ticket", "blocked"],
            "description": "Returns direct downstream blocked tickets",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 5],
    },
    {
        "name": "tree",
        "summary": "Display dependency graph projection as a tree",
        "usage": "ticket tree <ticket_key> [options]",
        "category": "dependencies",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Root ticket key",
            }
        ],
        "options": [
            {
                "name": "--direction",
                "aliases": [],
                "type": "enum",
                "values": list(TREE_DIRECTIONS),
                "required": False,
                "default": DEFAULT_TREE_DIRECTION,
                "description": "Traversal direction: blocked (downstream) or blockers (upstream)",
            },
            {
                "name": "--format",
                "aliases": [],
                "type": "enum",
                "values": ["text", "dot", "mermaid"],
                "required": False,
                "default": "text",
                "description": "Text-mode graph format (text, dot, mermaid)",
            },
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket tree T-1",
            "ticket tree T-4 --direction blockers --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "root", "direction", "nodes"],
            "description": "Returns dependency tree rooted at ticket_key",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Invalid direction value",
            },
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "history",
        "summary": "Show append-only audit event history for a ticket",
        "usage": "ticket history <ticket_key> [options]",
        "category": "history",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket history T-1", "ticket history T-1 --json"],
        "success_response": {
            "top_level_fields": ["ok", "ticket", "events"],
            "description": "Returns ordered audit events for ticket",
        },
        "errors": [
            {
                "code": "not_found",
                "exit_code": 3,
                "description": "Ticket not found",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 3, 5],
    },
    {
        "name": "export",
        "summary": "Export database snapshot as JSON",
        "usage": "ticket export [options]",
        "category": "system",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [
            {
                "name": "--output",
                "aliases": [],
                "type": "path",
                "required": False,
                "default": None,
                "description": "Output file path (defaults to stdout)",
            },
            {
                "name": "--format",
                "aliases": [],
                "type": "enum",
                "values": ["json", "markdown"],
                "required": False,
                "default": "json",
                "description": "Export format (json or markdown)",
            },
            _opt_db(),
            _opt_json(),
        ],
        "examples": [
            "ticket export --json",
            "ticket export --output backup.json --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "format_version", "schema_version", "tickets"],
            "description": "Returns exported JSON snapshot or file summary when --output is set",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Output file could not be written",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 5],
    },
    {
        "name": "import",
        "summary": "Import database snapshot from JSON file",
        "usage": "ticket import <file> [options]",
        "category": "system",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "file",
                "type": "path",
                "required": True,
                "description": "Path to JSON export file",
            }
        ],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket import backup.json --json"],
        "success_response": {
            "top_level_fields": ["ok", "imported"],
            "description": "Returns counts of imported tickets, comments, events, and dependencies",
        },
        "errors": [
            {
                "code": "validation_error",
                "exit_code": 2,
                "description": "Invalid file, JSON, schema, or reference",
            },
            {
                "code": "conflict",
                "exit_code": 4,
                "description": "Ticket key conflict or dependency cycle/duplicate",
            },
            {
                "code": "database_error",
                "exit_code": 5,
                "description": "Database operation failed",
            },
        ],
        "exit_codes": [0, 2, 4, 5],
    },
    {
        "name": "heartbeat",
        "summary": "Extend an active claim lease for an agent",
        "usage": "ticket heartbeat <ticket_key> --agent <agent_id> [options]",
        "category": "agents",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {
                "name": "ticket_key",
                "type": "string",
                "required": True,
                "description": "Ticket key (e.g. T-1)",
            }
        ],
        "options": [
            {
                "name": "--agent",
                "aliases": [],
                "type": "string",
                "required": True,
                "default": None,
                "description": "Agent owning the claim",
            },
            {
                "name": "--lease",
                "aliases": [],
                "type": "string",
                "required": False,
                "default": "30m",
                "description": "Lease extension duration (e.g. 30s, 15m, 2h, 1d)",
            },
            _opt_actor(),
            _opt_db(),
            _opt_json(),
        ],
        "examples": ["ticket heartbeat T-1 --agent agent-a --lease 30m --json"],
        "success_response": {
            "top_level_fields": ["ok", "ticket"],
            "description": "Returns ticket with updated lease_until timestamp",
        },
        "errors": [
            {"code": "validation_error", "exit_code": 2, "description": "Invalid lease duration"},
            {"code": "not_found", "exit_code": 3, "description": "Ticket not found"},
            {"code": "conflict", "exit_code": 4, "description": "Ticket not claimed by agent"},
            {"code": "invalid_actor", "exit_code": 7, "description": "Missing agent"},
        ],
        "exit_codes": [0, 2, 3, 4, 5, 7],
    },
    {
        "name": "label",
        "summary": "Add, remove, or list ticket labels",
        "usage": "ticket label <add|remove|list> [args] [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [_opt_actor(), _opt_db(), _opt_json()],
        "examples": [
            "ticket label add T-1 backend --json",
            "ticket label list T-1 --json",
        ],
        "success_response": {
            "top_level_fields": ["ok", "labels"],
            "description": "Returns label update or list",
        },
        "errors": [
            {"code": "not_found", "exit_code": 3, "description": "Ticket or label not found"},
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "artifact",
        "summary": "Attach, list, or remove ticket artifacts",
        "usage": "ticket artifact <add|list|remove> [args] [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [_opt_actor(), _opt_db(), _opt_json()],
        "examples": [
            "ticket artifact add T-1 ./patch.diff --kind patch --json",
            "ticket artifact list T-1 --json",
        ],
        "success_response": {
            "top_level_fields": ["ok"],
            "description": "Returns created artifact, artifact list, or removal status",
        },
        "errors": [
            {"code": "not_found", "exit_code": 3, "description": "Ticket or artifact not found"},
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "search",
        "summary": "Search tickets and comments",
        "usage": "ticket search <query> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {"name": "query", "type": "string", "required": True, "description": "Search text"}
        ],
        "options": [
            {
                "name": "--limit",
                "aliases": [],
                "type": "integer",
                "required": False,
                "default": None,
                "description": "Maximum results",
            },
            _opt_db(),
            _opt_json(),
        ],
        "examples": ['ticket search "login" --json'],
        "success_response": {
            "top_level_fields": ["ok", "query", "tickets"],
            "description": "Returns matching tickets",
        },
        "errors": [
            {"code": "validation_error", "exit_code": 2, "description": "Empty query or invalid limit"},
        ],
        "exit_codes": [0, 2, 5],
    },
    {
        "name": "report",
        "summary": "Show aggregate ticket counts report",
        "usage": "ticket report [options]",
        "category": "system",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [_opt_db(), _opt_json()],
        "examples": ["ticket report --json"],
        "success_response": {
            "top_level_fields": ["ok", "report"],
            "description": "Returns counts by status, priority, type, label, blocked, and claims",
        },
        "errors": [],
        "exit_codes": [0, 5],
    },
    {
        "name": "meta",
        "summary": "Set, get, or list project metadata",
        "usage": "ticket meta <set|get|list> [args] [options]",
        "category": "system",
        "requires_database": True,
        "supports_json": True,
        "arguments": [],
        "options": [_opt_db(), _opt_json()],
        "examples": ['ticket meta set owner "platform" --json', "ticket meta list --json"],
        "success_response": {
            "top_level_fields": ["ok"],
            "description": "Returns metadata value or map",
        },
        "errors": [
            {"code": "not_found", "exit_code": 3, "description": "Metadata key not found"},
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "git-link",
        "summary": "Attach current Git branch and commit to a ticket",
        "usage": "ticket git-link <ticket_key> [options]",
        "category": "tickets",
        "requires_database": True,
        "supports_json": True,
        "arguments": [
            {"name": "ticket_key", "type": "string", "required": True, "description": "Ticket key"}
        ],
        "options": [_opt_actor(), _opt_db(), _opt_json()],
        "examples": ["ticket git-link T-1 --json"],
        "success_response": {
            "top_level_fields": ["ok", "ticket", "git", "artifact"],
            "description": "Returns linked branch, commit, and artifact record",
        },
        "errors": [
            {"code": "validation_error", "exit_code": 2, "description": "Not in a Git repository"},
            {"code": "not_found", "exit_code": 3, "description": "Ticket not found"},
        ],
        "exit_codes": [0, 2, 3, 5],
    },
    {
        "name": "completion",
        "summary": "Generate shell completion script",
        "usage": "ticket completion <bash|zsh|fish> [options]",
        "category": "system",
        "requires_database": False,
        "supports_json": True,
        "arguments": [
            {"name": "shell", "type": "string", "required": True, "description": "bash, zsh, or fish"}
        ],
        "options": [_opt_json()],
        "examples": ["ticket completion bash", "ticket completion zsh", "ticket completion fish"],
        "success_response": {
            "top_level_fields": ["ok", "shell", "script"],
            "description": "Outputs shell completion script text or JSON envelope",
        },
        "errors": [
            {"code": "validation_error", "exit_code": 2, "description": "Unsupported shell"},
        ],
        "exit_codes": [0, 2],
    },
]

EXIT_CODE_SPECS: Dict[str, Dict[str, str]] = {
    "0": {
        "name": "success",
        "description": "Command completed successfully",
    },
    "1": {
        "name": "general_error",
        "description": "Unexpected or uncategorized error",
    },
    "2": {
        "name": "validation_error",
        "description": "Invalid command input or invalid field value",
    },
    "3": {
        "name": "not_found",
        "description": "Requested ticket, dependency, or resource was not found",
    },
    "4": {
        "name": "conflict",
        "description": "Operation conflicts with current state",
    },
    "5": {
        "name": "database_error",
        "description": "Database initialization, schema, or SQLite error",
    },
    "6": {
        "name": "blocked",
        "description": "Operation cannot proceed because ticket has unresolved blockers",
    },
    "7": {
        "name": "invalid_actor",
        "description": "Missing or invalid actor/agent",
    },
}

JSON_CONTRACT: Dict[str, Any] = {
    "success_envelope": {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "boolean", "const": True}},
        "additional_command_fields": True,
    },
    "error_envelope": {
        "type": "object",
        "required": ["ok", "error"],
        "properties": {
            "ok": {"type": "boolean", "const": False},
            "error": {
                "type": "object",
                "required": ["code", "message"],
                "properties": {
                    "code": {"type": "string"},
                    "message": {"type": "string"},
                    "hint": {"type": "string"},
                    "allowed_values": {"type": "array"},
                    "retryable": {"type": "boolean"},
                    "details": {"type": "object"},
                },
            },
        },
    },
}

AGENT_PROTOCOL: Dict[str, Any] = {
    "recommended_flow": [
        {
            "step": 1,
            "command": "ticket version --json",
            "purpose": "Check tool and database status",
        },
        {
            "step": 2,
            "command": "ticket manifest --json",
            "purpose": "Discover commands and supported values",
        },
        {
            "step": 3,
            "command": "ticket next --agent <agent_id> --json",
            "purpose": "Find next actionable ticket",
        },
        {
            "step": 4,
            "command": "ticket claim <ticket_key> --agent <agent_id> --json",
            "purpose": "Claim ticket before working",
        },
        {
            "step": 5,
            "command": "ticket show <ticket_key> --json",
            "purpose": "Inspect ticket detail, comments, blockers, and history",
        },
        {
            "step": 6,
            "command": "ticket comment <ticket_key> <body> --author <agent_id> --json",
            "purpose": "Record progress",
        },
        {
            "step": 7,
            "command": "ticket close <ticket_key> --resolution <summary> --actor <agent_id> --json",
            "purpose": "Close completed ticket",
        },
    ],
    "rules": [
        "Agents should use --json for all commands.",
        "Agents should call ticket manifest --json before relying on command behavior.",
        "Agents should call ticket next rather than manually choosing from ticket list.",
        "Agents should claim a ticket before working on it.",
        "Agents should not work tickets with unresolved blockers.",
        "Agents should add a comment when meaningful progress occurs.",
        "Agents should provide a resolution when closing tickets.",
    ],
    "retry_guidance": {
        "validation_error": "Do not retry without changing input.",
        "not_found": "Do not retry unless the ticket key may have been created later.",
        "conflict": "Refresh ticket state before retrying.",
        "database_error": "Retry only if the database issue may be transient.",
        "blocked": "Do not retry until blockers are resolved.",
        "invalid_actor": "Retry with a valid agent or actor.",
    },
}

CAPABILITIES: Dict[str, bool] = {
    "local_first": True,
    "sqlite": True,
    "no_third_party_dependencies": True,
    "json_output": True,
    "structured_errors": True,
    "stable_exit_codes": True,
    "command_manifest": True,
    "tickets": True,
    "comments": True,
    "events": True,
    "dependencies": True,
    "cycle_detection": True,
    "dependency_aware_next": True,
    "claiming": True,
    "leases": True,
    "artifacts": True,
    "labels": True,
    "mcp_core": False,
    "mcp_adapter_available": True,
    "http_api": True,
    "web_ui": False,
}


def get_manifest() -> Dict[str, Any]:
    """Build and return the full machine-readable CLI manifest."""
    return {
        "ok": True,
        "tool": TOOL_NAME,
        "version": VERSION,
        "manifest_version": MANIFEST_VERSION,
        "schema_version": SCHEMA_VERSION,
        "description": DESCRIPTION,
        "default_output": "text",
        "supported_output_formats": ["text", "json"],
        "commands": COMMAND_SPECS,
        "enums": {
            "statuses": list(STATUSES),
            "priorities": list(PRIORITIES),
            "priority_order": list(PRIORITIES),
            "types": list(TICKET_TYPES),
            "resolved_statuses": list(RESOLVED_STATUSES),
            "link_types": list(LINK_TYPES),
            "tree_directions": list(TREE_DIRECTIONS),
            "reopen_statuses": list(REOPEN_STATUSES),
        },
        "exit_codes": EXIT_CODE_SPECS,
        "json_contract": JSON_CONTRACT,
        "agent_protocol": AGENT_PROTOCOL,
        "capabilities": CAPABILITIES,
    }
