"""Permanent issue deletion and its preview, inside the caller's write transaction."""

import re
import sqlite3

from . import clock, events, issue_json
from .errors import BdError


def delete_issues(conn: sqlite3.Connection, prefix: str, actor: str, ids: list[str], *,
                  force: bool, cascade: bool, dry_run: bool) -> dict:
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise BdError("no issue IDs provided")
    missing = [issue_id for issue_id in ids if conn.execute(
        "SELECT 1 FROM issues WHERE prefix = ? AND id = ?", (prefix, issue_id)).fetchone() is None]
    if missing:
        message = f"issue {missing[0]} not found" if len(missing) == 1 else f"issues not found: {', '.join(missing)}"
        raise BdError(message, status=404)
    deleting = set(ids)
    if cascade:
        for issue_id in ids:
            for row in conn.execute("SELECT d.issue_id FROM deps d JOIN issues i ON i.id = d.issue_id "
                                    "WHERE d.depends_on_id = ? ORDER BY d.created_at, d.issue_id", (issue_id,)).fetchall():
                if row[0] not in deleting:
                    deleting.add(row[0])
                    ids.append(row[0])
    marks = ", ".join("?" for _ in ids)
    deps = [dict(row) for row in conn.execute(
        f"SELECT * FROM deps WHERE issue_id IN ({marks}) OR depends_on_id IN ({marks}) "
        "ORDER BY created_at, issue_id, depends_on_id", [*ids, *ids])]
    orphans = list(dict.fromkeys(dep["issue_id"] for dep in deps if dep["issue_id"] not in deleting))
    connected = list(dict.fromkeys(other for dep in deps for other in (dep["issue_id"], dep["depends_on_id"])
                                   if other not in deleting))
    references = []
    changes = {}
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True)) + r")\b")
    for other in connected:
        row = issue_json.load(conn, other)
        if row is None:
            continue
        fields = {}
        for field in ("description", "notes", "design", "acceptance_criteria"):
            value = pattern.sub(lambda match: f"[deleted:{match[0]}]", row[field])
            if value != row[field]:
                fields[field] = value
        if fields:
            references.append({"id": other, "title": row["title"]})
        changes[other] = fields
    counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table} WHERE issue_id IN ({marks})", ids).fetchone()[0]
              for table in ("labels", "events")}
    result = {"deleted": False, "issue_ids": ids, "issues": [issue_json.base_dict(conn, issue_json.load(conn, i)) for i in ids],
              "dependencies": deps, "references": references, "orphaned_issues": orphans,
              "dependencies_removed": len(deps), "labels_removed": counts["labels"], "events_removed": counts["events"],
              "references_updated": len(references), "cascade": cascade, "dry_run": dry_run}
    if orphans and not cascade and not force:
        first = next(i for i in ids if any(d["depends_on_id"] == i and d["issue_id"] not in deleting for d in deps))
        result["error"] = (f"issue {first} has dependents not in deletion set. "
                           "Use --cascade to delete them or --force to orphan them")
    if not force or dry_run:
        return result
    conn.execute(f"DELETE FROM deps WHERE issue_id IN ({marks}) OR depends_on_id IN ({marks})", [*ids, *ids])
    for table in ("labels", "comments", "events", "attachments"):
        conn.execute(f"DELETE FROM {table} WHERE issue_id IN ({marks})", ids)
    conn.execute(f"DELETE FROM issues WHERE id IN ({marks})", ids)
    # A marker keeps the delete in the change feed: the board drops the card and the stream seq moves.
    for issue_id in ids:
        events.record_deleted(conn, prefix, issue_id, actor)
    for other, fields in changes.items():
        fields["updated_at"] = clock.now()
        conn.execute(f"UPDATE issues SET {', '.join(f'{key} = ?' for key in fields)} WHERE id = ?",
                     [*fields.values(), other])
        row = issue_json.load(conn, other)
        events.record(conn, row["prefix"], "update", other, actor)
    result["deleted"] = True
    return result
