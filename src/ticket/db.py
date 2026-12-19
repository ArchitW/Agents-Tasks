"""Database path resolution, SQLite connection factory, and schema migrations."""

import os
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Union

from .config import load_config
from .constants import (
    BUSY_TIMEOUT_MS,
    DB_ENV_VAR,
    DEFAULT_DB_PATH,
    SCHEMA_VERSION,
    TOOL_NAME,
)
from .errors import DatabaseError, DatabaseNotInitializedError
from .utils import utc_now

PathLike = Union[str, os.PathLike]

SCHEMA_V1_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS schema_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        description TEXT,
        status TEXT NOT NULL,
        priority TEXT NOT NULL,
        type TEXT NOT NULL,
        assignee TEXT,
        resolution TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        closed_at TEXT,

        CHECK (length(trim(title)) > 0),
        CHECK (status IN ('open', 'ready', 'doing', 'blocked', 'review', 'done', 'cancelled')),
        CHECK (priority IN ('urgent', 'high', 'normal', 'low')),
        CHECK (type IN ('task', 'bug', 'request', 'incident', 'chore'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER NOT NULL,
        author TEXT,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL,

        CHECK (length(trim(body)) > 0),
        FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ticket_id INTEGER,
        actor TEXT,
        event_type TEXT NOT NULL,
        old_value TEXT,
        new_value TEXT,
        metadata_json TEXT,
        created_at TEXT NOT NULL,

        CHECK (length(trim(event_type)) > 0),
        FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ticket_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_ticket_id INTEGER NOT NULL,
        target_ticket_id INTEGER NOT NULL,
        link_type TEXT NOT NULL,
        note TEXT,
        created_at TEXT NOT NULL,
        created_by TEXT,
        metadata_json TEXT,

        CHECK (source_ticket_id != target_ticket_id),
        CHECK (link_type IN ('blocks')),
        UNIQUE (source_ticket_id, target_ticket_id, link_type),
        FOREIGN KEY (source_ticket_id) REFERENCES tickets(id) ON DELETE CASCADE,
        FOREIGN KEY (target_ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_priority ON tickets(priority)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_type ON tickets(type)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_assignee ON tickets(assignee)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_created_at ON tickets(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_updated_at ON tickets(updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_comments_ticket_id ON comments(ticket_id)",
    "CREATE INDEX IF NOT EXISTS idx_comments_created_at ON comments(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_events_ticket_id ON events(ticket_id)",
    "CREATE INDEX IF NOT EXISTS idx_events_event_type ON events(event_type)",
    "CREATE INDEX IF NOT EXISTS idx_events_created_at ON events(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_events_actor ON events(actor)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_links_source ON ticket_links(source_ticket_id)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_links_target ON ticket_links(target_ticket_id)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_links_type ON ticket_links(link_type)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_links_target_type ON ticket_links(target_ticket_id, link_type)",
    "CREATE INDEX IF NOT EXISTS idx_ticket_links_source_type ON ticket_links(source_ticket_id, link_type)",
)


def resolve_db_path(cli_path: Optional[PathLike] = None) -> Path:
    """Resolve SQLite database path: --db > TICKET_DB > config.json > existing default > default."""
    if cli_path is not None and str(cli_path).strip():
        return Path(cli_path)

    env_path = os.environ.get(DB_ENV_VAR)
    if env_path is not None and env_path.strip():
        return Path(env_path)

    cfg = load_config()
    cfg_db = cfg.get("db")
    if isinstance(cfg_db, str) and cfg_db.strip():
        return Path(cfg_db)

    default_path = Path(DEFAULT_DB_PATH)
    if default_path.exists():
        return default_path

    return default_path


def connect(db_path: PathLike) -> sqlite3.Connection:
    """Open a configured SQLite connection with row factory, FKs, and busy timeout."""
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        return conn
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not connect to database: {exc}") from exc


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    """Return True if a table exists in the connected SQLite database."""
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone()
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not inspect database schema: {exc}") from exc
    return row is not None


def get_schema_version(conn: sqlite3.Connection) -> Optional[int]:
    """Return integer schema version from schema_meta, or None if uninitialized."""
    if not table_exists(conn, "schema_meta"):
        return None
    try:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not read schema version: {exc}") from exc
    if row is None:
        return None
    try:
        return int(row["value"])
    except (TypeError, ValueError) as exc:
        raise DatabaseError("Invalid schema version in database.") from exc


def set_schema_version(conn: sqlite3.Connection, version: int) -> None:
    """Store schema version in schema_meta."""
    conn.execute(
        "INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('schema_version', ?)",
        (str(version),),
    )


def migrate_to_1(conn: sqlite3.Connection) -> None:
    """Apply schema migration v1 idempotently inside a transaction."""
    now = utc_now()
    try:
        with conn:
            for statement in SCHEMA_V1_STATEMENTS:
                conn.execute(statement)
            conn.execute(
                "INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', ?)",
                ("1",),
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('tool', ?)",
                (TOOL_NAME,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('created_at', ?)",
                (now,),
            )
    except sqlite3.Error as exc:
        raise DatabaseError(f"Failed to apply schema migration v1: {exc}") from exc


MIGRATIONS: Dict[int, Callable[[sqlite3.Connection], None]] = {}


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row["name"] == column for row in rows)


def migrate_to_2(conn: sqlite3.Connection) -> None:
    """Apply schema migration v2: labels, artifacts, and ticket lease_until."""
    statements = (
        """
        CREATE TABLE IF NOT EXISTS labels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            CHECK (length(trim(name)) > 0)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS ticket_labels (
            ticket_id INTEGER NOT NULL,
            label_id INTEGER NOT NULL,
            PRIMARY KEY (ticket_id, label_id),
            FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE,
            FOREIGN KEY (label_id) REFERENCES labels(id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS artifacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            path TEXT,
            kind TEXT,
            description TEXT,
            created_at TEXT NOT NULL,
            created_by TEXT,
            FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_ticket_labels_label_id ON ticket_labels(label_id)",
        "CREATE INDEX IF NOT EXISTS idx_artifacts_ticket_id ON artifacts(ticket_id)",
    )
    try:
        with conn:
            if not _column_exists(conn, "tickets", "lease_until"):
                conn.execute("ALTER TABLE tickets ADD COLUMN lease_until TEXT")
            for statement in statements:
                conn.execute(statement)
            set_schema_version(conn, 2)
    except sqlite3.Error as exc:
        raise DatabaseError(f"Failed to apply schema migration v2: {exc}") from exc


MIGRATIONS = {
    1: migrate_to_1,
    2: migrate_to_2,
}


def migrate(conn: sqlite3.Connection) -> int:
    """Migrate connected database to SCHEMA_VERSION and return active version."""
    current = get_schema_version(conn)
    if current is None:
        migrate_to_1(conn)
        current = 1

    if current > SCHEMA_VERSION:
        raise DatabaseError(
            f"Unsupported database schema version: {current} (supported: {SCHEMA_VERSION})."
        )

    while current < SCHEMA_VERSION:
        next_version = current + 1
        migration = MIGRATIONS.get(next_version)
        if migration is None:
            raise DatabaseError(f"Missing migration for schema version {next_version}.")
        migration(conn)
        with conn:
            set_schema_version(conn, next_version)
        current = next_version

    return current


def is_database_initialized(db_path: PathLike) -> bool:
    """Return True if db_path exists and has a valid schema_meta version."""
    path = Path(db_path)
    if not path.exists():
        return False
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = connect(path)
        return get_schema_version(conn) is not None
    except DatabaseError:
        return False
    finally:
        if conn is not None:
            conn.close()


def ensure_initialized(conn: sqlite3.Connection) -> int:
    """Ensure the connected database has a supported initialized schema."""
    version = get_schema_version(conn)
    if version is None:
        raise DatabaseNotInitializedError(
            "Ticket database is not initialized.",
            hint="Run: ticket init",
            retryable=False,
        )
    if version > SCHEMA_VERSION:
        raise DatabaseError(
            f"Unsupported database schema version: {version} (supported: {SCHEMA_VERSION})."
        )
    if version < SCHEMA_VERSION:
        raise DatabaseError(
            f"Database schema version {version} is outdated (expected: {SCHEMA_VERSION}).",
            hint="Run: ticket init",
        )
    return version


def init_database(db_path: PathLike, wal: bool = False) -> Dict[str, Any]:
    """Create parent directory, initialize SQLite database, and run migrations."""
    path = Path(db_path)
    existed_before = path.exists()
    already_initialized = False

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DatabaseError(f"Could not create database directory: {exc}") from exc

    conn: Optional[sqlite3.Connection] = None
    journal_mode = "delete"
    try:
        conn = connect(path)
        if existed_before:
            already_initialized = get_schema_version(conn) is not None
        schema_version = migrate(conn)
        if wal:
            row = conn.execute("PRAGMA journal_mode = WAL").fetchone()
            journal_mode = str(row[0]).lower() if row else "wal"
        else:
            row = conn.execute("PRAGMA journal_mode").fetchone()
            journal_mode = str(row[0]).lower() if row else "delete"
    except sqlite3.Error as exc:
        raise DatabaseError(f"Could not configure journal mode: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()

    return {
        "path": str(path),
        "initialized": True,
        "already_existed": already_initialized,
        "schema_version": schema_version,
        "journal_mode": journal_mode,
    }
