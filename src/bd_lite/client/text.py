"""bd's text output, copied from the golden fixtures. Scripts and agents read these lines."""

from collections import Counter, defaultdict

from .. import DOCS_URL

ICONS = {"open": "○", "in_progress": "◐", "blocked": "●", "closed": "✓", "deferred": "❄"}
RULE = "-" * 80
LEGEND = ("Status: ○ open  ◐ in_progress  ● blocked  ✓ closed  ❄ deferred\n"
          "Priority: P0–P4 (label only; not a status icon)\n")
# bd tags the type in front of the title, but not for these two.
UNTAGGED_TYPES = ("task", "feature")
USAGE = f"""bd (bd-lite): a fast bd-compatible tracker

Reads:  ready, blocked, list, show, search, query, stale, history, children, comments, dep list|tree, human list, stats, status, count, memories, events export|tail, export, prime, attachment list, attachment get, label list, label list-all
Writes: create, update, close, reopen, defer, undefer, delete, dep add|remove, label add|remove, comment,
        comments add, human respond, remember, forget, import, attach, attachment remove
Limits: ready, list, search and query take --limit 0 to see all rows.
Setup:  init [--prefix <prefix>] registers this git repo with bd-lite
Parent: `bd create --parent <id>` or `bd update <id> --parent <id>` (`--parent ""` removes it)
All commands take --json, --actor and -C. `bd <group> --help` (label, attachment, dep, human, comments, events) lists that group's subcommands. Anything else: switch the repo to beads with bd-lite switch beads --repo .
Each command has its own help: `bd <command> --help` or `bd help <command>`.
Docs: {DOCS_URL}
"""


def _icon(status: str) -> str:
    return ICONS.get(status, "?")


def issue_line(item: dict) -> str:
    tag = "" if item["issue_type"] in UNTAGGED_TYPES else f"[{item['issue_type']}] "
    return f"{_icon(item['status'])} {item['id']} P{item['priority']} {tag}{item['title']}"


def _tree_lines(items: list[dict]) -> list[str]:
    shown = {item["id"] for item in items}
    # bd's text list sorts by priority, then id, checked against the real bd.
    ordered = sorted(items, key=lambda item: (item["priority"], item["id"]))
    kids: dict[str, list[dict]] = defaultdict(list)
    roots = []
    for item in ordered:
        parent = item.get("parent", "")
        (kids[parent] if parent in shown else roots).append(item)
    lines: list[str] = []

    def walk(item: dict, lead: str, branch: str, child_lead: str) -> None:
        lines.append(f"{lead}{branch}{issue_line(item)}")
        children = kids.get(item["id"], [])
        for n, child in enumerate(children):
            last = n == len(children) - 1
            walk(child, child_lead, "└── " if last else "├── ", child_lead + ("    " if last else "│   "))

    for root in roots:
        walk(root, "", "", "")
    return lines


def list_text(items: list[dict]) -> str:
    if not items:
        return "No issues found.\n"
    count = Counter(item["status"] for item in items)
    return ("\n".join(_tree_lines(items)) + f"\n\n{RULE}\nTotal: {len(items)} issues "
            f"({count['open']} open, {count['in_progress']} in progress)\n\n{LEGEND}")


def ready_text(items: list[dict], open_work: bool) -> str:
    if not items and not open_work:
        return "\n✨ No open work\n\n"
    if not items:
        return "\n✨ No ready work found (the rest is blocked, waiting, deferred or in progress)\n\n"
    lines = "\n".join(issue_line(item) for item in items)
    # Keep "1 issues" to match the beads golden output.
    return f"{lines}\n\n{RULE}\nReady: {len(items)} issues with no active blockers\n\n{LEGEND}"


def blocked_text(items: list[dict], unlisted: int = 0) -> str:
    notice = ""
    if unlisted:
        how_many = "1 issue has" if unlisted == 1 else f"{unlisted} issues have"
        pronoun = "it" if unlisted == 1 else "them"
        notice = f"{how_many} status blocked without an open dep. See {pronoun} with: bd list --status blocked\n"
    if not items:
        return f"\n{notice}\n" if notice else "\n✨ No blocked issues\n\n"
    lines = "".join(f"[P{item['priority']}] {item['id']}: {item['title']}\n"
                    f"  Blocked by {item['blocked_by_count']} open dependencies: [{' '.join(item['blocked_by'])}]\n\n"
                    for item in items)
    return f"\n🚫 Blocked issues ({len(items)}):\n\n{lines}{notice}"


def dep_tree_text(items: list[dict], direction: str, max_depth: int = 50) -> str:
    root = items[0]
    words = {"down": "dependencies", "up": "dependents", "both": "dependencies or dependents"}
    if len(items) == 1:
        return f"\n{root['id']} has no {words[direction]}\n"
    items = [item for item in items if item["depth"] < max_depth]
    headers = {"down": "Dependency tree", "up": "Dependent tree", "both": "Full dependency graph"}
    children = defaultdict(list)
    for item in items[1:]:
        children[item["parent_id"]].append(item)
    blocked = any(item["status"] in ("open", "in_progress") and item["edge_from_parent"] == "blocks"
                  for item in children[root["id"]])
    lines = []
    leads = {root["id"]: ""}
    for item in items:
        lead = ""
        if item["depth"]:
            parent = item["parent_id"]
            last = children[parent][-1]["id"] == item["id"]
            lead = leads[parent] + ("└── " if last else "├── ")
            leads[item["id"]] = leads[parent] + ("    " if last else "│   ")
        line = f"{lead}{item['id']}: {item['title']} [P{item['priority']}] ({item['status']})"
        if item["depth"]:
            line += f" [{item['edge_from_parent']}]"
        elif item["status"] == "open":
            line += " [BLOCKED]" if blocked else " [READY]"
        lines.append(line)
    return f"\n🌲 {headers[direction]} for {root['id']}:\n\n" + "\n".join(lines) + "\n\n"


def delete_text(done: dict) -> str:
    ids = done["issue_ids"]
    single = len(ids) == 1 and not done["cascade"]
    if done["deleted"]:
        lines = [f"✓ Deleted {ids[0]}" if single else f"✓ Deleted {len(ids)} issue(s)",
                 f"  Removed {done['dependencies_removed']} dependency link(s)"]
        if not single:
            lines += [f"  Removed {done['labels_removed']} label(s)", f"  Removed {done['events_removed']} event(s)"]
        lines.append(f"  Updated text references in {done['references_updated']} issue(s)")
        if not single and done["orphaned_issues"]:
            lines.append(f"  ⚠ Orphaned {len(done['orphaned_issues'])} issue(s): {', '.join(done['orphaned_issues'])}")
        return "\n".join(lines) + "\n"
    lines = ["\n⚠️  DELETE PREVIEW", "\nIssue to delete:" if single else f"\nIssues to delete ({len(ids)}):"]
    lines += [f"  {item['id']}: {item['title']}" for item in done["issues"]]
    if done["cascade"]:
        lines.append("⚠ Cascade mode enabled - will also delete all dependent issues")
    if single:
        lines.append(f"\nDependency links to remove: {done['dependencies_removed']}")
        lines += [f"  {dep['issue_id']} → {dep['depends_on_id']} ({dep['type'] if dep['issue_id'] == ids[0] else 'inbound'})"
                  for dep in sorted(done["dependencies"], key=lambda dep: dep["issue_id"] != ids[0])]
        lines.append("\nConnected issues where text references will be updated:")
        lines += [f"  {item['id']}: {item['title']}" for item in done["references"]] or ["  (none have text references)"]
    if done["dry_run"] or not single:
        lines += [f"\nWould delete: {len(ids)} issues",
                  f"Would remove: {done['dependencies_removed']} dependencies, {done['labels_removed']} labels, {done['events_removed']} events"]
        if done["orphaned_issues"]:
            lines.append(f"Would orphan: {len(done['orphaned_issues'])} issues")
    if done["dry_run"]:
        lines.append("\n(Dry-run mode - no changes made)")
    elif single:
        lines += ["\nThis operation cannot be undone!", f"To proceed, run: bd delete {ids[0]} --force", ""]
    elif done["cascade"]:
        lines.append(f"To proceed with cascade deletion, run: bd delete {' '.join(ids)} --cascade --force")
    else:
        lines.append(f"To proceed, run: bd delete {' '.join(ids)} --force")
    return "\n".join(lines) + "\n"


def stale_text(items: list[dict], days: int) -> str:
    if not items:
        return f"No stale issues (none untouched for {days} days).\n"
    # Oldest first, as the server sends them, with the day of the last update.
    lines = "".join(f"{issue_line(item)}  (updated {item['updated_at'][:10]})\n" for item in items)
    return f"Stale issues ({len(items)} untouched for {days}+ days):\n\n{lines}"


def history_text(issue_id: str, events: list[dict]) -> str:
    if not events:
        return f"No history for {issue_id}.\n"
    lines = []
    for event in events:
        who = f" by {event['actor']}" if event.get("actor") else ""
        lines.append(f"{event['ts']}  {event['op']}{who}  [{event['issue'].get('status', '')}] {event['issue'].get('title', '')}")
    return f"History of {issue_id} ({len(events)} events):\n\n" + "\n".join(lines) + "\n"


def human_text(items: list[dict] | None) -> str:
    if not items:
        return "No human-needed beads found.\n"
    return "".join(issue_line(item) + "\n" for item in items)


WIDTH = 78


def _render_markdown(body: str) -> list[str]:
    """Imitate bd's terminal markdown: 2 space margin, lines padded to 78, bullets as `•` with a blank line before.

    A fenced code block loses its fence lines and keeps its text (with `- x` lines as they are) indented 2 more.
    """
    out: list[str] = []
    in_fence = just_closed = False
    for line in body.rstrip("\n").splitlines():
        if line.startswith("```"):
            if not in_fence and out and out[-1].strip():
                out.append("")
            just_closed = in_fence
            in_fence = not in_fence
            continue
        if in_fence:
            out.append("    " + line if line.strip() else "")
            continue
        if just_closed and line.strip() and out[-1].strip():
            out.append("")
        just_closed = False
        bullet = line.startswith(("- ", "* "))
        if bullet and (not out or (out[-1].strip() and not out[-1].startswith("  • "))):
            out.append("")
        if bullet:
            line = "• " + line[2:]
        out.append("  " + line if line.strip() else "")
    return [line.ljust(WIDTH) for line in out]


def _dep_line(arrow: str, dep: dict) -> str:
    return f"  {arrow} {_icon(dep['status'])} {dep['id']}: ({dep['issue_type'].upper()}) {dep['title']} P{dep['priority']}"


def file_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} bytes"


def show_text(item: dict, comments: list[dict]) -> str:
    who = [f"Created by: {item.get('created_by', '')}"]
    if item.get("assignee"):
        who.append(f"Assignee: {item['assignee']}")
    who.append(f"Type: {item['issue_type']}")
    lines = [f"{_icon(item['status'])} {item['id']} · {item['title']}   [P{item['priority']} · {item['status'].upper()}]",
             " · ".join(who)]
    dates = [f"{name}: {item[key][:10]}" for name, key in (("Created", "created_at"), ("Started", "started_at"),
                                                            ("Updated", "updated_at"), ("Closed", "closed_at")) if item.get(key)]
    lines.append(" · ".join(dates))
    if item.get("close_reason"):
        lines.append(f"Close reason: {item['close_reason']}")
    for title, key in (("DESCRIPTION", "description"), ("ACCEPTANCE CRITERIA", "acceptance_criteria"),
                       ("DESIGN", "design"), ("NOTES", "notes")):
        if item.get(key):
            lines += ["", title, "", *_render_markdown(item[key]), "", ""]
    if item.get("labels"):
        lines += ["", "LABELS: " + ", ".join(item["labels"])]
    if item.get("metadata"):
        lines += ["", "METADATA", *(f"  {key}: {value}" for key, value in sorted(item["metadata"].items()))]
    deps = item.get("dependencies") or []
    dependents = item.get("dependents") or []
    for title, arrow, group, wanted in (("PARENT", "↑", deps, True), ("DEPENDS ON", "→", deps, False),
                                        ("CHILDREN", "↓", dependents, True), ("BLOCKS", "←", dependents, False)):
        chosen = [d for d in group if (d["dependency_type"] == "parent-child") == wanted]
        if chosen:
            lines += ["", title] + [_dep_line(arrow, d) for d in chosen]
    if comments:
        lines += ["", "COMMENTS"]
        for comment in comments:
            lines += [f"  {comment['created_at'][:10]} {comment['created_at'][11:16]} {comment['author']}", "    ",
                      *("    " + line for line in _render_markdown(comment["text"]))]
    if item.get("attachments"):
        lines += ["", "ATTACHMENTS"]
        for file in item["attachments"]:
            lines.append(f"  {file['name']} · {file['content_type']} · {file_size(file['size'])} · {file['created_at'][:10]} · {file['created_by']}")
        lines.append(f"  Get one with: bd attachment get {item['id']} <name> --out <path>")
    # bd ends the page with one blank line, also when the bead has no comments.
    return "\n".join(lines) + "\n\n"


def comments_text(issue_id: str, comments: list[dict]) -> str:
    if not comments:
        return f"No comments on {issue_id}\n"
    lines = ["", f"Comments on {issue_id}:", ""]
    for comment in comments:
        lines += [f"[{comment['author']}] at {comment['created_at'][:10]} {comment['created_at'][11:16]}",
                  "  ", *("  " + line for line in _render_markdown(comment["text"])), ""]
    return "\n".join(lines) + "\n"


def search_text(query: str, items: list[dict]) -> str:
    if not items:
        return f"No issues found matching '{query}'\n"
    lines = [f"Found {len(items)} issues matching '{query}':"]
    for item in items:
        who = f" @{item['assignee']}" if item.get("assignee") else ""
        labels = f" [{' '.join(item['labels'])}]" if item.get("labels") else ""
        lines.append(f"{item['id']} [P{item['priority']}] [{item['issue_type']}] {item['status']}{who}{labels} - {item['title']}")
    return "\n".join(lines) + "\n"


def stats_text(stats: dict) -> str:
    summary = stats["summary"]
    body = (f"  Total Issues:           {summary['total_issues']}\n"
            f"  Open:                   {summary['open_issues']}\n"
            f"  In Progress:            {summary['in_progress_issues']}\n"
            f"  Blocked (status):       {summary.get('status_blocked_issues', '?')}\n"
            f"  Deferred:               {summary['deferred_issues']}\n"
            f"  Closed:                 {summary['closed_issues']}\n\n"
            f"  Ready to Work:          {summary['ready_issues']}\n"
            f"  Blocked by a dep:       {summary['blocked_issues']}\n")
    return f"\n📊 Issue Database Status\n\nSummary:\n{body}\nFor more details, use 'bd list' to see individual issues.\n\n"


def memories_text(items: list[dict], query: str) -> str:
    if not items:
        return f'No memories matching "{query}".\n' if query else "No memories stored. Use 'bd remember \"insight\"' to add one.\n"
    head = f'Memories matching "{query}":' if query else f"Memories ({len(items)}):"
    return f"{head}\n\n" + "".join(f"  {m['key']}\n    {m['value']}\n\n" for m in items)


def dep_list_text(issue_ids: list[str], items: list[dict], direction: str) -> str:
    if direction != "up" and len(issue_ids) > 1:
        # Several ids going down give bare edges, one block per id, as bd prints them.
        blocks = []
        for issue_id in issue_ids:
            edges = [edge for edge in items if edge["issue_id"] == issue_id]
            lines = "".join(f"  {edge['depends_on_id']} via {edge['type']}\n" for edge in edges)
            blocks.append(f"\n📋 Dependencies of {issue_id}:\n\n{lines}" if edges else f"\n{issue_id} has no dependencies\n")
        return "".join(blocks) + "\n"
    if not items:
        name = ", ".join(issue_ids)
        return f"\nNo issues depend on {name}\n" if direction == "up" else f"\n{name} has no dependencies\n"
    return "".join(f"  {i['id']}: {i['title']} [P{i['priority']}] ({i['status']}) via {i['dependency_type']}\n"
                   for i in items) + "\n"


def created_text(item: dict) -> str:
    return f"✓ Created issue: {item['id']} — {item['title']}\n  Priority: P{item['priority']}\n  Status: {item['status']}\n"
