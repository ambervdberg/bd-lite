"""beads JSONL, the format of `bd export` and `bd import`. The switch and the backup use it.

Fields bd-lite does not model go to issues.extra and come back out on export, so a round trip loses nothing.
"""

import json
import sqlite3
import uuid

from . import clock, events, issue_json, writes
from .errors import BdError

_TEXT_COLUMNS = tuple(c for c in issue_json.BASE_ORDER if c not in ("id", "priority"))
_KNOWN = set(issue_json.BASE_ORDER) | {"labels", "ephemeral", "rank"}
_DERIVED = {"_type", "dependencies", "comments", "dependency_count", "dependent_count", "comment_count",
            "attachment_count", "parent"}
# Export order stays priority then newest first. Rank travels as a field, so the file order carries no meaning.
_ORDER = " ORDER BY priority ASC, created_at DESC, rowid DESC"


def _dumps(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"))


def export_lines(conn: sqlite3.Connection, prefix: str, *, include_all: bool) -> list[str]:
    sql = "SELECT * FROM issues WHERE prefix = ?" + ("" if include_all else " AND ephemeral = 0") + _ORDER
    lines = [_dumps(issue_json.export_item(conn, row)) for row in conn.execute(sql, (prefix,)).fetchall()]
    if include_all:
        lines += [_dumps({"_type": "memory", "key": key, "value": value})
                  for key, value in conn.execute("SELECT key, value FROM memories WHERE prefix = ? ORDER BY key", (prefix,))]
    return lines


def _text(value: object) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value)


def _upsert_issue(conn: sqlite3.Connection, prefix: str, record: dict) -> None:
    issue_id = record["id"]
    holder = conn.execute("SELECT prefix FROM issues WHERE id = ?", (issue_id,)).fetchone()
    if holder is not None and holder[0] != prefix:
        # The upsert would move the bead out of its own repo.
        raise BdError(f"{issue_id} belongs to another repo")
    created = record.get("created_at") or clock.now()
    values = {column: _text(record.get(column)) for column in _TEXT_COLUMNS}
    values.update(status=values["status"] or "open", issue_type=values["issue_type"] or "task", created_at=created,
                  updated_at=values["updated_at"] or created)
    # A metadata object gets its own column. Any other metadata shape stays in extra, so it still round-trips.
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    extra = {key: value for key, value in record.items()
             if key not in _KNOWN and key not in _DERIVED and not (key == "metadata" and isinstance(value, dict))}
    columns = ["id", "prefix", "priority", *_TEXT_COLUMNS, "ephemeral", "extra", "rank", "metadata"]
    row = [issue_id, prefix, int(record.get("priority") if record.get("priority") is not None else 2),
           *(values[c] for c in _TEXT_COLUMNS), 1 if record.get("ephemeral") else 0, json.dumps(extra, ensure_ascii=False),
           record.get("rank"), json.dumps(metadata, ensure_ascii=False)]
    conn.execute(f"INSERT INTO issues({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) "
                 f"ON CONFLICT(id) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in columns[1:])}", row)
    conn.execute("DELETE FROM labels WHERE issue_id = ?", (issue_id,))
    conn.executemany("INSERT OR IGNORE INTO labels(issue_id, label) VALUES (?, ?)",
                     [(issue_id, label) for label in record.get("labels") or []])
    conn.execute("DELETE FROM deps WHERE issue_id = ?", (issue_id,))
    conn.executemany("INSERT OR REPLACE INTO deps(issue_id, depends_on_id, type, created_at, created_by, metadata) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     [(issue_id, d["depends_on_id"], d.get("type") or "blocks", d.get("created_at") or created,
                       d.get("created_by") or "", _text(d.get("metadata")) or "{}") for d in record.get("dependencies") or []])
    for c in record.get("comments") or []:
        comment_id = str(c.get("id") or uuid.uuid4())
        owner = conn.execute("SELECT issue_id FROM comments WHERE id = ?", (comment_id,)).fetchone()
        values = (issue_id, c.get("author") or "", c.get("text") or "", c.get("created_at") or created)
        if owner is not None and owner[0] != issue_id:
            # comments.id is one global key, so a clash with another issue's comment gets a new id instead of a drop.
            # A rerun finds the earlier copy by content, so the import stays idempotent.
            if conn.execute("SELECT 1 FROM comments WHERE issue_id = ? AND author = ? AND text = ? AND created_at = ?",
                            values).fetchone():
                continue
            comment_id = str(uuid.uuid4())
        conn.execute("INSERT OR IGNORE INTO comments(id, issue_id, author, text, created_at) VALUES (?, ?, ?, ?, ?)",
                     (comment_id, *values))


def import_lines(conn: sqlite3.Connection, prefix: str, lines, *, record_events: bool = False) -> dict:
    counts = {"issues": 0, "memories": 0}
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("_type") == "memory":
            conn.execute("INSERT INTO memories(prefix, key, value, created_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(prefix, key) DO UPDATE SET value = excluded.value",
                         (prefix, record["key"], record["value"], clock.now()))
            counts["memories"] += 1
        else:
            _upsert_issue(conn, prefix, record)
            if record_events:
                # bd import writes no events, but the board and the Changes tab need to see the bead.
                events.record(conn, prefix, "create", record["id"], "")
            counts["issues"] += 1
    return counts


def _append_beads_events(conn: sqlite3.Connection, prefix: str, lines) -> int:
    # A later switch exports the same beads journal again, so only events past the last one taken go in.
    # bd's seq starts at 1 again after a re-clone or a migration, so another first event resets that floor.
    found = [json.loads(line) for line in lines if line.strip()]
    first = next((event for event in found if int(event.get("seq") or 0) == 1), None)
    fingerprint = f"{first.get('ts')}|{first.get('issue_id')}" if first else ""
    key, first_key = f"beads_seq:{prefix}", f"beads_first:{prefix}"
    last = int(writes.get_setting(conn, key) or 0)
    if fingerprint and fingerprint != writes.get_setting(conn, first_key):
        last = 0
    top, added = last, 0
    for event in found:
        seq = int(event.get("seq") or 0)
        if seq <= last:
            continue
        conn.execute("INSERT INTO events(prefix, issue_id, op, actor, ts, issue, dep, comment, attachment) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (prefix, event.get("issue_id") or "", event.get("op") or "", event.get("actor") or "",
                      event.get("ts") or clock.now(), json.dumps(event.get("issue") or {}, ensure_ascii=False),
                      json.dumps(event["dep"]) if event.get("dep") else None,
                      json.dumps(event["comment"], ensure_ascii=False) if event.get("comment") else None,
                      json.dumps(event["attachment"], ensure_ascii=False) if event.get("attachment") is not None else None))
        top, added = max(top, seq), added + 1
    writes.set_setting(conn, key, str(top))
    if fingerprint:
        writes.set_setting(conn, first_key, fingerprint)
    return added


def replace_repo(conn: sqlite3.Connection, name: str, prefix: str, issue_lines, event_lines) -> dict:
    writes.add_repo(conn, name, prefix)
    # Attachments stay because issue ids survive a beads round trip.
    for table in ("labels", "deps", "comments"):
        conn.execute(f"DELETE FROM {table} WHERE issue_id IN (SELECT id FROM issues WHERE prefix = ?)", (prefix,))
    conn.execute("DELETE FROM issues WHERE prefix = ?", (prefix,))
    conn.execute("DELETE FROM memories WHERE prefix = ?", (prefix,))
    counts = import_lines(conn, prefix, issue_lines)
    counts["events"] = _append_beads_events(conn, prefix, event_lines)
    return counts
