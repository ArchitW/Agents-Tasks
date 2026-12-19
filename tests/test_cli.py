"""Subprocess CLI integration tests covering commands, help text, and exit codes."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ticket as _ticket_pkg

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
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


class TestCLISubprocess(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db_path = self.workdir / "custom.db"

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_help_and_version_and_manifest_without_db(self) -> None:
        top_help = run_cli("--help", cwd=self.workdir)
        self.assertEqual(top_help.returncode, 0)
        for cmd in ("init", "create", "list", "show", "next", "claim", "manifest", "version"):
            self.assertIn(cmd, top_help.stdout)

        create_help = run_cli("create", "--help", cwd=self.workdir)
        self.assertEqual(create_help.returncode, 0)
        self.assertIn("--priority", create_help.stdout)

        version_res = run_cli("version", "--db", str(self.db_path), "--json", cwd=self.workdir)
        self.assertEqual(version_res.returncode, 0)
        version_data = json.loads(version_res.stdout)
        self.assertTrue(version_data["ok"])
        self.assertFalse(version_data["database"]["initialized"])
        self.assertFalse(self.db_path.exists())

        manifest_text = run_cli("manifest", cwd=self.workdir)
        self.assertEqual(manifest_text.returncode, 0)
        self.assertIn("ticket manifest --json", manifest_text.stdout)

    def test_missing_db_returns_exit_5_with_hint(self) -> None:
        text_res = run_cli("list", "--db", str(self.db_path), cwd=self.workdir)
        self.assertEqual(text_res.returncode, 5)
        self.assertIn("ticket init", text_res.stderr)

        json_res = run_cli("list", "--db", str(self.db_path), "--json", cwd=self.workdir)
        self.assertEqual(json_res.returncode, 5)
        data = json.loads(json_res.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"]["code"], "database_not_initialized")
        self.assertIn("ticket init", data["error"]["hint"])

    def test_end_to_end_cli_workflow_and_exit_codes(self) -> None:
        db = str(self.db_path)

        # Init (and verify global flags before subcommand)
        init_res = run_cli("--db", db, "init", "--json", cwd=self.workdir)
        self.assertEqual(init_res.returncode, 0)
        self.assertTrue(json.loads(init_res.stdout)["database"]["initialized"])

        # Create tickets
        c1 = run_cli("create", "Build DB", "--desc", "Schema v1", "--status", "ready", "--priority", "high", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(c1.returncode, 0)
        self.assertEqual(json.loads(c1.stdout)["ticket"]["key"], "T-1")

        c2 = run_cli("create", "Build CLI", "--status", "ready", "--priority", "urgent", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(c2.returncode, 0)
        self.assertEqual(json.loads(c2.stdout)["ticket"]["key"], "T-2")

        # Invalid enum -> exit 2
        bad_status = run_cli("create", "Bad", "--status", "nope", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(bad_status.returncode, 2)
        self.assertEqual(json.loads(bad_status.stdout)["error"]["code"], "invalid_status")

        # Unknown command -> exit 2
        bad_cmd = run_cli("frobnicate", "--json", cwd=self.workdir)
        self.assertEqual(bad_cmd.returncode, 2)
        self.assertFalse(json.loads(bad_cmd.stdout)["ok"])

        # Block T-1 -> T-2
        block_res = run_cli("block", "T-1", "T-2", "--note", "DB first", "--actor", "alice", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(block_res.returncode, 0)

        # Cycle T-2 -> T-1 -> exit 4
        cycle_res = run_cli("block", "T-2", "T-1", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(cycle_res.returncode, 4)
        self.assertEqual(json.loads(cycle_res.stdout)["error"]["code"], "cycle_detected")

        # Missing agent -> exit 7
        no_agent = run_cli("next", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(no_agent.returncode, 7)
        self.assertEqual(json.loads(no_agent.stdout)["error"]["code"], "invalid_actor")

        # Next picks T-1 (T-2 is blocked)
        next_res = run_cli("next", "--agent", "agent-a", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(next_res.returncode, 0)
        self.assertEqual(json.loads(next_res.stdout)["ticket"]["key"], "T-1")

        # Claiming blocked T-2 -> exit 6
        claim_blocked = run_cli("claim", "T-2", "--agent", "agent-a", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(claim_blocked.returncode, 6)
        self.assertEqual(json.loads(claim_blocked.stdout)["error"]["code"], "ticket_blocked")

        # Claim T-1
        claim_ok = run_cli("claim", "T-1", "--agent", "agent-a", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(claim_ok.returncode, 0)
        self.assertEqual(json.loads(claim_ok.stdout)["ticket"]["status"], "doing")

        # Claim T-1 as another agent -> exit 4
        claim_conflict = run_cli("claim", "T-1", "--agent", "agent-b", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(claim_conflict.returncode, 4)
        self.assertEqual(json.loads(claim_conflict.stdout)["error"]["code"], "already_claimed")

        # Comment, show, close T-1
        comment_res = run_cli("comment", "T-1", "Done coding", "--author", "agent-a", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(comment_res.returncode, 0)

        show_res = run_cli("show", "T-1", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(show_res.returncode, 0)
        show_data = json.loads(show_res.stdout)
        self.assertEqual(len(show_data["comments"]), 1)

        close_res = run_cli("close", "T-1", "--resolution", "Shipped", "--actor", "agent-a", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(close_res.returncode, 0)
        self.assertEqual(json.loads(close_res.stdout)["ticket"]["status"], "done")

        # Not found -> exit 3
        nf = run_cli("show", "T-999", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(nf.returncode, 3)
        self.assertEqual(json.loads(nf.stdout)["error"]["code"], "not_found")

        # Tree text rendering
        tree_res = run_cli("tree", "T-1", "--db", db, cwd=self.workdir)
        self.assertEqual(tree_res.returncode, 0)
        self.assertIn("T-1", tree_res.stdout)
        self.assertIn("T-2", tree_res.stdout)

        # Next with no remaining work after closing T-2
        run_cli("close", "T-2", "--resolution", "Done", "--db", db, cwd=self.workdir)
        empty_next = run_cli("next", "--agent", "agent-a", "--explain", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(empty_next.returncode, 0)
        empty_data = json.loads(empty_next.stdout)
        self.assertIsNone(empty_data["ticket"])
        self.assertIn("explanation", empty_data)

    def test_additional_error_paths(self) -> None:
        db = str(self.db_path)
        run_cli("init", "--db", db, cwd=self.workdir)
        run_cli("create", "Work item", "--status", "ready", "--db", db, cwd=self.workdir)

        no_cmd = run_cli("--json", cwd=self.workdir)
        self.assertEqual(no_cmd.returncode, 2)
        self.assertFalse(json.loads(no_cmd.stdout)["ok"])

        bad_blocked = run_cli("list", "--blocked", "maybe", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(bad_blocked.returncode, 2)
        self.assertEqual(json.loads(bad_blocked.stdout)["error"]["code"], "validation_error")

        claim_no_agent = run_cli("claim", "T-1", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(claim_no_agent.returncode, 7)
        self.assertEqual(json.loads(claim_no_agent.stdout)["error"]["code"], "invalid_actor")

        run_cli("claim", "T-1", "--agent", "agent-a", "--db", db, cwd=self.workdir)
        bad_release = run_cli("release", "T-1", "--agent", "agent-b", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(bad_release.returncode, 4)
        self.assertEqual(json.loads(bad_release.stdout)["error"]["code"], "conflict")

        bad_reopen = run_cli("reopen", "T-1", "--status", "doing", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(bad_reopen.returncode, 2)
        self.assertEqual(json.loads(bad_reopen.stdout)["error"]["code"], "invalid_status")

        unblock_missing = run_cli("unblock", "T-1", "T-1", "--db", db, "--json", cwd=self.workdir)
        self.assertEqual(unblock_missing.returncode, 3)
        self.assertEqual(json.loads(unblock_missing.stdout)["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
