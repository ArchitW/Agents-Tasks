"""Unit and CLI tests for structured exceptions and corrupt-database handling."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ticket as _ticket_pkg
from ticket.errors import (
    AlreadyClaimedError,
    BlockedError,
    ConflictError,
    CycleDetectedError,
    DatabaseError,
    DatabaseNotInitializedError,
    DuplicateDependencyError,
    InvalidActorError,
    NotFoundError,
    TicketError,
    ValidationError,
)
from ticket.output import error_response

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"


class TestStructuredErrors(unittest.TestCase):
    def test_all_error_classes_have_contract_exit_codes_and_envelopes(self) -> None:
        cases = [
            (TicketError("boom"), "error", 1),
            (ValidationError("bad input", hint="fix it"), "validation_error", 2),
            (NotFoundError("missing"), "not_found", 3),
            (ConflictError("conflict"), "conflict", 4),
            (CycleDetectedError("cycle", source="T-2", target="T-1"), "cycle_detected", 4),
            (DuplicateDependencyError("dup"), "duplicate_dependency", 4),
            (AlreadyClaimedError("claimed", assignee="agent-a"), "already_claimed", 4),
            (DatabaseError("db fail"), "database_error", 5),
            (DatabaseNotInitializedError("not init", hint="Run: ticket init"), "database_not_initialized", 5),
            (BlockedError("blocked", blockers=[{"key": "T-1"}]), "ticket_blocked", 6),
            (InvalidActorError("no agent"), "invalid_actor", 7),
        ]
        for exc, expected_code, expected_exit in cases:
            self.assertEqual(exc.code, expected_code)
            self.assertEqual(exc.exit_code, expected_exit)
            env = error_response(exc)
            self.assertFalse(env["ok"])
            self.assertEqual(env["error"]["code"], expected_code)
            self.assertEqual(env["error"]["message"], exc.message)

        cycle_env = CycleDetectedError("cycle", source="T-2", target="T-1", retryable=False).to_envelope()
        self.assertFalse(cycle_env["error"]["retryable"])
        self.assertEqual(cycle_env["error"]["details"], {"source": "T-2", "target": "T-1"})

    def test_corrupt_database_cli_returns_exit_5_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            corrupt = Path(tmpdir) / "corrupt.db"
            corrupt.write_bytes(b"corrupt non-sqlite payload")
            env = os.environ.copy()
            if Path(_ticket_pkg.__file__).resolve().parent.parent == SRC_ROOT:
                existing = env.get("PYTHONPATH")
                env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)

            ver = subprocess.run(
                [sys.executable, "-m", "ticket", "version", "--db", str(corrupt), "--json"],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(ver.returncode, 0)
            ver_data = json.loads(ver.stdout)
            self.assertTrue(ver_data["ok"])
            self.assertFalse(ver_data["database"]["initialized"])

            lst = subprocess.run(
                [sys.executable, "-m", "ticket", "list", "--db", str(corrupt), "--json"],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(lst.returncode, 5)
            lst_data = json.loads(lst.stdout)
            self.assertFalse(lst_data["ok"])
            self.assertEqual(lst_data["error"]["code"], "database_error")
            self.assertNotIn("Traceback", lst.stderr)
            self.assertNotIn("Traceback", lst.stdout)


if __name__ == "__main__":
    unittest.main()
