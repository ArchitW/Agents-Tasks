"""Tests for --desc-file, --desc-stdin, export, and import."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ticket as _ticket_pkg

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"


def _run_cli(args, cwd: Path, stdin_text=None):
    env = os.environ.copy()
    if Path(_ticket_pkg.__file__).resolve().parent.parent == SRC_ROOT:
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "ticket", *args],
        cwd=str(cwd),
        env=env,
        input=stdin_text,
        capture_output=True,
        text=True,
    )


class TestErgonomicsAndPortability(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db = str(self.workdir / "main.db")
        _run_cli(["init", "--db", self.db], self.workdir)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_desc_file_and_desc_stdin_and_conflicts(self) -> None:
        desc_path = self.workdir / "body.md"
        multiline = "Line 1\nLine 2 with 'quotes' and \"double\"\n"
        desc_path.write_text(multiline, encoding="utf-8")

        c_file = _run_cli(
            ["create", "From file", "--desc-file", str(desc_path), "--db", self.db, "--json"],
            self.workdir,
        )
        self.assertEqual(c_file.returncode, 0)
        self.assertEqual(json.loads(c_file.stdout)["ticket"]["description"], multiline)

        c_stdin = _run_cli(
            ["create", "From stdin", "--desc-stdin", "--db", self.db, "--json"],
            self.workdir,
            stdin_text="Alpha\nBeta\n",
        )
        self.assertEqual(c_stdin.returncode, 0)
        self.assertEqual(json.loads(c_stdin.stdout)["ticket"]["description"], "Alpha\nBeta\n")

        u_stdin = _run_cli(
            ["update", "T-1", "--desc-stdin", "--db", self.db, "--json"],
            self.workdir,
            stdin_text="Updated\nBody",
        )
        self.assertEqual(u_stdin.returncode, 0)
        self.assertEqual(json.loads(u_stdin.stdout)["ticket"]["description"], "Updated\nBody")

        # Conflicting description flags -> exit 2
        conflict = _run_cli(
            ["create", "Conflict", "--desc", "a", "--desc-stdin", "--db", self.db, "--json"],
            self.workdir,
            stdin_text="b",
        )
        self.assertEqual(conflict.returncode, 2)
        self.assertEqual(json.loads(conflict.stdout)["error"]["code"], "validation_error")

        # Missing file -> exit 2
        missing = _run_cli(
            ["create", "Missing", "--desc-file", str(self.workdir / "nope.md"), "--db", self.db, "--json"],
            self.workdir,
        )
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(json.loads(missing.stdout)["error"]["code"], "validation_error")

    def test_export_and_import_round_trip_and_errors(self) -> None:
        _run_cli(["create", "DB", "--status", "ready", "--priority", "high", "--db", self.db], self.workdir)
        _run_cli(["create", "API", "--status", "ready", "--db", self.db], self.workdir)
        _run_cli(["block", "T-1", "T-2", "--note", "first", "--db", self.db], self.workdir)
        _run_cli(["comment", "T-1", "Started", "--author", "agent-a", "--db", self.db], self.workdir)

        exp = _run_cli(["export", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(exp.returncode, 0)
        snapshot = json.loads(exp.stdout)
        self.assertEqual(snapshot["format_version"], 2)
        self.assertEqual(len(snapshot["tickets"]), 2)
        self.assertEqual(len(snapshot["comments"]), 1)
        self.assertEqual(len(snapshot["dependencies"]), 1)

        snap_file = self.workdir / "snapshot.json"
        snap_file.write_text(json.dumps(snapshot), encoding="utf-8")

        # Import into duplicate DB fails with conflict (exit 4)
        dup = _run_cli(["import", str(snap_file), "--db", self.db, "--json"], self.workdir)
        self.assertEqual(dup.returncode, 4)

        # Import into fresh DB succeeds and preserves state
        fresh = str(self.workdir / "fresh.db")
        _run_cli(["init", "--db", fresh], self.workdir)
        imp = _run_cli(["import", str(snap_file), "--db", fresh, "--json"], self.workdir)
        self.assertEqual(imp.returncode, 0)
        self.assertEqual(json.loads(imp.stdout)["imported"]["tickets"], 2)

        show_t2 = _run_cli(["show", "T-2", "--db", fresh, "--json"], self.workdir)
        self.assertEqual(show_t2.returncode, 0)
        t2 = json.loads(show_t2.stdout)
        self.assertTrue(t2["ticket"]["blocked"])
        self.assertEqual(t2["blockers"][0]["key"], "T-1")

        # Bad version rejected (exit 2)
        bad_ver = self.workdir / "bad_ver.json"
        bad_ver.write_text(json.dumps({"format_version": 99, "tickets": []}), encoding="utf-8")
        bad_res = _run_cli(["import", str(bad_ver), "--db", fresh, "--json"], self.workdir)
        self.assertEqual(bad_res.returncode, 2)

        # Invalid JSON rejected (exit 2)
        bad_json = self.workdir / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        bad_json_res = _run_cli(["import", str(bad_json), "--db", fresh, "--json"], self.workdir)
        self.assertEqual(bad_json_res.returncode, 2)

        # Cycle inside import rejected (exit 4)
        cyc_file = self.workdir / "cycle.json"
        cyc_file.write_text(
            json.dumps(
                {
                    "format_version": 1,
                    "tickets": [
                        {"key": "T-10", "title": "A"},
                        {"key": "T-11", "title": "B"},
                    ],
                    "dependencies": [
                        {"source": "T-10", "target": "T-11"},
                        {"source": "T-11", "target": "T-10"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        cyc_res = _run_cli(["import", str(cyc_file), "--db", fresh, "--json"], self.workdir)
        self.assertEqual(cyc_res.returncode, 4)
        self.assertEqual(json.loads(cyc_res.stdout)["error"]["code"], "cycle_detected")


if __name__ == "__main__":
    unittest.main()
