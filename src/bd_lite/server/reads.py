"""All reads. Each function takes a read connection and returns bd's JSON shape."""

import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

from . import attachments, clock, issue_json, query
from .errors import BdError, NotFound

# Ranked beads first within a priority (NULL rank last), then newest first. Beads made in the same second keep their insertion order.
_ORDER = " ORDER BY i.priority, i.rank IS NULL, i.rank, i.created_at DESC, i.rowid DESC"
_MISSING_HINT = ("Hint: this ID may have never existed, or may reference a deleted/purged record with no trace left "
                 "in the live database — try 'bd history {id}'")


@dataclass(frozen=True)
class ListFilter:
    statuses: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()
    exclude_labels: tuple[str, ...] = ()
    issue_type: str = ""
    include_ephemeral: bool = False
    only_ephemeral: bool = False
    all: bool = False
    created_after: str = ""
    closed_after: str = ""
    title_contains: str = ""
    assignee: str = ""
    parent: str = ""
    labels_any: tuple[str, ...] = ()
    external_contains: str = ""
    metadata: tuple[tuple[str, str], ...] = ()
    limit: int = 50


def prefix_of(conn: sqlite3.Connection, repo_name: str) -> str:
    row = conn.execute("SELECT prefix FROM repos WHERE name = ?", (repo_name,)).fetchone()
    if row is None:
        # stderr set, so the client prints the spec's words with no "Error: " in front.
        raise BdError("not in a bd-lite repo", status=404, stderr=["not in a bd-lite repo"])
    return row[0]


def repos(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT name, prefix FROM repos ORDER BY name")]


def blocked_ids(conn: sqlite3.Connection, prefix: str) -> set[str]:
    # Blocked = an open `blocks` target, or a blocked parent. A target in no loaded repo does not block.
    blocked = {row[0] for row in conn.execute(
        "SELECT d.issue_id FROM deps d JOIN issues i ON i.id = d.issue_id JOIN issues t ON t.id = d.depends_on_id "
        "WHERE i.prefix = ? AND d.type = 'blocks' AND t.status != 'closed'", (prefix,))}
    children: dict[str, list[str]] = defaultdict(list)
    for child, parent in conn.execute(
            "SELECT d.issue_id, d.depends_on_id FROM deps d JOIN issues i ON i.id = d.issue_id "
            "WHERE i.prefix = ? AND d.type = 'parent-child'", (prefix,)):
        children[parent].append(child)
    todo = list(blocked)
    while todo:
        for child in children.get(todo.pop(), ()):
            if child not in blocked:
                blocked.add(child)
                todo.append(child)
    return blocked


def _marks(values) -> str:
    return ", ".join("?" for _ in values)


def list_issues(conn: sqlite3.Connection, prefix: str, flt: ListFilter) -> list[dict]:
    where, params = ["i.prefix = ?"], [prefix]
    if flt.statuses:
        where.append(f"i.status IN ({_marks(flt.statuses)})")
        params += flt.statuses
    elif not flt.all:
        where.append("i.status != 'closed'")
    if flt.only_ephemeral:
        where.append("i.ephemeral = 1")
    elif not flt.include_ephemeral:
        where.append("i.ephemeral = 0")
    if flt.issue_type:
        where.append("i.issue_type = ?")
        params.append(flt.issue_type)
    for wanted in flt.labels:
        where.append("EXISTS (SELECT 1 FROM labels l WHERE l.issue_id = i.id AND l.label = ?)")
        params.append(wanted)
    if flt.exclude_labels:
        where.append(f"NOT EXISTS (SELECT 1 FROM labels l WHERE l.issue_id = i.id AND l.label IN ({_marks(flt.exclude_labels)}))")
        params += flt.exclude_labels
    if flt.created_after:
        where.append("i.created_at > ?")
        params.append(flt.created_after)
    if flt.closed_after:
        where.append("i.closed_at != '' AND i.closed_at > ?")
        params.append(flt.closed_after)
    if flt.title_contains:
        where.append("instr(lower(i.title), lower(?)) > 0")
        params.append(flt.title_contains)
    if flt.assignee:
        where.append("i.assignee = ?")
        params.append(flt.assignee)
    if flt.parent:
        where.append("EXISTS (SELECT 1 FROM deps d WHERE d.issue_id = i.id AND d.type = 'parent-child' AND d.depends_on_id = ?)")
        params.append(flt.parent)
    if flt.labels_any:
        where.append(f"EXISTS (SELECT 1 FROM labels l WHERE l.issue_id = i.id AND l.label IN ({_marks(flt.labels_any)}))")
        params += flt.labels_any
    if flt.external_contains:
        where.append("instr(i.external_ref, ?) > 0")
        params.append(flt.external_contains)
    for key, value in flt.metadata:
        where.append("EXISTS (SELECT 1 FROM json_each(i.metadata) m WHERE m.key = ? AND m.value = ?)")
        params += [key, value]
    sql = f"SELECT i.* FROM {issue_json.ISSUES} i WHERE {' AND '.join(where)}{_ORDER}"
    if flt.limit:
        sql += " LIMIT ?"
        params.append(flt.limit)
    return [issue_json.list_item(conn, row) for row in conn.execute(sql, params).fetchall()]


def query_issues(conn: sqlite3.Connection, prefix: str, expr: str, *, include_closed: bool = False,
                 limit: int = 50) -> list[dict]:
    where = query.parse(expr)
    sql = f"SELECT i.* FROM {issue_json.ISSUES} i WHERE i.prefix = ? AND i.ephemeral = 0 AND ({where.sql})"
    # Like bd query, closed beads stay out unless asked for, and asking for a status counts as asking.
    if not include_closed and not where.names_status:
        sql += " AND i.status != 'closed'"
    params: list = [prefix, *where.params]
    sql += _ORDER
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [issue_json.list_item(conn, row) for row in conn.execute(sql, params).fetchall()]


def stale(conn: sqlite3.Connection, prefix: str, *, days: int = 30, statuses: tuple[str, ...] = ("open", "in_progress"),
          limit: int = 50) -> list[dict]:
    try:
        cutoff = clock.ago(days=days)
    except OverflowError:
        raise BdError(f"invalid number for --days: {days} is too large") from None
    # Oldest first, like bd stale, so the most forgotten bead leads.
    sql = (f"SELECT i.* FROM {issue_json.ISSUES} i WHERE i.prefix = ? AND i.ephemeral = 0 AND i.status IN ({_marks(statuses)}) "
           "AND i.updated_at < ? ORDER BY i.updated_at, i.rowid")
    params: list = [prefix, *statuses, cutoff]
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [issue_json.list_item(conn, row) for row in conn.execute(sql, params).fetchall()]


def ready(conn: sqlite3.Connection, prefix: str, *, exclude_labels=(), labels=(), limit: int = 10) -> list[dict]:
    blocked = blocked_ids(conn, prefix)
    # bd's ready list is oldest first within a priority, unlike list. A deferred bead whose date passed is ready again.
    rows = conn.execute(f"SELECT i.* FROM {issue_json.ISSUES} i WHERE i.prefix = ? AND i.ephemeral = 0 "
                        "AND i.status = 'open' "
                        "AND (i.defer_until = '' OR i.defer_until <= ?) ORDER BY i.priority, i.rank IS NULL, i.rank, i.created_at, i.rowid",
                        (prefix, clock.now())).fetchall()
    out = []
    for row in rows:
        if row["id"] in blocked:
            continue
        have = set(issue_json.labels_of(conn, row["id"]))
        if have & set(exclude_labels) or not set(labels) <= have:
            continue
        item = issue_json.list_item(conn, row)
        out.append(item)
        if limit and len(out) >= limit:
            break
    return out


def show(conn: sqlite3.Connection, prefix: str, issue_ids: list[str], *, include_dependents: bool = False) -> list[dict]:
    found, missing = [], []
    for issue_id in issue_ids:
        row = conn.execute(f"SELECT * FROM {issue_json.ISSUES} WHERE id = ? AND prefix = ?", (issue_id, prefix)).fetchone()
        if row is None:
            missing.append(issue_id)
        else:
            item = issue_json.show_item(conn, row, include_dependents=include_dependents)
            files = attachments.list_for_issue(conn, prefix, issue_id)
            if files:
                repo = conn.execute("SELECT name FROM repos WHERE prefix = ?", (prefix,)).fetchone()[0]
                for file in files:
                    file["url"] = f"/api/r/{quote(repo, safe='')}/attachment?id={quote(issue_id, safe='')}&name={quote(file['name'], safe='')}"
                item["attachments"] = files
            found.append(item)
    if missing:
        lines = [line for i in missing for line in (f"Issue {i} not found", _MISSING_HINT.format(id=i))]
        raise BdError(f"Issue {missing[0]} not found", status=404, stderr=lines,
                      json_body={"error": "no issues found matching the provided IDs", "schema_version": 1})
    return found


def blocked(conn: sqlite3.Connection, prefix: str, *, parent: str = "", labels=(), labels_any=(),
            exclude_labels=(), unlisted: bool = False) -> list[dict]:
    blocked_set = blocked_ids(conn, prefix)
    descendants = set()
    if parent:
        todo = [parent]
        while todo:
            for row in conn.execute("SELECT issue_id FROM deps WHERE depends_on_id = ? AND type = 'parent-child'",
                                    (todo.pop(),)).fetchall():
                if row[0] != parent and row[0] not in descendants:
                    descendants.add(row[0])
                    todo.append(row[0])
    rows = conn.execute(f"SELECT * FROM {issue_json.ISSUES} WHERE prefix = ? AND ephemeral = 0 AND status != 'closed' "
                        "ORDER BY priority, created_at DESC, rowid DESC", (prefix,)).fetchall()
    out = []
    for row in rows:
        by_dep = row["id"] in blocked_set
        if by_dep == unlisted or (unlisted and row["status"] != "blocked"):
            continue
        if parent and row["id"] not in descendants:
            continue
        have = set(issue_json.labels_of(conn, row["id"]))
        if not set(labels) <= have or (labels_any and not have.intersection(labels_any)) or have.intersection(exclude_labels):
            continue
        if unlisted:
            out.append(issue_json.list_item(conn, row))
            continue
        targets = [r[0] for r in conn.execute(
            "SELECT d.depends_on_id FROM deps d JOIN issues t ON t.id = d.depends_on_id "
            "WHERE d.issue_id = ? AND d.type = 'blocks' AND t.status != 'closed' "
            "ORDER BY d.created_at, d.depends_on_id", (row["id"],))]
        if not targets:
            targets = [issue_json.parent_of(conn, row["id"])]
        out.append({**issue_json.list_item(conn, row), "blocked_by_count": len(targets), "blocked_by": targets})
    return out


def dep_tree(conn: sqlite3.Connection, prefix: str, issue_id: str, *, direction: str = "down",
             max_depth: int = 50) -> list[dict]:
    show(conn, prefix, [issue_id])
    if direction not in ("down", "up", "both"):
        raise BdError("--direction must be 'down', 'up', or 'both'")
    if max_depth < 1:
        raise BdError("--max-depth must be >= 1")
    visited = set()
    out = []
    todo = [(issue_id, 0, "", "")]
    while todo:
        node, depth, parent, edge_type = todo.pop()
        if node in visited:
            continue
        row = issue_json.load(conn, node)
        if row is None:
            continue
        visited.add(node)
        item = {**issue_json.list_item(conn, row), "depth": depth, "parent_id": parent, "truncated": False}
        if parent:
            item["edge_from_parent"] = edge_type
        out.append(item)
        if depth + 1 >= max_depth:
            continue
        edges = []
        for near, far in (("issue_id", "depends_on_id"), ("depends_on_id", "issue_id")):
            if (direction == "down" and near != "issue_id") or (direction == "up" and near != "depends_on_id"):
                continue
            edges.extend(conn.execute(f"SELECT {far}, type, created_at FROM deps WHERE {near} = ? AND type != 'relates-to'",
                                      (node,)).fetchall())
        edges.sort(key=lambda edge: (edge["created_at"], edge[0]))
        todo.extend((edge[0], depth + 1, node, edge["type"]) for edge in reversed(edges))
    return out


def dep_list(conn: sqlite3.Connection, prefix: str, issue_ids: list[str], *, direction: str = "down",
             dep_type: str = "") -> list[dict]:
    if direction not in ("down", "up"):
        raise BdError(f"invalid direction: {direction} (expected down or up)")
    for issue_id in issue_ids:
        if conn.execute("SELECT 1 FROM issues WHERE id = ? AND prefix = ?", (issue_id, prefix)).fetchone() is None:
            message = f"resolving {issue_id}: {NotFound(issue_id).message}"
            raise BdError(message, status=404, json_body={"error": message, "schema_version": 1})
    if direction == "down" and len(issue_ids) > 1:
        # bd prints two shapes: several ids going down give the edge records themselves.
        return [edge for issue_id in issue_ids for edge in issue_json.full_deps(conn, issue_id)
                if not dep_type or edge["type"] == dep_type]
    # One id, or --direction=up, gives the beads on the other end with the edge type.
    near, far = ("issue_id", "depends_on_id") if direction == "down" else ("depends_on_id", "issue_id")
    out = []
    for issue_id in issue_ids:
        for other_id, edge_type in conn.execute(f"SELECT {far}, type FROM deps WHERE {near} = ? ORDER BY created_at, {far}",
                                                (issue_id,)).fetchall():
            other = issue_json.load(conn, other_id)
            if other is not None and (not dep_type or edge_type == dep_type):
                out.append({**issue_json.base_dict(conn, other), "dependency_type": edge_type})
    return out


def comments(conn: sqlite3.Connection, prefix: str, issue_id: str) -> list[dict]:
    issue_json.must_load(conn, prefix, issue_id)
    return issue_json.comments_of(conn, issue_id)


def children(conn: sqlite3.Connection, prefix: str, issue_id: str) -> list[dict]:
    try:
        issue_json.must_load(conn, prefix, issue_id)
    except NotFound:
        raise BdError(f"error checking parent issue: not found: issue {issue_id}", status=404) from None
    return list_issues(conn, prefix, ListFilter(all=True, include_ephemeral=True, parent=issue_id, limit=0))


def search(conn: sqlite3.Connection, prefix: str, query: str, *, statuses: tuple[str, ...] = (),
           limit: int = 50) -> list[dict]:
    # "#1229" also has to find "PR 1229", and the bare digits match both spellings.
    if re.fullmatch(r"#\d+", query):
        query = query[1:]
    near = " OR ".join(f"instr(lower(i.{field}), lower(?)) > 0" for field in ("title", "description", "id"))
    sql = (f"SELECT i.* FROM {issue_json.ISSUES} i WHERE i.prefix = ? AND i.ephemeral = 0 AND ({near} "
           "OR instr(lower(i.close_reason), lower(?)) > 0 "
           "OR EXISTS (SELECT 1 FROM comments c WHERE c.issue_id = i.id AND instr(lower(c.text), lower(?)) > 0))")
    params: list = [prefix, *[query] * 5]
    if statuses:
        sql += f" AND i.status IN ({_marks(statuses)})"
        params += statuses
    # Title, description and id matches lead, so a comment or close reason match never pushes one past the limit.
    sql += f" ORDER BY ({near}) DESC, {_ORDER.removeprefix(' ORDER BY ')}"
    params += [query] * 3
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    # bd's search items carry the counts but no dependencies list.
    return [{k: v for k, v in issue_json.list_item(conn, row).items() if k != "dependencies"}
            for row in conn.execute(sql, params).fetchall()]


def closed_search(conn: sqlite3.Connection, prefix: str, query: str, *, label: str = "",
                  issue_type: str = "", priority: int | None = None, limit: int = 20) -> dict:
    where, params = ["i.prefix = ?", "i.status = 'closed'", "i.ephemeral = 0"], [prefix]
    if issue_type:
        where.append("i.issue_type = ?")
        params.append(issue_type)
    if priority is not None:
        where.append("i.priority = ?")
        params.append(priority)
    rows = conn.execute(f"SELECT i.* FROM {issue_json.ISSUES} i WHERE {' AND '.join(where)} "
                        "ORDER BY i.closed_at DESC, i.id", params).fetchall()
    # Python lower matches the page for labels and text with non ASCII capitals.
    wanted, wanted_label = query.strip().lower(), label.strip().lower()
    labels = defaultdict(list)
    if wanted_label:
        for issue_id, name in conn.execute(
                "SELECT l.issue_id, l.label FROM labels l JOIN issues i ON i.id = l.issue_id "
                "WHERE i.prefix = ? AND i.status = 'closed' AND i.ephemeral = 0", (prefix,)):
            labels[issue_id].append(name.lower())
    matched = [row for row in rows
               if wanted in (row["id"] + " " + row["title"] + " " + row["description"]).lower()
               and (not wanted_label or any(wanted_label in name for name in labels[row["id"]]))]
    return {"items": [issue_json.list_item(conn, row) for row in (matched[:limit] if limit else matched)],
            "total": len(matched)}


def human_list(conn: sqlite3.Connection, prefix: str) -> list[dict] | None:
    rows = conn.execute(f"SELECT i.* FROM {issue_json.ISSUES} i WHERE i.prefix = ? AND i.status != 'closed' AND EXISTS "
                        f"(SELECT 1 FROM labels l WHERE l.issue_id = i.id AND l.label = 'human'){_ORDER}", (prefix,)).fetchall()
    # bd prints null, not [], when the queue is empty.
    return [issue_json.base_dict(conn, row) for row in rows] or None


def _hours(start: str, end: str) -> float:
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (datetime.strptime(end, fmt) - datetime.strptime(start, fmt)).total_seconds() / 3600


def _go_number(value: float) -> float | int:
    # Go's JSON writes a whole float as 0, not 0.0.
    return int(value) if value == int(value) else value


def stats(conn: sqlite3.Connection, prefix: str) -> dict:
    rows = conn.execute(f"SELECT id, status, created_at, closed_at FROM {issue_json.ISSUES} WHERE prefix = ? AND ephemeral = 0",
                        (prefix,)).fetchall()
    by_status = Counter(row["status"] for row in rows)
    blocked = blocked_ids(conn, prefix)
    lead = [_hours(r["created_at"], r["closed_at"]) for r in rows if r["status"] == "closed" and r["closed_at"]]
    summary = {
        "average_lead_time_hours": _go_number(round(sum(lead) / len(lead), 2)) if lead else 0,
        "blocked_issues": sum(1 for r in rows if r["id"] in blocked and r["status"] != "closed"),
        "closed_issues": by_status["closed"],
        "deferred_issues": by_status["deferred"],
        "epics_eligible_for_closure": 0,
        "in_progress_issues": by_status["in_progress"],
        "open_issues": by_status["open"],
        "pinned_issues": by_status["pinned"],
        "ready_issues": len(ready(conn, prefix, limit=0)),
        "status_blocked_issues": by_status["blocked"],
        "total_issues": len(rows),
    }
    return {"schema_version": 1, "summary": summary}


def memories(conn: sqlite3.Connection, prefix: str, query: str = "") -> list[dict]:
    rows = conn.execute("SELECT key, value FROM memories WHERE prefix = ? ORDER BY key", (prefix,)).fetchall()
    wanted = query.lower()
    return [dict(row) for row in rows if wanted in row["key"].lower() or wanted in row["value"].lower()]


def changes(conn: sqlite3.Connection, since: int, repo_name: str = "", include_ephemeral: bool = False) -> dict:
    sql = ("SELECT e.issue_id, r.name, MAX(e.seq) AS last FROM events e JOIN repos r ON r.prefix = e.prefix "
           "WHERE e.seq > ?")
    params: list = [since]
    if repo_name:
        sql += " AND r.name = ?"
        params.append(repo_name)
    items = []
    deleted = []
    for issue_id, name, _ in conn.execute(sql + " GROUP BY e.issue_id, r.name ORDER BY last", params).fetchall():
        row = issue_json.load(conn, issue_id)
        if row is None:
            if conn.execute("SELECT 1 FROM events WHERE issue_id = ? AND op = 'deleted'", (issue_id,)).fetchone():
                deleted.append(issue_id)
            continue
        # Signals are ephemeral beads, so they come only when asked for, like in the list read.
        if row is not None and (include_ephemeral or not row["ephemeral"]):
            items.append({**issue_json.list_item(conn, row), "repo": name})
    top = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
    return {"seq": max(top, since), "issues": items, "deleted": deleted}
