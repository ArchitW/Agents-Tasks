"""SQLite repository layer for tickets, comments, events, and dependency links."""

import json
import sqlite3
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .constants import PRIORITY_ORDER_SQL, RESOLVED_STATUSES
from .errors import DatabaseError
from .utils import row_to_dict, utc_now

_RESOLVED_SQL = ", ".join(f"'{s}'" for s in RESOLVED_STATUSES)


def _format_ticket_row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    data = row_to_dict(row)
    if data is None:
        return None
    if "unresolved_blocker_count" in data:
        count = int(data["unresolved_blocker_count"])
        data["unresolved_blocker_count"] = count
        data["blocked"] = count > 0
    return data


def _format_event_row(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    raw_metadata = data.pop("metadata_json", None)
    if raw_metadata:
        try:
            data["metadata"] = json.loads(raw_metadata)
        except json.JSONDecodeError:
            data["metadata"] = {}
    else:
        data["metadata"] = {}
    return data


class TicketRepository:
    """Data access layer owning all SQL queries for the ticket system."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create_ticket(
        self,
        title: str,
        description: Optional[str] = None,
        status: str = "open",
        priority: str = "normal",
        type_: str = "task",
        assignee: Optional[str] = None,
        created_at: Optional[str] = None,
        updated_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Insert a ticket and assign its public key T-<id> atomically."""
        now = utc_now()
        created = created_at or now
        updated = updated_at or created
        closed_at = now if status in RESOLVED_STATUSES else None
        temp_key = f"__pending__:{uuid.uuid4().hex}"

        try:
            cursor = self.conn.execute(
                """
                INSERT INTO tickets (
                    key, title, description, status, priority, type,
                    assignee, resolution, created_at, updated_at, closed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    temp_key,
                    title,
                    description,
                    status,
                    priority,
                    type_,
                    assignee,
                    created,
                    updated,
                    closed_at,
                ),
            )
            ticket_id = cursor.lastrowid
            key = f"T-{ticket_id}"
            self.conn.execute(
                "UPDATE tickets SET key = ? WHERE id = ?",
                (key, ticket_id),
            )
            self.conn.commit()
        except sqlite3.Error as exc:
            self.conn.rollback()
            raise DatabaseError(f"Failed to create ticket: {exc}") from exc

        ticket = self.get_ticket_by_id(ticket_id)
        if ticket is None:
            raise DatabaseError("Created ticket could not be reloaded.")
        return ticket

    def get_ticket_by_id(self, ticket_id: int) -> Optional[Dict[str, Any]]:
        """Return a ticket dict with computed blocked fields by numeric ID."""
        row = self.conn.execute(
            f"""
            SELECT t.*,
                   (
                       SELECT COUNT(*)
                       FROM ticket_links l
                       JOIN tickets b ON b.id = l.source_ticket_id
                       WHERE l.target_ticket_id = t.id
                         AND l.link_type = 'blocks'
                         AND b.status NOT IN ({_RESOLVED_SQL})
                   ) AS unresolved_blocker_count
            FROM tickets t
            WHERE t.id = ?
            """,
            (ticket_id,),
        ).fetchone()
        return _format_ticket_row(row)

    def get_ticket_by_key(self, key: str) -> Optional[Dict[str, Any]]:
        """Return a ticket dict with computed blocked fields by public key."""
        row = self.conn.execute(
            f"""
            SELECT t.*,
                   (
                       SELECT COUNT(*)
                       FROM ticket_links l
                       JOIN tickets b ON b.id = l.source_ticket_id
                       WHERE l.target_ticket_id = t.id
                         AND l.link_type = 'blocks'
                         AND b.status NOT IN ({_RESOLVED_SQL})
                   ) AS unresolved_blocker_count
            FROM tickets t
            WHERE t.key = ?
            """,
            (key,),
        ).fetchone()
        return _format_ticket_row(row)

    def list_tickets(
        self,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        ticket_type: Optional[str] = None,
        assignee: Optional[str] = None,
        blocked: Optional[bool] = None,
        label: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """List tickets with optional filters sorted by priority then creation time."""
        conditions: List[str] = []
        params: List[Any] = []

        if status is not None:
            conditions.append("t.status = ?")
            params.append(status)
        if priority is not None:
            conditions.append("t.priority = ?")
            params.append(priority)
        if ticket_type is not None:
            conditions.append("t.type = ?")
            params.append(ticket_type)
        if assignee is not None:
            conditions.append("t.assignee = ?")
            params.append(assignee)
        if blocked is True:
            conditions.append("COALESCE(bc.unresolved_count, 0) > 0")
        elif blocked is False:
            conditions.append("COALESCE(bc.unresolved_count, 0) = 0")
        if label is not None:
            conditions.append(
                """
                EXISTS (
                    SELECT 1
                    FROM ticket_labels tl
                    JOIN labels lb ON lb.id = tl.label_id
                    WHERE tl.ticket_id = t.id
                      AND lb.name = ?
                )
                """
            )
            params.append(label)

        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        limit_sql = ""
        if limit is not None:
            limit_sql = "LIMIT ?"
            params.append(limit)

        query = f"""
            SELECT t.*,
                   COALESCE(bc.unresolved_count, 0) AS unresolved_blocker_count
            FROM tickets t
            LEFT JOIN (
                SELECT l.target_ticket_id, COUNT(*) AS unresolved_count
                FROM ticket_links l
                JOIN tickets b ON b.id = l.source_ticket_id
                WHERE l.link_type = 'blocks'
                  AND b.status NOT IN ({_RESOLVED_SQL})
                GROUP BY l.target_ticket_id
            ) bc ON bc.target_ticket_id = t.id
            {where_sql}
            ORDER BY {PRIORITY_ORDER_SQL}, t.created_at ASC, t.id ASC
            {limit_sql}
        """
        rows = self.conn.execute(query, tuple(params)).fetchall()
        return [_format_ticket_row(row) for row in rows if row is not None]

    def update_ticket_fields(
        self, ticket_id: int, updates: Dict[str, Any], commit: bool = True
    ) -> Dict[str, Any]:
        """Update specific whitelisted ticket columns."""
        allowed_columns = (
            "title",
            "description",
            "status",
            "priority",
            "type",
            "assignee",
            "resolution",
            "lease_until",
            "updated_at",
            "closed_at",
        )
        assignments: List[str] = []
        values: List[Any] = []
        for col, val in updates.items():
            if col not in allowed_columns:
                raise ValueError(f"Unsupported ticket column: {col}")
            assignments.append(f"{col} = ?")
            values.append(val)

        if not assignments:
            ticket = self.get_ticket_by_id(ticket_id)
            if ticket is None:
                raise DatabaseError(f"Ticket id {ticket_id} not found.")
            return ticket

        values.append(ticket_id)
        try:
            self.conn.execute(
                f"UPDATE tickets SET {', '.join(assignments)} WHERE id = ?",
                tuple(values),
            )
            if commit:
                self.conn.commit()
        except sqlite3.Error as exc:
            if commit:
                self.conn.rollback()
            raise DatabaseError(f"Failed to update ticket: {exc}") from exc

        ticket = self.get_ticket_by_id(ticket_id)
        if ticket is None:
            raise DatabaseError(f"Updated ticket id {ticket_id} could not be reloaded.")
        return ticket

    def insert_comment(
        self,
        ticket_id: int,
        body: str,
        author: Optional[str] = None,
        created_at: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Insert an append-only comment on a ticket."""
        created = created_at or utc_now()
        try:
            cursor = self.conn.execute(
                """
                INSERT INTO comments (ticket_id, author, body, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (ticket_id, author, body, created),
            )
            comment_id = cursor.lastrowid
            if commit:
                self.conn.commit()
        except sqlite3.Error as exc:
            if commit:
                self.conn.rollback()
            raise DatabaseError(f"Failed to insert comment: {exc}") from exc

        row = self.conn.execute(
            """
            SELECT c.id, t.key AS ticket_key, c.author, c.body, c.created_at
            FROM comments c
            JOIN tickets t ON t.id = c.ticket_id
            WHERE c.id = ?
            """,
            (comment_id,),
        ).fetchone()
        return dict(row)

    def list_comments(self, ticket_id: int) -> List[Dict[str, Any]]:
        """List comments for a ticket in chronological order."""
        rows = self.conn.execute(
            """
            SELECT c.id, t.key AS ticket_key, c.author, c.body, c.created_at
            FROM comments c
            JOIN tickets t ON t.id = c.ticket_id
            WHERE c.ticket_id = ?
            ORDER BY c.created_at ASC, c.id ASC
            """,
            (ticket_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def insert_event(
        self,
        ticket_id: Optional[int],
        event_type: str,
        actor: Optional[str] = None,
        old_value: Optional[str] = None,
        new_value: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        created_at: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Insert an append-only audit event."""
        created = created_at or utc_now()
        metadata_json = json.dumps(metadata) if metadata is not None else None
        try:
            cursor = self.conn.execute(
                """
                INSERT INTO events (
                    ticket_id, actor, event_type, old_value, new_value,
                    metadata_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (ticket_id, actor, event_type, old_value, new_value, metadata_json, created),
            )
            event_id = cursor.lastrowid
            if commit:
                self.conn.commit()
        except sqlite3.Error as exc:
            if commit:
                self.conn.rollback()
            raise DatabaseError(f"Failed to insert event: {exc}") from exc

        row = self.conn.execute(
            """
            SELECT id, ticket_id, event_type, actor, old_value, new_value,
                   metadata_json, created_at
            FROM events
            WHERE id = ?
            """,
            (event_id,),
        ).fetchone()
        return _format_event_row(row)

    def list_events(self, ticket_id: int) -> List[Dict[str, Any]]:
        """List audit events for a ticket ordered by timestamp and ID."""
        rows = self.conn.execute(
            """
            SELECT id, event_type, actor, old_value, new_value,
                   metadata_json, created_at
            FROM events
            WHERE ticket_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (ticket_id,),
        ).fetchall()
        return [_format_event_row(row) for row in rows]

    def link_exists(
        self, source_id: int, target_id: int, link_type: str = "blocks"
    ) -> bool:
        """Return True if the directed link already exists."""
        row = self.conn.execute(
            """
            SELECT 1
            FROM ticket_links
            WHERE source_ticket_id = ?
              AND target_ticket_id = ?
              AND link_type = ?
            LIMIT 1
            """,
            (source_id, target_id, link_type),
        ).fetchone()
        return row is not None

    def add_link(
        self,
        source_id: int,
        target_id: int,
        note: Optional[str] = None,
        created_by: Optional[str] = None,
        link_type: str = "blocks",
        created_at: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Insert a directed dependency link (source blocks target)."""
        created = created_at or utc_now()
        metadata_json = json.dumps(metadata) if metadata is not None else None
        try:
            self.conn.execute(
                """
                INSERT INTO ticket_links (
                    source_ticket_id, target_ticket_id, link_type,
                    note, created_at, created_by, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (source_id, target_id, link_type, note, created, created_by, metadata_json),
            )
            if commit:
                self.conn.commit()
        except sqlite3.IntegrityError:
            if commit:
                self.conn.rollback()
            raise
        except sqlite3.Error as exc:
            if commit:
                self.conn.rollback()
            raise DatabaseError(f"Failed to add dependency link: {exc}") from exc

        row = self.conn.execute(
            """
            SELECT s.key AS source, t.key AS target, l.link_type AS type,
                   l.note, l.created_at, l.created_by
            FROM ticket_links l
            JOIN tickets s ON s.id = l.source_ticket_id
            JOIN tickets t ON t.id = l.target_ticket_id
            WHERE l.source_ticket_id = ?
              AND l.target_ticket_id = ?
              AND l.link_type = ?
            """,
            (source_id, target_id, link_type),
        ).fetchone()
        return dict(row)

    def remove_link(
        self,
        source_id: int,
        target_id: int,
        link_type: str = "blocks",
        commit: bool = True,
    ) -> bool:
        """Delete a directed dependency link and return True if a row was removed."""
        try:
            cursor = self.conn.execute(
                """
                DELETE FROM ticket_links
                WHERE source_ticket_id = ?
                  AND target_ticket_id = ?
                  AND link_type = ?
                """,
                (source_id, target_id, link_type),
            )
            removed = cursor.rowcount > 0
            if commit:
                self.conn.commit()
            return removed
        except sqlite3.Error as exc:
            if commit:
                self.conn.rollback()
            raise DatabaseError(f"Failed to remove dependency link: {exc}") from exc

    def get_blockers(self, ticket_id: int) -> List[Dict[str, Any]]:
        """Return direct blocker tickets for ticket_id."""
        rows = self.conn.execute(
            """
            SELECT b.id, b.key, b.title, b.status, b.priority, b.type, b.assignee
            FROM ticket_links l
            JOIN tickets b ON b.id = l.source_ticket_id
            WHERE l.target_ticket_id = ?
              AND l.link_type = 'blocks'
            ORDER BY b.created_at ASC, b.id ASC
            """,
            (ticket_id,),
        ).fetchall()
        result: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["resolved"] = item["status"] in RESOLVED_STATUSES
            result.append(item)
        return result

    def get_blocked(self, ticket_id: int) -> List[Dict[str, Any]]:
        """Return direct downstream tickets blocked by ticket_id."""
        rows = self.conn.execute(
            """
            SELECT t.id, t.key, t.title, t.status, t.priority, t.type, t.assignee
            FROM ticket_links l
            JOIN tickets t ON t.id = l.target_ticket_id
            WHERE l.source_ticket_id = ?
              AND l.link_type = 'blocks'
            ORDER BY t.created_at ASC, t.id ASC
            """,
            (ticket_id,),
        ).fetchall()
        result: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["resolved"] = item["status"] in RESOLVED_STATUSES
            result.append(item)
        return result

    def unresolved_blocker_count(self, ticket_id: int) -> int:
        """Count unresolved direct blockers for ticket_id."""
        row = self.conn.execute(
            f"""
            SELECT COUNT(*) AS unresolved_count
            FROM ticket_links l
            JOIN tickets b ON b.id = l.source_ticket_id
            WHERE l.target_ticket_id = ?
              AND l.link_type = 'blocks'
              AND b.status NOT IN ({_RESOLVED_SQL})
            """,
            (ticket_id,),
        ).fetchone()
        return int(row["unresolved_count"])

    def path_exists(self, start_id: int, end_id: int) -> bool:
        """Return True if a directed blocks path exists from start_id to end_id."""
        row = self.conn.execute(
            """
            WITH RECURSIVE path(id) AS (
                SELECT target_ticket_id
                FROM ticket_links
                WHERE source_ticket_id = ?
                  AND link_type = 'blocks'

                UNION

                SELECT l.target_ticket_id
                FROM ticket_links l
                JOIN path p ON l.source_ticket_id = p.id
                WHERE l.link_type = 'blocks'
            )
            SELECT 1
            FROM path
            WHERE id = ?
            LIMIT 1
            """,
            (start_id, end_id),
        ).fetchone()
        return row is not None

    def get_next_actionable(self, agent: str) -> Optional[Dict[str, Any]]:
        """Return highest-priority unblocked ready ticket assignable to agent."""
        row = self.conn.execute(
            f"""
            SELECT t.*, 0 AS unresolved_blocker_count
            FROM tickets t
            WHERE t.status = 'ready'
              AND (t.assignee IS NULL OR t.assignee = ?)
              AND NOT EXISTS (
                  SELECT 1
                  FROM ticket_links l
                  JOIN tickets blocker ON blocker.id = l.source_ticket_id
                  WHERE l.target_ticket_id = t.id
                    AND l.link_type = 'blocks'
                    AND blocker.status NOT IN ({_RESOLVED_SQL})
              )
            ORDER BY {PRIORITY_ORDER_SQL}, t.created_at ASC, t.id ASC
            LIMIT 1
            """,
            (agent,),
        ).fetchone()
        return _format_ticket_row(row)

    def get_actionability_summary(self, agent: str) -> Dict[str, int]:
        """Count tickets by reason they were skipped when searching for next work."""
        row = self.conn.execute(
            f"""
            SELECT
                SUM(CASE WHEN t.status = 'ready' THEN 1 ELSE 0 END) AS ready_total,
                SUM(CASE WHEN t.status = 'ready' AND t.assignee IS NOT NULL AND t.assignee != ? THEN 1 ELSE 0 END) AS assigned_to_other,
                SUM(CASE WHEN t.status = 'ready' AND EXISTS (
                    SELECT 1
                    FROM ticket_links l
                    JOIN tickets blocker ON blocker.id = l.source_ticket_id
                    WHERE l.target_ticket_id = t.id
                      AND l.link_type = 'blocks'
                      AND blocker.status NOT IN ({_RESOLVED_SQL})
                ) THEN 1 ELSE 0 END) AS ready_blocked,
                SUM(CASE WHEN t.status != 'ready' AND t.status NOT IN ({_RESOLVED_SQL}) THEN 1 ELSE 0 END) AS not_ready_open
            FROM tickets t
            """,
            (agent,),
        ).fetchone()
        return {
            "ready_total": int(row["ready_total"] or 0),
            "ready_blocked": int(row["ready_blocked"] or 0),
            "assigned_to_other": int(row["assigned_to_other"] or 0),
            "not_ready_open": int(row["not_ready_open"] or 0),
        }

    def begin_immediate(self) -> None:
        """Start an immediate write transaction for atomic updates."""
        try:
            self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise DatabaseError(f"Could not start database transaction: {exc}") from exc

    def commit(self) -> None:
        """Commit the current transaction."""
        try:
            self.conn.commit()
        except sqlite3.Error as exc:
            raise DatabaseError(f"Could not commit database transaction: {exc}") from exc

    def rollback(self) -> None:
        """Roll back the current transaction."""
        try:
            self.conn.rollback()
        except sqlite3.Error:
            pass

    def add_label(self, ticket_id: int, name: str, created_at: Optional[str] = None) -> bool:
        """Attach a label to a ticket, returning True if newly added."""
        created = created_at or utc_now()
        try:
            with self.conn:
                self.conn.execute(
                    "INSERT OR IGNORE INTO labels (name, created_at) VALUES (?, ?)",
                    (name, created),
                )
                label_row = self.conn.execute(
                    "SELECT id FROM labels WHERE name = ?",
                    (name,),
                ).fetchone()
                cursor = self.conn.execute(
                    "INSERT OR IGNORE INTO ticket_labels (ticket_id, label_id) VALUES (?, ?)",
                    (ticket_id, label_row["id"]),
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to add label: {exc}") from exc

    def remove_label(self, ticket_id: int, name: str) -> bool:
        """Detach a label from a ticket, returning True if removed."""
        try:
            with self.conn:
                cursor = self.conn.execute(
                    """
                    DELETE FROM ticket_labels
                    WHERE ticket_id = ?
                      AND label_id IN (SELECT id FROM labels WHERE name = ?)
                    """,
                    (ticket_id, name),
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to remove label: {exc}") from exc

    def list_labels(self, ticket_id: Optional[int] = None) -> List[str]:
        """List sorted labels for one ticket or all labels in the database."""
        if ticket_id is not None:
            rows = self.conn.execute(
                """
                SELECT lb.name
                FROM ticket_labels tl
                JOIN labels lb ON lb.id = tl.label_id
                WHERE tl.ticket_id = ?
                ORDER BY lb.name ASC
                """,
                (ticket_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT name FROM labels ORDER BY name ASC"
            ).fetchall()
        return [str(row["name"]) for row in rows]

    def add_artifact(
        self,
        ticket_id: int,
        path: Optional[str],
        kind: Optional[str] = None,
        description: Optional[str] = None,
        created_by: Optional[str] = None,
        created_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach an artifact record to a ticket."""
        created = created_at or utc_now()
        try:
            with self.conn:
                cursor = self.conn.execute(
                    """
                    INSERT INTO artifacts (ticket_id, path, kind, description, created_at, created_by)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (ticket_id, path, kind, description, created, created_by),
                )
                artifact_id = cursor.lastrowid
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to add artifact: {exc}") from exc

        row = self.conn.execute(
            """
            SELECT a.id, t.key AS ticket_key, a.path, a.kind, a.description,
                   a.created_at, a.created_by
            FROM artifacts a
            JOIN tickets t ON t.id = a.ticket_id
            WHERE a.id = ?
            """,
            (artifact_id,),
        ).fetchone()
        return dict(row)

    def list_artifacts(self, ticket_id: int) -> List[Dict[str, Any]]:
        """List artifacts attached to a ticket."""
        rows = self.conn.execute(
            """
            SELECT a.id, t.key AS ticket_key, a.path, a.kind, a.description,
                   a.created_at, a.created_by
            FROM artifacts a
            JOIN tickets t ON t.id = a.ticket_id
            WHERE a.ticket_id = ?
            ORDER BY a.id ASC
            """,
            (ticket_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def remove_artifact(self, ticket_id: int, artifact_id: int) -> bool:
        """Delete an artifact record belonging to ticket_id."""
        try:
            with self.conn:
                cursor = self.conn.execute(
                    "DELETE FROM artifacts WHERE ticket_id = ? AND id = ?",
                    (ticket_id, artifact_id),
                )
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to remove artifact: {exc}") from exc

    def export_snapshot(self) -> Dict[str, List[Dict[str, Any]]]:
        """Export tickets, comments, events, links, labels, and artifacts."""
        tickets = [
            dict(row)
            for row in self.conn.execute(
                """
                SELECT key, title, description, status, priority, type,
                       assignee, resolution, lease_until, created_at, updated_at, closed_at
                FROM tickets
                ORDER BY id ASC
                """
            ).fetchall()
        ]
        label_map: Dict[str, List[str]] = {}
        for row in self.conn.execute(
            """
            SELECT t.key AS ticket_key, lb.name
            FROM ticket_labels tl
            JOIN tickets t ON t.id = tl.ticket_id
            JOIN labels lb ON lb.id = tl.label_id
            ORDER BY lb.name ASC
            """
        ).fetchall():
            label_map.setdefault(row["ticket_key"], []).append(row["name"])
        for item in tickets:
            item["labels"] = label_map.get(item["key"], [])

        comments = [
            dict(row)
            for row in self.conn.execute(
                """
                SELECT t.key AS ticket_key, c.author, c.body, c.created_at
                FROM comments c
                JOIN tickets t ON t.id = c.ticket_id
                ORDER BY c.id ASC
                """
            ).fetchall()
        ]
        events: List[Dict[str, Any]] = []
        for row in self.conn.execute(
            """
            SELECT t.key AS ticket_key, e.actor, e.event_type,
                   e.old_value, e.new_value, e.metadata_json, e.created_at
            FROM events e
            LEFT JOIN tickets t ON t.id = e.ticket_id
            ORDER BY e.id ASC
            """
        ).fetchall():
            item = dict(row)
            raw_meta = item.pop("metadata_json", None)
            if raw_meta:
                try:
                    item["metadata"] = json.loads(raw_meta)
                except json.JSONDecodeError:
                    item["metadata"] = {}
            else:
                item["metadata"] = {}
            events.append(item)

        dependencies = [
            dict(row)
            for row in self.conn.execute(
                """
                SELECT s.key AS source, t.key AS target, l.link_type AS type,
                       l.note, l.created_at, l.created_by
                FROM ticket_links l
                JOIN tickets s ON s.id = l.source_ticket_id
                JOIN tickets t ON t.id = l.target_ticket_id
                ORDER BY l.id ASC
                """
            ).fetchall()
        ]
        artifacts = [
            dict(row)
            for row in self.conn.execute(
                """
                SELECT t.key AS ticket_key, a.path, a.kind, a.description,
                       a.created_at, a.created_by
                FROM artifacts a
                JOIN tickets t ON t.id = a.ticket_id
                ORDER BY a.id ASC
                """
            ).fetchall()
        ]
        return {
            "tickets": tickets,
            "comments": comments,
            "events": events,
            "dependencies": dependencies,
            "artifacts": artifacts,
        }

    def import_snapshot(
        self,
        tickets: Sequence[Dict[str, Any]],
        comments: Sequence[Dict[str, Any]],
        events: Sequence[Dict[str, Any]],
        dependencies: Sequence[Dict[str, Any]],
        artifacts: Sequence[Dict[str, Any]] = (),
    ) -> Dict[str, int]:
        """Atomically insert a validated snapshot of tickets and related records."""
        key_to_id: Dict[str, int] = {}
        label_count = 0
        self.begin_immediate()
        try:
            for item in tickets:
                cursor = self.conn.execute(
                    """
                    INSERT INTO tickets (
                        key, title, description, status, priority, type,
                        assignee, resolution, lease_until, created_at, updated_at, closed_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["key"],
                        item["title"],
                        item.get("description"),
                        item["status"],
                        item["priority"],
                        item["type"],
                        item.get("assignee"),
                        item.get("resolution"),
                        item.get("lease_until"),
                        item["created_at"],
                        item["updated_at"],
                        item.get("closed_at"),
                    ),
                )
                ticket_id = int(cursor.lastrowid)
                key_to_id[item["key"]] = ticket_id
                for label_name in item.get("labels") or ():
                    self.conn.execute(
                        "INSERT OR IGNORE INTO labels (name, created_at) VALUES (?, ?)",
                        (label_name, item["created_at"]),
                    )
                    label_row = self.conn.execute(
                        "SELECT id FROM labels WHERE name = ?",
                        (label_name,),
                    ).fetchone()
                    self.conn.execute(
                        "INSERT OR IGNORE INTO ticket_labels (ticket_id, label_id) VALUES (?, ?)",
                        (ticket_id, label_row["id"]),
                    )
                    label_count += 1

            for comment in comments:
                ticket_id = key_to_id.get(comment["ticket_key"])
                if ticket_id is None:
                    raise DatabaseError(
                        f"Comment references unknown ticket key: {comment['ticket_key']}"
                    )
                self.conn.execute(
                    """
                    INSERT INTO comments (ticket_id, author, body, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        comment.get("author"),
                        comment["body"],
                        comment["created_at"],
                    ),
                )

            for event in events:
                ticket_key = event.get("ticket_key")
                ticket_id: Optional[int] = None
                if ticket_key is not None:
                    ticket_id = key_to_id.get(ticket_key)
                    if ticket_id is None:
                        raise DatabaseError(
                            f"Event references unknown ticket key: {ticket_key}"
                        )
                metadata = event.get("metadata")
                metadata_json = json.dumps(metadata) if metadata is not None else None
                self.conn.execute(
                    """
                    INSERT INTO events (
                        ticket_id, actor, event_type, old_value, new_value,
                        metadata_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        event.get("actor"),
                        event["event_type"],
                        event.get("old_value"),
                        event.get("new_value"),
                        metadata_json,
                        event["created_at"],
                    ),
                )

            for dep in dependencies:
                source_id = key_to_id.get(dep["source"])
                target_id = key_to_id.get(dep["target"])
                if source_id is None or target_id is None:
                    raise DatabaseError(
                        f"Dependency references unknown ticket key: {dep['source']} -> {dep['target']}"
                    )
                self.conn.execute(
                    """
                    INSERT INTO ticket_links (
                        source_ticket_id, target_ticket_id, link_type,
                        note, created_at, created_by, metadata_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        source_id,
                        target_id,
                        dep.get("type", "blocks"),
                        dep.get("note"),
                        dep["created_at"],
                        dep.get("created_by"),
                    ),
                )

            for artifact in artifacts:
                ticket_id = key_to_id.get(artifact["ticket_key"])
                if ticket_id is None:
                    raise DatabaseError(
                        f"Artifact references unknown ticket key: {artifact['ticket_key']}"
                    )
                self.conn.execute(
                    """
                    INSERT INTO artifacts (
                        ticket_id, path, kind, description, created_at, created_by
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ticket_id,
                        artifact.get("path"),
                        artifact.get("kind"),
                        artifact.get("description"),
                        artifact["created_at"],
                        artifact.get("created_by"),
                    ),
                )

            self.commit()
        except BaseException:
            self.rollback()
            raise

        return {
            "tickets": len(tickets),
            "comments": len(comments),
            "events": len(events),
            "dependencies": len(dependencies),
            "labels": label_count,
            "artifacts": len(artifacts),
        }

    def search_tickets(self, query: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Case-insensitive escaped LIKE search across title, description, and comments."""
        escaped = (
            query.lower()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        params: List[Any] = [pattern, pattern, pattern]
        limit_sql = ""
        if limit is not None:
            limit_sql = "LIMIT ?"
            params.append(limit)
        rows = self.conn.execute(
            f"""
            SELECT DISTINCT t.*,
                   (
                       SELECT COUNT(*)
                       FROM ticket_links l
                       JOIN tickets b ON b.id = l.source_ticket_id
                       WHERE l.target_ticket_id = t.id
                         AND l.link_type = 'blocks'
                         AND b.status NOT IN ({_RESOLVED_SQL})
                   ) AS unresolved_blocker_count
            FROM tickets t
            LEFT JOIN comments c ON c.ticket_id = t.id
            WHERE LOWER(t.title) LIKE ? ESCAPE '\\'
               OR LOWER(COALESCE(t.description, '')) LIKE ? ESCAPE '\\'
               OR LOWER(COALESCE(c.body, '')) LIKE ? ESCAPE '\\'
            ORDER BY {PRIORITY_ORDER_SQL}, t.created_at ASC, t.id ASC
            {limit_sql}
            """,
            tuple(params),
        ).fetchall()
        return [_format_ticket_row(row) for row in rows if row is not None]

    def get_report_counts(self) -> Dict[str, Any]:
        """Compute aggregate ticket counts by status, priority, type, labels, and claims."""
        total = int(self.conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
        by_status = {
            row["status"]: int(row["cnt"])
            for row in self.conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM tickets GROUP BY status ORDER BY status"
            ).fetchall()
        }
        by_priority = {
            row["priority"]: int(row["cnt"])
            for row in self.conn.execute(
                "SELECT priority, COUNT(*) AS cnt FROM tickets GROUP BY priority ORDER BY priority"
            ).fetchall()
        }
        by_type = {
            row["type"]: int(row["cnt"])
            for row in self.conn.execute(
                "SELECT type, COUNT(*) AS cnt FROM tickets GROUP BY type ORDER BY type"
            ).fetchall()
        }
        by_label = {
            row["name"]: int(row["cnt"])
            for row in self.conn.execute(
                """
                SELECT lb.name, COUNT(*) AS cnt
                FROM ticket_labels tl
                JOIN labels lb ON lb.id = tl.label_id
                GROUP BY lb.name
                ORDER BY lb.name
                """
            ).fetchall()
        }
        blocked_count = int(
            self.conn.execute(
                f"""
                SELECT COUNT(DISTINCT l.target_ticket_id)
                FROM ticket_links l
                JOIN tickets b ON b.id = l.source_ticket_id
                WHERE l.link_type = 'blocks'
                  AND b.status NOT IN ({_RESOLVED_SQL})
                """
            ).fetchone()[0]
        )
        claimed_count = int(
            self.conn.execute(
                f"""
                SELECT COUNT(*)
                FROM tickets
                WHERE assignee IS NOT NULL
                  AND status NOT IN ({_RESOLVED_SQL})
                """
            ).fetchone()[0]
        )
        return {
            "total": total,
            "blocked": blocked_count,
            "active_claims": claimed_count,
            "by_status": by_status,
            "by_priority": by_priority,
            "by_type": by_type,
            "by_label": by_label,
        }

    def set_meta(self, key: str, value: str) -> None:
        """Persist a project metadata key inside schema_meta under meta.<key>."""
        meta_key = f"meta.{key}"
        try:
            with self.conn:
                self.conn.execute(
                    "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
                    (meta_key, value),
                )
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to set metadata: {exc}") from exc

    def get_meta(self, key: str) -> Optional[str]:
        """Read a project metadata value from schema_meta."""
        row = self.conn.execute(
            "SELECT value FROM schema_meta WHERE key = ?",
            (f"meta.{key}",),
        ).fetchone()
        return None if row is None else str(row["value"])

    def list_meta(self) -> Dict[str, str]:
        """List all project metadata entries stored under meta.*."""
        rows = self.conn.execute(
            "SELECT key, value FROM schema_meta WHERE key LIKE 'meta.%' ORDER BY key ASC"
        ).fetchall()
        return {str(row["key"])[5:]: str(row["value"]) for row in rows}
