"""Core product constants, enums, event types, and exit codes."""

TOOL_NAME = "ticket"
VERSION = "0.1.0"
MANIFEST_VERSION = 1
SCHEMA_VERSION = 2
DESCRIPTION = "Opinionated dependency-aware CLI ticket system for agents"

DEFAULT_DB_DIR = ".tickets"
DEFAULT_DB_FILENAME = "tickets.db"
DEFAULT_DB_PATH = ".tickets/tickets.db"
DB_ENV_VAR = "TICKET_DB"
BUSY_TIMEOUT_MS = 5000

DEFAULT_STATUS = "open"
DEFAULT_PRIORITY = "normal"
DEFAULT_TYPE = "task"
DEFAULT_REOPEN_STATUS = "open"
DEFAULT_TREE_DIRECTION = "blocked"

STATUSES = ("open", "ready", "doing", "blocked", "review", "done", "cancelled")
PRIORITIES = ("urgent", "high", "normal", "low")
TICKET_TYPES = ("task", "bug", "request", "incident", "chore")
RESOLVED_STATUSES = ("done", "cancelled")
REOPEN_STATUSES = ("open", "ready")
LINK_TYPES = ("blocks",)
TREE_DIRECTIONS = ("blocked", "blockers")

PRIORITY_ORDER_SQL = """
CASE t.priority
  WHEN 'urgent' THEN 1
  WHEN 'high' THEN 2
  WHEN 'normal' THEN 3
  WHEN 'low' THEN 4
  ELSE 5
END
"""

# Event types
EVENT_TICKET_CREATED = "ticket.created"
EVENT_TICKET_UPDATED = "ticket.updated"
EVENT_TICKET_STATUS_CHANGED = "ticket.status_changed"
EVENT_TICKET_PRIORITY_CHANGED = "ticket.priority_changed"
EVENT_TICKET_TYPE_CHANGED = "ticket.type_changed"
EVENT_TICKET_ASSIGNED = "ticket.assigned"
EVENT_TICKET_CLAIMED = "ticket.claimed"
EVENT_TICKET_RELEASED = "ticket.released"
EVENT_TICKET_CLOSED = "ticket.closed"
EVENT_TICKET_REOPENED = "ticket.reopened"
EVENT_COMMENT_ADDED = "comment.added"
EVENT_DEPENDENCY_ADDED = "dependency.added"
EVENT_DEPENDENCY_REMOVED = "dependency.removed"
EVENT_LABEL_ADDED = "label.added"
EVENT_LABEL_REMOVED = "label.removed"
EVENT_ARTIFACT_ADDED = "artifact.added"
EVENT_ARTIFACT_REMOVED = "artifact.removed"
EVENT_TICKET_HEARTBEAT = "ticket.heartbeat"

DEFAULT_LEASE_DURATION = "30m"

# Exit codes
EXIT_SUCCESS = 0
EXIT_GENERAL_ERROR = 1
EXIT_VALIDATION_ERROR = 2
EXIT_NOT_FOUND = 3
EXIT_CONFLICT = 4
EXIT_DATABASE_ERROR = 5
EXIT_BLOCKED = 6
EXIT_INVALID_ACTOR = 7

EXIT_CODE_NAMES = {
    EXIT_SUCCESS: "success",
    EXIT_GENERAL_ERROR: "general_error",
    EXIT_VALIDATION_ERROR: "validation_error",
    EXIT_NOT_FOUND: "not_found",
    EXIT_CONFLICT: "conflict",
    EXIT_DATABASE_ERROR: "database_error",
    EXIT_BLOCKED: "blocked",
    EXIT_INVALID_ACTOR: "invalid_actor",
}
