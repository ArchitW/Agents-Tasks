"""Unit tests for database path resolution, connections, and schema migrations."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ticket.constants import DB_ENV_VAR, DEFAULT_DB_PATH, SCHEMA_VERSION
from ticket.db import (
    connect,
    ensure_initialized,
    get_schema_version,
    init_database,
    is_database_initialized,
    migrate,
    resolve_db_path,
    table_exists,
)
from ticket.errors import DatabaseError, DatabaseNotInitializedError


class TestResolveDbPath(unittest.TestCase):
    def test_cli_path_wins_over_env_and_default(self) -> None:
        with mock.patch.dict(os.environ, {DB_ENV_VAR: "/env/tickets.db"}, clear=False):
            resolved = resolve_db_path("/cli/custom.db")
        self.assertEqual(resolved, Path("/cli/custom.db"))

    def test_env_var_used_when_no_cli_path(self) -> None:
        with mock.patch.dict(os.environ, {DB_ENV_VAR: "/env/tickets.db"}, clear=False):
            resolved = resolve_db_path(None)
        self.assertEqual(resolved, Path("/env/tickets.db"))

    def test_existing_default_path_returned(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            old_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                default_file = Path(DEFAULT_DB_PATH)
                default_file.parent.mkdir(parents=True, exist_ok=True)
                default_file.touch()
                with mock.patch.dict(os.environ, {}, clear=True):
                    resolved = resolve_db_path(None)
                self.assertEqual(resolved, Path(DEFAULT_DB_PATH))
            finally:
                os.chdir(old_cwd)

    def test_default_path_when_nothing_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            old_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                with mock.patch.dict(os.environ, {}, clear=True):
                    resolved = resolve_db_path(None)
                self.assertEqual(resolved, Path(DEFAULT_DB_PATH))
            finally:
                os.chdir(old_cwd)


class TestDatabaseConnectionAndSchema(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / ".tickets" / "tickets.db"

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_connection_pragmas_and_row_factory(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = connect(self.db_path)
        try:
            self.assertIs(conn.row_factory, sqlite3.Row)
            fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
            self.assertEqual(fk, 1)
            self.assertEqual(busy, 5000)
        finally:
            conn.close()

    def test_init_creates_tables_indexes_and_metadata(self) -> None:
        info = init_database(self.db_path)
        self.assertTrue(self.db_path.exists())
        self.assertTrue(info["initialized"])
        self.assertFalse(info["already_existed"])
        self.assertEqual(info["schema_version"], SCHEMA_VERSION)
        self.assertTrue(is_database_initialized(self.db_path))

        conn = connect(self.db_path)
        try:
            for table in (
                "schema_meta",
                "tickets",
                "comments",
                "events",
                "ticket_links",
                "labels",
                "ticket_labels",
                "artifacts",
            ):
                self.assertTrue(table_exists(conn, table), f"Missing table {table}")
            self.assertEqual(get_schema_version(conn), SCHEMA_VERSION)
            self.assertEqual(ensure_initialized(conn), SCHEMA_VERSION)

            indexes = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }
            for idx_name in (
                "idx_tickets_status",
                "idx_tickets_priority",
                "idx_tickets_type",
                "idx_tickets_assignee",
                "idx_tickets_created_at",
                "idx_tickets_updated_at",
                "idx_comments_ticket_id",
                "idx_events_ticket_id",
                "idx_ticket_links_source_type",
                "idx_ticket_links_target_type",
            ):
                self.assertIn(idx_name, indexes)
        finally:
            conn.close()

    def test_migration_is_idempotent(self) -> None:
        first = init_database(self.db_path)
        second = init_database(self.db_path)
        self.assertFalse(first["already_existed"])
        self.assertTrue(second["already_existed"])

        conn = connect(self.db_path)
        try:
            self.assertEqual(migrate(conn), SCHEMA_VERSION)
            self.assertEqual(migrate(conn), SCHEMA_VERSION)
            self.assertEqual(get_schema_version(conn), SCHEMA_VERSION)
        finally:
            conn.close()

    def test_ensure_initialized_raises_when_missing_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = connect(self.db_path)
        try:
            with self.assertRaises(DatabaseNotInitializedError) as ctx:
                ensure_initialized(conn)
            self.assertEqual(ctx.exception.exit_code, 5)
            self.assertEqual(ctx.exception.code, "database_not_initialized")
        finally:
            conn.close()

    def test_unsupported_future_schema_version_rejected(self) -> None:
        init_database(self.db_path)
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE schema_meta SET value = '99' WHERE key = 'schema_version'"
                )
            with self.assertRaises(DatabaseError):
                migrate(conn)
            with self.assertRaises(DatabaseError):
                ensure_initialized(conn)
        finally:
            conn.close()

    def test_corrupt_database_raises_structured_database_error(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.write_bytes(b"not a valid sqlite database file at all")
        self.assertFalse(is_database_initialized(self.db_path))

        conn = connect(self.db_path)
        try:
            with self.assertRaises(DatabaseError) as ctx:
                ensure_initialized(conn)
            self.assertEqual(ctx.exception.exit_code, 5)
            self.assertEqual(ctx.exception.code, "database_error")
        finally:
            conn.close()

    def test_invalid_schema_version_value_rejected(self) -> None:
        init_database(self.db_path)
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE schema_meta SET value = 'not-an-int' WHERE key = 'schema_version'"
                )
            with self.assertRaises(DatabaseError) as ctx:
                get_schema_version(conn)
            self.assertEqual(ctx.exception.exit_code, 5)
        finally:
            conn.close()

    def test_outdated_schema_version_rejected_by_ensure_initialized(self) -> None:
        init_database(self.db_path)
        conn = connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE schema_meta SET value = '0' WHERE key = 'schema_version'"
                )
            with self.assertRaises(DatabaseError) as ctx:
                ensure_initialized(conn)
            self.assertEqual(ctx.exception.exit_code, 5)
        finally:
            conn.close()

    def test_sqlite_backup_round_trip_preserves_data(self) -> None:
        init_database(self.db_path)
        backup_path = Path(self.tmpdir.name) / "backup.db"
        src = connect(self.db_path)
        dst = connect(backup_path)
        try:
            with src:
                src.execute(
                    "INSERT INTO tickets (key, title, status, priority, type, created_at, updated_at) "
                    "VALUES ('T-1', 'Backup test', 'open', 'normal', 'task', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            src.backup(dst)
            row = dst.execute("SELECT key, title FROM tickets WHERE key = 'T-1'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["title"], "Backup test")
        finally:
            dst.close()
            src.close()

    def test_check_constraints_and_foreign_keys_enforced(self) -> None:
        init_database(self.db_path)
        conn = connect(self.db_path)
        try:
            # Invalid status
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO tickets (key, title, status, priority, type, created_at, updated_at) "
                    "VALUES ('T-1', 'Bad status', 'invalid', 'normal', 'task', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            # Invalid priority
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO tickets (key, title, status, priority, type, created_at, updated_at) "
                    "VALUES ('T-1', 'Bad pri', 'open', 'critical', 'task', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            # Invalid type
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO tickets (key, title, status, priority, type, created_at, updated_at) "
                    "VALUES ('T-1', 'Bad type', 'open', 'normal', 'epic', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            # Empty title
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO tickets (key, title, status, priority, type, created_at, updated_at) "
                    "VALUES ('T-1', '   ', 'open', 'normal', 'task', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
                )
            # Foreign key violation on comment
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO comments (ticket_id, body, created_at) "
                    "VALUES (9999, 'orphan', '2026-01-01T00:00:00Z')"
                )
            # Valid ticket + self-link constraint
            conn.execute(
                "INSERT INTO tickets (key, title, status, priority, type, created_at, updated_at) "
                "VALUES ('T-1', 'Valid', 'open', 'normal', 'task', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
            )
            tid = conn.execute("SELECT id FROM tickets WHERE key = 'T-1'").fetchone()["id"]
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO ticket_links (source_ticket_id, target_ticket_id, link_type, created_at) "
                    "VALUES (?, ?, 'blocks', '2026-01-01T00:00:00Z')",
                    (tid, tid),
                )
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
