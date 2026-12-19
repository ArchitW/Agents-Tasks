"""Tests for V20-004 (search), V20-008 (markdown export & report), V20-011 (meta & git-link), V20-012 (dot & mermaid)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ticket as _ticket_pkg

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


class TestV20SearchReportsGitViz(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db = str(self.workdir / "v2.db")
        _run_cli(["init", "--db", self.db], self.workdir)
        _run_cli(["create", "Auth login bug", "--desc", "Fix 100% token check", "--status", "ready", "--priority", "high", "--db", self.db], self.workdir)
        _run_cli(["create", "Dashboard UI", "--status", "ready", "--db", self.db], self.workdir)
        _run_cli(["comment", "T-2", "Depends on login redirect", "--author", "alice", "--db", self.db], self.workdir)
        _run_cli(["block", "T-1", "T-2", "--db", self.db], self.workdir)
        _run_cli(["label", "add", "T-1", "security", "--db", self.db], self.workdir)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_search_matches_title_description_comment_and_escapes_wildcards(self) -> None:
        r_login = _run_cli(["search", "login", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(r_login.returncode, 0)
        self.assertEqual({t["key"] for t in json.loads(r_login.stdout)["tickets"]}, {"T-1", "T-2"})

        r_pct = _run_cli(["search", "100%", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(r_pct.returncode, 0)
        self.assertEqual([t["key"] for t in json.loads(r_pct.stdout)["tickets"]], ["T-1"])

        r_empty = _run_cli(["search", "   ", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(r_empty.returncode, 2)

    def test_markdown_export_and_report(self) -> None:
        md_res = _run_cli(["export", "--format", "markdown", "--db", self.db], self.workdir)
        self.assertEqual(md_res.returncode, 0)
        self.assertIn("# Tickets Export", md_res.stdout)
        self.assertIn("## T-1: Auth login bug", md_res.stdout)
        self.assertIn("`security`", md_res.stdout)
        self.assertIn("Blockers: T-1", md_res.stdout)

        rep_res = _run_cli(["report", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(rep_res.returncode, 0)
        rep = json.loads(rep_res.stdout)["report"]
        self.assertEqual(rep["total"], 2)
        self.assertEqual(rep["blocked"], 1)
        self.assertEqual(rep["by_label"]["security"], 1)

    def test_tree_dot_and_mermaid(self) -> None:
        dot = _run_cli(["tree", "T-1", "--format", "dot", "--db", self.db], self.workdir)
        self.assertEqual(dot.returncode, 0)
        self.assertIn("digraph tickets", dot.stdout)
        self.assertIn('"T-1" -> "T-2";', dot.stdout)

        mmd = _run_cli(["tree", "T-1", "--format", "mermaid", "--db", self.db], self.workdir)
        self.assertEqual(mmd.returncode, 0)
        self.assertIn("flowchart TD", mmd.stdout)
        self.assertIn("T_1 --> T_2", mmd.stdout)

    def test_meta_and_git_link(self) -> None:
        _run_cli(["meta", "set", "owner", "core", "--db", self.db], self.workdir)
        got = _run_cli(["meta", "get", "owner", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(got.returncode, 0)
        self.assertEqual(json.loads(got.stdout)["value"], "core")

        missing = _run_cli(["meta", "get", "nope", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(missing.returncode, 3)

        # Outside a git repo fails cleanly with exit 2
        no_git = _run_cli(["git-link", "T-1", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(no_git.returncode, 2)

        # Inside a temp git repo links branch@commit as artifact
        subprocess.run(["git", "init", "-b", "main"], cwd=str(self.workdir), check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=str(self.workdir), check=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(self.workdir), check=True)
        (self.workdir / "f.txt").write_text("hi", encoding="utf-8")
        subprocess.run(["git", "add", "f.txt"], cwd=str(self.workdir), check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(self.workdir), check=True, capture_output=True)

        linked = _run_cli(["git-link", "T-1", "--db", self.db, "--json"], self.workdir)
        self.assertEqual(linked.returncode, 0)
        data = json.loads(linked.stdout)
        self.assertEqual(data["git"]["branch"], "main")
        self.assertEqual(data["artifact"]["kind"], "git")


if __name__ == "__main__":
    unittest.main()
