"""One function per bd command: build one request, print bd's text or --json output."""

import base64
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from .. import VERSION, agents_md
from . import console, settings, text
from . import repo as repo_lookup
from .api import Api, ApiError, Unreachable
from .argv import GROUP_USAGE, ArgvError, Call, InputConflict
from .beads_file import BeadsFileError, parse_beads_file
from .help_render import help_for_words

LOCAL = ("help", "version", "dolt push", "dolt pull", "dolt remote", "hooks run")
AGENT_ACTORS = (("CLAUDECODE", "Claude Code"), ("COPILOT_CLI", "GitHub Copilot"), ("CODEX_THREAD_ID", "Codex"))
PRIME_FILE = Path(__file__).with_name("prime.md")
# Matches server.attachments.MAX_FILE_SIZE without importing server code into the client.
MAX_FILE_SIZE = 10 * 1024 * 1024


@dataclass
class Outcome:
    stdout: str = ""
    stderr: str = ""
    code: int = 0


@dataclass
class Context:
    api: Api
    repo: str
    root: Path
    cwd: Path
    explicit_actor: str = ""
    # Set once a command read stdin, so main knows the call cannot be handed to beads afterwards.
    read_stdin: bool = False
    _actor: str | None = field(default=None, repr=False)

    def actor(self) -> str:
        # Reads never need the actor, so git is asked only when a write does.
        if self._actor is None:
            self._actor = (self.explicit_actor or os.environ.get("BEADS_ACTOR")
                           or next((name for variable, name in AGENT_ACTORS if os.environ.get(variable)), "")
                           or repo_lookup.git_config(self.root, "user.name") or os.environ.get("USERNAME") or os.environ.get("USER") or "")
        return self._actor

    def path(self, action: str) -> str:
        return f"/api/r/{quote(self.repo, safe='')}/{action}"


def _json(data: object) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _jsonl(records: list[dict]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records)


def _split(values: object) -> list[str]:
    return [part.strip() for value in (values or []) for part in str(value).split(",") if part.strip()]


def _statuses(call: Call) -> tuple[list[str], bool]:
    """The --status values to filter on, and whether `all` asked for every status, closed included."""
    statuses = _split(call.flags.get("status"))
    return ([], True) if "all" in statuses else (statuses, False)


def _need(call: Call, count: int, usage: str) -> list[str]:
    if len(call.args) < count:
        raise ArgvError(f"usage: bd {usage}")
    return call.args


def _read_file(ctx: Context, name: str) -> str:
    if name == "-":
        ctx.read_stdin = True
        return sys.stdin.buffer.read().decode("utf-8-sig")
    path = Path(name) if Path(name).is_absolute() else ctx.cwd / name
    try:
        # Read bytes so CRLF stays. Text mode turns it into LF and the stored body would differ from the file.
        return path.read_bytes().decode("utf-8-sig")
    except OSError as error:
        raise ArgvError(f"cannot read {name}: {error.strerror or error}") from None


def _read_body_file(ctx: Context, name: str) -> str:
    # Stored with LF line ends whatever the file holds, so a body written on Windows reads the same as one from Linux.
    return _read_file(ctx, name).replace("\r\n", "\n")


def _when(value: str) -> str:
    # bd reads a bare date as local midnight and stores it as UTC.
    raw = value.strip()
    try:
        moment = datetime.strptime(raw, "%Y-%m-%d") if len(raw) == 10 else datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ArgvError(f"invalid date: {value}") from None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _limited_rows(call: Call, ctx: Context, action: str, params: dict,
                  render: Callable[[list[dict]], str]) -> Outcome:
    # One row over the limit shows the cut without a second count call. Other values go to the server as typed.
    limit = int(params["limit"]) if params["limit"].isdecimal() else 0
    if limit > 0:
        params = {**params, "limit": str(limit + 1)}
    items = ctx.api.get(ctx.path(action), params)
    note = ""
    if limit > 0 and len(items) > limit:
        items = items[:limit]
        note = "... more rows, use --limit 0 to see all\n"
    output = render(items)
    return Outcome(output, note) if call.json else Outcome(output + note)


def cmd_ready(call: Call, ctx: Context) -> Outcome:
    def render(items: list[dict]) -> str:
        if call.json:
            return _json(items)
        open_work = bool(items) or bool(ctx.api.get(ctx.path("list"), {"limit": "1"}))
        return text.ready_text(items, open_work)

    return _limited_rows(call, ctx, "ready", {"limit": call.flags.get("limit", "10"),
                                            "exclude_label": _split(call.flags.get("exclude_label")),
                                            "label": _split(call.flags.get("label"))}, render)


_BRIEF_DROPS = {"description", "design", "acceptance_criteria", "notes"}


def cmd_blocked(call: Call, ctx: Context) -> Outcome:
    flags = call.flags
    path = ctx.path("blocked")
    params = {"parent": flags.get("parent", ""), "label": _split(flags.get("label")),
              "label_any": _split(flags.get("label_any")), "exclude_label": _split(flags.get("exclude_label"))}
    items = ctx.api.get(path, params)
    if call.json:
        return Outcome(_json(items))
    shown = {item["id"] for item in items}
    unlisted = ctx.api.get(path, {**params, "unlisted": True})
    count = sum(item["status"] == "blocked" and item["id"] not in shown for item in unlisted)
    return Outcome(text.blocked_text(items, count))


def cmd_dep_tree(call: Call, ctx: Context) -> Outcome:
    ids = _need(call, 1, GROUP_USAGE["dep tree"])
    if len(ids) != 1:
        raise ArgvError(f"usage: bd {GROUP_USAGE['dep tree']}")
    direction = "up" if call.flags.get("reverse") else call.flags.get("direction", "down")
    if direction not in ("down", "up", "both"):
        raise ArgvError("--direction must be 'down', 'up', or 'both'")
    raw = call.flags.get("max_depth", "50")
    try:
        depth = int(raw)
    except ValueError:
        raise ArgvError(f"invalid number for --max-depth: {raw}") from None
    if depth < 1:
        raise ArgvError("--max-depth must be >= 1")
    # Text needs one neighbour to distinguish a depth limit from an isolated root.
    items = ctx.api.get(ctx.path("dep-tree"), {"id": ids[0], "direction": direction,
                        "max_depth": str(depth if call.json else max(2, depth))})
    return Outcome(_json(items) if call.json else text.dep_tree_text(items, direction, depth))


def cmd_delete(call: Call, ctx: Context) -> Outcome:
    ids = list(call.args)
    if call.flags.get("from_file"):
        ids += [line.strip() for line in _read_file(ctx, call.flags["from_file"]).splitlines()
                if line.strip() and not line.strip().startswith("#")]
    if not ids:
        raise ArgvError("no issue IDs provided")
    done = ctx.api.post(ctx.path("delete"), {"actor": ctx.actor(), "ids": ids,
                        "force": bool(call.flags.get("force")), "cascade": bool(call.flags.get("cascade")),
                        "dry_run": bool(call.flags.get("dry_run"))})
    ids = done["issue_ids"]
    if call.json:
        if not done["deleted"]:
            data = {"preview": True, "dry_run": done["dry_run"], "issue_ids": ids, "cascade": done["cascade"]}
            if done.get("error"):
                data["error"] = done["error"]
            else:
                data.update(would_delete=len(ids), would_remove_dependencies=done["dependencies_removed"],
                            would_remove_labels=done["labels_removed"], would_remove_events=done["events_removed"],
                            would_orphan=len(done["orphaned_issues"]))
        elif len(ids) == 1 and not done["cascade"]:
            data = {"deleted": ids[0], "dependencies_removed": done["dependencies_removed"],
                    "references_updated": done["references_updated"]}
        else:
            data = {"deleted": ids, "deleted_count": len(ids),
                    **{key: done[key] for key in ("dependencies_removed", "labels_removed", "events_removed",
                                                 "references_updated", "orphaned_issues")}}
        output = _json({**data, "schema_version": 1})
    else:
        output = text.delete_text(done)
    return Outcome(output, f"Error: {done['error']}\n" if done.get("error") else "", int(bool(done.get("error"))))


def cmd_list(call: Call, ctx: Context) -> Outcome:
    flags = call.flags
    statuses, every_status = _statuses(call)
    params = {"status": statuses, "label": _split(flags.get("label")),
              "exclude_label": _split(flags.get("exclude_label")), "type": flags.get("type", ""),
              "include_ephemeral": bool(flags.get("include_ephemeral")), "ephemeral": bool(flags.get("ephemeral")),
              "all": bool(flags.get("all")) or every_status,
              "created_after": _when(flags["created_after"]) if flags.get("created_after") else "",
              "closed_after": _when(flags["closed_after"]) if flags.get("closed_after") else "",
              "title_contains": flags.get("title_contains", ""), "assignee": flags.get("assignee", ""),
              "parent": flags.get("parent", ""), "label_any": _split(flags.get("label_any")),
              "external_contains": flags.get("external_contains", ""), "limit": flags.get("limit", "50"),
              "meta": [f"{key}={value}" for key, value in _meta_pairs(flags.get("meta")).items()]}

    def render(items: list[dict]) -> str:
        if flags.get("brief"):
            items = [{k: v for k, v in item.items() if k not in _BRIEF_DROPS} for item in items]
        return _json(items) if call.json else text.list_text(items)

    result = _limited_rows(call, ctx, "list", params, render)
    if not call.json and not params["all"] and "status" not in flags:
        if ctx.api.get(ctx.path("list"), {**params, "status": ["closed"], "limit": "1"}):
            result.stdout += "Closed issues are not shown. Add --all to see them.\n"
    return result


def cmd_show(call: Call, ctx: Context) -> Outcome:
    ids = _need(call, 1, "show <id> [<id>...]")
    # Text needs the dependents for its BLOCKS part, JSON shows them only when asked, like bd.
    items = ctx.api.get(ctx.path("show"), {"id": ids, "include_dependents": bool(call.flags.get("include_dependents")) or not call.json})
    def comments(item: dict) -> list[dict]:
        return ctx.api.get(ctx.path("comments"), {"id": item["id"]})

    if call.json:
        if call.flags.get("include_comments"):
            for item in items:
                item["comments"] = comments(item)
                item.pop("comments_omitted", None)
        return Outcome(_json(items))
    return Outcome("\n".join(text.show_text(item, comments(item)) for item in items))


def cmd_attach(call: Call, ctx: Context) -> Outcome:
    issue_id, file = _need(call, 2, "attach <id> <file>")[:2]
    path = ctx.cwd / file
    try:
        # Bound the read so an oversized file does not fill client memory before the cap check.
        with path.open("rb") as source:
            data = source.read(MAX_FILE_SIZE + 1)
    except OSError as error:
        raise ArgvError(f"cannot read {file}: {error.strerror or error}") from None
    if len(data) > MAX_FILE_SIZE:
        raise ArgvError("file exceeds the 10 MB cap")
    done = ctx.api.post(ctx.path("attach"), {"actor": ctx.actor(), "id": issue_id, "name": path.name,
                                           "data": base64.b64encode(data).decode("ascii")})
    return Outcome(_json(done) if call.json else
                   f"Attached {done['name']} to {done['id']} ({text.file_size(done['size'])}, {done['content_type']})\n")


def cmd_attachment_list(call: Call, ctx: Context) -> Outcome:
    issue_id = _need(call, 1, GROUP_USAGE["attachment list"])[0]
    item = ctx.api.get(ctx.path("show"), {"id": [issue_id]})[0]
    files = sorted(item.get("attachments", []), key=lambda file: file["created_at"])
    if call.json:
        return Outcome(_json(files))
    return Outcome("".join(f"{file['name']}  {file['content_type']}  {text.file_size(file['size'])}\n" for file in files)
                   or "No attachments.\n")


def cmd_attachment_get(call: Call, ctx: Context) -> Outcome:
    issue_id, name = _need(call, 2, GROUP_USAGE["attachment get"])[:2]
    output = str(call.flags.get("out") or name)
    path = ctx.cwd / output
    if path.exists() and not call.flags.get("force"):
        raise ArgvError(f"{output} already exists: use --force to overwrite it")
    data = ctx.api.get_bytes(ctx.path("attachment"), {"id": issue_id, "name": name})
    try:
        # Exclusive creation also protects a file created while the download was running.
        with path.open("wb" if call.flags.get("force") else "xb") as target:
            target.write(data)
    except FileExistsError:
        raise ArgvError(f"{output} already exists: use --force to overwrite it") from None
    except OSError as error:
        raise ArgvError(f"cannot write {output}: {error.strerror or error}") from None
    return Outcome(f"Saved {output}\n")


def cmd_attachment_remove(call: Call, ctx: Context) -> Outcome:
    issue_id, name = _need(call, 2, GROUP_USAGE["attachment remove"])[:2]
    done = ctx.api.post(ctx.path("attachment-delete"), {"actor": ctx.actor(), "id": issue_id, "name": name})
    return Outcome(_json(done) if call.json else f"✓ Removed attachment {name} from {issue_id}\n")


def cmd_dep_list(call: Call, ctx: Context) -> Outcome:
    ids = _need(call, 1, GROUP_USAGE["dep list"])
    direction = call.flags.get("direction", "down")
    items = ctx.api.get(ctx.path("deps"), {"id": ids, "direction": direction, "type": call.flags.get("type", "")})
    return Outcome(_json(items) if call.json else text.dep_list_text(ids, items, direction))


def cmd_comments(call: Call, ctx: Context) -> Outcome:
    issue_id = _need(call, 1, "comments <id>")[0]
    items = ctx.api.get(ctx.path("comments"), {"id": issue_id})
    return Outcome(_json(items) if call.json else text.comments_text(issue_id, items))


def cmd_children(call: Call, ctx: Context) -> Outcome:
    parent_id = _need(call, 1, "children <id>")[0]
    items = ctx.api.get(ctx.path("children"), {"id": parent_id})
    if call.json:
        return Outcome(_json(items))
    # bd's text tree starts at the parent itself.
    parent = ctx.api.get(ctx.path("show"), {"id": [parent_id], "include_dependents": False})
    return Outcome(text.list_text(parent + items))


def cmd_search(call: Call, ctx: Context) -> Outcome:
    query = " ".join(_need(call, 1, "search <text>"))
    statuses, _ = _statuses(call)  # search covers every status when none is sent
    return _limited_rows(call, ctx, "search", {"q": query, "status": statuses, "limit": call.flags.get("limit", "50")},
                         _json if call.json else lambda items: text.search_text(query, items))


def cmd_human_list(call: Call, ctx: Context) -> Outcome:
    items = ctx.api.get(ctx.path("human"))
    return Outcome(_json(items) if call.json else text.human_text(items))


def cmd_stats(call: Call, ctx: Context) -> Outcome:
    stats = ctx.api.get(ctx.path("stats"))
    return Outcome(_json(stats) if call.json else text.stats_text(stats))


def cmd_query(call: Call, ctx: Context) -> Outcome:
    expr = " ".join(_need(call, 1, 'query "<expr>"'))
    return _limited_rows(call, ctx, "query", {"q": expr, "all": bool(call.flags.get("all")),
                                             "limit": call.flags.get("limit", "50")},
                         _json if call.json else text.list_text)


def cmd_stale(call: Call, ctx: Context) -> Outcome:
    days = call.flags.get("days", "30")
    if not str(days).isdigit():
        raise ArgvError(f"invalid number for --days: {days}")
    items = ctx.api.get(ctx.path("stale"), {"days": days, "status": _split(call.flags.get("status")),
                                            "limit": call.flags.get("limit", "50")})
    return Outcome(_json(items) if call.json else text.stale_text(items, int(days)))


def cmd_history(call: Call, ctx: Context) -> Outcome:
    issue_id = _need(call, 1, "history <id>")[0]
    events = ctx.api.get(ctx.path("events"), {"since": "0", "issue": issue_id})
    if not events:
        # No events means no such bead here, and show gives bd's not-found error for that.
        ctx.api.get(ctx.path("show"), {"id": [issue_id], "include_dependents": False})
    return Outcome(_json(events) if call.json else text.history_text(issue_id, events))


def cmd_count(call: Call, ctx: Context) -> Outcome:
    flags = call.flags
    if call.args:
        # A query expression takes the place of the flags. Like bd count, closed beads count too.
        items = ctx.api.get(ctx.path("query"), {"q": " ".join(call.args), "all": True, "limit": "0"})
        return Outcome(_json({"count": len(items)}) if call.json else f"{len(items)}\n")
    statuses, _ = _statuses(call)
    # Like bd count, no --status counts closed beads too.
    items = ctx.api.get(ctx.path("list"), {"status": statuses, "all": not statuses, "label": _split(flags.get("label")),
                                           "type": flags.get("type", ""), "assignee": flags.get("assignee", ""), "limit": "0"})
    return Outcome(_json({"count": len(items)}) if call.json else f"{len(items)}\n")


def cmd_memories(call: Call, ctx: Context) -> Outcome:
    query = " ".join(call.args)
    items = ctx.api.get(ctx.path("memories"), {"q": query})
    if call.json:
        return Outcome(_json({**{m["key"]: m["value"] for m in items}, "schema_version": 1}))
    return Outcome(text.memories_text(items, query))


def cmd_events_export(call: Call, ctx: Context) -> Outcome:
    return Outcome(_jsonl(ctx.api.get(ctx.path("events"), {"since": "0"})))


def cmd_events_tail(call: Call, ctx: Context) -> Outcome:
    return Outcome(_jsonl(ctx.api.get(ctx.path("events"), {"since": call.flags.get("since", "0")})))


def cmd_export(call: Call, ctx: Context) -> Outcome:
    lines = ctx.api.get_text(ctx.path("export"), {"all": bool(call.flags.get("all"))})
    if call.flags.get("output"):
        target = Path(call.flags["output"])
        (target if target.is_absolute() else ctx.cwd / target).write_bytes(lines.encode("utf-8"))  # write_text would write CRLF on Windows
        return Outcome()
    return Outcome(lines)


# Claude Code cuts hook output at 10,000 characters. The rest leaves room for the JSON envelope.
PRIME_MAX_CHARS = 9_000
# --hook-json=<style>: the JSON each tool reads extra session context from.
HOOK_STYLES = ("default", "cursor", "copilot")


def hook_json(context: str, style: str) -> str:
    """The SessionStart hook answer for a tool. No context gives `{}`, which each tool reads as no action."""
    if style not in HOOK_STYLES:
        raise ArgvError(f"unknown --hook-json style: {style} (use {', '.join(HOOK_STYLES)})")
    if not context:
        return "{}\n"
    if style == "cursor":
        data: dict = {"additional_context": context}
    elif style == "copilot":
        data = {"additionalContext": context}
    else:  # Claude Code, Codex and Antigravity CLI
        data = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}
    return json.dumps(data, ensure_ascii=False) + "\n"


def _memory_section(items: list[dict], room: int) -> str:
    """The memories that fit in `room` characters, then one line that says how many were left out."""
    head = "\n## Saved memories\n\n"
    lines = [f"- **{m['key']}**: {m['value']}\n" for m in items]
    tail = "- {} more: run `bd memories` to see all.\n"
    kept: list[str] = []
    used = len(head) + len(tail.format(len(lines)))
    for line in lines:
        if used + len(line) > room:
            break
        kept.append(line)
        used += len(line)
    left = len(lines) - len(kept)
    return head + "".join(kept) + (tail.format(left) if left else "")


def _prime_server_url(url: str) -> str:
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rsplit("@", 1)[-1], path=parts.path.rstrip("/"),
                          query="", fragment="").geturl()


def _prime_text(call: Call, ctx: Context) -> Outcome:
    guide = PRIME_FILE.read_text(encoding="utf-8")
    try:
        local = (settings.config_home() / "prime-local.md").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        local = ""
    if local.strip():
        sections = re.split(r"(?m)(?=^## )", guide)
        headings = {section.split("\n", 1)[0].rstrip(): i for i, section in enumerate(sections) if section.startswith("## ")}
        replacements: dict[int, list[str]] = {}
        unmatched = []
        for section in re.split(r"(?m)(?=^## )", local):
            if not section.strip():
                continue
            index = headings.get(section.split("\n", 1)[0].rstrip())
            if index is None:
                unmatched.append(section.rstrip())
            else:
                replacements.setdefault(index, []).append(section.rstrip())
        if replacements:
            for index, parts in replacements.items():
                sections[index] = "\n\n".join(parts)
            guide = "\n\n".join(section.rstrip() for section in sections) + "\n"
        if unmatched:
            guide += "\n## Local notes\n\n" + "\n\n".join(unmatched) + "\n"
    item_rule = "When you name an item to the user, write its title, never only its id."
    try:
        items = ctx.api.get(ctx.path("memories"))
    except ApiError as error:
        if error.status == 404:
            return Outcome()  # a repo bd-lite does not track gets no guide, like bd outside a workspace
        raise
    except Unreachable as error:
        return Outcome(guide.replace("{item_rule}", item_rule),
                       f"bd-lite server not reachable at {_prime_server_url(error.url)}\n")
    try:
        server_settings = ctx.api.get("/api/settings")
        if isinstance(server_settings, dict) and server_settings.get("board") is True:
            item_rule = (
                "When you name an item to the user, write its title as a link to the board, never only its id: "
                f"`[<title>]({_prime_server_url(ctx.api.base_url)}/board?repo={quote(ctx.repo, safe='')}#bead=<id>)`. "
                "If other rules in this session name another link, use that one."
            )
        newest = server_settings["new_version"]
        if newest:
            guide = f"bd-lite {newest} is out. Ask the user if you should run `bd-lite upgrade`.\n\n" + guide
    except (ApiError, Unreachable, KeyError, TypeError):
        pass  # the version line is a hint, so prime never fails on it
    guide = guide.replace("{item_rule}", item_rule)
    cap = os.environ.get("BD_PRIME_MAX_MEMORIES", "")
    if cap.isdigit():
        items = items[:int(cap)]
    if items and not call.flags.get("no_memories"):
        guide += _memory_section(items, PRIME_MAX_CHARS - len(guide))
    return Outcome(guide)


def cmd_prime(call: Call, ctx: Context) -> Outcome:
    outcome = _prime_text(call, ctx)
    style = call.flags.get("hook_json")
    if style is not None:
        outcome.stdout = hook_json(outcome.stdout, str(style))
    return outcome


_CREATE_FIELDS = (("acceptance", "acceptance_criteria"), ("design", "design"), ("notes", "notes"),
                  ("priority", "priority"), ("type", "issue_type"), ("assignee", "assignee"), ("parent", "parent"),
                  ("external_ref", "external_ref"))
_UPDATE_FIELDS = (("title", "title"), ("description", "description"), ("acceptance", "acceptance_criteria"),
                  ("design", "design"), ("notes", "notes"), ("status", "status"), ("priority", "priority"),
                  ("assignee", "assignee"), ("type", "issue_type"), ("external_ref", "external_ref"))
_DEP_WORDS = {"discovered-from": "was discovered from"}


def _meta_pairs(values: object) -> dict[str, str]:
    """The --meta key=value flags as a map. Not split on commas, since a value may hold one."""
    pairs = {}
    for item in values or []:
        key, equals, value = str(item).partition("=")
        if not equals or not key.strip():
            raise ArgvError(f"invalid --meta {item!r}: use key=value")
        pairs[key.strip()] = value
    return pairs


def _meta_file(ctx: Context, name: str) -> dict[str, str]:
    try:
        data = json.loads(_read_file(ctx, name))
    except ValueError as error:
        raise ArgvError(f"--meta-file {name} is not JSON: {error}") from None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ArgvError(f"--meta-file {name} must hold one JSON object with text values")
    return data


def _spec_from_flags(call: Call, ctx: Context) -> dict:
    flags = call.flags
    spec: dict = {"title": flags.get("title") or " ".join(call.args)}
    body = _read_file(ctx, "-") if flags.get("stdin") else _read_body_file(ctx, flags["body_file"]) if flags.get("body_file") else flags.get("description")
    if body is not None:
        spec["description"] = body
    if flags.get("design_file"):
        spec["design"] = _read_file(ctx, flags["design_file"])
    spec.update({key: flags[flag] for flag, key in _CREATE_FIELDS if flags.get(flag) not in (None, "")})
    if _split(flags.get("labels")):
        spec["labels"] = _split(flags.get("labels"))
    if _split(flags.get("deps")):
        spec["deps"] = _split(flags.get("deps"))
    if flags.get("ephemeral"):
        spec["ephemeral"] = True
    # --meta wins over the same key in --meta-file.
    metadata = {**(_meta_file(ctx, flags["meta_file"]) if flags.get("meta_file") else {}), **_meta_pairs(flags.get("meta"))}
    if metadata:
        spec["metadata"] = metadata
    return spec


def _refuse_acceptance_in_description(description, acceptance, issue_id=None) -> None:
    if not acceptance and re.search(
        r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*|__)?acceptance(?:\s+criteria)?\s*:?\s*(?:\*\*|__)?\s*:?\s*$",
        description or "", re.I | re.M,
    ):
        item = f" for {issue_id}" if issue_id else ""
        raise ArgvError(f"description holds acceptance criteria{item} but the item has none. Please move the criteria into --acceptance.")


def cmd_create(call: Call, ctx: Context) -> Outcome:
    from_file = bool(call.flags.get("file"))
    if from_file:
        try:
            specs = parse_beads_file(_read_file(ctx, call.flags["file"]))
        except BeadsFileError as error:
            raise ArgvError(str(error)) from None
    else:
        spec = _spec_from_flags(call, ctx)
        specs = [spec]
        _refuse_acceptance_in_description(spec.get("description"), spec.get("acceptance_criteria"))
    made = ctx.api.post(ctx.path("create"), {"actor": ctx.actor(), "owner": repo_lookup.git_config(ctx.root, "user.email"),
                                             "issues": specs})
    if call.flags.get("silent"):
        return Outcome("".join(f"{m['id']}\n" for m in made))
    if call.json:
        # bd prints a list for -f, and one object with sorted keys plus schema_version otherwise.
        return Outcome(_json(made) if from_file else _json(dict(sorted({**made[0], "schema_version": 1}.items()))))
    return Outcome("".join(text.created_text(m) for m in made))


def cmd_update(call: Call, ctx: Context) -> Outcome:
    ids = _need(call, 1, "update <id> [<id>...] [flags]")
    flags = call.flags
    fields = {key: flags[flag] for flag, key in _UPDATE_FIELDS if flag in flags}
    if flags.get("stdin"):
        fields["description"] = _read_file(ctx, "-")
    elif flags.get("body_file"):
        fields["description"] = _read_body_file(ctx, flags["body_file"])
    if flags.get("design_file"):
        fields["design"] = _read_file(ctx, flags["design_file"])
    if "description" in fields:
        if "acceptance_criteria" in fields:
            _refuse_acceptance_in_description(fields["description"], fields["acceptance_criteria"])
        else:
            for item in ctx.api.get(ctx.path("show"), {"id": ids}):
                _refuse_acceptance_in_description(fields["description"], item.get("acceptance_criteria"), item["id"])
    result = ctx.api.post(ctx.path("update"), {
        "actor": ctx.actor(), "ids": ids, "claim": bool(flags.get("claim")), "if_assignee": flags.get("if_assignee"),
        "if_status": flags.get("if_status"), "set": fields, "add_labels": _split(flags.get("add_label")),
        "remove_labels": _split(flags.get("remove_label")), "set_metadata": _meta_pairs(flags.get("meta")),
        "unset_metadata": [str(key).strip() for key in flags.get("unset_meta") or []],
        **({"parent": flags["parent"]} if "parent" in flags else {})})
    if call.json:
        return Outcome(_json(result["updated"]))
    return Outcome("".join(f"✓ Updated issue: {u['id']} — {u['title']}\n" for u in result["updated"]))


def cmd_close(call: Call, ctx: Context) -> Outcome:
    result = ctx.api.post(ctx.path("close"), {"actor": ctx.actor(), "ids": _need(call, 1, "close <id> [<id>...]"),
                                              "reason": call.flags.get("reason", ""), "force": bool(call.flags.get("force"))})
    if call.json:
        return Outcome(_json(result["closed"]))
    return Outcome("".join(f"✓ Closed {c['id']} — {c['title']}: {c['reason']}\n" for c in result["closed"]))


def cmd_reopen(call: Call, ctx: Context) -> Outcome:
    result = ctx.api.post(ctx.path("reopen"), {"actor": ctx.actor(), "ids": _need(call, 1, "reopen <id> [<id>...]")})
    return Outcome(_json(result["reopened"]) if call.json else "".join(f"↻ Reopened {r['id']}\n" for r in result["reopened"]))


def cmd_undefer(call: Call, ctx: Context) -> Outcome:
    result = ctx.api.post(ctx.path("undefer"), {"actor": ctx.actor(), "ids": _need(call, 1, "undefer <id> [<id>...]")})
    return Outcome(_json(result["undeferred"]) if call.json else "".join(f"* Undeferred {r['id']}\n" for r in result["undeferred"]))


def cmd_defer(call: Call, ctx: Context) -> Outcome:
    until = _when(call.flags["until"]) if call.flags.get("until") else ""
    ids = _need(call, 1, "defer <id> [--until DATE] [--reason TEXT]")
    result = ctx.api.post(ctx.path("defer"), {"actor": ctx.actor(), "ids": ids, "until": until})
    if call.flags.get("reason"):
        # bd-lite has no defer reason field, so the reason lands as a comment the board and bd show both display.
        for issue_id in ids:
            ctx.api.post(ctx.path("comment"), {"actor": ctx.actor(), "id": issue_id, "text": f"Deferred: {call.flags['reason']}"})
    warning = ""
    if until and until <= datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"):
        local = datetime.fromisoformat(until.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
        warning = (f'! Defer date "{local}" is in the past. Issue will appear in bd ready immediately.\n'
                   "  Did you mean a future date? Use --until=+1h or --until=tomorrow\n")
    shown = _json(result["deferred"]) if call.json else "".join(f"* Deferred {d['id']}\n" for d in result["deferred"])
    return Outcome(shown, warning)


def _dep(call: Call, ctx: Context, op: str) -> dict:
    issue_id, depends_on = _need(call, 2, GROUP_USAGE[f"dep {op}"])[:2]
    return ctx.api.post(ctx.path("dep"), {"actor": ctx.actor(), "op": op, "issue": issue_id, "depends_on": depends_on,
                                          "type": call.flags.get("type", "blocks")})


def cmd_dep_add(call: Call, ctx: Context) -> Outcome:
    done = _dep(call, ctx, "add")
    issue, target, kind = done["issue"], done["depends_on"], done["type"]
    words = _DEP_WORDS.get(kind, "depends on")
    return Outcome(_json(done) if call.json else
                   f"✓ Added dependency: {issue['id']} ({issue['title']}) {words} {target['id']} ({target['title']}) ({kind})\n")


def cmd_dep_remove(call: Call, ctx: Context) -> Outcome:
    done = _dep(call, ctx, "remove")
    issue, target = done["issue"], done["depends_on"]
    return Outcome(_json(done) if call.json else
                   f"✓ Removed dependency: {issue['id']} ({issue['title']}) → {target['id']} ({target['title']})\n")


def _label(call: Call, ctx: Context, op: str) -> Outcome:
    args = _need(call, 2, GROUP_USAGE[f"label {op}"])
    done = ctx.api.post(ctx.path("label"), {"actor": ctx.actor(), "op": op, "ids": args[:-1], "label": args[-1]})
    words = "Added label '{label}' to" if op == "add" else "Removed label '{label}' from"
    return Outcome(_json(done) if call.json else
                   "".join(f"✓ {words.format(label=done['label'])} {issue_id}\n" for issue_id in done["ids"]))


def cmd_label_list(call: Call, ctx: Context) -> Outcome:
    issue_id = _need(call, 1, GROUP_USAGE["label list"])[0]
    item = ctx.api.get(ctx.path("show"), {"id": [issue_id]})[0]
    labels = sorted(item.get("labels", []))
    return Outcome(_json(labels) if call.json else "".join(f"{label}\n" for label in labels))


def cmd_label_list_all(call: Call, ctx: Context) -> Outcome:
    items = ctx.api.get(ctx.path("list"), {"all": True, "include_ephemeral": True, "limit": "0"})
    counts = Counter(label for item in items for label in set(item.get("labels", [])))
    labels = [{"label": label, "count": count} for label, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))]
    return Outcome(_json(labels) if call.json else "".join(f"{item['label']}  {item['count']}\n" for item in labels))


def cmd_label_add(call: Call, ctx: Context) -> Outcome:
    return _label(call, ctx, "add")


def cmd_label_remove(call: Call, ctx: Context) -> Outcome:
    return _label(call, ctx, "remove")


def _body(call: Call, ctx: Context, args: list[str]) -> str:
    """The text of a comment or response, from a file, stdin or the args after the id."""
    if "body_file" in call.flags:
        if args[1:]:
            raise InputConflict(f'cannot combine positional text "{" ".join(args[1:])}" with --body-file')
        for flag in ("file", "stdin"):
            if flag in call.flags:
                raise InputConflict(f"cannot combine --{flag} with --body-file")
        return _read_body_file(ctx, call.flags["body_file"])
    if call.flags.get("stdin"):
        if args[1:]:
            raise ArgvError(f'cannot combine positional text "{" ".join(args[1:])}" with --stdin')
        return _read_file(ctx, "-").rstrip()  # bd trims stdin comments, unlike --file
    return _read_file(ctx, call.flags["file"]) if call.flags.get("file") else " ".join(args[1:])


def _comment(call: Call, ctx: Context, args: list[str]) -> dict:
    return ctx.api.post(ctx.path("comment"), {"actor": ctx.actor(), "id": args[0], "text": _body(call, ctx, args)})


def cmd_comment(call: Call, ctx: Context) -> Outcome:
    args = _need(call, 1 if call.flags.get("file") or call.flags.get("stdin") or "body_file" in call.flags else 2,
                 'comment <id> "text" (or --file <file>, --stdin, --body-file <file>)')
    done = _comment(call, ctx, args)
    return Outcome(_json(done) if call.json else f"✓ Comment added to {done['issue_id']} — {done['title']}\n")


def cmd_comments_add(call: Call, ctx: Context) -> Outcome:
    done = _comment(call, ctx, _need(call, 1, GROUP_USAGE["comments add"]))
    return Outcome(_json(done) if call.json else f"Comment added to {done['issue_id']}\n")


def cmd_human_respond(call: Call, ctx: Context) -> Outcome:
    args = _need(call, 1, GROUP_USAGE["human respond"])
    done = ctx.api.post(ctx.path("human-respond"), {"actor": ctx.actor(), "id": args[0], "text": _body(call, ctx, args)})
    return Outcome(_json(done) if call.json else f"✔ Bead {done['id']} closed with response.\n")


def cmd_remember(call: Call, ctx: Context) -> Outcome:
    done = ctx.api.post(ctx.path("remember"), {"actor": ctx.actor(), "text": " ".join(_need(call, 1, 'remember "text"')),
                                               "key": call.flags.get("key") or None})
    return Outcome(_json(done) if call.json else f"Remembered [{done['key']}]: {done['value']}\n")


def cmd_forget(call: Call, ctx: Context) -> Outcome:
    done = ctx.api.post(ctx.path("forget"), {"actor": ctx.actor(), "key": _need(call, 1, "forget <key>")[0]})
    return Outcome(_json(done) if call.json else f"Forgot [{done['key']}]: {done['value']}\n")


def cmd_import(call: Call, ctx: Context) -> Outcome:
    body = _read_file(ctx, call.args[0] if call.args else "-")
    done = ctx.api.post_text(ctx.path("import"), body)
    if call.json:
        return Outcome(_json(done))
    # bd prints its import summary on stderr, so stdout stays clean for pipes.
    return Outcome("", f"Imported {done['issues']} issues from {call.args[0] if call.args else '-'}\n")


def cmd_init(call: Call, ctx: Context) -> Outcome:
    if call.args:
        raise ArgvError("usage: bd init [--prefix <prefix>]")
    # A new bd-lite repo next to real beads data would split the repo's beads in two places.
    if (ctx.root / ".beads").is_dir():
        return Outcome("", f"{ctx.root.name} has a .beads folder, so it already holds beads data. "
                           f"{repo_lookup.beads_folder_hint(ctx.root)}", 1)
    prefix = str(call.flags.get("prefix") or repo_lookup.default_prefix(ctx.repo))
    if not prefix:
        raise ArgvError(f'no prefix fits the folder name "{ctx.repo}", pass one: bd init --prefix <prefix>')
    done = ctx.api.post("/api/admin/init-repo", {"name": ctx.repo, "prefix": prefix})
    lines = ""
    warning = ""
    if not agents_md.is_bd_lite_checkout(ctx.root):
        try:
            if not agents_md.has_section(ctx.root):
                lines = "\n".join(agents_md.add(ctx.root)) + "\n"
        except (OSError, UnicodeDecodeError) as error:
            warning = f"warning: repo {ctx.repo} is registered, but AGENTS.md could not be updated: {error}\n"
    if call.json:
        return Outcome(_json(done), lines + warning)
    return Outcome(f"✓ bd-lite repo {done['name']} registered with prefix {done['prefix']}\n" + lines, warning)


HANDLERS: dict[str, Callable[[Call, Context], Outcome]] = {
    "blocked": cmd_blocked, "dep tree": cmd_dep_tree, "delete": cmd_delete,
    "ready": cmd_ready, "list": cmd_list, "show": cmd_show, "comments": cmd_comments, "children": cmd_children,
    "search": cmd_search, "human list": cmd_human_list, "stats": cmd_stats, "status": cmd_stats, "count": cmd_count,
    "memories": cmd_memories, "query": cmd_query, "stale": cmd_stale, "history": cmd_history,
    "events export": cmd_events_export, "events tail": cmd_events_tail, "export": cmd_export, "prime": cmd_prime,
    "dep list": cmd_dep_list, "create": cmd_create, "update": cmd_update, "close": cmd_close, "reopen": cmd_reopen,
    "defer": cmd_defer, "undefer": cmd_undefer, "dep add": cmd_dep_add, "dep remove": cmd_dep_remove, "label add": cmd_label_add,
    "label list": cmd_label_list, "label list-all": cmd_label_list_all, "label remove": cmd_label_remove, "comment": cmd_comment, "comments add": cmd_comments_add,
    "human respond": cmd_human_respond, "remember": cmd_remember, "forget": cmd_forget, "import": cmd_import,
    "init": cmd_init, "attach": cmd_attach, "attachment list": cmd_attachment_list, "attachment get": cmd_attachment_get, "attachment remove": cmd_attachment_remove,
}


def run(call: Call, ctx: Context) -> Outcome:
    return HANDLERS[call.command](call, ctx)


def run_local(call: Call) -> Outcome:
    if call.command == "help" and call.args and not call.flags.get("help"):
        output = help_for_words(call.args)
        if output is None:
            return Outcome(stderr=f'Error: unknown command "{" ".join(call.args)}". bd help lists the commands.\n', code=1)
        return Outcome(output)
    if call.command == "version":
        release = VERSION.split("+")[0]
        # Team tooling reads the release from "(bd-lite x.y.z)", so a checkout build names itself after it.
        return Outcome(f"bd (bd-lite {release})" + (f" dev build {VERSION}" if release != VERSION else "") + "\n")
    if call.command in ("dolt push", "dolt pull", "dolt remote"):
        # Nothing to sync, and the hooks and tasks that call these keep working unchanged.
        return Outcome("bd-lite: no sync needed\n")
    if call.command == "hooks run":
        # The beads git hooks call this on every commit. There is nothing to export, and a refusal fails the commit.
        return Outcome("")
    return Outcome(text.USAGE)


def from_api_error(call: Call, error: ApiError) -> Outcome:
    stdout = ""
    if call.json and error.json_body is not None:
        stdout = _json(error.json_body)
    elif isinstance(error.json_body, dict) and "updated" in error.json_body:
        stdout = "".join(f"✓ Updated issue: {u['id']} — {u['title']}\n" for u in error.json_body["updated"])
    stderr = "".join(f"{line}\n" for line in error.stderr) if error.stderr else f"Error: {error.error}\n"
    return Outcome(stdout, stderr, error.exit_code)


def finish(outcome: Outcome) -> int:
    console.out(outcome.stdout)
    console.err(outcome.stderr)
    return outcome.code
