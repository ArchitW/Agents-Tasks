"""Tests for V20-005 (HTTP API adapter) and V20-007 (shell completions & config.json)."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import ticket as _ticket_pkg
from ticket.db import init_database

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
sys.path.insert(0, str(REPO_ROOT))
import ticket_http  # noqa: E402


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


def _http_call(base: str, method: str, path: str, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class TestV20HttpCompletionsConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self.tmpdir.name)
        self.db_path = self.workdir / "http.db"
        init_database(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_http_api_lifecycle_and_errors(self) -> None:
        server = ticket_http.make_server(host="127.0.0.1", port=0, db_path=str(self.db_path))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            code, health = _http_call(base, "GET", "/health")
            self.assertEqual(code, 200)
            self.assertTrue(health["ok"])

            code, created = _http_call(
                base, "POST", "/tickets", {"title": "HTTP task", "status": "ready", "priority": "high"}
            )
            self.assertEqual(code, 201)
            self.assertEqual(created["ticket"]["key"], "T-1")

            code, listed = _http_call(base, "GET", "/tickets?status=ready")
            self.assertEqual(code, 200)
            self.assertEqual(len(listed["tickets"]), 1)

            code, claimed = _http_call(base, "POST", "/tickets/T-1/claim", {"agent": "agent-h", "lease": "10m"})
            self.assertEqual(code, 200)
            self.assertEqual(claimed["ticket"]["assignee"], "agent-h")

            code, conflict = _http_call(base, "POST", "/tickets/T-1/claim", {"agent": "agent-x"})
            self.assertEqual(conflict["error"]["code"], "already_claimed")
            self.assertEqual(code, 409)

            code, closed = _http_call(base, "POST", "/tickets/T-1/close", {"resolution": "done"})
            self.assertEqual(code, 200)
            self.assertEqual(closed["ticket"]["status"], "done")

            code, nf = _http_call(base, "GET", "/tickets/T-999")
            self.assertEqual(code, 404)
            self.assertEqual(nf["error"]["code"], "not_found")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_shell_completions_and_config_defaults(self) -> None:
        for shell, marker in (
            ("bash", "complete -F _ticket_completions ticket"),
            ("zsh", "#compdef ticket"),
            ("fish", "complete -c ticket -f"),
        ):
            res = _run_cli(["completion", shell], self.workdir)
            self.assertEqual(res.returncode, 0)
            self.assertIn(marker, res.stdout)

        # Config file supplies default db/actor/agent without overriding explicit CLI flags
        cfg_dir = self.workdir / ".tickets"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        cfg_db = self.workdir / "cfg.db"
        init_database(cfg_db)
        (cfg_dir / "config.json").write_text(
            json.dumps({"db": str(cfg_db), "actor": "cfg-actor", "agent": "cfg-agent"}),
            encoding="utf-8",
        )
        created = _run_cli(["create", "From config", "--status", "ready", "--json"], self.workdir)
        self.assertEqual(created.returncode, 0)
        hist = _run_cli(["history", "T-1", "--json"], self.workdir)
        self.assertEqual(json.loads(hist.stdout)["events"][0]["actor"], "cfg-actor")

        nxt = _run_cli(["next", "--json"], self.workdir)
        self.assertEqual(nxt.returncode, 0)
        self.assertEqual(json.loads(nxt.stdout)["ticket"]["key"], "T-1")

        # Explicit --actor wins over config
        c2 = _run_cli(["create", "Explicit", "--actor", "cli-actor", "--json"], self.workdir)
        self.assertEqual(c2.returncode, 0)
        h2 = _run_cli(["history", "T-2", "--json"], self.workdir)
        self.assertEqual(json.loads(h2.stdout)["events"][0]["actor"], "cli-actor")


if __name__ == "__main__":
    unittest.main()
