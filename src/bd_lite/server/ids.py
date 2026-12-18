"""bd style ids, so beads made here import into beads with no clash and imported ids stay valid."""

import secrets
import sqlite3

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
_TRIES_PER_LENGTH = 10


def _taken(conn: sqlite3.Connection, issue_id: str) -> bool:
    return conn.execute("SELECT 1 FROM issues WHERE id = ?", (issue_id,)).fetchone() is not None


def new_id(conn: sqlite3.Connection, prefix: str, *, ephemeral: bool = False) -> str:
    stem = f"{prefix}-wisp-" if ephemeral else f"{prefix}-"
    length = 3
    while True:
        for _ in range(_TRIES_PER_LENGTH):
            candidate = stem + "".join(secrets.choice(_ALPHABET) for _ in range(length))
            if not _taken(conn, candidate):
                return candidate
        length += 1


def child_id(conn: sqlite3.Connection, parent_id: str) -> str:
    rows = conn.execute("SELECT id FROM issues WHERE id LIKE ? ESCAPE '\\'",
                        (parent_id.replace("_", "\\_").replace("%", "\\%") + ".%",)).fetchall()
    numbers = [int(rest) for (rest,) in ((row[0][len(parent_id) + 1:],) for row in rows) if rest.isdigit()]
    return f"{parent_id}.{max(numbers, default=0) + 1}"
