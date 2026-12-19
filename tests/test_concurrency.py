"""Multi-process concurrency and scale smoke tests."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ticket as _ticket_pkg
from ticket.db import connect, init_database
from ticket.repository import TicketRepository
from ticket.service import TicketService

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"


def _run_ticket(args, cwd: Path):
    env = os.environ.copy()
    if Path(_ticket_pkg.__file__).resolve().parent.parent == SRC_ROOT:
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    proc = subprocess.run(
        [sys.executable, "-m", "ticket", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    return proc.returncode, json.loads(proc.stdout)


class TestConcurrencyAndScale(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db_path = self.workdir / "race.db"
        init_database(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_concurrent_claim_has_exactly_one_winner(self) -> None:
        code, created = _run_ticket(
            ["create", "Contended task", "--status", "ready", "--db", str(self.db_path), "--json"],
            self.workdir,
        )
        self.assertEqual(code, 0)
        key = created["ticket"]["key"]

        agents = [f"agent-{idx}" for idx in range(6)]
        with ThreadPoolExecutor(max_workers=len(agents)) as pool:
            futures = [
                pool.submit(
                    _run_ticket,
                    ["claim", key, "--agent", agent, "--db", str(self.db_path), "--json"],
                    self.workdir,
                )
                for agent in agents
            ]
            results = [f.result() for f in futures]

        winners = [payload for rc, payload in results if rc == 0]
        conflicts = [
            payload
            for rc, payload in results
            if rc == 4 and payload["error"]["code"] == "already_claimed"
        ]
        self.assertEqual(len(winners), 1, f"Expected 1 winner, got: {results}")
        self.assertEqual(len(conflicts), len(agents) - 1, f"Unexpected results: {results}")

    def test_concurrent_create_generates_unique_keys(self) -> None:
        count = 8
        with ThreadPoolExecutor(max_workers=count) as pool:
            futures = [
                pool.submit(
                    _run_ticket,
                    ["create", f"Parallel {idx}", "--db", str(self.db_path), "--json"],
                    self.workdir,
                )
                for idx in range(count)
            ]
            results = [f.result() for f in futures]

        for rc, payload in results:
            self.assertEqual(rc, 0, f"Create failed: {payload}")
        keys = {payload["ticket"]["key"] for _, payload in results}
        self.assertEqual(len(keys), count)

    def test_scale_smoke_250_tickets_with_chain_dependencies(self) -> None:
        conn = connect(self.db_path)
        try:
            service = TicketService(TicketRepository(conn))
            total = 250
            keys = []
            for idx in range(total):
                priority = ("urgent", "high", "normal", "low")[idx % 4]
                ticket = service.create_ticket(
                    f"Ticket {idx}",
                    status="ready",
                    priority=priority,
                )
                keys.append(ticket["key"])
            for idx in range(0, 50):
                service.add_block(keys[idx], keys[idx + 50])

            listed = service.list_tickets()
            self.assertEqual(len(listed), total)
            blocked = service.list_tickets(blocked=True)
            self.assertEqual(len(blocked), 50)
            nxt = service.next_ticket("agent-scale")
            self.assertIsNotNone(nxt)
            self.assertFalse(nxt["blocked"])
            tree = service.tree(keys[0], direction="blocked")
            self.assertEqual(len(tree["nodes"][0]["children"]), 1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
