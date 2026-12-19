"""Human-readable text formatters for CLI output."""

from typing import Any, Dict, List


def format_ticket_list(tickets: List[Dict[str, Any]]) -> str:
    """Format tickets as a compact plain-text table."""
    if not tickets:
        return "No tickets found."

    rows = [("KEY", "PRI", "STATUS", "BLOCKED", "ASSIGNEE", "TITLE")]
    for ticket in tickets:
        blocked_text = "yes" if ticket.get("blocked") else "no"
        assignee_text = ticket.get("assignee") or "-"
        rows.append(
            (
                str(ticket.get("key", "")),
                str(ticket.get("priority", "")),
                str(ticket.get("status", "")),
                blocked_text,
                assignee_text,
                str(ticket.get("title", "")),
            )
        )

    widths = [max(len(row[idx]) for row in rows) for idx in range(5)]
    lines: List[str] = []
    for row in rows:
        lines.append(
            f"{row[0]:<{widths[0]}}  {row[1]:<{widths[1]}}  "
            f"{row[2]:<{widths[2]}}  {row[3]:<{widths[3]}}  "
            f"{row[4]:<{widths[4]}}  {row[5]}"
        )
    return "\n".join(lines)


def format_ticket_detail(data: Dict[str, Any]) -> str:
    """Format full ticket detail including blockers, downstream links, and comments."""
    ticket = data["ticket"]
    blockers = data.get("blockers", [])
    blocked = data.get("blocked", [])
    comments = data.get("comments", [])

    lines = [
        f"{ticket['key']} {ticket['title']}",
        f"Status: {ticket['status']}",
        f"Priority: {ticket['priority']}",
        f"Type: {ticket['type']}",
        f"Assignee: {ticket.get('assignee') or '-'}",
        f"Blocked: {'yes' if ticket.get('blocked') else 'no'}",
    ]
    if ticket.get("lease_until"):
        lines.append(f"Lease Until: {ticket['lease_until']}")
    labels = data.get("labels", [])
    if labels:
        lines.append(f"Labels: {', '.join(labels)}")
    if ticket.get("resolution"):
        lines.append(f"Resolution: {ticket['resolution']}")

    lines.append("")
    lines.append("Description:")
    lines.append(f"  {ticket.get('description') or '-'}")

    lines.append("")
    lines.append("Blockers:")
    if not blockers:
        lines.append("  none")
    else:
        for item in blockers:
            resolved_marker = " (resolved)" if item.get("resolved") else ""
            lines.append(
                f"  {item['key']} {item['status']} {item['title']}{resolved_marker}"
            )

    lines.append("")
    lines.append("Blocks:")
    if not blocked:
        lines.append("  none")
    else:
        for item in blocked:
            lines.append(f"  {item['key']} {item['status']} {item['title']}")

    lines.append("")
    lines.append("Comments:")
    if not comments:
        lines.append("  none")
    else:
        for comment in comments:
            author = comment.get("author") or "unknown"
            lines.append(f"  [{comment['created_at']}] {author}: {comment['body']}")

    artifacts = data.get("artifacts", [])
    if artifacts:
        lines.append("")
        lines.append("Artifacts:")
        for art in artifacts:
            kind = f" ({art['kind']})" if art.get("kind") else ""
            lines.append(f"  #{art['id']} {art.get('path') or '-'}{kind}")

    return "\n".join(lines)


def format_history(data: Dict[str, Any]) -> str:
    """Format event history lines for a ticket."""
    key = data["ticket"]["key"]
    events = data.get("events", [])
    if not events:
        return f"No history for {key}."

    lines = [f"History for {key}:"]
    for event in events:
        actor = event.get("actor") or "-"
        transition = ""
        if event.get("old_value") is not None or event.get("new_value") is not None:
            old_val = event.get("old_value") if event.get("old_value") is not None else "-"
            new_val = event.get("new_value") if event.get("new_value") is not None else "-"
            transition = f" {old_val} -> {new_val}"
        lines.append(
            f"{event['created_at']} {event['event_type']} actor={actor}{transition}"
        )
    return "\n".join(lines)


def format_blockers(data: Dict[str, Any]) -> str:
    """Format direct blockers list."""
    key = data["ticket"]["key"]
    blockers = data.get("blockers", [])
    if not blockers:
        return f"{key} has no blockers."
    lines = [f"{key} is blocked by:"]
    for item in blockers:
        lines.append(f"  {item['key']} {item['status']} {item['title']}")
    return "\n".join(lines)


def format_blocked(data: Dict[str, Any]) -> str:
    """Format direct blocked downstream tickets list."""
    key = data["ticket"]["key"]
    blocked = data.get("blocked", [])
    if not blocked:
        return f"{key} blocks no tickets."
    lines = [f"{key} blocks:"]
    for item in blocked:
        lines.append(f"  {item['key']} {item['status']} {item['title']}")
    return "\n".join(lines)


def format_tree(data: Dict[str, Any]) -> str:
    """Format dependency graph tree with repeated-node markers."""
    nodes = data.get("nodes", [])
    if not nodes:
        return "No tree nodes."

    lines: List[str] = []

    def render_node(node: Dict[str, Any], prefix: str, is_last: bool, is_root: bool) -> None:
        marker = " *" if node.get("repeated") else ""
        label = f"{node['key']} {node['title']} [{node['status']}]{marker}"
        if is_root:
            lines.append(label)
            child_prefix = ""
        else:
            branch = "└─ " if is_last else "├─ "
            lines.append(f"{prefix}{branch}{label}")
            child_prefix = prefix + ("   " if is_last else "│  ")

        children = node.get("children", [])
        for idx, child in enumerate(children):
            render_node(child, child_prefix, idx == len(children) - 1, False)

    for root in nodes:
        render_node(root, "", True, True)
    return "\n".join(lines)


def format_next_explanation(explanation: Dict[str, int]) -> str:
    """Format summary explaining why no ticket was actionable."""
    return (
        f"Ready tickets: {explanation.get('ready_total', 0)} "
        f"(blocked: {explanation.get('ready_blocked', 0)}, "
        f"assigned to others: {explanation.get('assigned_to_other', 0)}); "
        f"non-ready open tickets: {explanation.get('not_ready_open', 0)}."
    )


def format_tree_dot(data: Dict[str, Any]) -> str:
    """Render dependency tree as Graphviz DOT directed graph."""
    lines = ["digraph tickets {"]
    seen_nodes: Dict[str, str] = {}
    edges: List[str] = []

    def walk(node: Dict[str, Any]) -> None:
        key = str(node["key"])
        if key not in seen_nodes:
            label = f"{key}: {node['title']} [{node['status']}]".replace('"', '\\"')
            seen_nodes[key] = label
        for child in node.get("children", []):
            child_key = str(child["key"])
            if child_key not in seen_nodes:
                clabel = f"{child_key}: {child['title']} [{child['status']}]".replace('"', '\\"')
                seen_nodes[child_key] = clabel
            if data.get("direction") == "blockers":
                edges.append(f'  "{child_key}" -> "{key}";')
            else:
                edges.append(f'  "{key}" -> "{child_key}";')
            walk(child)

    for root in data.get("nodes", []):
        walk(root)
    for key, label in seen_nodes.items():
        lines.append(f'  "{key}" [label="{label}"];')
    lines.extend(edges)
    lines.append("}")
    return "\n".join(lines)


def format_tree_mermaid(data: Dict[str, Any]) -> str:
    """Render dependency tree as a Mermaid flowchart."""
    lines = ["flowchart TD"]
    seen_nodes: Dict[str, str] = {}
    edges: List[str] = []

    def node_id(key: str) -> str:
        return key.replace("-", "_")

    def walk(node: Dict[str, Any]) -> None:
        key = str(node["key"])
        if key not in seen_nodes:
            label = f"{key} {node['title']} [{node['status']}]".replace('"', "'")
            seen_nodes[key] = f'  {node_id(key)}["{label}"]'
        for child in node.get("children", []):
            child_key = str(child["key"])
            if child_key not in seen_nodes:
                clabel = f"{child_key} {child['title']} [{child['status']}]".replace('"', "'")
                seen_nodes[child_key] = f'  {node_id(child_key)}["{clabel}"]'
            if data.get("direction") == "blockers":
                edges.append(f"  {node_id(child_key)} --> {node_id(key)}")
            else:
                edges.append(f"  {node_id(key)} --> {node_id(child_key)}")
            walk(child)

    for root in data.get("nodes", []):
        walk(root)
    lines.extend(seen_nodes.values())
    lines.extend(edges)
    return "\n".join(lines)


def format_export_markdown(snapshot: Dict[str, Any]) -> str:
    """Render exported snapshot as a readable Markdown document."""
    lines = [
        "# Tickets Export",
        "",
        f"- Exported: `{snapshot.get('exported_at', '')}`",
        f"- Schema version: `{snapshot.get('schema_version', '')}`",
        f"- Tickets: `{len(snapshot.get('tickets', []))}`",
        "",
    ]
    comments_by_key: Dict[str, List[Dict[str, Any]]] = {}
    for cmt in snapshot.get("comments", []):
        comments_by_key.setdefault(cmt["ticket_key"], []).append(cmt)
    deps_by_target: Dict[str, List[str]] = {}
    for dep in snapshot.get("dependencies", []):
        deps_by_target.setdefault(dep["target"], []).append(dep["source"])

    for t in snapshot.get("tickets", []):
        lines.append(f"## {t['key']}: {t['title']}")
        lines.append("")
        lines.append(
            f"- Status: `{t['status']}` | Priority: `{t['priority']}` | "
            f"Type: `{t['type']}` | Assignee: `{t.get('assignee') or '-'}`"
        )
        if t.get("labels"):
            lines.append(f"- Labels: {', '.join(f'`{lb}`' for lb in t['labels'])}")
        blockers = deps_by_target.get(t["key"], [])
        if blockers:
            lines.append(f"- Blockers: {', '.join(blockers)}")
        if t.get("description"):
            lines.append("")
            lines.append(t["description"])
        cmts = comments_by_key.get(t["key"], [])
        if cmts:
            lines.append("")
            lines.append("### Comments")
            for c in cmts:
                lines.append(f"- **{c.get('author') or 'unknown'}** ({c['created_at']}): {c['body']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def format_report(report: Dict[str, Any]) -> str:
    """Format aggregate summary report counts as plain text."""
    lines = [
        f"Total tickets: {report.get('total', 0)}",
        f"Blocked tickets: {report.get('blocked', 0)}",
        f"Active claims: {report.get('active_claims', 0)}",
    ]
    for label, key in (
        ("By status", "by_status"),
        ("By priority", "by_priority"),
        ("By type", "by_type"),
        ("By label", "by_label"),
    ):
        bucket = report.get(key, {})
        if bucket:
            summary = ", ".join(f"{k}={v}" for k, v in bucket.items())
            lines.append(f"{label}: {summary}")
    return "\n".join(lines)
