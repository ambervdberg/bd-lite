"""The report `bd-lite switch tracker` prints before it changes anything.

Per repo: the `bd` calls in its agent files that bd-lite cannot run, the beads counts, and the custom types and
statuses bd-lite does not know. Then the user decides to go on.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..client.argv import COMMANDS, GLOBAL, GROUPS, VALUE
from ..server.writes import ISSUE_TYPES, RETIRED_TYPES, STATUSES
from . import switch_safety

# Where a repo keeps its agent instructions, hooks and scripts.
REPO_FILES = ("AGENTS.md", "CLAUDE.md")
REPO_FOLDERS = (".claude", ".codex", "scripts")
# Copies of the repo and scratch, not the repo's own instructions.
SKIPPED_FOLDERS = {"worktrees", "tmp", "node_modules", ".git", "__pycache__"}
MAX_FILE_SIZE = 1_000_000


def user_hook_files(home: Path) -> list[Path]:
    """The user level files where Claude Code and Codex keep hooks that may call bd."""
    return [home / ".claude" / "settings.json", home / ".claude" / "settings.local.json",
            home / ".codex" / "hooks.json", home / ".codex" / "config.toml"]


def repo_files(root: Path) -> list[Path]:
    """The repo's agent instructions, hooks and scripts that exist, in a fixed order."""
    found = [root / name for name in REPO_FILES if (root / name).is_file()]
    for folder in REPO_FOLDERS:
        if (root / folder).is_dir():
            found.extend(_walk(root / folder))
    return found


def _walk(folder: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(folder.iterdir()):
        if path.is_dir() and path.name not in SKIPPED_FOLDERS:
            files.extend(_walk(path))
        elif path.is_file() and path.stat().st_size <= MAX_FILE_SIZE:
            files.append(path)
    return files


# A bd call starts a line or follows a backtick, quote, bracket, pipe, `;`, `&` or `$`. So `bd ready` in a script
# or in backticks counts, and prose such as "bd is the tracker" in the middle of a sentence does not.
_BD_CALL = re.compile(r"(?:^|[`'\"(|;&$])\s*bd[ \t]+([^\n`'\")|;&]*)", re.MULTILINE)
_COMMAND_WORD = re.compile(r"[a-z][a-z-]*$")


def command_of(words: list[str]) -> str | None:
    """The bd command a call names, as the client's parser reads it, or None when no command word is there."""
    index = 0
    while index < len(words) and words[index].startswith("-"):
        flag = words[index].partition("=")[0]
        takes_value = "=" not in words[index] and GLOBAL.get(flag, ("", ""))[1] == VALUE
        index += 2 if takes_value else 1
    if index >= len(words) or not _COMMAND_WORD.match(words[index]):
        return None
    command = words[index]
    second = words[index + 1] if index + 1 < len(words) else ""
    if command in GROUPS and (second in GROUPS[command] or command not in COMMANDS) and _COMMAND_WORD.match(second):
        return f"{command} {second}"
    return command


def unsupported_calls(files: list[Path], base: Path | None = None) -> dict[str, list[str]]:
    """Each bd command in the files that bd-lite cannot run, with the `file:line` places it shows up."""
    found: dict[str, list[str]] = {}
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        shown = path.relative_to(base) if base is not None and path.is_relative_to(base) else path
        for match in _BD_CALL.finditer(text):
            command = command_of(match.group(1).split())
            if command is not None and command not in COMMANDS:
                line = text.count("\n", 0, match.start(1)) + 1
                found.setdefault(command, []).append(f"{shown.as_posix()}:{line}")
    return found


@dataclass
class RepoReport:
    name: str
    counts: dict
    unsupported: dict[str, list[str]] = field(default_factory=dict)
    unknown_types: list[str] = field(default_factory=list)
    unknown_statuses: list[str] = field(default_factory=list)


def build(name: str, root: Path, issue_lines: list[str], event_lines: list[str], custom_types: list[str],
          custom_statuses: list[str]) -> RepoReport:
    """One repo's report from its beads export, events journal and the custom types and statuses beads has set."""
    types, statuses = set(custom_types), set(custom_statuses)
    for line in issue_lines:
        record = json.loads(line)
        if record.get("_type", "issue") == "issue":
            types.add(record.get("issue_type") or "task")
            statuses.add(record.get("status") or "open")
    return RepoReport(name=name, counts=switch_safety.count_lines(issue_lines, len(event_lines)),
                      unsupported=unsupported_calls(repo_files(root), root),
                      unknown_types=sorted(types - (set(ISSUE_TYPES) | set(RETIRED_TYPES))),
                      unknown_statuses=sorted(statuses - set(STATUSES)))


def render(reports: list[RepoReport], user_calls: dict[str, list[str]]) -> list[str]:
    """The report lines, one block per repo, then the user level hook files."""
    lines: list[str] = []
    for report in reports:
        counts = report.counts
        lines.append(f"{report.name}: {counts['issues']} issues, {counts['labels']} labels, {counts['deps']} deps, "
                     f"{counts['comments']} comments, {counts['events']} events in beads")
        lines.extend(_calls(report.unsupported))
        if report.unknown_types:
            lines.append(f"  types bd-lite does not know: {', '.join(report.unknown_types)}")
        if report.unknown_statuses:
            lines.append(f"  statuses bd-lite does not know: {', '.join(report.unknown_statuses)}")
    if user_calls:
        lines.append("user hook files:")
        lines.extend(_calls(user_calls))
    return lines


def _calls(calls: dict[str, list[str]]) -> list[str]:
    return [f"  bd {command}: bd-lite cannot run it, used in {', '.join(places)}"
            for command, places in sorted(calls.items())]


def has_problems(reports: list[RepoReport], user_calls: dict[str, list[str]]) -> bool:
    """True when the report found something bd-lite cannot carry over or run."""
    return bool(user_calls) or any(report.unsupported or report.unknown_types or report.unknown_statuses
                                   for report in reports)
