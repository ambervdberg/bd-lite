"""The event journal in bd's `events export` shape. Issue deletion removes its events too and leaves one `deleted` marker.

Each event holds the bead's snapshot after the change, which other tools diff.
"""

import json
import sqlite3

from . import clock, issue_json


def record(conn: sqlite3.Connection, prefix: str, op: str, issue_id: str, actor: str, *,
           dep: dict | None = None, comment: dict | None = None, attachment: dict | None = None) -> None:
    snapshot = issue_json.base_dict(conn, issue_json.load(conn, issue_id))
    conn.execute("INSERT INTO events(prefix, issue_id, op, actor, ts, issue, dep, comment, attachment) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (prefix, issue_id, op, actor or "", clock.now(), json.dumps(snapshot, ensure_ascii=False),
                  json.dumps(dep) if dep else None, json.dumps(comment, ensure_ascii=False) if comment else None,
                  json.dumps(attachment, ensure_ascii=False) if attachment is not None else None))


def record_deleted(conn: sqlite3.Connection, prefix: str, issue_id: str, actor: str) -> None:
    """Leaves a marker for the change feed after the issue and its events are gone. `export` skips it."""
    conn.execute("INSERT INTO events(prefix, issue_id, op, actor, ts, issue) VALUES (?, ?, 'deleted', ?, ?, '{}')",
                 (prefix, issue_id, actor or "", clock.now()))


def as_dict(row: sqlite3.Row) -> dict:
    out = {"seq": row["seq"], "ts": row["ts"], "op": row["op"], "issue_id": row["issue_id"]}
    if row["actor"]:
        out["actor"] = row["actor"]
    out["issue"] = json.loads(row["issue"])
    if row["dep"]:
        out["dep"] = json.loads(row["dep"])
    if row["comment"]:
        out["comment"] = json.loads(row["comment"])
    if row["attachment"]:
        out["attachment"] = json.loads(row["attachment"])
    return out


def export(conn: sqlite3.Connection, prefix: str, since: int = 0, issue_id: str = "") -> list[dict]:
    rows = conn.execute("SELECT * FROM events WHERE prefix = ? AND seq > ? AND op != 'deleted' AND (? = '' OR issue_id = ?) ORDER BY seq",
                        (prefix, since, issue_id, issue_id))
    return [as_dict(row) for row in rows]
