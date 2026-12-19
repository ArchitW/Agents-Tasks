# ticket

Opinionated, local-first, dependency-aware CLI ticket system for humans and coding agents.

- Python standard library only (zero third-party runtime dependencies).
- Local SQLite persistence via `sqlite3`.
- Plain text output for humans; structured JSON envelopes (`--json`) for agents.
- Stable exit codes and machine-readable command manifest (`ticket manifest --json`).

## Install and Run

Install in editable mode with Python 3.8+ (adds the `ticket` console script):

```bash
python3 -m pip install --no-build-isolation --no-deps -e .
ticket --help
```

Or run directly from the `src/` layout without installing:

```bash
PYTHONPATH=src python3 -m ticket --help
```

The database defaults to `.tickets/tickets.db`. Override it with `--db <path>` or the `TICKET_DB` environment variable.

## Initialize

```bash
python3 -m ticket init
python3 -m ticket init --db ./custom.db --json
```

`init` creates parent directories, applies schema v1, and is safe to run repeatedly.

## Create, List, Show, and Update

```bash
python3 -m ticket create "Setup database" --status ready --priority high --type task
python3 -m ticket create "Build API" --status ready --priority urgent --desc "Expose endpoints"
python3 -m ticket list
python3 -m ticket list --status ready --blocked false --json
python3 -m ticket show T-1 --json
python3 -m ticket update T-1 --priority urgent --actor alice
python3 -m ticket comment T-1 "Schema drafted." --author alice
python3 -m ticket history T-1 --json
python3 -m ticket create "Multi-line spec" --desc-file ./body.md
printf "Line 1\nLine 2\n" | python3 -m ticket update T-1 --desc-stdin
```

## Export and Import

```bash
python3 -m ticket export --output backup.json --json
python3 -m ticket import backup.json --db ./restored.db --json
```

Supported enums:
- Statuses: `open`, `ready`, `doing`, `blocked`, `review`, `done`, `cancelled`
- Priorities: `urgent`, `high`, `normal`, `low`
- Types: `task`, `bug`, `request`, `incident`, `chore`

## Dependencies

Canonical direction is **source blocks target**:

```bash
python3 -m ticket block T-1 T-2 --note "DB before API"
python3 -m ticket blockers T-2 --json
python3 -m ticket blocked T-1 --json
python3 -m ticket tree T-1 --direction blocked
python3 -m ticket tree T-2 --direction blockers
python3 -m ticket unblock T-1 T-2
```

Self-dependencies, duplicate links, and cycles are rejected. Blocked state (`blocked`, `unresolved_blocker_count`) is computed dynamically and clears automatically when blockers are `done` or `cancelled`.

## Agent Workflow

```bash
python3 -m ticket version --json
python3 -m ticket manifest --json
python3 -m ticket next --agent agent-a --json
python3 -m ticket claim T-1 --agent agent-a --json
python3 -m ticket show T-1 --json
python3 -m ticket comment T-1 "Implemented and tested." --author agent-a --json
python3 -m ticket close T-1 --resolution "Completed." --actor agent-a --json
```

Release or reopen when needed:

```bash
python3 -m ticket release T-1 --agent agent-a --json
python3 -m ticket reopen T-1 --status ready --actor agent-a --json
```

Use `--explain` with `next` to inspect why no tickets are currently actionable.

## JSON Output

Every `--json` response includes `"ok"`:

Success example:

```json
{
  "ok": true,
  "ticket": {
    "key": "T-1",
    "status": "ready"
  }
}
```

Error example:

```json
{
  "ok": false,
  "error": {
    "code": "ticket_blocked",
    "message": "Ticket T-2 is blocked by unresolved dependencies."
  }
}
```

## Manifest Discovery

Run `ticket manifest --json` (works without an initialized database) to discover commands, arguments, options, enums, exit codes, JSON response contracts, capabilities, and the recommended agent protocol.

## MCP Adapter (Optional v1.5)

An optional, dependency-free stdio JSON-RPC 2.0 MCP server is provided at `ticket_mcp.py`. It keeps the core `src/ticket/` package free of MCP protocol code and delegates all operations to `TicketService` with manifest-derived `ticket_*` tool schemas:

```bash
python3 ticket_mcp.py --db .tickets/tickets.db
```

Supported JSON-RPC methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call` (18 namespaced tools: `ticket_version`, `ticket_manifest`, `ticket_create`, `ticket_list`, `ticket_show`, `ticket_update`, `ticket_comment`, `ticket_close`, `ticket_reopen`, `ticket_next`, `ticket_claim`, `ticket_release`, `ticket_block`, `ticket_unblock`, `ticket_blockers`, `ticket_blocked`, `ticket_tree`, `ticket_history`), `resources/list`, `resources/read` (`ticket://manifest`, `ticket://list/ready`, `ticket://<key>`, `ticket://history/<key>`, `ticket://blockers/<key>`), and `prompts/list`, `prompts/get` (`ticket_agent_workflow`, `ticket_triage_ticket`, `ticket_close_summary`, `ticket_dependency_review`).

An optional SDK-based MCP adapter is provided at `ticket_mcp_sdk.py` using the optional extra:

```bash
python3 -m pip install "ticket-system[mcp]"
python3 ticket_mcp_sdk.py --db .tickets/tickets.db
```

## Optional HTTP API Adapter & v2.0 Features

- **HTTP JSON API (stdlib-only, binds `127.0.0.1` by default):** `python3 ticket_http.py --port 8787 --db .tickets/tickets.db`
- **Labels & artifacts:** `ticket label add|remove|list`, `ticket artifact add|list|remove`, `ticket list --label <name>`
- **Claim leases & heartbeats:** `ticket claim T-1 --agent agent-a --lease 30m`, `ticket heartbeat T-1 --agent agent-a --lease 30m`
- **WAL mode:** `ticket init --wal`
- **Search, reports, Markdown export:** `ticket search <query>`, `ticket report --json`, `ticket export --format markdown`
- **Metadata & Git link:** `ticket meta set|get|list`, `ticket git-link T-1`
- **Graph formats:** `ticket tree T-1 --format dot|mermaid`
- **Shell completions & config:** `ticket completion bash|zsh|fish` and optional `.tickets/config.json` (`db`, `actor`, `agent`)

## Exit Codes

| Code | Name | Meaning |
| --- | --- | --- |
| `0` | `success` | Command completed successfully |
| `1` | `general_error` | Unexpected or uncategorized error |
| `2` | `validation_error` | Invalid command input or field value |
| `3` | `not_found` | Ticket or dependency not found |
| `4` | `conflict` | Cycle, duplicate link, already claimed, or invalid state transition |
| `5` | `database_error` | Database not initialized, schema mismatch, or SQLite error |
| `6` | `blocked` | Operation blocked by unresolved dependencies |
| `7` | `invalid_actor` | Missing or invalid `--agent` / actor |

## Running Tests

After installing the package (`pip install --no-build-isolation --no-deps -e .`):

```bash
python3 -m unittest discover -s tests -v
```

Without installing:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
