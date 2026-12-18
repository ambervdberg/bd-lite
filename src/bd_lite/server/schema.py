"""All tables of tracker.db. Field names follow beads' JSONL export, so import and export need no mapping."""

import json
import sqlite3
from collections.abc import Callable

SCHEMA_VERSION = 6

_TABLES = """
CREATE TABLE IF NOT EXISTS repos(name TEXT PRIMARY KEY, prefix TEXT NOT NULL UNIQUE, mode TEXT NOT NULL DEFAULT 'tracker');
CREATE TABLE IF NOT EXISTS issues(
  id TEXT PRIMARY KEY, prefix TEXT NOT NULL,
  title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', acceptance_criteria TEXT NOT NULL DEFAULT '',
  design TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open', priority INTEGER NOT NULL DEFAULT 2, issue_type TEXT NOT NULL DEFAULT 'task',
  assignee TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '', external_ref TEXT NOT NULL DEFAULT '',
  ephemeral INTEGER NOT NULL DEFAULT 0, defer_until TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
  started_at TEXT NOT NULL DEFAULT '', closed_at TEXT NOT NULL DEFAULT '', close_reason TEXT NOT NULL DEFAULT '',
  extra TEXT NOT NULL DEFAULT '{}', rank INTEGER, metadata TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS labels(issue_id TEXT NOT NULL, label TEXT NOT NULL, PRIMARY KEY(issue_id, label));
CREATE TABLE IF NOT EXISTS deps(issue_id TEXT NOT NULL, depends_on_id TEXT NOT NULL, type TEXT NOT NULL DEFAULT 'blocks',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '', metadata TEXT NOT NULL DEFAULT '{}',
  PRIMARY KEY(issue_id, depends_on_id));
CREATE TABLE IF NOT EXISTS comments(id TEXT PRIMARY KEY, issue_id TEXT NOT NULL, author TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attachments(issue_id TEXT NOT NULL, prefix TEXT NOT NULL, name TEXT NOT NULL,
  content_type TEXT NOT NULL, size INTEGER NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT '', PRIMARY KEY(issue_id, name));
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, prefix TEXT NOT NULL, issue_id TEXT NOT NULL,
  op TEXT NOT NULL, actor TEXT NOT NULL DEFAULT '', ts TEXT NOT NULL, issue TEXT NOT NULL, dep TEXT, comment TEXT, attachment TEXT);
CREATE TABLE IF NOT EXISTS memories(prefix TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
  created_at TEXT NOT NULL, PRIMARY KEY(prefix, key));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS write_rules(prefix TEXT NOT NULL, label TEXT NOT NULL, key TEXT NOT NULL,
  allowed TEXT NOT NULL DEFAULT '[]', hint TEXT NOT NULL DEFAULT '', PRIMARY KEY(prefix, label, key));
CREATE INDEX IF NOT EXISTS issues_prefix_status ON issues(prefix, status);
CREATE INDEX IF NOT EXISTS labels_label ON labels(label);
CREATE INDEX IF NOT EXISTS deps_target ON deps(depends_on_id);
CREATE INDEX IF NOT EXISTS comments_issue ON comments(issue_id);
CREATE INDEX IF NOT EXISTS events_prefix_seq ON events(prefix, seq);
INSERT OR IGNORE INTO settings(key, value) VALUES ('board', '0'), ('writable', '0'), ('board_actor', 'board'), ('default_mode', 'tracker');
"""


def _add_repo_modes(conn: sqlite3.Connection) -> None:
    # _TABLES makes a missing repos table with the column already, so only an old table gains it.
    if "mode" not in {row[1] for row in conn.execute("PRAGMA table_info(repos)")}:
        conn.execute("ALTER TABLE repos ADD COLUMN mode TEXT NOT NULL DEFAULT 'tracker'")
    # Before modes were per repo, writes off on a running tracker meant beads mode, so those repos start in beads.
    if conn.execute("SELECT value FROM settings WHERE key = 'writable'").fetchone()[0] == "0":
        conn.execute("UPDATE repos SET mode = 'beads'")
        conn.execute("UPDATE settings SET value = 'beads' WHERE key = 'default_mode'")


def _add_metadata(conn: sqlite3.Connection) -> None:
    # Old rows get an empty map. _TABLES already made write_rules, and a missing issues table with the column.
    if "metadata" not in {row[1] for row in conn.execute("PRAGMA table_info(issues)")}:
        conn.execute("ALTER TABLE issues ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'")
    # A beads import kept a bead's metadata object in extra, so it moves to the new column.
    for issue_id, extra in conn.execute("SELECT id, extra FROM issues WHERE extra LIKE '%\"metadata\"%'").fetchall():
        data = json.loads(extra)
        if isinstance(data.get("metadata"), dict):
            metadata = data.pop("metadata")
            conn.execute("UPDATE issues SET metadata = ?, extra = ? WHERE id = ?",
                         (json.dumps(metadata, ensure_ascii=False), json.dumps(data, ensure_ascii=False), issue_id))


def _add_event_attachment(conn: sqlite3.Connection) -> None:
    # _TABLES creates a missing events table with the column already.
    if "attachment" not in {row[1] for row in conn.execute("PRAGMA table_info(events)")}:
        conn.execute("ALTER TABLE events ADD COLUMN attachment TEXT")


# Keyed by the version they upgrade to. A new column is an entry here plus a SCHEMA_VERSION bump.
_MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {
    2: lambda conn: conn.executescript("ALTER TABLE issues ADD COLUMN rank INTEGER;"),
    3: _add_repo_modes,
    4: _add_metadata,
    5: lambda conn: None,  # _TABLES creates attachments for existing databases too.
    6: _add_event_attachment,
}


def apply(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > SCHEMA_VERSION:
        raise RuntimeError(f"the database is schema {current}, made by a newer bd-lite than this one (schema {SCHEMA_VERSION}), upgrade bd-lite")
    conn.executescript(_TABLES)
    # A new database (version 0) already has the latest columns from _TABLES.
    for version in sorted(v for v in _MIGRATIONS if v > current > 0):
        _MIGRATIONS[version](conn)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
