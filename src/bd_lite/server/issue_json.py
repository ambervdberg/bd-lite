"""bd 1.3.1 JSON shapes for one bead, copied from the golden fixtures.

Empty text is left out like bd does. Key order follows bd so a diff against its output stays readable.
"""

import json
import sqlite3

from .errors import NotFound

BASE_ORDER = ("id", "title", "description", "acceptance_criteria", "design", "notes", "status", "priority",
              "issue_type", "assignee", "owner", "external_ref", "created_at", "created_by", "updated_at",
              "started_at", "closed_at", "close_reason", "defer_until")
ZERO_TIME = "0001-01-01T00:00:00Z"
_LAPSED = "status = 'deferred' AND defer_until != '' AND defer_until <= strftime('%Y-%m-%dT%H:%M:%SZ','now')"
ISSUES = (
    "(SELECT rowid AS rowid, id, prefix, title, description, acceptance_criteria, design, notes, "
    f"CASE WHEN {_LAPSED} THEN 'open' ELSE status END AS status, "
    "priority, issue_type, assignee, owner, external_ref, ephemeral, "
    f"CASE WHEN {_LAPSED} THEN '' ELSE defer_until END AS defer_until, "
    "created_at, created_by, updated_at, started_at, closed_at, close_reason, extra, rank, metadata FROM issues)"
)


def load(conn: sqlite3.Connection, issue_id: str) -> sqlite3.Row | None:
    return conn.execute(f"SELECT * FROM {ISSUES} WHERE id = ?", (issue_id,)).fetchone()


def must_load(conn: sqlite3.Connection, prefix: str, issue_id: str) -> sqlite3.Row:
    row = conn.execute(f"SELECT * FROM {ISSUES} WHERE id = ? AND prefix = ?", (issue_id, prefix)).fetchone()
    if row is None:
        raise NotFound(issue_id)
    return row


def labels_of(conn: sqlite3.Connection, issue_id: str) -> list[str]:
    return [r[0] for r in conn.execute("SELECT label FROM labels WHERE issue_id = ? ORDER BY label", (issue_id,))]


def base_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    out: dict = {}
    for key in BASE_ORDER:
        if key == "priority" or row[key] != "":
            out[key] = row[key]
    # A bead nobody ordered has no rank, so the key stays out.
    if row["rank"] is not None:
        out["rank"] = row["rank"]
    labels = labels_of(conn, row["id"])
    if labels:
        out["labels"] = labels
    metadata = json.loads(row["metadata"])
    if metadata:
        out["metadata"] = metadata
    if row["ephemeral"]:
        out["ephemeral"] = True
    out.update(json.loads(row["extra"]))
    return out


def full_deps(conn: sqlite3.Connection, issue_id: str) -> list[dict]:
    rows = conn.execute("SELECT issue_id, depends_on_id, type, created_at, created_by, metadata FROM deps "
                        "WHERE issue_id = ? ORDER BY created_at, depends_on_id", (issue_id,))
    return [dict(row) for row in rows]


def _brief(conn: sqlite3.Connection, other_id: str, dep_type: str) -> dict:
    other = load(conn, other_id)
    title, status, priority, issue_type = (other["title"], other["status"], other["priority"], other["issue_type"]) if other else ("", "", 0, "")
    return {"id": other_id, "title": title, "status": status, "priority": priority, "issue_type": issue_type,
            "created_at": ZERO_TIME, "updated_at": ZERO_TIME, "dependency_type": dep_type}


def counts(conn: sqlite3.Connection, issue_id: str) -> dict:
    # bd counts only blocking edges here, a parent-child or discovered-from edge counts as 0.
    def one(sql: str) -> int:
        return conn.execute(sql, (issue_id,)).fetchone()[0]

    return {"dependency_count": one("SELECT COUNT(*) FROM deps WHERE issue_id = ? AND type = 'blocks'"),
            "dependent_count": one("SELECT COUNT(*) FROM deps WHERE depends_on_id = ? AND type = 'blocks'"),
            "comment_count": one("SELECT COUNT(*) FROM comments WHERE issue_id = ?")}


def parent_of(conn: sqlite3.Connection, issue_id: str) -> str:
    row = conn.execute("SELECT depends_on_id FROM deps WHERE issue_id = ? AND type = 'parent-child'", (issue_id,)).fetchone()
    return row[0] if row else ""


def comment_dict(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "issue_id": row["issue_id"], "author": row["author"], "text": row["text"],
            "created_at": row["created_at"]}


def comments_of(conn: sqlite3.Connection, issue_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM comments WHERE issue_id = ? ORDER BY created_at, rowid", (issue_id,))
    return [comment_dict(row) for row in rows]


def list_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    out = base_dict(conn, row)
    deps = full_deps(conn, row["id"])
    if deps:
        out["dependencies"] = deps
    out.update(counts(conn, row["id"]))
    attachment_count = conn.execute("SELECT COUNT(*) FROM attachments WHERE issue_id = ?", (row["id"],)).fetchone()[0]
    if attachment_count:
        out["attachment_count"] = attachment_count
    parent = parent_of(conn, row["id"])
    if parent:
        out["parent"] = parent
    return out


def show_item(conn: sqlite3.Connection, row: sqlite3.Row, *, include_dependents: bool) -> dict:
    out = base_dict(conn, row)
    deps = [_brief(conn, r[0], r[1]) for r in conn.execute(
        "SELECT depends_on_id, type FROM deps WHERE issue_id = ? ORDER BY created_at, depends_on_id", (row["id"],)).fetchall()]
    if deps:
        out["dependencies"] = deps
    if include_dependents:
        dependents = [_brief(conn, r[0], r[1]) for r in conn.execute(
            "SELECT issue_id, type FROM deps WHERE depends_on_id = ? ORDER BY created_at, issue_id", (row["id"],)).fetchall()]
        if dependents:
            out["dependents"] = dependents
    found = counts(conn, row["id"])
    # show counts every edge type, list and children count only blocking edges, as bd does.
    found["dependency_count"] = conn.execute("SELECT COUNT(*) FROM deps WHERE issue_id = ?", (row["id"],)).fetchone()[0]
    found["dependent_count"] = conn.execute("SELECT COUNT(*) FROM deps WHERE depends_on_id = ?", (row["id"],)).fetchone()[0]
    out.update(dependent_count=found["dependent_count"], dependency_count=found["dependency_count"],
               comment_count=found["comment_count"])
    if found["comment_count"]:
        out["comments_omitted"] = True
    return out


def export_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    out = {"_type": "issue", **base_dict(conn, row)}
    comments = comments_of(conn, row["id"])
    if comments:
        out["comments"] = comments
    deps = full_deps(conn, row["id"])
    if deps:
        out["dependencies"] = deps
    out.update(counts(conn, row["id"]))
    return out
