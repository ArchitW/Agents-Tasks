"""Tests for v2.0 schema upgrade, WAL mode, labels, artifacts, and claim leases."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ticket as _ticket_pkg
from ticket.constants import SCHEMA_VERSION
from ticket.db import connect, get_schema_version, init_database, migrate, migrate_to_1
from ticket.errors import AlreadyClaimedError, ConflictError, NotFoundError, ValidationError
from ticket.repository import TicketRepository
from ticket.service import TicketService

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"


def _run_cli(args, cwd: Path):
    env = os.environ.copy()
    if Path(_ticket_pkg.__file__).resolve().parent.parent == SRC_ROOT:
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "ticket", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


class TestV20SchemaAndClaims(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db_path = self.workdir / "v2.db"

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_v1_to_v2_migration_and_wal_mode(self) -> None:
        conn = connect(self.db_path)
        try:
            migrate_to_1(conn)
            self.assertEqual(get_schema_version(conn), 1)
            self.assertEqual(migrate(conn), SCHEMA_VERSION)
            self.assertEqual(get_schema_version(conn), 2)
        finally:
            conn.close()

        wal_db = self.workdir / "wal.db"
        res = _run_cli(["init", "--wal", "--db", str(wal_db), "--json"], self.workdir)
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertEqual(data["database"]["journal_mode"], "wal")
        self.assertEqual(data["database"]["schema_version"], 2)

    def test_labels_artifacts_and_export_v2(self) -> None:
        init_database(self.db_path)
        conn = connect(self.db_path)
        try:
            svc = TicketService(TicketRepository(conn))
            svc.create_ticket("T1", status="ready")
            svc.create_ticket("T2", status="ready")

            added = svc.add_label("T-1", "backend", actor="alice")
            self.assertTrue(added["added"])
            self.assertFalse(svc.add_label("T-1", "backend")["added"])
            svc.add_label("T-1", "urgent-fix")

            filtered = svc.list_tickets(label="backend")
            self.assertEqual([t["key"] for t in filtered], ["T-1"])

            art = svc.add_artifact("T-1", "./patch.diff", kind="patch", description="fix", actor="alice")
            self.assertEqual(art["kind"], "patch")

            shown = svc.show_ticket("T-1")
            self.assertEqual(shown["labels"], ["backend", "urgent-fix"])
            self.assertEqual(len(shown["artifacts"]), 1)

            snap = svc.export_data()
            self.assertEqual(snap["format_version"], 2)
            self.assertEqual(len(snap["artifacts"]), 1)

            svc.remove_label("T-1", "backend", actor="alice")
            with self.assertRaises(NotFoundError):
                svc.remove_label("T-1", "backend")
            svc.remove_artifact("T-1", art["id"], actor="alice")
            with self.assertRaises(NotFoundError):
                svc.remove_artifact("T-1", art["id"])
        finally:
            conn.close()

        # Import v2 snapshot into fresh DB
        fresh = self.workdir / "fresh.db"
        init_database(fresh)
        conn2 = connect(fresh)
        try:
            svc2 = TicketService(TicketRepository(conn2))
            imp = svc2.import_data(snap)
            self.assertEqual(imp["imported"]["labels"], 2)
            self.assertEqual(imp["imported"]["artifacts"], 1)
            self.assertEqual(svc2.show_ticket("T-1")["labels"], ["backend", "urgent-fix"])
        finally:
            conn2.close()

    def test_claim_lease_heartbeat_and_expired_reclaim(self) -> None:
        init_database(self.db_path)
        conn = connect(self.db_path)
        try:
            svc = TicketService(TicketRepository(conn))
            svc.create_ticket("Leased", status="ready")

            with self.assertRaises(ValidationError):
                svc.claim_ticket("T-1", "agent-a", lease="0s")

            claimed = svc.claim_ticket("T-1", "agent-a", lease="10m")
            self.assertIsNotNone(claimed["lease_until"])

            # Active lease blocks other agent
            with self.assertRaises(AlreadyClaimedError):
                svc.claim_ticket("T-1", "agent-b", lease="10m")

            # Heartbeat by wrong agent fails
            with self.assertRaises(ConflictError):
                svc.heartbeat_ticket("T-1", "agent-b", lease="15m")

            # Heartbeat by owning agent extends lease
            hb = svc.heartbeat_ticket("T-1", "agent-a", lease="1h")
            self.assertGreaterEqual(hb["lease_until"], claimed["lease_until"])

            # Expire lease manually and reclaim as agent-b
            with conn:
                conn.execute("UPDATE tickets SET lease_until = '2020-01-01T00:00:00Z' WHERE key = 'T-1'")
            reclaimed = svc.claim_ticket("T-1", "agent-b", lease="15m")
            self.assertEqual(reclaimed["assignee"], "agent-b")

            # Release clears lease_until
            released = svc.release_ticket("T-1", agent="agent-b")
            self.assertIsNone(released["lease_until"])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
