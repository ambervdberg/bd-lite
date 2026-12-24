"""Command descriptions shared by client help and the command reference."""

from typing import NamedTuple

from ..attachment_types import ALLOWED_TYPES


class Help(NamedTuple):
    summary: str
    usage: str
    options: dict[str, tuple[str, str]]


_LIMIT = {"limit": ("count", "maximum rows, 0 for all")}
_LABEL = {"label": ("labels", "require all of these labels, comma separated or repeated")}
_STATUS = {"status": ("statuses", "match these statuses, comma separated or repeated")}
_STATUS_OR_ALL = {"status": ("statuses", _STATUS["status"][1] + ", all means every status, closed included")}
_TYPE = {"type": ("type", "match this issue type")}
_ASSIGNEE = {"assignee": ("name", "match this assignee")}
_EXCLUDE = {"exclude_label": ("labels", "exclude any of these labels, comma separated or repeated")}
_TEXT = {
    "title": ("text", "set the title"),
    "description": ("text", "set the description"),
    "acceptance": ("text", "set the acceptance criteria"),
    "design": ("text", "set the design"),
    "notes": ("text", "set the notes"),
    "body_file": ("file", "read the description from a file, with LF line endings"),
    "design_file": ("file", "read the design from a file, or - for stdin"),
    "priority": ("priority", "set priority from 0 to 4"),
    "type": ("type", "set the issue type"),
    "assignee": ("name", "set the assignee"),
    "external_ref": ("text", "set the external reference"),
}
_COMMENT = {
    "file": ("file", "read the text from a file, or - for stdin"),
    "stdin": ("", "read the text from stdin and trim trailing whitespace"),
    "body_file": ("file", "read the text from a file, with LF line endings"),
}
_META = {"meta": ("key=value", "set a metadata value, may be repeated")}

HELP: dict[str, Help] = {
    "help": Help("List commands or show help for one command.", "help [<command>...]", {}),
    "init": Help("Register this git repo with bd-lite.", "init [options]", {
        "prefix": ("prefix", "use this issue ID prefix"),
        "non_interactive": ("", "accepted for compatibility, has no effect"),
    }),
    "version": Help("Print the client version.", "version", {}),
    "prime": Help("Print the agent guide and saved memories.", "prime [options]", {
        "no_memories": ("", "omit saved memories from the guide"),
        "hook_json": ("style", "wrap the guide in hook JSON, style is default, cursor or copilot"),
    }),
    "ready": Help("List open issues with no blocking dependencies.", "ready [options]", {**_LIMIT, **_LABEL, **_EXCLUDE}),
    "blocked": Help("List issues with blocking dependencies.", "blocked [options]", {
        **_LABEL, **_EXCLUDE, "parent": ("id", "show descendants of this issue"),
        "label_any": ("labels", "require any of these labels, comma separated or repeated"),
    }),
    "list": Help("List issues that match the filters.", "list [options]", {
        **_LIMIT, **_LABEL, **_STATUS_OR_ALL, **_EXCLUDE, **_TYPE,
        "include_ephemeral": ("", "include ephemeral issues"),
        "ephemeral": ("", "show only ephemeral issues"),
        "all": ("", "include closed issues when no status filter is given"),
        "created_after": ("date", "show issues created after this date or ISO timestamp"),
        "closed_after": ("date", "show issues closed after this date or ISO timestamp, use --all to include closed issues"),
        "title_contains": ("text", "match title text without case sensitivity"),
        **_ASSIGNEE,
        "parent": ("id", "show children of this issue"),
        "label_any": ("labels", "require any of these labels, comma separated or repeated"),
        "external_contains": ("text", "match text in the external reference, case sensitive"),
        "brief": ("", "omit description, design, acceptance criteria and notes from JSON"),
        "meta": ("key=value", "require a metadata value, may be repeated"),
    }),
    "show": Help("Show one or more issues.", "show <id> [<id>...] [options]", {
        "include_dependents": ("", "include dependents in JSON, text always includes them"),
        "brief_deps": ("", "accepted for compatibility, has no effect"),
        "include_comments": ("", "include comments in JSON, text always includes them"),
    }),
    "attach": Help(f"Attach a file of up to 10 MB to an issue. Allowed: {ALLOWED_TYPES}.", "attach <id> <file>", {}),
    "attachment list": Help("List files attached to an issue.", "attachment list <id>", {}),
    "attachment get": Help("Save an attached file.", "attachment get <id> <name> [--out <path>] [--force]", {
        "out": ("path", "save here instead of using the attachment name"),
        "force": ("", "overwrite an existing file"),
    }),
    "attachment remove": Help("Remove an attached file.", "attachment remove <id> <name>", {}),
    "search": Help("Search titles, descriptions, IDs, comments and close reasons, including closed issues.", "search <text> [options]", {
        **_LIMIT, **_STATUS_OR_ALL, "all": ("", "accepted for compatibility, search already includes closed issues"),
    }),
    "query": Help("Find issues using a query expression.", 'query "<expr>" [options]', {
        **_LIMIT, "all": ("", "include closed issues"),
    }),
    "stale": Help("List issues with no recent updates.", "stale [options]", {
        **_LIMIT, "days": ("days", "minimum days since the last update, default 30"), **_STATUS,
    }),
    "history": Help("Show an issue's change history.", "history <id>", {}),
    "children": Help("List an issue's children.", "children <id>", {}),
    "comments": Help("List an issue's comments.", "comments <id>", {}),
    "comments add": Help("Add a comment to an issue.", 'comments add <id> "text" (or -f <file>, --stdin, --body-file <file>)', _COMMENT),
    "comment": Help("Add a comment to an issue.", 'comment <id> "text" (or --file <file>, --stdin, --body-file <file>)', _COMMENT),
    "human list": Help("List open issues that need a human response.", "human list", {}),
    "human respond": Help("Add a response and close the issue.", "human respond <id> --file <file>", {
        "file": _COMMENT["file"],
    }),
    "stats": Help("Show repo issue totals.", "stats", {}),
    "status": Help("Show repo issue totals.", "status", {}),
    "count": Help("Count matching issues, including closed issues by default. A query expression takes precedence over filters.", 'count ["<expr>"] [options]', {
        **_LABEL, **_STATUS_OR_ALL, **_TYPE, **_ASSIGNEE,
    }),
    "memories": Help("List saved memories, optionally matching text.", "memories [<text>...]", {}),
    "remember": Help("Save a repo memory.", 'remember "text" [options]', {"key": ("key", "use this memory key instead of generating one")}),
    "forget": Help("Remove a saved memory.", "forget <key>", {}),
    "create": Help("Create one or more issues.", "create [<title>...] [options]", {
        "file": ("file", "create issues from a beads Markdown file, or - for stdin"),
        **_TEXT,
        "labels": ("labels", "add labels, comma separated or repeated"),
        "parent": ("id", "create this issue under a parent"),
        "silent": ("", "print only the created IDs"),
        "deps": ("type:id", "add dependencies, comma separated or repeated, type defaults to blocks"),
        "ephemeral": ("", "create an ephemeral issue"),
        "stdin": ("", "read the description from stdin"),
        **_META,
        "meta_file": ("file", "read metadata from a JSON object with text values, --meta takes precedence"),
    }),
    "update": Help("Update one or more issues.", "update <id> [<id>...] [options]", {
        **_TEXT,
        "claim": ("", "assign to the actor and set in_progress, refuse if claimed by someone else"),
        "status": ("status", "set the status"),
        "if_assignee": ("name", "update only when the current assignee matches, empty matches unassigned"),
        "if_status": ("status", "update only when the current status matches"),
        "parent": ("id", "set the parent, empty removes it"),
        "add_label": ("labels", "add labels, comma separated or repeated"),
        "remove_label": ("labels", "remove labels, comma separated or repeated"),
        "stdin": ("", "read the description from stdin"),
        **_META,
        "unset_meta": ("key", "remove a metadata key, may be repeated"),
    }),
    "close": Help("Close one or more issues.", "close <id> [<id>...] [options]", {
        "reason": ("text", "why it is closed"),
        "force": ("", "close it even when another person holds it as assignee"),
    }),
    "reopen": Help("Reopen one or more issues.", "reopen <id> [<id>...] [options]", {
        "reason": ("text", "accepted for compatibility, has no effect"),
    }),
    "defer": Help("Defer one or more issues.", "defer <id> [<id>...] [options]", {
        "until": ("date", "wake at this date or ISO timestamp, omit to defer indefinitely"),
        "reason": ("text", "add the reason as a comment prefixed with Deferred:"),
    }),
    "undefer": Help("Remove deferral from one or more issues.", "undefer <id> [<id>...]", {}),
    "delete": Help("Preview or permanently delete issues.", "delete [<id>...] [options]", {
        "force": ("", "perform the deletion and orphan dependents unless cascading"),
        "dry_run": ("", "preview without changing any rows"),
        "cascade": ("", "include all dependent issues, transitively"),
        "from_file": ("file", "read additional IDs from a file, one per line"),
    }),
    "dep add": Help("Add a dependency between issues.", "dep add <issue> <depends-on> [--type <type>]", {
        "type": ("type", "dependency type, default blocks"),
    }),
    "dep remove": Help("Remove a dependency between issues.", "dep remove <issue> <depends-on>", {}),
    "dep tree": Help("Show an issue's dependency tree.", "dep tree <id> [options]", {
        "max_depth": ("n", "show depths 0 through n minus 1, default 50"),
        "direction": ("dir", "down, up or both, default down"),
        "reverse": ("", "show dependents, the same as --direction up"),
        "show_all_paths": ("", "accepted for compatibility, has no effect"),
    }),
    "dep list": Help("List issue dependencies.", "dep list <id> [<id>...] [--direction <dir>] [--type <type>]", {
        "direction": ("dir", "down for dependencies, up for dependents, default down"),
        "type": ("type", "show only this dependency type"),
    }),
    "label list": Help("List an issue's labels.", "label list <id>", {}),
    "label list-all": Help("Count each label across all repo issues.", "label list-all", {}),
    "label add": Help("Add a label to one or more issues.", "label add <id> [<id>...] <label>", {}),
    "label remove": Help("Remove a label from one or more issues.", "label remove <id> [<id>...] <label>", {}),
    "events export": Help("Print all repo events as JSON lines.", "events export", {}),
    "events tail": Help("Print repo events after a sequence number as JSON lines.", "events tail [--since <seq>]", {
        "since": ("seq", "show events after this event sequence number, default 0 for all events"),
    }),
    "export": Help("Export repo issues as beads JSON lines.", "export [options]", {
        "all": ("", "include ephemeral issues and memories"),
        "output": ("file", "write to this file instead of stdout"),
    }),
    "import": Help("Import beads JSON lines from a file or stdin.", "import [<file>]", {}),
    "dolt push": Help("Do nothing because bd-lite needs no sync.", "dolt push [options]", {
        "force": ("", "accepted for beads compatibility and ignored"),
    }),
    "dolt pull": Help("Do nothing because bd-lite needs no sync.", "dolt pull [options]", {
        "remote": ("name", "accepted for beads compatibility and ignored"),
    }),
    "dolt remote": Help("Do nothing because bd-lite needs no sync.", "dolt remote", {}),
    "hooks run": Help("Do nothing because bd-lite needs no export hook.", "hooks run", {}),
}
