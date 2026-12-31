"""The HTTP API: route tables, JSON answers, bd's errors.

Writes need the X-BD-Lite header, which a cross-site page cannot set without a preflight we never allow, and a
browser's Origin must be the board's own.
With a server token set, each call must also send it (see auth), except the short health answer.
All writes run inside Db.write, so it is one transaction under the writer lock.
GET /api/stream sends board change notifications after committed writes.
"""

import base64
import binascii
import json
import logging
import os
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlencode, urlsplit

from .. import VERSION
from . import attachments, auth, backup, board, board_upgrade, delete, events, jsonl, paths, reads, rules, schema, update_check, writes
from .db import Db
from .errors import BdError, InBeadsMode, ReadOnly

log = logging.getLogger("bd_lite.server")

JSON_TYPE = "application/json; charset=utf-8"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
DEFER_UNTIL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


@dataclass
class Response:
    status: int
    body: bytes
    content_type: str = JSON_TYPE
    headers: dict[str, str] = field(default_factory=dict)
    stream: Iterator[bytes] | None = None


def json_response(data: object, status: int = 200) -> Response:
    return Response(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))


def error_response(error: BdError) -> Response:
    return json_response({"error": error.message, "exit": error.exit_code, "stderr": error.stderr,
                          "json": error.json_body}, error.status)


def _one(query: dict, name: str, default: str = "") -> str:
    values = query.get(name) or [default]
    return values[-1]


def _many(query: dict, name: str) -> list[str]:
    # A repeated param and a comma list mean the same thing, as in bd's flags.
    return [part.strip() for value in query.get(name, []) for part in value.split(",") if part.strip()]


def _flag(query: dict, name: str) -> bool:
    return _one(query, name) in ("1", "true")


def _extra_hosts() -> set[str]:
    """The names in BD_LITE_ALLOWED_HOSTS, such as the tailnet name."""
    return set(os.environ.get("BD_LITE_ALLOWED_HOSTS", "").lower().replace(",", " ").split())


def _host_allowed(host: str) -> bool:
    # A DNS rebinding page reaches 127.0.0.1 under its own name, so only known names get an answer.
    # BD_LITE_ALLOWED_HOSTS adds the tailnet name, which tailscale serve passes on as the Host.
    name = urlsplit("//" + host).hostname or ""
    return name in {*LOCAL_HOSTS, *_extra_hosts()}


def _origin_allowed(origin: str, host: str | None) -> bool:
    """True for a write from the board's own page: the Origin names the Host it was sent to, or an allowed name.

    Another page on this machine, such as one on 127.0.0.1 at another port, has its own origin and is refused.
    Behind tailscale serve the Origin carries the tailnet port while the Host may not, so a tailnet name passes
    on its name alone.
    """
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False  # "null" from a sandboxed frame or a file page
    return (host is not None and parts.netloc.lower() == host.lower()) or parts.hostname in _extra_hosts()


def _int(query: dict, name: str, default: int) -> int:
    text = _one(query, name)
    if not text:
        return default
    if not text.isdigit():
        raise BdError(f"invalid number for {name}: {text}")
    return int(text)


# Reads: fn(conn, prefix, query) -> data
def _read_list(conn, prefix, q):
    return reads.list_issues(conn, prefix, reads.ListFilter(
        statuses=tuple(_many(q, "status")), labels=tuple(_many(q, "label")), exclude_labels=tuple(_many(q, "exclude_label")),
        issue_type=_one(q, "type"), include_ephemeral=_flag(q, "include_ephemeral"), all=_flag(q, "all"),
        only_ephemeral=_flag(q, "ephemeral"),
        created_after=_one(q, "created_after"), closed_after=_one(q, "closed_after"),
        title_contains=_one(q, "title_contains"), assignee=_one(q, "assignee"), parent=_one(q, "parent"),
        labels_any=tuple(_many(q, "label_any")), external_contains=_one(q, "external_contains"),
        metadata=_meta_pairs(q), limit=_int(q, "limit", 50)))


def _meta_pairs(q: dict) -> tuple[tuple[str, str], ...]:
    # Not _many: a metadata value may hold a comma.
    pairs = [value.partition("=") for value in q.get("meta", [])]
    if any(not key.strip() or not equals for key, equals, _ in pairs):
        raise BdError("bad request: meta must look like key=value")
    return tuple((key.strip(), value) for key, _, value in pairs)


def _read_query(conn, prefix, q):
    return reads.query_issues(conn, prefix, _one(q, "q"), include_closed=_flag(q, "all"), limit=_int(q, "limit", 50))


def _read_stale(conn, prefix, q):
    return reads.stale(conn, prefix, days=_int(q, "days", 30), statuses=tuple(_many(q, "status")) or ("open", "in_progress"),
                       limit=_int(q, "limit", 50))


def _read_ready(conn, prefix, q):
    return reads.ready(conn, prefix, exclude_labels=_many(q, "exclude_label"), labels=_many(q, "label"),
                       limit=_int(q, "limit", 10))


def _read_show(conn, prefix, q):
    return reads.show(conn, prefix, _many(q, "id"), include_dependents=_flag(q, "include_dependents"))


def _read_blocked(conn, prefix, q):
    return reads.blocked(conn, prefix, parent=_one(q, "parent"), labels=_many(q, "label"),
                         labels_any=_many(q, "label_any"), exclude_labels=_many(q, "exclude_label"),
                         unlisted=_flag(q, "unlisted"))


def _read_dep_tree(conn, prefix, q):
    raw = _one(q, "max_depth", "50")
    try:
        depth = int(raw)
    except ValueError:
        raise BdError(f"invalid number for --max-depth: {raw}") from None
    return reads.dep_tree(conn, prefix, _one(q, "id"), direction=_one(q, "direction", "down"), max_depth=depth)


def _read_deps(conn, prefix, q):
    return reads.dep_list(conn, prefix, _many(q, "id"), direction=_one(q, "direction", "down"), dep_type=_one(q, "type"))


def _read_comments(conn, prefix, q):
    return reads.comments(conn, prefix, _one(q, "id"))


def _read_children(conn, prefix, q):
    return reads.children(conn, prefix, _one(q, "id"))


def _read_search(conn, prefix, q):
    return reads.search(conn, prefix, _one(q, "q"), statuses=tuple(_many(q, "status")), limit=_int(q, "limit", 50))


def _read_closed_search(conn, prefix, q):
    return reads.closed_search(conn, prefix, _one(q, "q"), label=_one(q, "label"),
                               issue_type=_one(q, "type"),
                               priority=_int(q, "priority", 0) if _one(q, "priority") else None,
                               limit=_int(q, "limit", 20))


def _read_human(conn, prefix, q):
    return reads.human_list(conn, prefix)


def _read_stats(conn, prefix, q):
    return reads.stats(conn, prefix)


def _read_memories(conn, prefix, q):
    return reads.memories(conn, prefix, _one(q, "q"))


def _read_events(conn, prefix, q):
    return events.export(conn, prefix, _int(q, "since", 0), _one(q, "issue"))


def _read_rules(conn, prefix, q):
    return rules.list_rules(conn, prefix)


REPO_READS: dict[str, Callable[[sqlite3.Connection, str, dict], object]] = {
    "blocked": _read_blocked, "dep-tree": _read_dep_tree,
    "list": _read_list, "ready": _read_ready, "show": _read_show, "deps": _read_deps, "comments": _read_comments,
    "children": _read_children, "search": _read_search, "human": _read_human, "stats": _read_stats,
    "memories": _read_memories, "events": _read_events, "query": _read_query, "stale": _read_stale,
    "rules": _read_rules, "closed-search": _read_closed_search,
}


# Writes: fn(conn, prefix, body) -> data. Import gets the JSONL text as body.
def _check_string_lists(spec: dict) -> None:
    # A bare string would be read one character at a time as labels or deps.
    for name in ("labels", "deps"):
        value = spec.get(name)
        if value is not None and not (isinstance(value, list) and all(isinstance(item, str) for item in value)):
            raise BdError(f"bad request: {name} must be a list of strings")


def _write_create(conn, prefix, b):
    for spec in b["issues"]:
        _check_string_lists(spec)
    return [writes.create(conn, prefix, b["actor"], b.get("owner") or "", spec) for spec in b["issues"]]


def _write_update(conn, prefix, b):
    return writes.update(conn, prefix, b["actor"], b["ids"], claim=bool(b.get("claim")), if_assignee=b.get("if_assignee"),
                         if_status=b.get("if_status"), fields=b.get("set") or {}, add_labels=b.get("add_labels") or [],
                         remove_labels=b.get("remove_labels") or [], set_metadata=b.get("set_metadata"),
                         unset_metadata=b.get("unset_metadata") or [], parent=b.get("parent"))


def _write_reorder(conn, prefix, b):
    return writes.reorder(conn, prefix, b["actor"], b["ids"], b["moved"], b.get("priority"))


def _write_close(conn, prefix, b):
    return writes.close(conn, prefix, b["actor"], b["ids"], reason=b.get("reason") or "", force=bool(b.get("force")))


def _write_reopen(conn, prefix, b):
    return writes.reopen(conn, prefix, b["actor"], b["ids"])


def _write_undefer(conn, prefix, b):
    return writes.undefer(conn, prefix, b["actor"], b["ids"])


def _write_defer(conn, prefix, b):
    until = b.get("until") or ""
    # ready and the wake check compare defer dates as text, so only this one form sorts right.
    if until and not DEFER_UNTIL.fullmatch(until):
        raise BdError("bad request: until must look like 2026-01-31T09:00:00Z")
    return writes.defer(conn, prefix, b["actor"], b["ids"], until=until)


def _write_dep(conn, prefix, b):
    return writes.dep(conn, prefix, b["actor"], op=b["op"], issue_id=b["issue"], depends_on=b["depends_on"],
                      dep_type=b.get("type") or "blocks")


def _write_label(conn, prefix, b):
    return writes.label(conn, prefix, b["actor"], op=b["op"], issue_ids=b["ids"], label=b["label"])


def _write_comment(conn, prefix, b):
    return writes.comment(conn, prefix, b["actor"], b["id"], b["text"])


def _write_human_respond(conn, prefix, b):
    return writes.human_respond(conn, prefix, b["actor"], b["id"], b["text"])


def _write_remember(conn, prefix, b):
    return writes.remember(conn, prefix, b["text"], b.get("key"))


def _write_forget(conn, prefix, b):
    return writes.forget(conn, prefix, b["key"])


def _write_import(conn, prefix, text):
    return jsonl.import_lines(conn, prefix, text.split("\n"), record_events=True)


def _write_attach(conn, prefix, b):
    if not isinstance(b["data"], str):
        raise BdError("bad request: data must be base64 text")
    try:
        data = base64.b64decode(b["data"], validate=True)
    except (ValueError, binascii.Error):
        raise BdError("bad request: data must be valid base64") from None
    if not isinstance(b["actor"], str) or not isinstance(b["id"], str):
        raise BdError("bad request: actor and id must be text")
    return attachments.insert(conn, prefix, b["actor"], b["id"], b["name"], data)


def _write_attachment_delete(conn, prefix, b):
    if any(not isinstance(b[key], str) for key in ("actor", "id", "name")):
        raise BdError("bad request: actor, id and name must be text")
    return attachments.remove(conn, prefix, b["actor"], b["id"], b["name"])


def _write_delete(conn, prefix, b):
    if not isinstance(b["actor"], str):
        raise BdError("bad request: actor must be text")
    if not isinstance(b["ids"], list) or not all(isinstance(item, str) for item in b["ids"]):
        raise BdError("bad request: ids must be a list of strings")
    for key in ("force", "cascade", "dry_run"):
        if not isinstance(b.get(key, False), bool):
            raise BdError(f"bad request: {key} must be true or false")
    return delete.delete_issues(conn, prefix, b["actor"], b["ids"], force=b.get("force", False),
                                cascade=b.get("cascade", False), dry_run=b.get("dry_run", False))


REPO_WRITES: dict[str, Callable[[sqlite3.Connection, str, object], object]] = {
    "delete": _write_delete,
    "create": _write_create, "update": _write_update, "reorder": _write_reorder, "close": _write_close, "reopen": _write_reopen,
    "defer": _write_defer, "undefer": _write_undefer, "dep": _write_dep, "label": _write_label, "comment": _write_comment,
    "human-respond": _write_human_respond, "remember": _write_remember, "forget": _write_forget,
    "import": _write_import, "attach": _write_attach, "attachment-delete": _write_attachment_delete,
}


# Admin writes: fn(conn, body) -> data. They work while read-only, the switch needs them then.
def _admin_repos(conn, b):
    return writes.add_repo(conn, b["name"], b["prefix"])


def _admin_init_repo(conn, b):
    # A repo added while writes are off would miss the switch that turned them off.
    if not writes.is_writable(conn):
        raise ReadOnly()
    return writes.init_repo(conn, b["name"], b["prefix"])


def _admin_remove_repo(conn, b):
    return writes.remove_repo(conn, b["name"], bool(b.get("force")))


def _admin_rename_repo(conn, b):
    return writes.rename_repo(conn, b["old"], b["new"])


def _admin_board_startup(conn, b):
    on = b.get("startup")
    if not isinstance(on, bool):
        raise BdError("bad request: startup must be true or false")
    writes.set_board_startup(conn, on)
    return {"board_startup": on}


def _admin_board(conn, b):
    on = b.get("board")
    if not isinstance(on, bool):
        raise BdError("bad request: board must be true or false")
    writes.set_board_on(conn, on)
    return {"board": on}


def _admin_update_check(conn, b):
    on = b.get("on")
    if not isinstance(on, bool):
        raise BdError("bad request: on must be true or false")
    writes.set_setting(conn, "update_check", "1" if on else "0")
    return {"update_check": on}


def _admin_writable(conn, b):
    on = bool(b["writable"])
    freeze_id = b.get("beads_switch")
    release = bool(b.get("release_beads_switch"))
    if freeze_id is not None and (not isinstance(freeze_id, str) or not freeze_id):
        raise BdError("bad request: beads switch id must be nonempty text")
    if writes.get_setting(conn, writes.TRACKER_SWITCH):
        if not on or b.get("keep_tracker_switch") or freeze_id:
            raise BdError("a switch to tracker already holds writes off", status=409)
        # A manual writable on makes any later retry of this freeze unsafe.
        writes.set_setting(conn, writes.TRACKER_SWITCH, "")
    beads_switch = writes.get_setting(conn, writes.BEADS_SWITCH)
    if beads_switch and beads_switch != freeze_id:
        if not on or freeze_id or b.get("keep_tracker_switch"):
            raise BdError("a switch to beads already holds writes off", status=409)
    if freeze_id and on and not beads_switch and not writes.is_writable(conn):
        raise BdError("this switch to beads no longer holds writes off", status=409)
    if release and (on or not freeze_id or freeze_id != beads_switch):
        raise BdError("this switch to beads no longer holds writes off", status=409)
    if beads_switch or freeze_id:
        writes.set_setting(conn, writes.BEADS_SWITCH, freeze_id if freeze_id and not on and not release else "")
    writes.set_writable(conn, on)
    return {"writable": writes.is_writable(conn)}


def _admin_tracker_switch(conn, b):
    switch_id, action = b.get("id"), b.get("action")
    if not isinstance(switch_id, str) or not switch_id:
        raise BdError("bad request: tracker switch id is required")
    if action == "begin":
        repos, default, resume = b.get("repos"), b.get("default"), b.get("resume")
        if (not isinstance(repos, dict)
                or not all(isinstance(name, str) and isinstance(prefix, str) for name, prefix in repos.items())
                or not isinstance(default, bool) or not isinstance(resume, bool)):
            raise BdError("bad request: tracker switch needs repos with prefixes, default, and resume")
        if resume and writes.tracker_switch_finished(conn, switch_id):
            return {"ok": True, "finished": True}
        writes.begin_tracker_switch(conn, switch_id, repos, default=default, resume=resume)
    elif action in ("finish", "abort"):
        if writes.tracker_switch_finished(conn, switch_id):
            return {"ok": True, "finished": True}
        writes.end_tracker_switch(conn, switch_id, abort=action == "abort")
    else:
        raise BdError("bad request: unknown tracker switch action")
    return {"ok": True}


def _admin_mode(conn, b):
    repos, default = b.get("repos") or {}, b.get("default")
    if not isinstance(repos, dict) or (default is not None and not isinstance(default, str)):
        raise BdError("bad request: repos must map repo names to modes, default must be a mode")
    return writes.set_modes(conn, repos, default)


# Only board_actor: writable has its own route, and the rest of settings is the server's own state.
SETTABLE = ("board_actor",)


def _admin_settings(conn, b):
    key, value = b.get("key"), b.get("value")
    if key not in SETTABLE:
        raise BdError(f"unknown setting: {key}")
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
        raise BdError(f"{key} must be one line of text")
    writes.set_setting(conn, key, value.strip())
    return {"key": key, "value": value.strip()}


def _admin_rule(conn, b):
    # An admin route, so the tool that owns a repo's rules sets them even while writes are off.
    row = conn.execute("SELECT prefix FROM repos WHERE name = ?", (b.get("repo"),)).fetchone()
    if row is None:
        raise BdError(f'no repo named "{b.get("repo")}"', status=404)
    prefix = row[0]
    if b.get("remove"):
        return rules.remove_rule(conn, prefix, b.get("label"), b.get("key"))
    return rules.set_rule(conn, prefix, b.get("label"), b.get("key"), b.get("values") or [], b.get("hint") or "")


def _replace_repo_from_jsonl(conn, b):
    return jsonl.replace_repo(conn, b["name"], b["prefix"], b["issues_jsonl"].split("\n"), b["events_jsonl"].split("\n"))


def _admin_replace_repo(conn, b):
    # An agent's write between the export and this replace would be lost, so the switch turns writes off first.
    if writes.is_writable(conn):
        raise BdError("replace-repo needs writes off: run bd-lite writable off first", status=409)
    return _replace_repo_from_jsonl(conn, b)


def _admin_replace_repos(conn, b):
    # One write, so a bad line in any repo rolls every repo back.
    switch_id = b.get("switch_id")
    if switch_id is not None or writes.get_setting(conn, writes.TRACKER_SWITCH):
        state = writes.require_tracker_switch(conn, switch_id)
        repos = {r["name"]: r["prefix"] for r in b["repos"]}
        if len(repos) != len(b["repos"]) or repos != state["repos"]:
            raise BdError("replace-repos must match the tracker switch's repo set", status=409)
    if writes.is_writable(conn):
        raise BdError("replace-repos needs writes off: run bd-lite writable off first", status=409)
    return {"repos": {r["name"]: _replace_repo_from_jsonl(conn, r) for r in b["repos"]}}


ADMIN_WRITES: dict[str, Callable[[sqlite3.Connection, dict], object]] = {
    "repos": _admin_repos, "init-repo": _admin_init_repo, "remove-repo": _admin_remove_repo, "rename-repo": _admin_rename_repo, "writable": _admin_writable,
    "mode": _admin_mode, "settings": _admin_settings, "rule": _admin_rule, "replace-repo": _admin_replace_repo, "replace-repos": _admin_replace_repos,
    "tracker-switch": _admin_tracker_switch, "board": _admin_board, "board-startup": _admin_board_startup,
    "update-check": _admin_update_check,
}

# These routes could change the repo set or its data under a tracker switch.
BLOCKED_DURING_TRACKER_SWITCH = {"repos", "remove-repo", "rename-repo", "mode", "replace-repo"}


# Fixed GET routes: fn(api, query) -> Response
def _get_health(api: "Api", q: dict) -> Response:
    with api.db.read() as conn:
        writable = writes.is_writable(conn)
        board_on = writes.is_board_on(conn)
        board_startup = writes.is_board_startup_on(conn)
    return json_response({"ok": True, "board": board_on, "board_startup": board_startup, "writable": writable, "schema": schema.SCHEMA_VERSION, "version": VERSION,
                          "home": str(paths.server_home().resolve()), "backup": backup.read_status()})


def _get_repos(api: "Api", q: dict) -> Response:
    with api.db.read() as conn:
        return json_response(reads.repos(conn))


def _get_changes(api: "Api", q: dict) -> Response:
    with api.db.read() as conn:
        return json_response(reads.changes(conn, _int(q, "since", 0), _one(q, "repo"),
                                                  _flag(q, "include_ephemeral")))


def _get_board(api: "Api", q: dict) -> Response:
    origins = board.frame_ancestors()
    return Response(200, board.render(origins).encode("utf-8"), "text/html; charset=utf-8",
                    {"Content-Security-Policy": board.csp_header(origins)})


def _get_modes(api: "Api", q: dict) -> Response:
    with api.db.read() as conn:
        if _flag(q, "settled"):
            writes.require_no_active_switch(conn)
        return json_response({"default": writes.default_mode(conn), "repos": writes.repo_modes(conn)})


def _get_settings(api: "Api", q: dict) -> Response:
    with api.db.read() as conn:
        beads_repos = [name for name, mode in writes.repo_modes(conn).items() if mode == "beads"]
        return json_response({"board": writes.is_board_on(conn), "board_startup": writes.is_board_startup_on(conn), "writable": writes.is_writable(conn), "board_actor": writes.get_setting(conn, "board_actor"),
                              "beads_repos": beads_repos, "version": VERSION,
                              "new_version": update_check.new_version(conn), "update_check": update_check.is_on(conn),
                              "seq": conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]})


def _get_stream(api: "Api", q: dict) -> Response:
    return Response(200, b"", "text/event-stream", stream=api.db.notifier.open(api.db))


def _get_upgrade(api: "Api", q: dict) -> Response:
    return json_response(board_upgrade.state())


GET_ROUTES: dict[str, Callable[["Api", dict], Response]] = {
    "/api/health": _get_health, "/api/repos": _get_repos, "/api/changes": _get_changes,
    "/board": _get_board, "/api/settings": _get_settings, "/api/modes": _get_modes,
    "/api/stream": _get_stream, "/api/upgrade": _get_upgrade,
}


def _repo_route(path: str) -> tuple[str, str]:
    parts = path.split("/")
    if len(parts) != 5 or parts[1:3] != ["api", "r"] or not parts[3]:
        raise BdError(f"unknown route: {path}", status=404)
    return unquote(parts[3]), parts[4]


def _json_body(body: bytes) -> dict:
    data = json.loads(body.decode("utf-8") or "{}")
    if not isinstance(data, dict):
        raise BdError("bad request: body must be a JSON object")
    return data


BOARD_LOGIN_PATH = "/board/login"


def _note_page(text: str) -> str:
    """A small static page in the board's colours, light or dark from the browser, readable inside a frame."""
    return ("<!DOCTYPE html><meta charset=utf-8><title>bd-lite board</title>"
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<style>:root{color-scheme:light dark}'
            'body{box-sizing:border-box;margin:0;min-height:100dvh;display:grid;place-items:center;padding:24px;'
            'background:light-dark(#F2F0E5,#100F0F);color:light-dark(#1C1B1A,#EDECE6);'
            'font:14px/1.45 ui-rounded,"SF Pro Rounded",Nunito,"Varela Round","Segoe UI","Noto Sans",system-ui,sans-serif}'
            'p{box-sizing:border-box;max-width:480px;margin:0;padding:24px;border-radius:14px;'
            'background:light-dark(#FFFCF0,#282726);'
            'border:1px solid light-dark(color-mix(in oklab,#100F0F 8%,transparent),color-mix(in oklab,#FFFCF0 9%,transparent))}'
            'code{white-space:nowrap;font:13px/1.4 ui-monospace,"SF Mono","Cascadia Mono","JetBrains Mono","DejaVu Sans Mono",monospace}'
            '</style>'
            f"<p>{text}</p>")


BOARD_NEEDS_LINK = _note_page("This board needs its token. Open the link that <code>bd-lite board start</code> prints.")
BOARD_OFF = _note_page("The board is off. Turn it on with <code>bd-lite board start</code>. Serve it after a restart with <code>bd-lite board startup on</code>.")


def _board_login(token: str, query: dict) -> Response:
    """Swap the token in the link for the board cookie, then go to the board with the link's ?repo= kept."""
    if not auth.token_matches(token, _one(query, "token")):
        return Response(401, BOARD_NEEDS_LINK.encode("utf-8"), "text/html; charset=utf-8")
    # Relative, so the browser stays on the host it came in on, such as the tailnet name.
    target = "/board" + ("?" + urlencode({"repo": _one(query, "repo")}) if "repo" in query else "")
    # No-referrer keeps the token in this address out of any request the board makes next.
    headers = {"Location": target, "Referrer-Policy": "no-referrer"}
    if token:
        headers["Set-Cookie"] = auth.cookie_header(token)
    return Response(303, b"", "text/plain; charset=utf-8", headers)


def _token_refused(method: str, path: str) -> Response:
    if method == "GET" and path == "/api/health":
        # Setup scripts and service checks poll this with no token, so they still see the server is up.
        return json_response({"ok": True, "auth": "token"})
    if method == "GET" and path == "/board":
        return Response(401, BOARD_NEEDS_LINK.encode("utf-8"), "text/html; charset=utf-8")
    response = error_response(BdError("token missing or wrong: set token in config.json to the server token",
                                      status=401))
    response.headers["WWW-Authenticate"] = 'Bearer realm="bd-lite"'
    return response


class Api:
    def __init__(self, db: Db, token: str = ""):
        self.db = db
        self.token = token

    def handle(self, method: str, path: str, query: dict, headers: Mapping[str, str], body: bytes) -> Response:
        try:
            host = headers.get("Host")
            if host is not None and not _host_allowed(host):
                raise BdError(f"host not allowed: {host}", status=403)
            if method == "GET" and path in ("/board", BOARD_LOGIN_PATH):
                with self.db.read() as conn:
                    if not writes.is_board_on(conn):
                        return Response(404, BOARD_OFF.encode("utf-8"), "text/html; charset=utf-8")
            if method == "GET" and path == BOARD_LOGIN_PATH:
                return _board_login(self.token, query)
            if not auth.token_ok(self.token, headers):
                return _token_refused(method, path)
            if method == "GET":
                return self._get(path, query)
            if method == "POST":
                if headers.get("X-BD-Lite") != "1":
                    raise BdError("missing X-BD-Lite header", status=403)
                # bd and the tools send no Origin. A browser always does on a POST, so a page from another site
                # cannot write even if the header check ever let it through.
                origin = headers.get("Origin")
                if origin is not None and not _origin_allowed(origin, host):
                    raise BdError(f"origin not allowed: {origin}", status=403)
                return self._post(path, body)
            raise BdError(f"method not allowed: {method}", status=405)
        except BdError as error:
            return error_response(error)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            # A write bug must not look like a plain client error.
            log.warning("bad request: %s %s", method, path, exc_info=True)
            # str(KeyError('actor')) is "'actor'", so name the field.
            detail = f"missing field: {error.args[0]}" if isinstance(error, KeyError) else error
            return error_response(BdError(f"bad request: {detail}", status=400))
        except Exception:
            log.exception("request failed: %s %s", method, path)
            return error_response(BdError("internal error, see the server log", status=500))

    def _get(self, path: str, query: dict) -> Response:
        route = GET_ROUTES.get(path)
        if route is not None:
            return route(self, query)
        repo, action = _repo_route(path)
        with self.db.read() as conn:
            prefix = reads.prefix_of(conn, repo)
            if action == "attachment":
                row = attachments.load(conn, prefix, _one(query, "id"), _one(query, "name"))
                name, content_type = row["name"], row["content_type"]
                fallback = "".join(c if 32 <= ord(c) < 127 and c not in ('"', "\\") else "_" for c in name)
                disposition = "attachment" if content_type == "application/pdf" else "inline"
                if content_type == attachments.MARKDOWN:
                    # Served as plain text so a browser never renders it as HTML.
                    content_type = "text/plain; charset=utf-8"
                return Response(200, row["data"], content_type, {
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "Content-Disposition": f'{disposition}; filename="{fallback}"; filename*=UTF-8\'\'{quote(name, safe="")}',
                })
            if action == "export":
                lines = jsonl.export_lines(conn, prefix, include_all=_flag(query, "all"))
                return Response(200, "".join(f"{line}\n" for line in lines).encode("utf-8"), "text/plain; charset=utf-8")
            handler = REPO_READS.get(action)
            if handler is None:
                raise BdError(f"unknown route: {path}", status=404)
            return json_response(handler(conn, prefix, query))

    def _backup(self, body: bytes) -> Response:
        payload = _json_body(body)
        day = payload.get("day")
        # The day becomes a folder name, so only a plain date gets through.
        if not isinstance(day, str) or not backup.DAY_FOLDER.fullmatch(day):
            raise BdError("bad request: day must look like 2030-01-31")
        folder = paths.backups_dir() / day
        upload_dir = payload.get("upload_dir")
        upload_folder = None
        if upload_dir is not None:
            if not isinstance(upload_dir, str) or not backup.UPLOAD_DIR.fullmatch(upload_dir):
                raise BdError("bad request: invalid backup upload directory")
            home = paths.server_home().resolve()
            staging = home / upload_dir
            if not staging.is_dir() or staging.is_symlink() or staging.resolve() != staging:
                raise BdError("backup upload directory does not exist")
            upload_folder = staging / day
        # Not Db.write: that holds the writer lock. A read connection gives a consistent snapshot under WAL.
        with self.db.read() as conn:
            try:
                backup.write_snapshot(conn, folder, upload_folder)
            except backup.BackupError as error:
                # The backup process puts this text in the DM, so it must say what failed.
                raise BdError(f"backup failed: {error}", status=500) from error
        return json_response({"folder": str(folder.resolve())})

    def _post(self, path: str, body: bytes) -> Response:
        if path == "/api/admin/backup":
            return self._backup(body)
        if path == "/api/admin/upgrade":
            with self.db.read() as conn:
                if writes.get_setting(conn, writes.TRACKER_SWITCH):
                    raise BdError("a switch to tracker is in progress", status=409)
            return json_response(board_upgrade.start())
        if path.startswith("/api/admin/"):
            action = path.removeprefix("/api/admin/")
            admin = ADMIN_WRITES.get(action)
            if admin is None:
                raise BdError(f"unknown route: {path}", status=404)
            payload = _json_body(body)

            def run_admin(conn):
                if action in BLOCKED_DURING_TRACKER_SWITCH and writes.get_setting(conn, writes.TRACKER_SWITCH):
                    raise BdError("a switch to tracker is in progress", status=409)
                return admin(conn, payload)

            return json_response(self.db.write(run_admin))
        repo, action = _repo_route(path)
        handler = REPO_WRITES.get(action)
        if handler is None:
            raise BdError(f"unknown route: {path}", status=404)
        payload = body.decode("utf-8") if action == "import" else _json_body(body)

        def run(conn):
            # Read-only first: during a switch a repo with no row yet must answer 409, not the 404 that sends bd to beads.
            if not writes.is_writable(conn):
                raise ReadOnly()
            prefix = reads.prefix_of(conn, repo)
            if writes.repo_mode(conn, repo) == "beads":
                raise InBeadsMode(repo)
            return handler(conn, prefix, payload)

        result = self.db.write(run)
        if action == "update":
            # bd applies the ids it can and fails the rest, so the successes are committed before this error.
            if result["stderr"]:
                return json_response({"error": result["stderr"][0], "exit": result["exit"], "stderr": result["stderr"],
                                      "json": {"updated": result["updated"]}}, 400)
            return json_response({"updated": result["updated"]})
        return json_response(result)
