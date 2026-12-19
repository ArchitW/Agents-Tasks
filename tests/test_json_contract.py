"""JSON contract tests verifying every stable command envelope and manifest."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ticket as _ticket_pkg

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"

EXPECTED_COMMANDS = {
    "init",
    "version",
    "manifest",
    "create",
    "list",
    "show",
    "update",
    "comment",
    "close",
    "reopen",
    "next",
    "claim",
    "release",
    "block",
    "unblock",
    "blockers",
    "blocked",
    "tree",
    "history",
    "export",
    "import",
    "heartbeat",
    "label",
    "artifact",
    "search",
    "report",
    "meta",
    "git-link",
    "completion",
}


def run_json(*args: str, cwd: Path):
    env = os.environ.copy()
    if Path(_ticket_pkg.__file__).resolve().parent.parent == SRC_ROOT:
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    proc = subprocess.run(
        [sys.executable, "-m", "ticket", *args, "--json"],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout)
    return proc.returncode, payload


class TestJSONContract(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db = str(self.workdir / "contract.db")

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_all_stable_commands_match_contract(self) -> None:
        code, init_data = run_json("init", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertTrue(init_data["ok"])
        self.assertIn("database", init_data)

        code, ver_data = run_json("version", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "tool", "version", "schema_version", "database"):
            self.assertIn(key, ver_data)

        code, manifest = run_json("manifest", cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in (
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
        ):
            self.assertIn(key, manifest)
        manifest_names = {cmd["name"] for cmd in manifest["commands"]}
        self.assertEqual(manifest_names, EXPECTED_COMMANDS)
        for cmd in manifest["commands"]:
            for field in (
                "name",
                "summary",
                "usage",
                "category",
                "requires_database",
                "supports_json",
                "arguments",
                "options",
                "examples",
                "success_response",
                "errors",
                "exit_codes",
            ):
                self.assertIn(field, cmd)

        code, c1 = run_json("create", "First", "--status", "ready", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertTrue(c1["ok"])
        self.assertIn("ticket", c1)

        code, c2 = run_json("create", "Second", "--status", "ready", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertTrue(c2["ok"])

        code, lst = run_json("list", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertTrue(lst["ok"])
        self.assertIn("tickets", lst)
        self.assertIn("blocked", lst["tickets"][0])
        self.assertIn("unresolved_blocker_count", lst["tickets"][0])

        code, show = run_json("show", "T-1", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "ticket", "comments", "blockers", "blocked", "events"):
            self.assertIn(key, show)

        code, upd = run_json("update", "T-1", "--priority", "high", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "ticket", "changes"):
            self.assertIn(key, upd)

        code, cmt = run_json("comment", "T-1", "Note", "--author", "agent-a", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("comment", cmt)

        code, blk = run_json("block", "T-1", "T-2", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("dependency", blk)

        code, blockers = run_json("blockers", "T-2", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "ticket", "blockers", "blocked", "unresolved_blocker_count"):
            self.assertIn(key, blockers)

        code, blocked = run_json("blocked", "T-1", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "ticket", "blocked"):
            self.assertIn(key, blocked)

        code, tree = run_json("tree", "T-1", "--direction", "blocked", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "root", "direction", "nodes"):
            self.assertIn(key, tree)

        code, hist = run_json("history", "T-1", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        for key in ("ok", "ticket", "events"):
            self.assertIn(key, hist)

        code, nxt = run_json("next", "--agent", "agent-a", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("ticket", nxt)

        code, clm = run_json("claim", "T-1", "--agent", "agent-a", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("ticket", clm)

        code, rel = run_json("release", "T-1", "--agent", "agent-a", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("ticket", rel)

        code, unblk = run_json("unblock", "T-1", "T-2", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("dependency", unblk)
        self.assertTrue(unblk["dependency"]["removed"])

        code, cls = run_json("close", "T-1", "--resolution", "ok", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("ticket", cls)

        code, reo = run_json("reopen", "T-1", "--status", "ready", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("ticket", reo)

        export_file = self.workdir / "export.json"
        code, exp = run_json("export", "--output", str(export_file), "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("counts", exp)

        fresh_db = str(self.workdir / "fresh.db")
        run_json("init", "--db", fresh_db, cwd=self.workdir)
        code, imp = run_json("import", str(export_file), "--db", fresh_db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("imported", imp)

        code, clm2 = run_json("claim", "T-1", "--agent", "agent-a", "--lease", "10m", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("lease_until", clm2["ticket"])

        code, hb = run_json("heartbeat", "T-1", "--agent", "agent-a", "--lease", "30m", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("ticket", hb)

        code, lbl = run_json("label", "add", "T-1", "backend", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("labels", lbl)

        code, art = run_json("artifact", "add", "T-1", "./patch.diff", "--kind", "patch", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 0)
        self.assertIn("artifact", art)

    def test_error_envelope_shape(self) -> None:
        code, err = run_json("show", "T-404", "--db", self.db, cwd=self.workdir)
        self.assertEqual(code, 5)
        self.assertFalse(err["ok"])
        self.assertIn("error", err)
        self.assertIn("code", err["error"])
        self.assertIn("message", err["error"])


if __name__ == "__main__":
    unittest.main()
