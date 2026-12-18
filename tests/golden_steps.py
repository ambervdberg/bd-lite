"""The fixed script of bd commands that bd-lite must answer like bd 1.3.1.

scripts/record_golden.py runs it against the real bd and tests/test_golden.py against bd-lite.
Ids differ per run, so a step that makes a bead captures its id under a name and later steps say {name}.
`check` says how test_golden compares the step, see test_golden.CHECKS.
"""

import re
from dataclasses import dataclass

PREFIX = "gx"
EMAIL = "g@example.com"
ACTOR = ("--actor", "Claude")


@dataclass(frozen=True)
class Step:
    name: str
    args: tuple[str, ...]
    capture: str = ""
    check: str = "text"
    stdin: str = ""


FILES = {
    "in/body1.md": "## First task\n### Priority\n1\n### Type\nfeature\n### Description\nLine one of the description.\n\n- a list item\n### Acceptance Criteria\n- it works\n",
    "in/human_body.md": "Plain body\n\n## Options\n1. Yes\n2. No\n",
    "in/sig.md": "Signal body\n",
    "in/c.md": "Comment from file\nsecond line\n",
    "in/resp.md": "Response text\n",
    "in/wisp.jsonl": '{"_type":"issue","id":"gx-wisp-imp","title":"Imported wisp","status":"open","priority":2,"issue_type":"task","ephemeral":true,"created_at":"2026-01-01T00:00:00Z","updated_at":"2026-01-01T00:00:00Z"}\n',
}

STEPS = [
    Step("create_silent", ("create", "--title", "Second task", "--description", "desc two", "--type", "bug", "--priority", "2", "--labels", "area:ui,team", "--silent", *ACTOR), capture="second"),
    Step("create_json", ("create", "--title", "Human question", "--body-file", "in/human_body.md", "--labels", "human", "--type", "task", "--priority", "1", "--json", *ACTOR), capture="human", check="json"),
    Step("create_f", ("create", "-f", "in/body1.md", "--json", *ACTOR), capture="first", check="json"),
    Step("create_signal", ("create", "--ephemeral", "--type", "signal", "--title", "A signal", "--body-file", "in/sig.md", "--labels", "source:x,role:y", "--deps", "discovered-from:{human}", "--json", *ACTOR), capture="signal", check="json"),
    Step("create_parent", ("create", "--title", "Child", "--parent", "{second}", "--silent", *ACTOR), capture="child"),
    Step("dep_add", ("dep", "add", "{second}", "{first}", *ACTOR)),
    Step("dep_cycle", ("dep", "add", "{first}", "{second}", *ACTOR), check="error"),
    Step("dep_list", ("dep", "list", "{second}", "--json"), check="json"),
    Step("dep_list_text", ("dep", "list", "{second}")),
    Step("dep_list_up", ("dep", "list", "{first}", "--direction=up", "-t", "blocks", "--json"), check="json"),
    Step("dep_list_multi", ("dep", "list", "{second}", "{first}", "-t", "blocks", "--json"), check="json"),
    Step("comment", ("comment", "{first}", "short comment", *ACTOR)),
    Step("comments_add", ("comments", "add", "{first}", "-f", "in/c.md", *ACTOR)),
    Step("claim", ("update", "{first}", "--claim", *ACTOR)),
    Step("claim2", ("update", "{first}", "--claim", "--actor", "Other")),
    Step("if_assignee", ("update", "{second}", "--if-assignee", "", "--assignee", "Lock", *ACTOR)),
    Step("if_assignee_miss", ("update", "{second}", "--if-assignee", "", "--assignee", "Lock2", *ACTOR)),
    Step("label_upd", ("update", "{second}", "--add-label", "x1", "--remove-label", "team", "--priority", "3", *ACTOR)),
    Step("defer", ("defer", "{child}", *ACTOR)),
    Step("ready", ("ready", "--json", "-n", "0"), check="json"),
    Step("ready_excl", ("ready", "--exclude-label", "human,triage,po", "-n", "0", "--json"), check="json"),
    Step("ready_text", ("ready",)),
    Step("list", ("list", "--status", "open,in_progress", "-n", "0", "--json"), check="json"),
    Step("list_text", ("list",)),
    Step("list_all", ("list", "--all", "--json", "-n", "0"), check="json"),
    Step("list_eph", ("list", "--include-ephemeral", "--type", "signal", "--status", "open", "--json"), check="json"),
    Step("show", ("show", "{first}", "--json"), check="json"),
    Step("show_text", ("show", "{first}"), check="head:2"),
    Step("show_multi", ("show", "{first}", "{second}", "--include-dependents", "--brief-deps", "--json"), check="json"),
    Step("comments_json", ("comments", "{first}", "--json"), check="json"),
    Step("comments_text", ("comments", "{first}"), check="head:3"),
    Step("human_list", ("human", "list", "--json"), check="json"),
    Step("human_respond", ("human", "respond", "{human}", "--file", "in/resp.md", *ACTOR)),
    Step("human_list2", ("human", "list", "--json"), check="json"),
    Step("close", ("close", "{second}", "--reason", "Done here", *ACTOR)),
    Step("close_text", ("close", "{first}", *ACTOR)),
    Step("reopen", ("reopen", "{first}", *ACTOR)),
    Step("children", ("children", "{second}", "--json"), check="json"),
    Step("children_text", ("children", "{second}")),
    Step("search", ("search", "task", "--json"), check="json"),
    Step("search_text", ("search", "task")),
    Step("stats", ("stats", "--json"), check="keys"),
    Step("create_text", ("create", "--title", "Plain create", "--type", "chore", "--priority", "4", *ACTOR), capture="plain"),
    Step("status_upd", ("update", "{plain}", "--status", "blocked", *ACTOR)),
    Step("if_status_miss", ("update", "{plain}", "--if-status", "open", "--status", "in_progress", *ACTOR)),
    Step("label_add", ("label", "add", "{plain}", "lbl-a", *ACTOR)),
    Step("label_remove", ("label", "remove", "{plain}", "lbl-a", *ACTOR)),
    Step("dep_add_t", ("dep", "add", "{plain}", "{second}", "-t", "discovered-from", *ACTOR)),
    Step("dep_remove", ("dep", "remove", "{plain}", "{second}", *ACTOR)),
    Step("defer_until", ("defer", "{plain}", "--until", "2099-01-01", *ACTOR)),
    Step("close_multi", ("close", "{plain}", "{child}", "--reason", "Bulk", "--force", *ACTOR)),
    Step("stats_text", ("stats",)),
    Step("show_missing", ("show", "gx-zzz", "--json"), check="json"),
    Step("update_missing", ("update", "gx-zzz", "--status", "open", *ACTOR)),
    Step("close_missing", ("close", "gx-zzz", *ACTOR)),
    Step("list_none", ("list", "--label", "nope", "--json"), check="json"),
    Step("list_none_text", ("list", "--label", "nope")),
    Step("ready_none_text", ("ready", "--label", "nope")),
    Step("human_none", ("human", "list", "--json"), check="json"),
    Step("human_text", ("human", "list")),
    Step("comments_none", ("comments", "{plain}", "--json"), check="json"),
    Step("created_after", ("list", "--created-after", "2000-01-01", "--all", "--json", "-n", "0"), check="ids"),
    Step("ready_default", ("ready", "--json"), check="json"),
    Step("comment_file", ("comment", "{first}", "--file", "in/c.md", *ACTOR)),
    Step("create_ext", ("create", "--title", "Ext ref", "--external-ref", "team:gx-1", "--acceptance", "Works", "--silent", *ACTOR), capture="ext"),
    Step("update_fields", ("update", "{ext}", "--title", "Ext ref two", "--notes", "N", "--design", "D", "--body-file", "in/c.md", "--external-ref", "team:gx-2", *ACTOR)),
    Step("claim_ext", ("update", "{ext}", "--claim", *ACTOR)),
    Step("update_clear", ("update", "{ext}", "--status", "open", "--assignee", "", *ACTOR)),
    Step("show_fields", ("show", "{ext}", "--json"), check="json"),
    Step("create_wait", ("create", "--title", "Stand-in", "--labels", "waits-on", "--silent", *ACTOR), capture="wait"),
    Step("defer_wait", ("defer", "{wait}", *ACTOR)),
    Step("list_waits", ("list", "--status", "deferred", "--label", "waits-on", "-n", "0", "--json"), check="json"),
    Step("create_wake", ("create", "--title", "Wake later", "--priority", "3", "--silent", *ACTOR), capture="wake"),
    Step("defer_past", ("defer", "{wake}", "--until", "2000-01-01", *ACTOR)),
    Step("ready_woken", ("ready", "--json", "-n", "0"), check="json"),
    Step("list_title", ("list", "--title-contains", "task", "-n", "0", "--json"), check="json"),
    Step("list_closed_after", ("list", "--status", "closed", "--closed-after", "2000-01-01", "-n", "0", "--json"), check="ids"),
    Step("list_excl", ("list", "--exclude-label", "human", "-n", "0", "--json"), check="json"),
    Step("list_label_any", ("list", "--label-any", "human,waits-on", "-n", "0", "--json"), check="json"),
    Step("list_ext", ("list", "--all", "--external-contains", "team:", "-n", "0", "--json"), check="json"),
    Step("import_wisp", ("import", "in/wisp.jsonl"), check="exit"),
    Step("list_wisp", ("list", "--include-ephemeral", "--title-contains", "Imported wisp", "--json"), check="json"),
    Step("remember", ("remember", "a fact to keep", *ACTOR)),
    Step("memories", ("memories",)),
    Step("memories_kw", ("memories", "fact")),
    Step("forget", ("forget", "a-fact-to-keep", *ACTOR)),
    Step("memories_none", ("memories",)),
    Step("memories_json", ("memories", "--json"), check="json"),
    Step("remember2", ("remember", "second fact here", "--key", "my-key", *ACTOR)),
    Step("memories_json2", ("memories", "--json"), check="json"),
    Step("bad_flag", ("list", "--bogus"), check="error"),
    Step("bad_type", ("create", "--title", "X", "--type", "weird", *ACTOR), check="error"),
    Step("events_export", ("events", "export", "--json"), check="events"),
    Step("events_tail", ("events", "tail", "--since", "3"), check="events"),
    Step("export", ("export",), check="jsonl"),
    Step("export_all", ("export", "--all"), check="jsonl"),
    # version, prime and dolt only check the exit code: bd-lite prints its own version, its own prime and a no-sync line by design.
    Step("version", ("version",), check="exit"),
    Step("prime", ("prime",), check="exit"),
    Step("dolt_push", ("dolt", "push"), check="exit"),
    Step("dolt_remote", ("dolt", "remote", "list"), check="exit"),
    # Added after the first recording: --brief and --stdin.
    Step("create_brief", ("create", "--title", "Brief probe", "--description", "long text", "--acceptance", "Works", "--design", "D", "--notes", "N", "--labels", "human", "--silent", *ACTOR), capture="brief"),
    Step("list_brief_human", ("list", "--status=open", "--label", "human", "--brief", "-n", "0", "--json"), check="json"),
    Step("claim_brief", ("update", "{brief}", "--claim", *ACTOR)),
    Step("list_brief_progress", ("list", "--status=in_progress", "--brief", "-n", "0", "--json"), check="json"),
    Step("list_brief_text", ("list", "--brief", "--status=in_progress", "--label", "human")),
    Step("create_stdin", ("create", "--title", "From stdin", "--stdin", "--json", *ACTOR), capture="stdin_bead", check="json", stdin="Body from stdin\nline two\n"),
    Step("update_stdin", ("update", "{brief}", "--stdin", *ACTOR), stdin="Updated from stdin\n"),
    Step("comment_stdin", ("comment", "{brief}", "--stdin", *ACTOR), stdin="Comment from stdin\nline two\n"),
    Step("show_stdin", ("show", "{brief}", "--json"), check="json"),
    Step("comments_stdin", ("comments", "{brief}", "--json"), check="json"),
]

_ID = re.compile(rf"\b{PREFIX}-(?:wisp-)?[0-9a-z]+(?:\.\d+)*")


def capture_id(stdout: str) -> str:
    """The first bead id a create printed: the id line, the first JSON "id", or the silent id."""
    found = _ID.search(stdout)
    if not found:
        raise ValueError(f"no id in output: {stdout[:200]!r}")
    return found.group(0)


def fill(args: tuple[str, ...], ids: dict[str, str]) -> list[str]:
    return [arg.format(**ids) if "{" in arg else arg for arg in args]
