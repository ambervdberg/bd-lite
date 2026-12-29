"""bd's argument parser for the commands bd-lite answers.

Like bd: flags may come before or after positionals, `--flag=value` works, and a value flag takes the next
word even when it is empty (`--if-assignee ""`). An unknown flag is an error. An unknown command raises
Unsupported, so the caller can tell the user to flip to beads.
"""

import re
from dataclasses import dataclass, field

from .help_table import HELP

BOOL, VALUE, MULTI = "bool", "value", "multi"
# A flag that works alone and also takes `--flag=value`. Alone it stores OPTIONAL_DEFAULT.
OPTIONAL = "optional"
OPTIONAL_DEFAULT = "default"

GLOBAL = {
    "--json": ("json", BOOL), "--actor": ("actor", VALUE), "-C": ("cwd", VALUE), "--quiet": ("quiet", BOOL),
    "-q": ("quiet", BOOL), "--verbose": ("verbose", BOOL), "-v": ("verbose", BOOL), "--sandbox": ("sandbox", BOOL),
    "--no-daemon": ("no_daemon", BOOL), "--help": ("help", BOOL), "-h": ("help", BOOL), "--version": ("version", BOOL),
}
_LIMIT = {"-n": ("limit", VALUE), "--limit": ("limit", VALUE)}
_LABEL = {"--label": ("label", MULTI), "--labels": ("label", MULTI), "-l": ("label", MULTI)}
_FILE = {"--file": ("file", VALUE), "-f": ("file", VALUE)}
_TEXT_FIELDS = {"--title": ("title", VALUE), "--description": ("description", VALUE), "-d": ("description", VALUE),
                "--acceptance": ("acceptance", VALUE), "--design": ("design", VALUE), "--notes": ("notes", VALUE),
                "--body-file": ("body_file", VALUE), "--design-file": ("design_file", VALUE),
                "--priority": ("priority", VALUE), "-p": ("priority", VALUE),
                "--type": ("type", VALUE), "-t": ("type", VALUE), "--assignee": ("assignee", VALUE),
                "-a": ("assignee", VALUE), "--external-ref": ("external_ref", VALUE)}

COMMANDS: dict[str, dict[str, tuple[str, str]]] = {
    "help": {},
    "init": {"--prefix": ("prefix", VALUE), "-p": ("prefix", VALUE), "--non-interactive": ("non_interactive", BOOL)},
    "version": {},
    "prime": {"--no-memories": ("no_memories", BOOL), "--hook-json": ("hook_json", OPTIONAL)},
    "ready": {**_LIMIT, **_LABEL, "--exclude-label": ("exclude_label", MULTI)},
    "blocked": {"--parent": ("parent", VALUE), "--label": ("label", MULTI), "-l": ("label", MULTI),
                "--label-any": ("label_any", MULTI), "--exclude-label": ("exclude_label", MULTI)},
    "list": {**_LIMIT, **_LABEL, "--status": ("status", MULTI), "-s": ("status", MULTI),
             "--exclude-label": ("exclude_label", MULTI), "--type": ("type", VALUE), "-t": ("type", VALUE),
             "--include-ephemeral": ("include_ephemeral", BOOL), "--ephemeral": ("ephemeral", BOOL), "--all": ("all", BOOL),
             "--created-after": ("created_after", VALUE), "--closed-after": ("closed_after", VALUE),
             "--title-contains": ("title_contains", VALUE), "--assignee": ("assignee", VALUE), "-a": ("assignee", VALUE),
             "--parent": ("parent", VALUE), "--label-any": ("label_any", MULTI),
             "--external-contains": ("external_contains", VALUE), "--brief": ("brief", BOOL),
             "--meta": ("meta", MULTI)},
    "show": {"--include-dependents": ("include_dependents", BOOL), "--brief-deps": ("brief_deps", BOOL),
             "--include-comments": ("include_comments", BOOL)},
    "attach": {},
    "attachment list": {},
    "attachment get": {"--out": ("out", VALUE), "--force": ("force", BOOL)},
    "attachment remove": {},
    # Search spans closed issues already, so --all is accepted for parity with bd list and has no effect.
    "search": {**_LIMIT, "--status": ("status", MULTI), "-s": ("status", MULTI), "--all": ("all", BOOL), "-a": ("all", BOOL)},
    "query": {**_LIMIT, "--all": ("all", BOOL), "-a": ("all", BOOL)},
    "stale": {**_LIMIT, "--days": ("days", VALUE), "-d": ("days", VALUE), "--status": ("status", MULTI),
              "-s": ("status", MULTI)},
    "history": {},
    "children": {},
    "comments": {},
    "comments add": {**_FILE, "--stdin": ("stdin", BOOL), "--body-file": ("body_file", VALUE)},
    "comment": {**_FILE, "--stdin": ("stdin", BOOL), "--body-file": ("body_file", VALUE)},
    "human list": {},
    "human respond": {**_FILE},
    "stats": {},
    "status": {},
    "count": {**_LABEL, "--status": ("status", MULTI), "-s": ("status", MULTI), "--type": ("type", VALUE),
              "-t": ("type", VALUE), "--assignee": ("assignee", VALUE), "-a": ("assignee", VALUE)},
    "memories": {},
    "remember": {"--key": ("key", VALUE)},
    "forget": {},
    "create": {**_FILE, **_TEXT_FIELDS, "--label": ("labels", MULTI), "--labels": ("labels", MULTI), "-l": ("labels", MULTI),
               "--parent": ("parent", VALUE), "--silent": ("silent", BOOL), "--deps": ("deps", MULTI),
               "--ephemeral": ("ephemeral", BOOL), "--stdin": ("stdin", BOOL), "--meta": ("meta", MULTI),
               "--meta-file": ("meta_file", VALUE)},
    "update": {**_TEXT_FIELDS, "--claim": ("claim", BOOL), "--status": ("status", VALUE), "-s": ("status", VALUE),
               "--if-assignee": ("if_assignee", VALUE), "--if-status": ("if_status", VALUE), "--parent": ("parent", VALUE),
               "--add-label": ("add_label", MULTI), "--remove-label": ("remove_label", MULTI),
               "--stdin": ("stdin", BOOL), "--meta": ("meta", MULTI), "--unset-meta": ("unset_meta", MULTI)},
    "close": {"--reason": ("reason", VALUE), "-r": ("reason", VALUE), "--force": ("force", BOOL)},
    "reopen": {"--reason": ("reason", VALUE), "-r": ("reason", VALUE)},
    "defer": {"--until": ("until", VALUE), "--reason": ("reason", VALUE), "-r": ("reason", VALUE)},
    "undefer": {},
    "delete": {"-f": ("force", BOOL), "--force": ("force", BOOL), "--dry-run": ("dry_run", BOOL),
               "--cascade": ("cascade", BOOL), "--from-file": ("from_file", VALUE)},
    "dep add": {"--type": ("type", VALUE), "-t": ("type", VALUE)},
    "dep remove": {},
    "dep tree": {"-d": ("max_depth", VALUE), "--max-depth": ("max_depth", VALUE),
                 "--direction": ("direction", VALUE), "--reverse": ("reverse", BOOL),
                 "--show-all-paths": ("show_all_paths", BOOL)},
    "dep list": {"--direction": ("direction", VALUE), "--type": ("type", VALUE), "-t": ("type", VALUE)},
    "label list": {},
    "label list-all": {},
    "label add": {},
    "label remove": {},
    "events export": {},
    "events tail": {"--since": ("since", VALUE)},
    "export": {"--all": ("all", BOOL), "--output": ("output", VALUE), "-o": ("output", VALUE)},
    "import": {},
    "dolt push": {"--force": ("force", BOOL)},
    "dolt pull": {"--remote": ("remote", VALUE)},
    "dolt remote": {},
    "hooks run": {},
}
GROUPS = {"attachment": ("list", "get", "remove"), "comments": ("add",), "human": ("list", "respond"), "dep": ("add", "remove", "list", "tree"), "label": ("add", "remove", "list", "list-all"),
          "events": ("export", "tail"), "dolt": ("push", "pull", "remote"),
          "hooks": ("run",)}
# The usage line of each GROUPS subcommand. The commands raise it on missing args and `bd <group> --help` lists it.
GROUP_USAGE = {f"{group} {sub}": HELP[f"{group} {sub}"].usage for group, subs in GROUPS.items() for sub in subs}


def group_usage(group: str) -> str:
    lines = [f"  bd {GROUP_USAGE[f'{group} {sub}']}" for sub in GROUPS[group]]
    return f"bd {group} runs these subcommands:\n" + "\n".join(lines) + "\n"


@dataclass
class Call:
    command: str
    args: list[str] = field(default_factory=list)
    flags: dict[str, object] = field(default_factory=dict)
    json: bool = False
    actor: str = ""
    cwd: str = ""


class ArgvError(Exception):
    code = 1


class UnknownFlag(ArgvError):
    def __init__(self, token: str, *, suggestion: str = ""):
        message = f"unknown flag: {token}"
        if suggestion:
            message += f". Did you mean {suggestion}?"
        super().__init__(message)
        self.command = ""
        name = token.partition("=")[0]
        if re.fullmatch(r"--[A-Za-z0-9][A-Za-z0-9_-]*", name):
            self.flag = name
        elif re.match(r"-[A-Za-z0-9]", token):
            self.flag = token[:2]
        else:
            self.flag = ""


class InputConflict(ArgvError):
    code = 2


class Unsupported(Exception):
    def __init__(self, command: str):
        super().__init__(command)
        self.command = command


class GroupUsage(Exception):
    """A group call with no known subcommand. `help` is true for `--help`. `unknown` is the word that matched none."""

    def __init__(self, group: str, unknown: str, help: bool):
        super().__init__(group)
        self.group, self.unknown, self.help = group, unknown, help


def _is_flag(token: str) -> bool:
    return token.startswith("-") and token != "-"


def _take(tokens: list[str], i: int, table: dict, flags: dict) -> int:
    name = token = tokens[i]
    inline = None
    spec = table.get(name)
    if spec is None:
        head, equals, tail = token.partition("=")
        if token.startswith("--"):
            name, inline = head, tail if equals else None
            spec = table.get(name)
        else:
            long_name = "-" + head
            if long_name in table:
                raise UnknownFlag(token, suggestion=long_name)
            short = token[:2]
            short_spec = table.get(short)
            if short_spec is not None and short_spec[1] in (VALUE, MULTI):
                name, spec, inline = short, short_spec, token[2:].removeprefix("=")
    if spec is None:
        raise UnknownFlag(name)
    key, kind = spec
    if kind == BOOL:
        flags[key] = inline is None or inline.lower() not in ("false", "0")
        return i + 1
    if kind == OPTIONAL:
        flags[key] = inline if inline is not None else OPTIONAL_DEFAULT
        return i + 1
    if inline is not None:
        value, after = inline, i + 1
    elif i + 1 < len(tokens):
        value, after = tokens[i + 1], i + 2
    else:
        raise ArgvError(f"flag needs an argument: {name}")
    if kind == MULTI:
        flags.setdefault(key, []).append(value)
    else:
        flags[key] = value
    return after


def _finish(command: str, args: list[str], flags: dict) -> Call:
    return Call(command=command, args=args, json=bool(flags.pop("json", False)), actor=str(flags.pop("actor", "")),
                cwd=str(flags.pop("cwd", "")), flags=flags)


def parse(tokens: list[str]) -> Call:
    flags: dict[str, object] = {}
    i = 0
    while i < len(tokens) and _is_flag(tokens[i]):
        i = _take(tokens, i, GLOBAL, flags)
    if i == len(tokens):
        return _finish("version" if flags.pop("version", False) else "help", [], flags)
    command = tokens[i]
    i += 1
    if command in GROUPS:
        second = tokens[i] if i < len(tokens) and not _is_flag(tokens[i]) else ""
        if second in GROUPS[command]:
            command, i = f"{command} {second}", i + 1
        elif command not in COMMANDS:
            raise GroupUsage(command, second, help=any(t in ("--help", "-h") for t in tokens[i:]))
    if command not in COMMANDS:
        raise Unsupported(command)
    table = {**GLOBAL, **COMMANDS[command]}
    args: list[str] = []
    only_positionals = False
    while i < len(tokens):
        token = tokens[i]
        if token == "--" and not only_positionals:
            only_positionals, i = True, i + 1
        elif only_positionals or not _is_flag(token):
            args.append(token)
            i += 1
        else:
            try:
                i = _take(tokens, i, table, flags)
            except UnknownFlag as error:
                error.command = command
                raise
    return _finish(command, args, flags)
