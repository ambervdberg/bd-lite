"""Attachment validation and storage, called inside the server's database transactions."""

import sqlite3
import unicodedata
from pathlib import PurePath

from . import clock, events, issue_json
from .errors import BdError

MAX_FILE_SIZE = 10 * 1024 * 1024
MARKDOWN = "text/markdown"
EXTENSIONS = {
    "image/png": ("PNG", (".png",)),
    "image/jpeg": ("JPEG", (".jpg", ".jpeg")),
    "image/gif": ("GIF", (".gif",)),
    "image/webp": ("WebP", (".webp",)),
    "application/pdf": ("PDF", (".pdf",)),
    MARKDOWN: ("Markdown", (".md",)),
}


def detect_type(data: bytes, name: str) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    # Markdown has no magic number, so the .md name plus valid UTF-8 text is the check.
    if PurePath(name).suffix.lower() == ".md" and _is_utf8(data):
        return MARKDOWN
    return None


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def validate_name(name: str) -> None:
    if (not isinstance(name, str) or not 1 <= len(name) <= 200 or name.startswith(".")
            or "/" in name or "\\" in name or any(unicodedata.category(c) == "Cc" for c in name)):
        raise BdError("file name must be a base name of 1 to 200 characters, with no leading dot, slashes or control characters")


def insert(conn: sqlite3.Connection, prefix: str, actor: str, issue_id: str, name: str, data: bytes) -> dict:
    issue_json.must_load(conn, prefix, issue_id)
    validate_name(name)
    size = len(data)
    if size > MAX_FILE_SIZE:
        raise BdError(f"file is {size / (1024 * 1024):.1f} MB, the cap is 10 MB", status=413)
    content_type = detect_type(data, name)
    if content_type is None:
        raise BdError(f'unknown file type for "{name}": only PNG, JPEG, WebP, GIF, PDF and UTF-8 Markdown (.md) are allowed', status=415)
    label, extensions = EXTENSIONS[content_type]
    if PurePath(name).suffix.lower() not in extensions:
        raise BdError(f'file name "{name}" does not match its content ({label})', status=415)
    if conn.execute("SELECT 1 FROM attachments WHERE issue_id = ? AND name = ?", (issue_id, name)).fetchone():
        raise BdError(f'attachment "{name}" already exists on {issue_id}: rename the file before attaching it', status=409)
    created_at = clock.now()
    conn.execute("INSERT INTO attachments(issue_id, prefix, name, content_type, size, data, created_at, created_by) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (issue_id, prefix, name, content_type, size, data, created_at, actor))
    conn.execute("UPDATE issues SET updated_at = ? WHERE id = ? AND prefix = ?", (created_at, issue_id, prefix))
    return {"id": issue_id, "name": name, "content_type": content_type, "size": size,
            "created_at": created_at, "created_by": actor}


def list_for_issue(conn: sqlite3.Connection, prefix: str, issue_id: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT name, content_type, size, created_at, created_by FROM attachments "
        "WHERE prefix = ? AND issue_id = ? ORDER BY created_at, name", (prefix, issue_id))]


def remove(conn: sqlite3.Connection, prefix: str, actor: str, issue_id: str, name: str) -> dict:
    issue_json.must_load(conn, prefix, issue_id)
    deleted = conn.execute("DELETE FROM attachments WHERE prefix = ? AND issue_id = ? AND name = ?",
                           (prefix, issue_id, name))
    if not deleted.rowcount:
        raise BdError(f'attachment "{name}" not found on {issue_id}', status=404)
    removed_at = clock.now()
    conn.execute("UPDATE issues SET updated_at = ? WHERE id = ? AND prefix = ?", (removed_at, issue_id, prefix))
    events.record(conn, prefix, "attachment_remove", issue_id, actor, attachment={"name": name})
    return {"id": issue_id, "name": name, "removed_at": removed_at, "removed_by": actor}


def load(conn: sqlite3.Connection, prefix: str, issue_id: str, name: str) -> sqlite3.Row:
    row = conn.execute("SELECT name, content_type, data FROM attachments WHERE prefix = ? AND issue_id = ? AND name = ?",
                       (prefix, issue_id, name)).fetchone()
    if row is None:
        raise BdError(f'attachment "{name}" not found on {issue_id}', status=404)
    detected = detect_type(row["data"], row["name"])
    if detected is None or detected != row["content_type"]:
        raise BdError(f'attachment "{name}" content type does not match its stored bytes', status=500)
    return row
