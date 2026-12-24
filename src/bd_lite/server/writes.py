"""All writes to tracker.db.

Each function runs inside Db.write, so it is one transaction under the writer lock, and it records its
events in that same transaction.
"""

import json
import re
import sqlite3
import uuid

from . import clock, events, ids, issue_json, rules
from .errors import BdError, NotFound

ISSUE_TYPES = ("task", "bug", "feature", "chore", "epic", "signal")
# Old items keep these types but new writes refuse them.
RETIRED_TYPES = ("decision",)
STATUSES = ("open", "in_progress", "blocked", "deferred", "closed")
EDITABLE = ("title", "description", "acceptance_criteria", "design", "notes", "status", "priority", "assignee",
            "issue_type", "external_ref")


def get_setting(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else ""


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, value))


def is_writable(conn: sqlite3.Connection) -> bool:
    return get_setting(conn, "writable") == "1"


def set_writable(conn: sqlite3.Connection, on: bool) -> None:
    set_setting(conn, "writable", "1" if on else "0")


def is_board_on(conn: sqlite3.Connection) -> bool:
    return get_setting(conn, "board") == "1"


def set_board_on(conn: sqlite3.Connection, on: bool) -> None:
    set_setting(conn, "board", "1" if on else "0")


def is_board_startup_on(conn: sqlite3.Connection) -> bool:
    return get_setting(conn, "board_startup") == "1"


def set_board_startup(conn: sqlite3.Connection, on: bool) -> None:
    set_setting(conn, "board_startup", "1" if on else "0")


def apply_board_startup(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT value FROM settings WHERE key = 'board_startup'").fetchone() is None:
        set_board_startup(conn, is_board_on(conn))
    set_board_on(conn, is_board_startup_on(conn))


MODES = ("tracker", "beads")


def default_mode(conn: sqlite3.Connection) -> str:
    """The mode of a repo the server has no row for."""
    return get_setting(conn, "default_mode") or "tracker"


def repo_modes(conn: sqlite3.Connection) -> dict[str, str]:
    return {row[0]: row[1] for row in conn.execute("SELECT name, mode FROM repos ORDER BY name")}


def repo_mode(conn: sqlite3.Connection, name: str) -> str:
    """The repo's own mode, or the default mode when the server has no row for it."""
    row = conn.execute("SELECT mode FROM repos WHERE name = ?", (name,)).fetchone()
    return row[0] if row else default_mode(conn)


def set_modes(conn: sqlite3.Connection, repos: dict[str, str], default: str | None) -> dict:
    """Set the mode of each named repo and, when given, the default mode, in one write. Unknown repos are refused."""
    for mode in [*repos.values(), *([default] if default is not None else [])]:
        if mode not in MODES:
            raise BdError(f"unknown mode: {mode!r}")
    known = repo_modes(conn)
    missing = sorted(set(repos) - set(known))
    if missing:
        raise BdError(f"no repo named {', '.join(missing)}", status=404)
    for name, mode in repos.items():
        conn.execute("UPDATE repos SET mode = ? WHERE name = ?", (mode, name))
    if default is not None:
        set_setting(conn, "default_mode", default)
    return {"default": default_mode(conn), "repos": repo_modes(conn)}


TRACKER_SWITCH = "tracker_switch"
TRACKER_SWITCH_DONE = "tracker_switch_done"
BEADS_SWITCH = "beads_switch"
SWITCH_RECOVERY = ("cannot safely resume the tracker switch: the server no longer holds its freeze. "
                   "Keep both copies and reconcile them before retrying, see RESTORE.md.")


def tracker_switch_finished(conn: sqlite3.Connection, switch_id: object) -> bool:
    return isinstance(switch_id, str) and bool(switch_id) and get_setting(conn, TRACKER_SWITCH_DONE) == switch_id


def require_tracker_switch(conn: sqlite3.Connection, switch_id: object) -> dict:
    saved = get_setting(conn, TRACKER_SWITCH)
    if saved and not is_writable(conn):
        state = json.loads(saved)
        if state["id"] == switch_id:
            return state
    raise BdError(SWITCH_RECOVERY, status=409)


def require_no_active_switch(conn: sqlite3.Connection) -> None:
    if get_setting(conn, TRACKER_SWITCH):
        raise BdError("a switch to tracker is already in progress, wait or rerun it from its original client",
                      status=409)
    if get_setting(conn, BEADS_SWITCH):
        raise BdError("a switch to beads already holds writes off", status=409)


def begin_tracker_switch(conn: sqlite3.Connection, switch_id: str, repos: dict[str, str], *,
                         default: bool, resume: bool) -> None:
    if resume:
        state = require_tracker_switch(conn, switch_id)
        if state["repos"] != repos or state["default"] != default:
            raise BdError("cannot safely resume with a different repo set or scope, rerun the original switch",
                          status=409)
        return
    require_no_active_switch(conn)
    # Check and freeze in the same write, before any selected repo changes mode.
    known = repo_modes(conn)
    for name in sorted(repos):
        if known.get(name) == "tracker":
            raise BdError(f"{name} is already in tracker mode, no repos were copied", status=409)
    for name, prefix in repos.items():
        add_repo(conn, name, prefix)
    prior_writable = is_writable(conn)
    set_writable(conn, False)
    prior_default = default_mode(conn) if default else None
    set_modes(conn, dict.fromkeys(repos, "tracker"), "tracker" if default else None)
    set_setting(conn, TRACKER_SWITCH_DONE, "")
    set_setting(conn, TRACKER_SWITCH, json.dumps({"id": switch_id, "repos": repos, "default": default,
                                                "prior_default": prior_default, "prior_writable": prior_writable}))


def end_tracker_switch(conn: sqlite3.Connection, switch_id: str, *, abort: bool) -> None:
    state = require_tracker_switch(conn, switch_id)
    if abort:
        if state["default"] and "prior_default" not in state:
            raise BdError("cannot safely abort without the prior default mode, see RESTORE.md", status=409)
        set_modes(conn, dict.fromkeys(state["repos"], "beads"), state.get("prior_default"))
    else:
        set_setting(conn, TRACKER_SWITCH_DONE, switch_id)
    set_setting(conn, TRACKER_SWITCH, "")
    set_writable(conn, state.get("prior_writable", True) if abort and not state["repos"] else True)


def _is_repo_name(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name


def add_repo(conn: sqlite3.Connection, name: str, prefix: str) -> dict:
    if not _is_repo_name(name) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", prefix):
        raise BdError(f"invalid repo name or prefix: {name!r} {prefix!r}")
    existing = conn.execute("SELECT prefix FROM repos WHERE name = ?", (name,)).fetchone()
    if existing is not None:
        if existing[0] != prefix:
            raise BdError(f'repo "{name}" is already registered with prefix "{existing[0]}"', status=409)
        return {"name": name, "prefix": prefix}
    owner = conn.execute("SELECT name FROM repos WHERE prefix = ?", (prefix,)).fetchone()
    if owner:
        raise BdError(f'prefix "{prefix}" already belongs to repo "{owner[0]}"', status=409)
    conn.execute("INSERT INTO repos(name, prefix) VALUES (?, ?)", (name, prefix))
    return {"name": name, "prefix": prefix}


def init_repo(conn: sqlite3.Connection, name: str, prefix: str) -> dict:
    """Register a new repo for `bd init`, which refuses even an identical registration."""
    if conn.execute("SELECT 1 FROM repos WHERE name = ?", (name,)).fetchone():
        raise BdError(f'repo "{name}" is already registered in bd-lite', status=409)
    return add_repo(conn, name, prefix)


def remove_repo(conn: sqlite3.Connection, name: str, force: bool) -> dict:
    # Refuses while the repo has issues, so a removal never drops work by accident. With force it drops them all.
    row = conn.execute("SELECT prefix FROM repos WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise BdError(f'no repo named "{name}"', status=404)
    prefix = row[0]
    count = conn.execute("SELECT COUNT(*) FROM issues WHERE prefix = ?", (prefix,)).fetchone()[0]
    if count and not force:
        raise BdError(f'repo "{name}" still has {count} issues: remove-repo refuses. '
                      f"Run remove-repo --force to remove the repo and its {count} issues", status=409)
    for table in ("labels", "deps", "comments"):
        conn.execute(f"DELETE FROM {table} WHERE issue_id IN (SELECT id FROM issues WHERE prefix = ?)", (prefix,))
    conn.execute("DELETE FROM issues WHERE prefix = ?", (prefix,))
    conn.execute("DELETE FROM memories WHERE prefix = ?", (prefix,))
    conn.execute("DELETE FROM events WHERE prefix = ?", (prefix,))
    conn.execute("DELETE FROM write_rules WHERE prefix = ?", (prefix,))
    conn.execute("DELETE FROM attachments WHERE prefix = ?", (prefix,))
    conn.execute("DELETE FROM repos WHERE name = ?", (name,))
    return {"name": name, "prefix": prefix, "issues_removed": count}


def rename_repo(conn: sqlite3.Connection, old: str, new: str) -> dict:
    # Only the repos row holds the name. All repo data hangs on the prefix, which stays.
    row = conn.execute("SELECT prefix FROM repos WHERE name = ?", (old,)).fetchone()
    if row is None:
        raise BdError(f'no repo named "{old}"', status=404)
    if not _is_repo_name(new):
        raise BdError(f"invalid repo name: {new!r}")
    if conn.execute("SELECT 1 FROM repos WHERE name = ?", (new,)).fetchone():
        raise BdError(f'repo "{new}" is already registered in bd-lite', status=409)
    conn.execute("UPDATE repos SET name = ? WHERE name = ?", (new, old))
    return {"name": new, "prefix": row[0]}


def _priority(value: object) -> int:
    text = str(value).strip().upper().removeprefix("P")
    if not text.isdigit() or not 0 <= int(text) <= 4:
        raise BdError(f"invalid priority: {value} (expected 0-4 or P0-P4)")
    return int(text)


def _check_metadata(value: object) -> dict:
    """A metadata map from a request: non-empty text keys with text values."""
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(k, str) and k.strip() and isinstance(v, str) for k, v in value.items()):
        raise BdError("bad request: metadata must map non-empty text keys to text values")
    return {k.strip(): v for k, v in value.items()}


def _check_keys(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(k, str) and k.strip() for k in value):
        raise BdError("bad request: unset_metadata must be a list of keys")
    return [k.strip() for k in value]


def _refuse_broken(lines: list[str]) -> None:
    if lines:
        raise BdError(lines[0], stderr=[f"Error: {lines[0]}", *lines[1:]])


def _insert_labels(conn: sqlite3.Connection, issue_id: str, labels) -> None:
    conn.executemany("INSERT OR IGNORE INTO labels(issue_id, label) VALUES (?, ?)",
                     [(issue_id, label.strip()) for label in labels if label.strip()])


def _dep_target(conn: sqlite3.Connection, target_id: str) -> sqlite3.Row:
    # A dep may point into another repo, so the target is looked up across all repos.
    row = issue_json.load(conn, target_id)
    if row is None:
        raise NotFound(target_id)
    return row


def _link(conn: sqlite3.Connection, prefix: str, actor: str, issue_id: str, target_id: str, dep_type: str) -> None:
    _dep_target(conn, target_id)
    conn.execute("INSERT INTO deps(issue_id, depends_on_id, type, created_at, created_by) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(issue_id, depends_on_id) DO UPDATE SET type = excluded.type",
                 (issue_id, target_id, dep_type, clock.now(), actor))
    events.record(conn, prefix, "dep_add", issue_id, actor, dep={"kind": dep_type, "target": target_id, "metadata": "{}"})


def create(conn: sqlite3.Connection, prefix: str, actor: str, owner: str, spec: dict) -> dict:
    title = (spec.get("title") or "").strip()
    if not title:
        raise BdError("title is required")
    issue_type = spec.get("issue_type") or "task"
    if issue_type not in ISSUE_TYPES:
        raise BdError(f"validation failed: validation failed for issue : invalid issue type: {issue_type}")
    priority = _priority(2 if spec.get("priority") in (None, "") else spec["priority"])
    metadata = _check_metadata(spec.get("metadata"))
    parent = spec.get("parent") or ""
    links = [(parent, "parent-child")] if parent else []
    for dep in spec.get("deps") or []:
        dep_type, _, target = dep.rpartition(":")
        links.append((target.strip(), dep_type.strip() or "blocks"))
    parents = {target for target, dep_type in links if dep_type == "parent-child"}
    if len(parents) > 1:
        raise BdError(f"cannot create an issue with multiple parents: {', '.join(sorted(parents))}")
    if parent:
        issue_json.must_load(conn, prefix, parent)
        new = ids.child_id(conn, parent)
    else:
        new = ids.new_id(conn, prefix, ephemeral=bool(spec.get("ephemeral")))
    now = clock.now()
    conn.execute(
        "INSERT INTO issues(id, prefix, title, description, acceptance_criteria, design, notes, priority, issue_type, "
        "assignee, owner, external_ref, ephemeral, created_at, created_by, updated_at, metadata) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (new, prefix, title, spec.get("description") or "", spec.get("acceptance_criteria") or "",
         spec.get("design") or "", spec.get("notes") or "", priority, issue_type, spec.get("assignee") or "",
         owner or "", spec.get("external_ref") or "", 1 if spec.get("ephemeral") else 0, now, actor, now,
         json.dumps(metadata, ensure_ascii=False)))
    labels = list(spec.get("labels") or [])
    if parent:
        labels += issue_json.labels_of(conn, parent)  # a child inherits its parent's labels, as in bd
    _insert_labels(conn, new, labels)
    # A create sets every label it has, so every rule for those labels counts. A refusal rolls the insert back.
    have = set(issue_json.labels_of(conn, new))
    # The refusal names no id, since the rollback drops the one just made.
    _refuse_broken(rules.broken_lines(conn, prefix, "new bead", have, metadata, added_labels=have, touched_keys=set(metadata)))
    events.record(conn, prefix, "create", new, actor)
    for target, dep_type in links:
        _link(conn, prefix, actor, new, target, dep_type)
    return issue_json.base_dict(conn, issue_json.load(conn, new))


def _refusal(row: sqlite3.Row, actor: str, claim: bool, if_assignee: str | None, if_status: str | None) -> tuple[str, int]:
    # bd exits 13 on a compare-and-set miss and 1 on a claim clash, agents branch on that.
    if if_assignee is not None and row["assignee"] != if_assignee:
        return f'assignee mismatch: {row["id"]} is held by "{row["assignee"]}", expected "{if_assignee}"', 13
    if if_status is not None and row["status"] != if_status:
        return f'status mismatch: {row["id"]} has status "{row["status"]}", expected "{if_status}"', 13
    if claim and row["assignee"] and row["assignee"] != actor:
        return f"issue already claimed by {row['assignee']}", 1
    return "", 0


def _check_fields(fields: dict) -> dict:
    unknown = sorted(set(fields) - set(EDITABLE))
    if unknown:
        raise BdError(f"cannot update fields: {', '.join(unknown)}")
    checked = dict(fields)
    if "priority" in checked:
        checked["priority"] = _priority(checked["priority"])
    if "status" in checked and checked["status"] not in STATUSES:
        raise BdError(f"invalid status: {checked['status']}")
    if "issue_type" in checked and checked["issue_type"] not in ISSUE_TYPES:
        raise BdError(f"validation failed: validation failed for issue : invalid issue type: {checked['issue_type']}")
    if "title" in checked and not str(checked["title"]).strip():
        raise BdError("title is required")
    return checked


def _metadata_after(row: sqlite3.Row, set_metadata: dict, unset_metadata: list[str]) -> dict:
    metadata = {**json.loads(row["metadata"]), **set_metadata}
    for key in unset_metadata:
        metadata.pop(key, None)
    return metadata


def _broken_by_update(conn: sqlite3.Connection, prefix: str, row: sqlite3.Row, add_labels, remove_labels,
                      set_metadata: dict, unset_metadata: list[str]) -> list[str]:
    added = {label.strip() for label in add_labels if label.strip()} - set(remove_labels)
    labels = (set(issue_json.labels_of(conn, row["id"])) | added) - set(remove_labels)
    return rules.broken_lines(conn, prefix, row["id"], labels, _metadata_after(row, set_metadata, unset_metadata),
                              added_labels=added, touched_keys={*set_metadata, *unset_metadata})


def _apply(conn: sqlite3.Connection, row: sqlite3.Row, actor: str, claim: bool, fields: dict,
           add_labels, remove_labels, set_metadata: dict, unset_metadata: list[str]) -> None:
    now = clock.now()
    changes = dict(fields)
    if set_metadata or unset_metadata:
        changes["metadata"] = json.dumps(_metadata_after(row, set_metadata, unset_metadata), ensure_ascii=False)
    if claim:
        changes.update(assignee=actor, status="in_progress")
    status = changes.get("status")
    if status == "in_progress" and not row["started_at"]:
        changes["started_at"] = now
    if status == "closed" and row["status"] != "closed":
        changes["closed_at"] = now
    if status and status != "closed" and row["status"] == "closed":
        changes.update(closed_at="", close_reason="")
    if status == "open":
        changes["defer_until"] = ""
    changes["updated_at"] = now
    assignments = ", ".join(f"{key} = ?" for key in changes)
    conn.execute(f"UPDATE issues SET {assignments} WHERE id = ?", (*changes.values(), row["id"]))
    _insert_labels(conn, row["id"], add_labels)
    conn.executemany("DELETE FROM labels WHERE issue_id = ? AND label = ?", [(row["id"], label) for label in remove_labels])


def _set_parent(conn: sqlite3.Connection, prefix: str, actor: str, issue_id: str, parent: str) -> None:
    current = issue_json.parent_of(conn, issue_id)
    if current == parent:
        return
    if current:
        dep(conn, prefix, actor, op="remove", issue_id=issue_id, depends_on=current)
    if parent:
        dep(conn, prefix, actor, op="add", issue_id=issue_id, depends_on=parent, dep_type="parent-child")


def update(conn: sqlite3.Connection, prefix: str, actor: str, issue_ids: list[str], *, claim: bool = False,
           if_assignee: str | None = None, if_status: str | None = None, fields: dict | None = None,
           add_labels=(), remove_labels=(), set_metadata: dict | None = None, unset_metadata=(),
           parent: str | None = None) -> dict:
    checked = _check_fields(fields or {})
    set_metadata, unset_metadata = _check_metadata(set_metadata), _check_keys(list(unset_metadata))
    updated, errors, details, exit_code = [], [], [], 0
    if parent:
        if parent in issue_ids:
            raise BdError(f"{parent} cannot be its own parent")
        _dep_target(conn, parent)
    for issue_id in issue_ids:
        row = conn.execute(f"SELECT * FROM {issue_json.ISSUES} WHERE id = ? AND prefix = ?", (issue_id, prefix)).fetchone()
        if row is None:
            message = NotFound(issue_id).message
            errors.append(f"Error resolving {issue_id}: {message}")
            details.append(f"  {issue_id}: resolving issue: {message}")
            exit_code = exit_code or 1
            continue
        problem, code = _refusal(row, actor, claim, if_assignee, if_status)
        broken = [] if problem else _broken_by_update(conn, prefix, row, add_labels, remove_labels, set_metadata,
                                                      unset_metadata)
        if broken:
            # The hint lines go on stderr under the refusal, so the caller sees how to fix the bead.
            errors.append(f"Error updating {issue_id}: {broken[0]}")
            errors += broken[1:]
            details.append(f"  {issue_id}: updating issue: {broken[0]}")
            exit_code = exit_code or 1
            continue
        if problem:
            errors.append(f"Error updating {issue_id}: {problem}")
            details.append(f"  {issue_id}: updating issue: {problem}")
            exit_code = exit_code or code
            continue
        _apply(conn, row, actor, claim, checked, add_labels, remove_labels, set_metadata, unset_metadata)
        if parent is not None:
            _set_parent(conn, prefix, actor, issue_id, parent)
        events.record(conn, prefix, "update", issue_id, actor)
        updated.append({"id": issue_id, "title": issue_json.load(conn, issue_id)["title"]})
    stderr = errors + [f"Error: {len(details)} of {len(issue_ids)} issues failed to update"] + details if details else []
    return {"updated": updated, "stderr": stderr, "exit": exit_code}


def _check_reorder(ids: object, moved: object, priority: object) -> None:
    if not (isinstance(ids, list) and ids and all(isinstance(i, str) and i for i in ids)) or len(set(ids)) != len(ids):
        raise BdError("bad request: ids must be a non-empty list of distinct strings")
    if moved not in ids:
        raise BdError("bad request: moved must be one of ids")
    if priority is not None and (isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 4):
        raise BdError("bad request: priority must be an integer from 0 to 4")


def reorder(conn: sqlite3.Connection, prefix: str, actor: str, ids: list[str], moved: str,
            priority: int | None = None) -> dict:
    _check_reorder(ids, moved, priority)
    ranks = []
    for place, issue_id in enumerate(ids, 1):
        found = issue_json.load(conn, issue_id)
        if found is None:
            raise NotFound(issue_id)
        if found["prefix"] != prefix:
            raise BdError(f"{issue_id} belongs to another repo")
        if found["rank"] != place:
            ranks.append((place, issue_id))
    # Rank is the 1-based place in the lane. Priority is the first sort key, so lanes of mixed priority still sort right.
    conn.executemany("UPDATE issues SET rank = ? WHERE id = ?", ranks)
    fields = {"updated_at": clock.now()}
    if priority is not None:
        fields["priority"] = priority
    conn.execute(f"UPDATE issues SET {', '.join(f'{key} = ?' for key in fields)} WHERE id = ?", (*fields.values(), moved))
    # Each shifted card gets an event too, so another board tab's poll sees its new rank.
    for _, issue_id in ranks:
        if issue_id != moved:
            events.record(conn, prefix, "update", issue_id, actor)
    events.record(conn, prefix, "update", moved, actor)
    return {"reordered": len(ids), "moved": moved}


def close(conn: sqlite3.Connection, prefix: str, actor: str, issue_ids: list[str], *, reason: str = "",
          force: bool = False) -> dict:
    rows = []
    for issue_id in issue_ids:
        row = conn.execute("SELECT * FROM issues WHERE id = ? AND prefix = ?", (issue_id, prefix)).fetchone()
        if row is None:
            raise BdError(f"resolving ID {issue_id}: {NotFound(issue_id).message}", status=404)
        if row["assignee"] and row["assignee"] != actor and not force:
            line = (f'cannot close {issue_id}: assignee is "{row["assignee"]}", actor is "{actor}"; '
                    "reclaim or use --force to override")
            raise BdError(line, stderr=[line])
        rows.append(row)
    reason = reason or "Closed"
    closed = []
    for row in rows:
        now = clock.now()
        conn.execute("UPDATE issues SET status = 'closed', closed_at = ?, close_reason = ?, updated_at = ? WHERE id = ?",
                     (now, reason, now, row["id"]))
        events.record(conn, prefix, "close", row["id"], actor)
        closed.append({"id": row["id"], "title": row["title"], "reason": reason})
    return {"closed": closed}


def reopen(conn: sqlite3.Connection, prefix: str, actor: str, issue_ids: list[str]) -> dict:
    reopened = []
    for issue_id in issue_ids:
        row = issue_json.must_load(conn, prefix, issue_id)
        conn.execute("UPDATE issues SET status = 'open', closed_at = '', close_reason = '', defer_until = '', "
                     "updated_at = ? WHERE id = ?", (clock.now(), issue_id))
        events.record(conn, prefix, "update", issue_id, actor)
        reopened.append({"id": issue_id, "title": row["title"]})
    return {"reopened": reopened}


def defer(conn: sqlite3.Connection, prefix: str, actor: str, issue_ids: list[str], *, until: str = "") -> dict:
    # A date already past wakes the bead at once, which is what bd shows after its next ready.
    woken = bool(until) and until <= clock.now()
    deferred = []
    for issue_id in issue_ids:
        row = issue_json.must_load(conn, prefix, issue_id)
        conn.execute("UPDATE issues SET status = ?, defer_until = ?, updated_at = ? WHERE id = ?",
                     ("open" if woken else "deferred", "" if woken else until, clock.now(), issue_id))
        events.record(conn, prefix, "update", issue_id, actor)
        deferred.append({"id": issue_id, "title": row["title"]})
    return {"deferred": deferred}


def undefer(conn: sqlite3.Connection, prefix: str, actor: str, issue_ids: list[str]) -> dict:
    undeferred = []
    for issue_id in issue_ids:
        row = issue_json.must_load(conn, prefix, issue_id)
        conn.execute("UPDATE issues SET status = 'open', defer_until = '', updated_at = ? "
                     "WHERE id = ? AND (status = 'deferred' OR (status = 'open' AND defer_until != ''))",
                     (clock.now(), issue_id))
        events.record(conn, prefix, "update", issue_id, actor)
        undeferred.append({"id": issue_id, "title": row["title"]})
    return {"undeferred": undeferred}


def _reaches(conn: sqlite3.Connection, start: str, goal: str) -> bool:
    # bd refuses a blocks or parent-child edge that closes a loop over those two edge types.
    seen, todo = {start}, [start]
    while todo:
        current = todo.pop()
        if current == goal:
            return True
        for (next_id,) in conn.execute("SELECT depends_on_id FROM deps WHERE issue_id = ? "
                                       "AND type IN ('blocks', 'parent-child')", (current,)).fetchall():
            if next_id not in seen:
                seen.add(next_id)
                todo.append(next_id)
    return False


def _check_one_parent(conn: sqlite3.Connection, child: str, parent: str) -> None:
    # bd keeps one parent per bead. Adding the same parent again stays allowed.
    current = issue_json.parent_of(conn, child)
    if current and current != parent:
        raise BdError(f"{child} already has parent {current}: remove it first")


def dep(conn: sqlite3.Connection, prefix: str, actor: str, *, op: str, issue_id: str, depends_on: str,
        dep_type: str = "blocks") -> dict:
    row = issue_json.must_load(conn, prefix, issue_id)
    if op not in ("add", "remove"):
        raise BdError(f"unknown dep op: {op}")
    # A remove must work when the target is gone, since that edge is the one left to clean up.
    target = issue_json.load(conn, depends_on) if op == "remove" else _dep_target(conn, depends_on)
    if target is None:
        target = {"id": depends_on, "title": ""}
    # Bumped before the event is written, so its snapshot carries the new time, as in label.
    conn.execute("UPDATE issues SET updated_at = ? WHERE id = ?", (clock.now(), issue_id))
    if op == "add":
        if issue_id == depends_on:
            raise BdError("an issue cannot depend on itself")
        dep_type = dep_type or "blocks"
        if dep_type in ("blocks", "parent-child") and _reaches(conn, depends_on, issue_id):
            raise BdError("adding dependency would create a cycle")
        if dep_type == "parent-child":
            _check_one_parent(conn, issue_id, depends_on)
        _link(conn, prefix, actor, issue_id, depends_on, dep_type)
    else:
        found = conn.execute("SELECT type FROM deps WHERE issue_id = ? AND depends_on_id = ?", (issue_id, depends_on)).fetchone()
        if found is None:
            raise BdError(f"no dependency from {issue_id} to {depends_on}")
        dep_type = found[0]
        conn.execute("DELETE FROM deps WHERE issue_id = ? AND depends_on_id = ?", (issue_id, depends_on))
        events.record(conn, prefix, "dep_remove", issue_id, actor, dep={"kind": dep_type, "target": depends_on, "metadata": "{}"})
    return {"issue": {"id": row["id"], "title": row["title"]},
            "depends_on": {"id": target["id"], "title": target["title"]}, "type": dep_type}


def label(conn: sqlite3.Connection, prefix: str, actor: str, *, op: str, issue_ids: list[str], label: str) -> dict:
    if op not in ("add", "remove") or not label.strip():
        raise BdError(f"bad label call: {op} {label!r}")
    for issue_id in issue_ids:
        row = issue_json.must_load(conn, prefix, issue_id)
        if op == "add":
            # Only an added label can break a rule. A refusal rolls back the labels added to earlier ids too.
            _refuse_broken(_broken_by_update(conn, prefix, row, [label], [], {}, []))
            _insert_labels(conn, issue_id, [label])
        else:
            conn.execute("DELETE FROM labels WHERE issue_id = ? AND label = ?", (issue_id, label))
        conn.execute("UPDATE issues SET updated_at = ? WHERE id = ?", (clock.now(), issue_id))
        events.record(conn, prefix, "update", issue_id, actor)
    return {"ids": list(issue_ids), "label": label}


def comment(conn: sqlite3.Connection, prefix: str, actor: str, issue_id: str, text: str) -> dict:
    row = issue_json.must_load(conn, prefix, issue_id)
    if not text.strip():
        raise BdError("comment text is empty")
    item = {"id": str(uuid.uuid4()), "issue_id": issue_id, "author": actor, "text": text, "created_at": clock.now()}
    conn.execute("INSERT INTO comments(id, issue_id, author, text, created_at) "
                 "VALUES (:id, :issue_id, :author, :text, :created_at)", item)
    conn.execute("UPDATE issues SET updated_at = ? WHERE id = ?", (clock.now(), issue_id))
    events.record(conn, prefix, "comment", issue_id, actor, comment={
        "id": item["id"], "author": actor, "text": text, "created_at": item["created_at"], "source": "structured"})
    return {**item, "title": row["title"]}


def human_respond(conn: sqlite3.Connection, prefix: str, actor: str, issue_id: str, text: str) -> dict:
    # bd writes the answer as a "Response: " comment, then closes with reason Responded.
    comment(conn, prefix, actor, issue_id, f"Response: {text}")
    close(conn, prefix, actor, [issue_id], reason="Responded", force=True)
    return {"id": issue_id}


def _memory_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "memory"


def remember(conn: sqlite3.Connection, prefix: str, text: str, key: str | None = None) -> dict:
    value = text.strip()
    if not value:
        raise BdError("memory text is empty")
    key = key or _memory_key(value)
    conn.execute("INSERT INTO memories(prefix, key, value, created_at) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT(prefix, key) DO UPDATE SET value = excluded.value", (prefix, key, value, clock.now()))
    return {"key": key, "value": value}


def forget(conn: sqlite3.Connection, prefix: str, key: str) -> dict:
    row = conn.execute("SELECT value FROM memories WHERE prefix = ? AND key = ?", (prefix, key)).fetchone()
    if row is None:
        raise BdError(f"no memory with key: {key}")
    conn.execute("DELETE FROM memories WHERE prefix = ? AND key = ?", (prefix, key))
    return {"key": key, "value": row[0]}
