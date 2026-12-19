"""Unit and stdio JSON-RPC integration tests for the optional v1.5 MCP adapter."""

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ticket.db import init_database
from ticket.manifest import get_manifest

REPO_ROOT = Path(__file__).resolve().parent.parent
MCP_SCRIPT = REPO_ROOT / "ticket_mcp.py"

EXPECTED_TOOLS = {
    "ticket_version",
    "ticket_manifest",
    "ticket_create",
    "ticket_list",
    "ticket_show",
    "ticket_update",
    "ticket_comment",
    "ticket_close",
    "ticket_reopen",
    "ticket_next",
    "ticket_claim",
    "ticket_release",
    "ticket_block",
    "ticket_unblock",
    "ticket_blockers",
    "ticket_blocked",
    "ticket_tree",
    "ticket_history",
}


def _send_session(messages, db_path: str):
    lines = []
    for msg in messages:
        if isinstance(msg, str):
            lines.append(msg)
        else:
            lines.append(json.dumps(msg))
    stdin_payload = "\n".join(lines) + "\n"
    proc = subprocess.run(
        [sys.executable, str(MCP_SCRIPT), "--db", db_path],
        input=stdin_payload,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


class TestMCPAdapter(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmpdir.name) / "mcp.db")

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_mcp_script_uses_only_stdlib_and_ticket(self) -> None:
        stdlib = sys.stdlib_module_names
        tree = ast.parse(MCP_SCRIPT.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    self.assertTrue(top in stdlib or top == "ticket", top)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                self.assertTrue(top in stdlib or top == "ticket", top)

    def test_help_and_manifest_capabilities(self) -> None:
        help_res = subprocess.run(
            [sys.executable, str(MCP_SCRIPT), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(help_res.returncode, 0)
        self.assertIn("--db", help_res.stdout)

        caps = get_manifest()["capabilities"]
        self.assertFalse(caps["mcp_core"])
        self.assertTrue(caps["mcp_adapter_available"])

    def test_stdio_lifecycle_tool_schemas_and_errors_without_db(self) -> None:
        responses = _send_session(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ticket_version", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "ticket_list", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "unknown_tool", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 7, "method": "nonexistent/method"},
                "{invalid json",
                {"jsonrpc": "2.0", "id": 8},
            ],
            self.db_path,
        )
        # Notification produces no response -> 9 responses for 10 inputs
        self.assertEqual(len(responses), 9)
        by_id = {r["id"]: r for r in responses if r.get("id") is not None}

        self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "ticket-mcp")
        self.assertEqual(by_id[2]["result"], {})

        tools = by_id[3]["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, EXPECTED_TOOLS)
        create_tool = next(t for t in tools if t["name"] == "ticket_create")
        self.assertIn("title", create_tool["inputSchema"]["required"])
        self.assertEqual(
            create_tool["inputSchema"]["properties"]["status"]["enum"],
            get_manifest()["enums"]["statuses"] + [None],
        )

        # ticket_version works without initialized DB
        ver_payload = by_id[4]["result"]["structuredContent"]
        self.assertTrue(ver_payload["ok"])
        self.assertFalse(ver_payload["database"]["initialized"])

        # ticket_list fails cleanly with database_not_initialized
        self.assertTrue(by_id[5]["result"]["isError"])
        self.assertEqual(
            by_id[5]["result"]["structuredContent"]["error"]["code"],
            "database_not_initialized",
        )

        # JSON-RPC error codes
        self.assertEqual(by_id[6]["error"]["code"], -32602)
        self.assertEqual(by_id[7]["error"]["code"], -32601)
        self.assertEqual(by_id[8]["error"]["code"], -32600)
        parse_err = next(r for r in responses if r.get("error", {}).get("code") == -32700)
        self.assertEqual(parse_err["error"]["code"], -32700)

    def test_full_agent_workflow_over_mcp_stdio(self) -> None:
        init_database(self.db_path)

        def call(req_id, name, arguments):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }

        responses = _send_session(
            [
                call(1, "ticket_manifest", {}),
                call(2, "ticket_create", {"title": "DB setup", "status": "ready", "priority": "high"}),
                call(3, "ticket_create", {"title": "Build API", "status": "ready", "priority": "urgent"}),
                call(4, "ticket_block", {"source_ticket_key": "T-1", "target_ticket_key": "T-2", "note": "order"}),
                call(5, "ticket_block", {"source_ticket_key": "T-2", "target_ticket_key": "T-1"}),
                call(6, "ticket_next", {"agent": "agent-a"}),
                call(7, "ticket_claim", {"ticket_key": "T-2", "agent": "agent-a"}),
                call(8, "ticket_claim", {"ticket_key": "T-1", "agent": "agent-a"}),
                call(9, "ticket_claim", {"ticket_key": "T-1", "agent": "agent-b"}),
                call(10, "ticket_comment", {"ticket_key": "T-1", "body": "Done", "author": "agent-a"}),
                call(11, "ticket_show", {"ticket_key": "T-1"}),
                call(12, "ticket_close", {"ticket_key": "T-1", "resolution": "Shipped", "actor": "agent-a"}),
                call(13, "ticket_history", {"ticket_key": "T-1"}),
                call(14, "ticket_next", {}),
                call(15, "ticket_show", {"ticket_key": "T-999"}),
                call(16, "ticket_list", {"blocked": True}),
                call(17, "ticket_tree", {"ticket_key": "T-1", "direction": "blocked"}),
                call(18, "ticket_reopen", {"ticket_key": "T-1", "status": "ready"}),
            ],
            self.db_path,
        )
        by_id = {r["id"]: r["result"] for r in responses}

        self.assertTrue(by_id[1]["structuredContent"]["ok"])
        self.assertEqual(by_id[2]["structuredContent"]["ticket"]["key"], "T-1")
        self.assertEqual(by_id[3]["structuredContent"]["ticket"]["key"], "T-2")
        self.assertFalse(by_id[4]["isError"])
        # Cycle rejected
        self.assertTrue(by_id[5]["isError"])
        self.assertEqual(by_id[5]["structuredContent"]["error"]["code"], "cycle_detected")
        # Next picks T-1 (T-2 is blocked)
        self.assertEqual(by_id[6]["structuredContent"]["ticket"]["key"], "T-1")
        # Claim blocked T-2 rejected
        self.assertTrue(by_id[7]["isError"])
        self.assertEqual(by_id[7]["structuredContent"]["error"]["code"], "ticket_blocked")
        # Claim T-1 succeeds
        self.assertEqual(by_id[8]["structuredContent"]["ticket"]["status"], "doing")
        # Already claimed by agent-a
        self.assertTrue(by_id[9]["isError"])
        self.assertEqual(by_id[9]["structuredContent"]["error"]["code"], "already_claimed")
        # Comment, show, close, history
        self.assertFalse(by_id[10]["isError"])
        self.assertEqual(len(by_id[11]["structuredContent"]["comments"]), 1)
        self.assertEqual(by_id[12]["structuredContent"]["ticket"]["status"], "done")
        self.assertGreaterEqual(len(by_id[13]["structuredContent"]["events"]), 3)
        # Missing agent -> invalid_actor
        self.assertTrue(by_id[14]["isError"])
        self.assertEqual(by_id[14]["structuredContent"]["error"]["code"], "invalid_actor")
        # Unknown ticket -> not_found
        self.assertTrue(by_id[15]["isError"])
        self.assertEqual(by_id[15]["structuredContent"]["error"]["code"], "not_found")
        # Boolean blocked filter works
        self.assertFalse(by_id[16]["isError"])
        self.assertEqual(by_id[17]["structuredContent"]["root"]["key"], "T-1")
        self.assertEqual(by_id[18]["structuredContent"]["ticket"]["status"], "ready")


if __name__ == "__main__":
    unittest.main()
