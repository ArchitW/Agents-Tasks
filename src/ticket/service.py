"""Domain service layer owning validation, workflows, and audit events."""

import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from .constants import (
    DEFAULT_LEASE_DURATION,
    DEFAULT_PRIORITY,
    DEFAULT_REOPEN_STATUS,
    DEFAULT_STATUS,
    DEFAULT_TREE_DIRECTION,
    DEFAULT_TYPE,
    EVENT_ARTIFACT_ADDED,
    EVENT_ARTIFACT_REMOVED,
    EVENT_COMMENT_ADDED,
    EVENT_DEPENDENCY_ADDED,
    EVENT_DEPENDENCY_REMOVED,
    EVENT_LABEL_ADDED,
    EVENT_LABEL_REMOVED,
    EVENT_TICKET_ASSIGNED,
    EVENT_TICKET_CLAIMED,
    EVENT_TICKET_CLOSED,
    EVENT_TICKET_CREATED,
    EVENT_TICKET_HEARTBEAT,
    EVENT_TICKET_PRIORITY_CHANGED,
    EVENT_TICKET_RELEASED,
    EVENT_TICKET_REOPENED,
    EVENT_TICKET_STATUS_CHANGED,
    EVENT_TICKET_TYPE_CHANGED,
    EVENT_TICKET_UPDATED,
    LINK_TYPES,
    PRIORITIES,
    REOPEN_STATUSES,
    RESOLVED_STATUSES,
    SCHEMA_VERSION,
    STATUSES,
    TICKET_TYPES,
    TREE_DIRECTIONS,
)
from .errors import (
    AlreadyClaimedError,
    BlockedError,
    ConflictError,
    CycleDetectedError,
    DatabaseError,
    DuplicateDependencyError,
    InvalidActorError,
    NotFoundError,
    ValidationError,
)
from .repository import TicketRepository
from .utils import (
    is_lease_expired,
    parse_duration_seconds,
    require_non_empty,
    utc_now,
    utc_plus_seconds,
    validate_enum,
)


class TicketService:
    """Adapter-ready business logic layer for tickets and dependencies."""

    def __init__(self, repo: TicketRepository) -> None:
        self.repo = repo

    def _require_ticket(self, ticket_key: str) -> Dict[str, Any]:
        key = require_non_empty(ticket_key, "ticket_key")
        ticket = self.repo.get_ticket_by_key(key)
        if ticket is None:
            raise NotFoundError(f"Ticket {key} not found.", retryable=False)
        return ticket

    def _require_agent(self, agent: Optional[str]) -> str:
        if agent is None or not str(agent).strip():
            raise InvalidActorError(
                "Missing or invalid agent identifier.",
                hint="Provide --agent <agent_id>.",
                retryable=False,
            )
        return str(agent).strip()

    def create_ticket(
        self,
        title: str,
        description: Optional[str] = None,
        status: str = DEFAULT_STATUS,
        priority: str = DEFAULT_PRIORITY,
        type_: str = DEFAULT_TYPE,
        assignee: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validate inputs, create a ticket, and record ticket.created event."""
        clean_title = require_non_empty(title, "title")
        validate_enum(status, STATUSES, "status")
        validate_enum(priority, PRIORITIES, "priority")
        validate_enum(type_, TICKET_TYPES, "type")
        clean_assignee = assignee.strip() if assignee and assignee.strip() else None
        clean_actor = actor.strip() if actor and actor.strip() else clean_assignee

        ticket = self.repo.create_ticket(
            title=clean_title,
            description=description,
            status=status,
            priority=priority,
            type_=type_,
            assignee=clean_assignee,
        )
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_TICKET_CREATED,
            actor=clean_actor,
            new_value=ticket["status"],
            metadata={
                "title": ticket["title"],
                "status": ticket["status"],
                "priority": ticket["priority"],
                "type": ticket["type"],
                "assignee": ticket["assignee"],
            },
        )
        return ticket

    def list_tickets(
        self,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        type_: Optional[str] = None,
        assignee: Optional[str] = None,
        blocked: Optional[bool] = None,
        label: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """List tickets matching optional filters."""
        if status is not None:
            validate_enum(status, STATUSES, "status")
        if priority is not None:
            validate_enum(priority, PRIORITIES, "priority")
        if type_ is not None:
            validate_enum(type_, TICKET_TYPES, "type")
        if limit is not None and limit < 0:
            raise ValidationError("limit must be non-negative.", retryable=False)

        return self.repo.list_tickets(
            status=status,
            priority=priority,
            ticket_type=type_,
            assignee=assignee,
            blocked=blocked,
            label=label,
            limit=limit,
        )

    def show_ticket(self, ticket_key: str) -> Dict[str, Any]:
        """Return full ticket detail including comments, blockers, blocked, labels, artifacts, and events."""
        ticket = self._require_ticket(ticket_key)
        ticket_id = ticket["id"]
        return {
            "ticket": ticket,
            "comments": self.repo.list_comments(ticket_id),
            "blockers": self.repo.get_blockers(ticket_id),
            "blocked": self.repo.get_blocked(ticket_id),
            "labels": self.repo.list_labels(ticket_id),
            "artifacts": self.repo.list_artifacts(ticket_id),
            "events": self.repo.list_events(ticket_id),
        }

    def update_ticket(
        self,
        ticket_key: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        type_: Optional[str] = None,
        assignee: Optional[str] = None,
        clear_assignee: bool = False,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update one or more ticket fields and record audit events."""
        if assignee is not None and clear_assignee:
            raise ValidationError(
                "Cannot specify both --assignee and --clear-assignee.",
                retryable=False,
            )

        requested: Dict[str, Any] = {}
        if title is not None:
            requested["title"] = require_non_empty(title, "title")
        if description is not None:
            requested["description"] = description
        if status is not None:
            validate_enum(status, STATUSES, "status")
            requested["status"] = status
        if priority is not None:
            validate_enum(priority, PRIORITIES, "priority")
            requested["priority"] = priority
        if type_ is not None:
            validate_enum(type_, TICKET_TYPES, "type")
            requested["type"] = type_
        if clear_assignee:
            requested["assignee"] = None
        elif assignee is not None:
            requested["assignee"] = assignee.strip() if assignee.strip() else None

        if not requested:
            raise ValidationError(
                "At least one field must be provided to update.",
                retryable=False,
            )

        ticket = self._require_ticket(ticket_key)
        now = utc_now()
        updates: Dict[str, Any] = {"updated_at": now}
        changes: List[Dict[str, Any]] = []

        for field, new_value in requested.items():
            old_value = ticket.get(field)
            updates[field] = new_value
            if old_value != new_value:
                changes.append(
                    {"field": field, "old": old_value, "new": new_value}
                )

        if "status" in requested:
            new_status = requested["status"]
            old_status = ticket["status"]
            if new_status in RESOLVED_STATUSES and ticket.get("closed_at") is None:
                updates["closed_at"] = now
            elif old_status in RESOLVED_STATUSES and new_status not in RESOLVED_STATUSES:
                updates["closed_at"] = None

        updated_ticket = self.repo.update_ticket_fields(ticket["id"], updates)

        clean_actor = actor.strip() if actor and actor.strip() else None
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_TICKET_UPDATED,
            actor=clean_actor,
            metadata={"changes": changes},
            created_at=now,
        )

        field_event_map = {
            "status": EVENT_TICKET_STATUS_CHANGED,
            "priority": EVENT_TICKET_PRIORITY_CHANGED,
            "type": EVENT_TICKET_TYPE_CHANGED,
            "assignee": EVENT_TICKET_ASSIGNED,
        }
        for change in changes:
            event_type = field_event_map.get(change["field"])
            if event_type is not None:
                self.repo.insert_event(
                    ticket_id=ticket["id"],
                    event_type=event_type,
                    actor=clean_actor,
                    old_value=None if change["old"] is None else str(change["old"]),
                    new_value=None if change["new"] is None else str(change["new"]),
                    created_at=now,
                )

        return {"ticket": updated_ticket, "changes": changes}

    def add_comment(
        self,
        ticket_key: str,
        body: str,
        author: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add an append-only comment to a ticket and record comment.added event."""
        clean_body = require_non_empty(body, "body")
        ticket = self._require_ticket(ticket_key)
        clean_author = author.strip() if author and author.strip() else None
        clean_actor = actor.strip() if actor and actor.strip() else clean_author
        effective_author = clean_author or clean_actor

        comment = self.repo.insert_comment(
            ticket_id=ticket["id"],
            body=clean_body,
            author=effective_author,
        )
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_COMMENT_ADDED,
            actor=clean_actor,
            metadata={"comment_id": comment["id"], "author": effective_author},
            created_at=comment["created_at"],
        )
        return comment

    def close_ticket(
        self,
        ticket_key: str,
        resolution: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Close a ticket as done with optional resolution."""
        ticket = self._require_ticket(ticket_key)
        now = utc_now()
        old_status = ticket["status"]
        clean_actor = actor.strip() if actor and actor.strip() else None

        updates: Dict[str, Any] = {
            "status": "done",
            "lease_until": None,
            "closed_at": now,
            "updated_at": now,
        }
        if resolution is not None:
            updates["resolution"] = resolution

        updated = self.repo.update_ticket_fields(ticket["id"], updates)
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_TICKET_CLOSED,
            actor=clean_actor,
            old_value=old_status,
            new_value="done",
            metadata={"resolution": updated.get("resolution")},
            created_at=now,
        )
        return updated

    def reopen_ticket(
        self,
        ticket_key: str,
        status: str = DEFAULT_REOPEN_STATUS,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reopen a done or cancelled ticket to open or ready."""
        validate_enum(status, REOPEN_STATUSES, "status")
        ticket = self._require_ticket(ticket_key)
        if ticket["status"] not in RESOLVED_STATUSES:
            raise ConflictError(
                f"Ticket {ticket['key']} cannot be reopened from status '{ticket['status']}'.",
                hint="Only done or cancelled tickets can be reopened.",
                retryable=False,
            )

        now = utc_now()
        old_status = ticket["status"]
        clean_actor = actor.strip() if actor and actor.strip() else None
        updated = self.repo.update_ticket_fields(
            ticket["id"],
            {
                "status": status,
                "closed_at": None,
                "updated_at": now,
            },
        )
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_TICKET_REOPENED,
            actor=clean_actor,
            old_value=old_status,
            new_value=status,
            created_at=now,
        )
        return updated

    def next_ticket(self, agent: Optional[str]) -> Optional[Dict[str, Any]]:
        """Return the highest-priority actionable ticket for agent, or None."""
        clean_agent = self._require_agent(agent)
        return self.repo.get_next_actionable(clean_agent)

    def explain_next(self, agent: Optional[str]) -> Dict[str, int]:
        """Return summary counts explaining ticket actionability for agent."""
        clean_agent = self._require_agent(agent)
        return self.repo.get_actionability_summary(clean_agent)

    def claim_ticket(
        self,
        ticket_key: str,
        agent: Optional[str],
        actor: Optional[str] = None,
        lease: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically claim an unblocked, available (or lease-expired) ticket for agent."""
        clean_agent = self._require_agent(agent)
        clean_actor = actor.strip() if actor and actor.strip() else clean_agent
        key = require_non_empty(ticket_key, "ticket_key")
        lease_until: Optional[str] = None
        if lease is not None:
            lease_seconds = parse_duration_seconds(lease)
            lease_until = utc_plus_seconds(lease_seconds)

        self.repo.begin_immediate()
        try:
            ticket = self.repo.get_ticket_by_key(key)
            if ticket is None:
                raise NotFoundError(f"Ticket {key} not found.", retryable=False)

            if ticket["status"] in RESOLVED_STATUSES:
                raise ConflictError(
                    f"Ticket {key} cannot be claimed because it is {ticket['status']}.",
                    retryable=False,
                )

            current_assignee = ticket.get("assignee")
            if current_assignee and current_assignee != clean_agent:
                if not is_lease_expired(ticket.get("lease_until")):
                    raise AlreadyClaimedError(
                        f"Ticket {key} is already claimed by {current_assignee}.",
                        assignee=current_assignee,
                        retryable=False,
                    )

            blockers = [
                b for b in self.repo.get_blockers(ticket["id"]) if not b["resolved"]
            ]
            if blockers:
                raise BlockedError(
                    f"Ticket {key} is blocked by unresolved dependencies.",
                    retryable=False,
                    blockers=[
                        {"key": b["key"], "title": b["title"], "status": b["status"]}
                        for b in blockers
                    ],
                )

            now = utc_now()
            old_status = ticket["status"]
            updated = self.repo.update_ticket_fields(
                ticket["id"],
                {
                    "assignee": clean_agent,
                    "status": "doing",
                    "lease_until": lease_until,
                    "updated_at": now,
                },
                commit=False,
            )
            self.repo.insert_event(
                ticket_id=ticket["id"],
                event_type=EVENT_TICKET_CLAIMED,
                actor=clean_actor,
                old_value=old_status,
                new_value="doing",
                metadata={"agent": clean_agent, "lease_until": lease_until},
                created_at=now,
                commit=False,
            )
            self.repo.commit()
            return updated
        except BaseException:
            self.repo.rollback()
            raise

    def heartbeat_ticket(
        self,
        ticket_key: str,
        agent: Optional[str],
        lease: str = DEFAULT_LEASE_DURATION,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Extend the claim lease for a ticket owned by agent."""
        clean_agent = self._require_agent(agent)
        clean_actor = actor.strip() if actor and actor.strip() else clean_agent
        key = require_non_empty(ticket_key, "ticket_key")
        lease_seconds = parse_duration_seconds(lease)
        lease_until = utc_plus_seconds(lease_seconds)

        self.repo.begin_immediate()
        try:
            ticket = self.repo.get_ticket_by_key(key)
            if ticket is None:
                raise NotFoundError(f"Ticket {key} not found.", retryable=False)
            if ticket.get("assignee") != clean_agent:
                raise ConflictError(
                    f"Ticket {key} is not claimed by {clean_agent}.",
                    assignee=ticket.get("assignee"),
                    retryable=False,
                )
            now = utc_now()
            updated = self.repo.update_ticket_fields(
                ticket["id"],
                {"lease_until": lease_until, "updated_at": now},
                commit=False,
            )
            self.repo.insert_event(
                ticket_id=ticket["id"],
                event_type=EVENT_TICKET_HEARTBEAT,
                actor=clean_actor,
                old_value=ticket.get("lease_until"),
                new_value=lease_until,
                metadata={"agent": clean_agent, "lease_until": lease_until},
                created_at=now,
                commit=False,
            )
            self.repo.commit()
            return updated
        except BaseException:
            self.repo.rollback()
            raise

    def release_ticket(
        self,
        ticket_key: str,
        agent: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Release a claimed ticket, clearing assignee and lease and moving doing -> ready."""
        key = require_non_empty(ticket_key, "ticket_key")
        clean_agent = agent.strip() if agent and agent.strip() else None
        clean_actor = actor.strip() if actor and actor.strip() else clean_agent

        self.repo.begin_immediate()
        try:
            ticket = self.repo.get_ticket_by_key(key)
            if ticket is None:
                raise NotFoundError(f"Ticket {key} not found.", retryable=False)

            current_assignee = ticket.get("assignee")
            if (
                clean_agent is not None
                and current_assignee is not None
                and current_assignee != clean_agent
            ):
                raise ConflictError(
                    f"Ticket {key} is assigned to {current_assignee}, not {clean_agent}.",
                    assignee=current_assignee,
                    retryable=False,
                )

            now = utc_now()
            old_status = ticket["status"]
            new_status = "ready" if old_status == "doing" else old_status
            updated = self.repo.update_ticket_fields(
                ticket["id"],
                {
                    "assignee": None,
                    "lease_until": None,
                    "status": new_status,
                    "updated_at": now,
                },
                commit=False,
            )
            self.repo.insert_event(
                ticket_id=ticket["id"],
                event_type=EVENT_TICKET_RELEASED,
                actor=clean_actor,
                old_value=current_assignee,
                new_value=None,
                metadata={"previous_status": old_status, "new_status": new_status},
                created_at=now,
                commit=False,
            )
            self.repo.commit()
            return updated
        except BaseException:
            self.repo.rollback()
            raise

    def add_block(
        self,
        source_key: str,
        target_key: str,
        note: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add directed blocking dependency: source blocks target."""
        source = self._require_ticket(source_key)
        target = self._require_ticket(target_key)

        if source["id"] == target["id"]:
            raise ValidationError(
                "A ticket cannot block itself.",
                retryable=False,
                source=source["key"],
                target=target["key"],
            )

        if self.repo.link_exists(source["id"], target["id"], "blocks"):
            raise DuplicateDependencyError(
                f"Dependency already exists: {source['key']} blocks {target['key']}.",
                retryable=False,
                source=source["key"],
                target=target["key"],
            )

        if self.repo.path_exists(target["id"], source["id"]):
            raise CycleDetectedError(
                "Cannot add dependency because it would create a cycle.",
                retryable=False,
                source=source["key"],
                target=target["key"],
            )

        clean_actor = actor.strip() if actor and actor.strip() else None
        try:
            dependency = self.repo.add_link(
                source_id=source["id"],
                target_id=target["id"],
                note=note,
                created_by=clean_actor,
                link_type="blocks",
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateDependencyError(
                f"Dependency already exists: {source['key']} blocks {target['key']}.",
                retryable=False,
                source=source["key"],
                target=target["key"],
            ) from exc

        self.repo.insert_event(
            ticket_id=target["id"],
            event_type=EVENT_DEPENDENCY_ADDED,
            actor=clean_actor,
            new_value=source["key"],
            metadata={
                "source": source["key"],
                "target": target["key"],
                "type": "blocks",
                "note": note,
            },
            created_at=dependency["created_at"],
        )
        return dependency

    def remove_block(
        self,
        source_key: str,
        target_key: str,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Remove directed blocking dependency: source blocks target."""
        source = self._require_ticket(source_key)
        target = self._require_ticket(target_key)

        removed = self.repo.remove_link(source["id"], target["id"], "blocks")
        if not removed:
            raise NotFoundError(
                f"Dependency not found: {source['key']} blocks {target['key']}.",
                retryable=False,
            )

        clean_actor = actor.strip() if actor and actor.strip() else None
        self.repo.insert_event(
            ticket_id=target["id"],
            event_type=EVENT_DEPENDENCY_REMOVED,
            actor=clean_actor,
            old_value=source["key"],
            metadata={
                "source": source["key"],
                "target": target["key"],
                "type": "blocks",
            },
        )
        return {
            "source": source["key"],
            "target": target["key"],
            "type": "blocks",
            "removed": True,
        }

    def blockers(self, ticket_key: str) -> Dict[str, Any]:
        """List direct blockers and unresolved count for ticket_key."""
        ticket = self._require_ticket(ticket_key)
        blocker_items = self.repo.get_blockers(ticket["id"])
        unresolved = sum(1 for item in blocker_items if not item["resolved"])
        return {
            "ticket": {"key": ticket["key"]},
            "blockers": [
                {
                    "key": item["key"],
                    "title": item["title"],
                    "status": item["status"],
                    "resolved": item["resolved"],
                }
                for item in blocker_items
            ],
            "blocked": unresolved > 0,
            "unresolved_blocker_count": unresolved,
        }

    def blocked(self, ticket_key: str) -> Dict[str, Any]:
        """List direct downstream tickets blocked by ticket_key."""
        ticket = self._require_ticket(ticket_key)
        blocked_items = self.repo.get_blocked(ticket["id"])
        return {
            "ticket": {"key": ticket["key"]},
            "blocked": [
                {
                    "key": item["key"],
                    "title": item["title"],
                    "status": item["status"],
                    "resolved": item["resolved"],
                }
                for item in blocked_items
            ],
        }

    def history(self, ticket_key: str) -> Dict[str, Any]:
        """Return audit event history for ticket_key."""
        ticket = self._require_ticket(ticket_key)
        return {
            "ticket": {"key": ticket["key"]},
            "events": self.repo.list_events(ticket["id"]),
        }

    def tree(
        self,
        ticket_key: str,
        direction: str = DEFAULT_TREE_DIRECTION,
    ) -> Dict[str, Any]:
        """Build a cycle-safe dependency tree starting at ticket_key."""
        validate_enum(direction, TREE_DIRECTIONS, "direction")
        root = self._require_ticket(ticket_key)
        visited: Set[int] = set()

        def build_node(item: Dict[str, Any]) -> Dict[str, Any]:
            node_id = item["id"]
            if node_id in visited:
                return {
                    "key": item["key"],
                    "title": item["title"],
                    "status": item["status"],
                    "repeated": True,
                    "children": [],
                }
            visited.add(node_id)
            if direction == "blocked":
                neighbors = self.repo.get_blocked(node_id)
            else:
                neighbors = self.repo.get_blockers(node_id)

            return {
                "key": item["key"],
                "title": item["title"],
                "status": item["status"],
                "children": [build_node(neighbor) for neighbor in neighbors],
            }

        root_node = build_node(root)
        return {
            "root": {
                "key": root["key"],
                "title": root["title"],
                "status": root["status"],
            },
            "direction": direction,
            "nodes": [root_node],
        }

    def add_label(
        self, ticket_key: str, name: str, actor: Optional[str] = None
    ) -> Dict[str, Any]:
        """Attach a label to a ticket and record label.added if newly attached."""
        ticket = self._require_ticket(ticket_key)
        clean_name = require_non_empty(name, "label")
        added = self.repo.add_label(ticket["id"], clean_name)
        if added:
            self.repo.insert_event(
                ticket_id=ticket["id"],
                event_type=EVENT_LABEL_ADDED,
                actor=actor.strip() if actor and actor.strip() else None,
                new_value=clean_name,
            )
        return {
            "ticket": {"key": ticket["key"]},
            "label": clean_name,
            "added": added,
            "labels": self.repo.list_labels(ticket["id"]),
        }

    def remove_label(
        self, ticket_key: str, name: str, actor: Optional[str] = None
    ) -> Dict[str, Any]:
        """Detach a label from a ticket and record label.removed."""
        ticket = self._require_ticket(ticket_key)
        clean_name = require_non_empty(name, "label")
        removed = self.repo.remove_label(ticket["id"], clean_name)
        if not removed:
            raise NotFoundError(
                f"Label '{clean_name}' not found on ticket {ticket['key']}.",
                retryable=False,
            )
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_LABEL_REMOVED,
            actor=actor.strip() if actor and actor.strip() else None,
            old_value=clean_name,
        )
        return {
            "ticket": {"key": ticket["key"]},
            "label": clean_name,
            "removed": True,
            "labels": self.repo.list_labels(ticket["id"]),
        }

    def list_labels(self, ticket_key: Optional[str] = None) -> Dict[str, Any]:
        """List labels for one ticket or all labels across the database."""
        if ticket_key is not None:
            ticket = self._require_ticket(ticket_key)
            return {
                "ticket": {"key": ticket["key"]},
                "labels": self.repo.list_labels(ticket["id"]),
            }
        return {"labels": self.repo.list_labels(None)}

    def add_artifact(
        self,
        ticket_key: str,
        path: str,
        kind: Optional[str] = None,
        description: Optional[str] = None,
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach an artifact reference to a ticket."""
        ticket = self._require_ticket(ticket_key)
        clean_path = require_non_empty(path, "path")
        clean_actor = actor.strip() if actor and actor.strip() else None
        artifact = self.repo.add_artifact(
            ticket_id=ticket["id"],
            path=clean_path,
            kind=kind,
            description=description,
            created_by=clean_actor,
        )
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_ARTIFACT_ADDED,
            actor=clean_actor,
            new_value=clean_path,
            metadata={"artifact_id": artifact["id"], "kind": kind},
        )
        return artifact

    def list_artifacts(self, ticket_key: str) -> Dict[str, Any]:
        """List artifacts attached to a ticket."""
        ticket = self._require_ticket(ticket_key)
        return {
            "ticket": {"key": ticket["key"]},
            "artifacts": self.repo.list_artifacts(ticket["id"]),
        }

    def remove_artifact(
        self, ticket_key: str, artifact_id: int, actor: Optional[str] = None
    ) -> Dict[str, Any]:
        """Remove an artifact from a ticket."""
        ticket = self._require_ticket(ticket_key)
        removed = self.repo.remove_artifact(ticket["id"], artifact_id)
        if not removed:
            raise NotFoundError(
                f"Artifact {artifact_id} not found on ticket {ticket['key']}.",
                retryable=False,
            )
        self.repo.insert_event(
            ticket_id=ticket["id"],
            event_type=EVENT_ARTIFACT_REMOVED,
            actor=actor.strip() if actor and actor.strip() else None,
            old_value=str(artifact_id),
        )
        return {"ticket": {"key": ticket["key"]}, "artifact_id": artifact_id, "removed": True}

    def export_data(self) -> Dict[str, Any]:
        """Export a portable JSON-serializable snapshot of the database."""
        snapshot = self.repo.export_snapshot()
        return {
            "format_version": 2,
            "schema_version": SCHEMA_VERSION,
            "exported_at": utc_now(),
            **snapshot,
        }

    def import_data(self, snapshot: Any) -> Dict[str, Any]:
        """Validate and atomically import a portable JSON snapshot (format v1 or v2)."""
        if not isinstance(snapshot, dict):
            raise ValidationError("Import payload must be a JSON object.", retryable=False)

        fmt_version = snapshot.get("format_version")
        if fmt_version not in (1, 2):
            raise ValidationError(
                f"Unsupported export format_version: {fmt_version}",
                allowed_values=[1, 2],
                retryable=False,
            )

        tickets = snapshot.get("tickets")
        comments = snapshot.get("comments", [])
        events = snapshot.get("events", [])
        dependencies = snapshot.get("dependencies", [])
        artifacts = snapshot.get("artifacts", [])

        for field_name, field_value in (
            ("tickets", tickets),
            ("comments", comments),
            ("events", events),
            ("dependencies", dependencies),
            ("artifacts", artifacts),
        ):
            if not isinstance(field_value, list):
                raise ValidationError(
                    f"Import field '{field_name}' must be a list.",
                    retryable=False,
                )

        seen_keys: Set[str] = set()
        now = utc_now()
        normalized_tickets: List[Dict[str, Any]] = []
        for idx, item in enumerate(tickets):
            if not isinstance(item, dict):
                raise ValidationError(f"Ticket entry {idx} must be an object.", retryable=False)
            key = require_non_empty(item.get("key"), f"tickets[{idx}].key")
            if key in seen_keys:
                raise ValidationError(f"Duplicate ticket key in import file: {key}", retryable=False)
            if self.repo.get_ticket_by_key(key) is not None:
                raise ConflictError(
                    f"Ticket key already exists in database: {key}",
                    retryable=False,
                )
            seen_keys.add(key)

            title = require_non_empty(item.get("title"), f"tickets[{idx}].title")
            status = item.get("status", DEFAULT_STATUS)
            priority = item.get("priority", DEFAULT_PRIORITY)
            ticket_type = item.get("type", DEFAULT_TYPE)
            validate_enum(status, STATUSES, "status")
            validate_enum(priority, PRIORITIES, "priority")
            validate_enum(ticket_type, TICKET_TYPES, "type")
            raw_labels = item.get("labels") or []
            if not isinstance(raw_labels, list):
                raise ValidationError(f"tickets[{idx}].labels must be a list.", retryable=False)
            normalized_labels = [
                require_non_empty(lb, f"tickets[{idx}].labels") for lb in raw_labels
            ]
            normalized_tickets.append(
                {
                    "key": key,
                    "title": title,
                    "description": item.get("description"),
                    "status": status,
                    "priority": priority,
                    "type": ticket_type,
                    "assignee": item.get("assignee"),
                    "resolution": item.get("resolution"),
                    "lease_until": item.get("lease_until"),
                    "labels": normalized_labels,
                    "created_at": item.get("created_at") or now,
                    "updated_at": item.get("updated_at") or item.get("created_at") or now,
                    "closed_at": item.get("closed_at"),
                }
            )

        normalized_comments: List[Dict[str, Any]] = []
        for idx, comment in enumerate(comments):
            if not isinstance(comment, dict):
                raise ValidationError(f"Comment entry {idx} must be an object.", retryable=False)
            tkey = require_non_empty(comment.get("ticket_key"), f"comments[{idx}].ticket_key")
            if tkey not in seen_keys:
                raise ValidationError(f"Comment references missing ticket key: {tkey}", retryable=False)
            body = require_non_empty(comment.get("body"), f"comments[{idx}].body")
            normalized_comments.append(
                {
                    "ticket_key": tkey,
                    "author": comment.get("author"),
                    "body": body,
                    "created_at": comment.get("created_at") or now,
                }
            )

        normalized_events: List[Dict[str, Any]] = []
        for idx, event in enumerate(events):
            if not isinstance(event, dict):
                raise ValidationError(f"Event entry {idx} must be an object.", retryable=False)
            tkey = event.get("ticket_key")
            if tkey is not None and tkey not in seen_keys:
                raise ValidationError(f"Event references missing ticket key: {tkey}", retryable=False)
            etype = require_non_empty(event.get("event_type"), f"events[{idx}].event_type")
            normalized_events.append(
                {
                    "ticket_key": tkey,
                    "actor": event.get("actor"),
                    "event_type": etype,
                    "old_value": event.get("old_value"),
                    "new_value": event.get("new_value"),
                    "metadata": event.get("metadata"),
                    "created_at": event.get("created_at") or now,
                }
            )

        normalized_deps: List[Dict[str, Any]] = []
        seen_edges: Set[Tuple[str, str, str]] = set()
        adjacency: Dict[str, List[str]] = {}
        for idx, dep in enumerate(dependencies):
            if not isinstance(dep, dict):
                raise ValidationError(f"Dependency entry {idx} must be an object.", retryable=False)
            src = require_non_empty(dep.get("source"), f"dependencies[{idx}].source")
            dst = require_non_empty(dep.get("target"), f"dependencies[{idx}].target")
            ltype = dep.get("type", "blocks")
            validate_enum(ltype, LINK_TYPES, "link_type")
            if src not in seen_keys or dst not in seen_keys:
                raise ValidationError(
                    f"Dependency references missing ticket key: {src} -> {dst}",
                    retryable=False,
                )
            if src == dst:
                raise ValidationError("A ticket cannot block itself.", retryable=False)
            edge = (src, dst, ltype)
            if edge in seen_edges:
                raise DuplicateDependencyError(
                    f"Duplicate dependency in import file: {src} blocks {dst}.",
                    retryable=False,
                )
            # Detect cycles within imported graph
            stack = [dst]
            visited_nodes: Set[str] = set()
            while stack:
                curr = stack.pop()
                if curr == src:
                    raise CycleDetectedError(
                        "Import payload contains a dependency cycle.",
                        source=src,
                        target=dst,
                        retryable=False,
                    )
                if curr in visited_nodes:
                    continue
                visited_nodes.add(curr)
                stack.extend(adjacency.get(curr, ()))

            seen_edges.add(edge)
            adjacency.setdefault(src, []).append(dst)
            normalized_deps.append(
                {
                    "source": src,
                    "target": dst,
                    "type": ltype,
                    "note": dep.get("note"),
                    "created_at": dep.get("created_at") or now,
                    "created_by": dep.get("created_by"),
                }
            )

        normalized_artifacts: List[Dict[str, Any]] = []
        for idx, artifact in enumerate(artifacts):
            if not isinstance(artifact, dict):
                raise ValidationError(f"Artifact entry {idx} must be an object.", retryable=False)
            tkey = require_non_empty(artifact.get("ticket_key"), f"artifacts[{idx}].ticket_key")
            if tkey not in seen_keys:
                raise ValidationError(
                    f"Artifact references missing ticket key: {tkey}",
                    retryable=False,
                )
            normalized_artifacts.append(
                {
                    "ticket_key": tkey,
                    "path": artifact.get("path"),
                    "kind": artifact.get("kind"),
                    "description": artifact.get("description"),
                    "created_at": artifact.get("created_at") or now,
                    "created_by": artifact.get("created_by"),
                }
            )

        try:
            counts = self.repo.import_snapshot(
                normalized_tickets,
                normalized_comments,
                normalized_events,
                normalized_deps,
                normalized_artifacts,
            )
        except sqlite3.IntegrityError as exc:
            raise DatabaseError(f"Import violated database constraint: {exc}") from exc

        return {"imported": counts}

    def search_tickets(self, query: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Search tickets across title, description, and comments."""
        clean_query = require_non_empty(query, "query")
        if limit is not None and limit < 0:
            raise ValidationError("limit must be non-negative.", retryable=False)
        return self.repo.search_tickets(clean_query, limit=limit)

    def report(self) -> Dict[str, Any]:
        """Return aggregate summary counts across the ticket database."""
        return {"report": self.repo.get_report_counts()}

    def set_meta(self, key: str, value: str) -> Dict[str, Any]:
        """Set a project metadata key-value entry."""
        clean_key = require_non_empty(key, "key")
        self.repo.set_meta(clean_key, str(value))
        return {"meta": {clean_key: str(value)}}

    def get_meta(self, key: str) -> Dict[str, Any]:
        """Get a project metadata value or raise NotFoundError."""
        clean_key = require_non_empty(key, "key")
        value = self.repo.get_meta(clean_key)
        if value is None:
            raise NotFoundError(f"Metadata key '{clean_key}' not found.", retryable=False)
        return {"key": clean_key, "value": value}

    def list_meta(self) -> Dict[str, Any]:
        """List all project metadata entries."""
        return {"meta": self.repo.list_meta()}
