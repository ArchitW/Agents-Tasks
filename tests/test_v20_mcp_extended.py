"""Tests for V20-009 (MCP resources & prompts) and V20-010 (optional SDK adapter)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
import ticket_mcp  # noqa: E402
import ticket_mcp_sdk  # noqa: E402
from ticket.db import init_database  # noqa: E402


class _FakeFastMCP:
    def __init__(self, name: str) -> None:
        self.name = name
        self.tools = {}

    def tool(self, name: str, description: str):
        def _decorator(fn):
            self.tools[name] = {"description": description, "fn": fn}
            return fn

        return _decorator


class TestV20MCPExtended(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmpdir.name) / "mcp_ext.db")
        init_database(self.db_path)
        ticket_mcp.call_tool("ticket_create", {"title": "Alpha", "status": "ready"}, db_path=self.db_path)
        ticket_mcp.call_tool("ticket_create", {"title": "Beta", "status": "ready"}, db_path=self.db_path)
        ticket_mcp.call_tool("ticket_block", {"source_ticket_key": "T-1", "target_ticket_key": "T-2"}, db_path=self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_resources_and_prompts(self) -> None:
        init_res = ticket_mcp.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            db_path=self.db_path,
        )
        self.assertIn("resources", init_res["result"]["capabilities"])
        self.assertIn("prompts", init_res["result"]["capabilities"])

        r_list = ticket_mcp.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 2, "method": "resources/list"},
            db_path=self.db_path,
        )
        uris = {r["uri"] for r in r_list["result"]["resources"]}
        self.assertIn("ticket://manifest", uris)
        self.assertIn("ticket://list/ready", uris)

        for uri in ("ticket://manifest", "ticket://list/ready", "ticket://T-1", "ticket://history/T-1", "ticket://blockers/T-2"):
            resp = ticket_mcp.handle_jsonrpc_message(
                {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": uri}},
                db_path=self.db_path,
            )
            payload = json.loads(resp["result"]["contents"][0]["text"])
            self.assertTrue(payload["ok"], f"{uri} failed: {payload}")

        bad_uri = ticket_mcp.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "http://bad"}},
            db_path=self.db_path,
        )
        self.assertEqual(bad_uri["error"]["code"], -32602)

        p_list = ticket_mcp.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 5, "method": "prompts/list"},
            db_path=self.db_path,
        )
        p_names = {p["name"] for p in p_list["result"]["prompts"]}
        self.assertEqual(
            p_names,
            {
                "ticket_agent_workflow",
                "ticket_triage_ticket",
                "ticket_close_summary",
                "ticket_dependency_review",
            },
        )

        p_get = ticket_mcp.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "prompts/get",
                "params": {"name": "ticket_triage_ticket", "arguments": {"ticket_key": "T-2"}},
            },
            db_path=self.db_path,
        )
        self.assertIn("T-2", p_get["result"]["messages"][0]["content"]["text"])

        p_bad = ticket_mcp.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 7, "method": "prompts/get", "params": {"name": "unknown"}},
            db_path=self.db_path,
        )
        self.assertEqual(p_bad["error"]["code"], -32602)

    def test_sdk_adapter_registers_tools_and_handles_missing_sdk(self) -> None:
        fake = ticket_mcp_sdk.build_sdk_server(db_path=self.db_path, server_factory=_FakeFastMCP)
        self.assertEqual(len(fake.tools), 18)
        res = fake.tools["ticket_show"]["fn"](ticket_key="T-1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["ticket"]["key"], "T-1")

        with mock.patch.dict(sys.modules, {"mcp": None, "mcp.server": None, "mcp.server.fastmcp": None}):
            rc = ticket_mcp_sdk.main(["--db", self.db_path])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
