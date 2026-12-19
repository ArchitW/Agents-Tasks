"""Unit tests for TicketRepository, TicketService, dependencies, and workflows."""

import tempfile
import unittest
from pathlib import Path

from ticket.db import connect, init_database
from ticket.errors import (
    AlreadyClaimedError,
    BlockedError,
    ConflictError,
    CycleDetectedError,
    DuplicateDependencyError,
    InvalidActorError,
    NotFoundError,
    ValidationError,
)
from ticket.repository import TicketRepository
from ticket.service import TicketService


class TestTicketService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "tickets.db"
        init_database(self.db_path)
        self.conn = connect(self.db_path)
        self.repo = TicketRepository(self.conn)
        self.service = TicketService(self.repo)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmpdir.cleanup()

    def test_create_ticket_defaults_and_key_generation(self) -> None:
        first = self.service.create_ticket("First ticket", actor="alice")
        second = self.service.create_ticket("Second ticket")
        self.assertEqual(first["key"], "T-1")
        self.assertEqual(second["key"], "T-2")
        self.assertEqual(first["status"], "open")
        self.assertEqual(first["priority"], "normal")
        self.assertEqual(first["type"], "task")
        self.assertFalse(first["blocked"])
        self.assertEqual(first["unresolved_blocker_count"], 0)

        events = self.service.history("T-1")["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event_type"], "ticket.created")
        self.assertEqual(events[0]["actor"], "alice")

    def test_create_ticket_validation_errors(self) -> None:
        with self.assertRaises(ValidationError):
            self.service.create_ticket("   ")
        with self.assertRaises(ValidationError) as status_err:
            self.service.create_ticket("Bad status", status="started")
        self.assertEqual(status_err.exception.code, "invalid_status")
        with self.assertRaises(ValidationError) as pri_err:
            self.service.create_ticket("Bad priority", priority="critical")
        self.assertEqual(pri_err.exception.code, "invalid_priority")
        with self.assertRaises(ValidationError) as type_err:
            self.service.create_ticket("Bad type", type_="story")
        self.assertEqual(type_err.exception.code, "invalid_type")

    def test_update_ticket_and_events(self) -> None:
        self.service.create_ticket("Original")
        with self.assertRaises(ValidationError):
            self.service.update_ticket("T-1")
        with self.assertRaises(ValidationError):
            self.service.update_ticket("T-1", assignee="a", clear_assignee=True)

        result = self.service.update_ticket(
            "T-1",
            title="Renamed",
            priority="urgent",
            status="ready",
            assignee="agent-a",
            actor="alice",
        )
        self.assertEqual(result["ticket"]["title"], "Renamed")
        self.assertEqual(result["ticket"]["priority"], "urgent")
        self.assertEqual(result["ticket"]["status"], "ready")
        self.assertEqual(result["ticket"]["assignee"], "agent-a")
        changed_fields = {c["field"] for c in result["changes"]}
        self.assertEqual(changed_fields, {"title", "priority", "status", "assignee"})

        cleared = self.service.update_ticket("T-1", clear_assignee=True, actor="alice")
        self.assertIsNone(cleared["ticket"]["assignee"])

        event_types = [e["event_type"] for e in self.service.history("T-1")["events"]]
        self.assertIn("ticket.updated", event_types)
        self.assertIn("ticket.status_changed", event_types)
        self.assertIn("ticket.priority_changed", event_types)
        self.assertIn("ticket.assigned", event_types)

    def test_comments_and_show(self) -> None:
        self.service.create_ticket("With comments")
        with self.assertRaises(ValidationError):
            self.service.add_comment("T-1", "   ")
        with self.assertRaises(NotFoundError):
            self.service.add_comment("T-999", "hello")

        comment = self.service.add_comment("T-1", "Investigating.", author="agent-a")
        self.assertEqual(comment["author"], "agent-a")
        detail = self.service.show_ticket("T-1")
        self.assertEqual(len(detail["comments"]), 1)
        self.assertEqual(detail["comments"][0]["body"], "Investigating.")
        self.assertIn("comment.added", [e["event_type"] for e in detail["events"]])

    def test_list_filters_and_sorting(self) -> None:
        self.service.create_ticket("Low open", priority="low", status="open")
        self.service.create_ticket("Urgent ready", priority="urgent", status="ready", type_="bug")
        self.service.create_ticket("High ready", priority="high", status="ready", assignee="agent-a")

        all_tickets = self.service.list_tickets()
        self.assertEqual([t["key"] for t in all_tickets], ["T-2", "T-3", "T-1"])

        ready_bugs = self.service.list_tickets(status="ready", type_="bug")
        self.assertEqual([t["key"] for t in ready_bugs], ["T-2"])

        limited = self.service.list_tickets(limit=2)
        self.assertEqual(len(limited), 2)

        by_assignee = self.service.list_tickets(assignee="agent-a")
        self.assertEqual([t["key"] for t in by_assignee], ["T-3"])

    def test_dependencies_cycles_and_blocked_state(self) -> None:
        self.service.create_ticket("A", status="ready")
        self.service.create_ticket("B", status="ready")
        self.service.create_ticket("C", status="ready")

        # Self dependency rejected
        with self.assertRaises(ValidationError):
            self.service.add_block("T-1", "T-1")

        # Add A -> B -> C
        dep = self.service.add_block("T-1", "T-2", note="seq", actor="alice")
        self.assertEqual(dep["source"], "T-1")
        self.assertEqual(dep["target"], "T-2")
        self.assertEqual(dep["note"], "seq")

        # Duplicate rejected
        with self.assertRaises(DuplicateDependencyError):
            self.service.add_block("T-1", "T-2")

        self.service.add_block("T-2", "T-3")

        # Cycle C -> A rejected
        with self.assertRaises(CycleDetectedError):
            self.service.add_block("T-3", "T-1")

        # Blocked state surfaced without mutating stored status
        t2 = self.service.show_ticket("T-2")["ticket"]
        self.assertEqual(t2["status"], "ready")
        self.assertTrue(t2["blocked"])
        self.assertEqual(t2["unresolved_blocker_count"], 1)

        blocked_list = self.service.list_tickets(blocked=True)
        self.assertEqual({t["key"] for t in blocked_list}, {"T-2", "T-3"})
        unblocked_list = self.service.list_tickets(blocked=False)
        self.assertEqual({t["key"] for t in unblocked_list}, {"T-1"})

        # Close A -> B becomes unblocked, C still blocked by B
        self.service.close_ticket("T-1", resolution="Done", actor="alice")
        t2_after = self.service.show_ticket("T-2")["ticket"]
        self.assertFalse(t2_after["blocked"])
        self.assertEqual(t2_after["unresolved_blocker_count"], 0)
        self.assertTrue(self.service.blockers("T-2")["blockers"][0]["resolved"])
        self.assertEqual(self.service.blocked("T-1")["blocked"][0]["key"], "T-2")

        # Unblock B -> C
        removed = self.service.remove_block("T-2", "T-3", actor="alice")
        self.assertTrue(removed["removed"])
        with self.assertRaises(NotFoundError):
            self.service.remove_block("T-2", "T-3")

    def test_tree_diamond_marks_repeated_nodes(self) -> None:
        self.service.create_ticket("Root")
        self.service.create_ticket("Left")
        self.service.create_ticket("Right")
        self.service.create_ticket("Leaf")
        self.service.add_block("T-1", "T-2")
        self.service.add_block("T-1", "T-3")
        self.service.add_block("T-2", "T-4")
        self.service.add_block("T-3", "T-4")

        downstream = self.service.tree("T-1", direction="blocked")
        root_children = downstream["nodes"][0]["children"]
        leaf_nodes = [
            child["children"][0] for child in root_children if child["children"]
        ]
        self.assertEqual(len(leaf_nodes), 2)
        self.assertFalse(leaf_nodes[0].get("repeated", False))
        self.assertTrue(leaf_nodes[1].get("repeated", False))

        upstream = self.service.tree("T-4", direction="blockers")
        self.assertEqual(upstream["root"]["key"], "T-4")
        self.assertEqual(len(upstream["nodes"][0]["children"]), 2)

        with self.assertRaises(ValidationError):
            self.service.tree("T-1", direction="sideways")

    def test_next_claim_release_close_reopen_workflow(self) -> None:
        self.service.create_ticket("Blocker", status="ready", priority="normal")
        self.service.create_ticket("Blocked high", status="ready", priority="urgent")
        self.service.create_ticket("Other agent", status="ready", priority="urgent", assignee="agent-b")
        self.service.add_block("T-1", "T-2")

        with self.assertRaises(InvalidActorError):
            self.service.next_ticket(None)
        with self.assertRaises(InvalidActorError):
            self.service.claim_ticket("T-1", "   ")

        # T-1 is only actionable ticket for agent-a
        nxt = self.service.next_ticket("agent-a")
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt["key"], "T-1")

        # Claiming blocked T-2 fails with exit 6
        with self.assertRaises(BlockedError) as blocked_exc:
            self.service.claim_ticket("T-2", "agent-a")
        self.assertEqual(blocked_exc.exception.exit_code, 6)
        self.assertEqual(blocked_exc.exception.details["blockers"][0]["key"], "T-1")

        # Claiming T-3 assigned to agent-b fails with AlreadyClaimedError (exit 4)
        with self.assertRaises(AlreadyClaimedError) as claimed_exc:
            self.service.claim_ticket("T-3", "agent-a")
        self.assertEqual(claimed_exc.exception.exit_code, 4)

        # Claim T-1
        claimed = self.service.claim_ticket("T-1", "agent-a")
        self.assertEqual(claimed["status"], "doing")
        self.assertEqual(claimed["assignee"], "agent-a")

        # No actionable ticket left for agent-a
        self.assertIsNone(self.service.next_ticket("agent-a"))
        summary = self.service.explain_next("agent-a")
        self.assertEqual(summary["ready_blocked"], 1)
        self.assertEqual(summary["assigned_to_other"], 1)

        # Release with wrong agent rejected
        with self.assertRaises(ConflictError):
            self.service.release_ticket("T-1", agent="agent-b")

        # Release with owning agent moves doing -> ready
        released = self.service.release_ticket("T-1", agent="agent-a")
        self.assertIsNone(released["assignee"])
        self.assertEqual(released["status"], "ready")

        # Cannot reopen non-closed ticket
        with self.assertRaises(ConflictError):
            self.service.reopen_ticket("T-1")

        # Close T-1 -> unblocks T-2
        closed = self.service.close_ticket("T-1", resolution="Finished", actor="agent-a")
        self.assertEqual(closed["status"], "done")
        self.assertIsNotNone(closed["closed_at"])
        self.assertEqual(closed["resolution"], "Finished")

        # Cannot claim closed ticket
        with self.assertRaises(ConflictError):
            self.service.claim_ticket("T-1", "agent-a")

        # Next ticket is now T-2
        self.assertEqual(self.service.next_ticket("agent-a")["key"], "T-2")

        # Reopen T-1 as ready clears closed_at
        reopened = self.service.reopen_ticket("T-1", status="ready", actor="alice")
        self.assertEqual(reopened["status"], "ready")
        self.assertIsNone(reopened["closed_at"])

        with self.assertRaises(ValidationError):
            self.service.reopen_ticket("T-1", status="doing")


if __name__ == "__main__":
    unittest.main()
