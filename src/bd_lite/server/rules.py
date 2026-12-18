"""Per-repo write rules: a bead with label X needs metadata key Y, with a value from a list.

bd-lite only stores and checks the rule. What a key or value means belongs to the tool that set the rule.
A rule counts only on a write that adds its label or touches its key, so old beads and unrelated writes pass.
Imports and switches never check rules, since they copy beads that already exist.
"""

import json
import sqlite3

from .errors import BdError


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BdError(f"bad request: {name} must be non-empty text")
    return value.strip()


def _as_dict(row: sqlite3.Row) -> dict:
    return {"label": row["label"], "key": row["key"], "values": json.loads(row["allowed"]), "hint": row["hint"]}


def list_rules(conn: sqlite3.Connection, prefix: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM write_rules WHERE prefix = ? ORDER BY label, key", (prefix,))
    return [_as_dict(row) for row in rows]


def set_rule(conn: sqlite3.Connection, prefix: str, label: object, key: object, values: object, hint: object) -> dict:
    """Add or replace the rule for one label and key. No values means any non-empty value passes."""
    label, key = _text(label, "label"), _text(key, "key")
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        raise BdError("bad request: values must be a list of non-empty strings")
    if not isinstance(hint, str):
        raise BdError("bad request: hint must be text")
    conn.execute("INSERT INTO write_rules(prefix, label, key, allowed, hint) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(prefix, label, key) DO UPDATE SET allowed = excluded.allowed, hint = excluded.hint",
                 (prefix, label, key, json.dumps([v.strip() for v in values], ensure_ascii=False), hint.strip()))
    return {"label": label, "key": key, "values": [v.strip() for v in values], "hint": hint.strip()}


def remove_rule(conn: sqlite3.Connection, prefix: str, label: object, key: object) -> dict:
    label, key = _text(label, "label"), _text(key, "key")
    gone = conn.execute("DELETE FROM write_rules WHERE prefix = ? AND label = ? AND key = ?", (prefix, label, key)).rowcount
    if not gone:
        raise BdError(f'no rule for label "{label}" and key "{key}"', status=404)
    return {"label": label, "key": key, "removed": True}


def _passes(rule: dict, value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and (not rule["values"] or value in rule["values"])


def broken_lines(conn: sqlite3.Connection, prefix: str, subject: str, labels: set[str], metadata: dict, *,
                 added_labels: set[str], touched_keys: set[str]) -> list[str]:
    """One line per rule this write breaks, each followed by its hint. Empty when the write passes.

    subject names the bead in the line: its id, or "new bead" on a create.
    """
    lines = []
    for rule in list_rules(conn, prefix):
        if rule["label"] not in labels or not (rule["label"] in added_labels or rule["key"] in touched_keys):
            continue
        if _passes(rule, metadata.get(rule["key"])):
            continue
        wanted = f"one of: {', '.join(rule['values'])}" if rule["values"] else "a value"
        lines.append(f'{subject}: label "{rule["label"]}" needs metadata key "{rule["key"]}" with {wanted}')
        if rule["hint"]:
            lines.append(f"Hint: {rule['hint']}")
    return lines
