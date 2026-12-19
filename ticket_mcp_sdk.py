#!/usr/bin/env python3
"""Optional SDK-based MCP adapter extra wrapping TicketService via `ticket_mcp`.

Requires optional dependency extra:
    pip install "ticket-system[mcp]"

Core `ticket` package remains zero-dependency.
"""

import argparse
import sys
from typing import Any, Callable, Dict, Optional, Sequence

import ticket_mcp


def _load_default_server_factory() -> Callable[..., Any]:
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Optional MCP SDK is not installed. Install with: pip install 'ticket-system[mcp]'"
        ) from exc
    return FastMCP


def build_sdk_server(
    db_path: Optional[str] = None,
    server_factory: Optional[Callable[..., Any]] = None,
) -> Any:
    """Create an MCP SDK server and register all manifest-derived ticket_* tools."""
    factory = server_factory if server_factory is not None else _load_default_server_factory()
    server = factory("ticket-mcp")
    registry = ticket_mcp.build_tool_registry()

    for tool_name, spec in registry.items():
        def _make_wrapper(name: str) -> Callable[..., Dict[str, Any]]:
            def _wrapper(**kwargs: Any) -> Dict[str, Any]:
                return ticket_mcp.call_tool(name, kwargs, db_path=db_path, registry=registry)

            _wrapper.__name__ = name
            _wrapper.__doc__ = spec["description"]
            return _wrapper

        decorator = server.tool(name=tool_name, description=spec["description"])
        decorator(_make_wrapper(tool_name))

    return server


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ticket_mcp_sdk.py",
        description="Optional SDK-based MCP adapter for the ticket system.",
    )
    parser.add_argument("--db", default=None, help="Path to SQLite database")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        server = build_sdk_server(db_path=args.db)
    except RuntimeError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1

    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
