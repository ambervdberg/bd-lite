"""Generate the command support table from the client parser."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scripts.genblock import ROOT, replace_block, write_doc  # noqa: E402
from bd_lite.client.argv import BOOL, COMMANDS, GLOBAL, GROUPS, MULTI, OPTIONAL, VALUE  # noqa: E402
from bd_lite.admin.cli import build_parser  # noqa: E402
from bd_lite.client.commands import LOCAL  # noqa: E402
from bd_lite.client.help_table import HELP  # noqa: E402

DOC = ROOT / "wiki" / "src" / "content" / "docs" / "reference" / "commands.md"
NO_OPS = {"dolt push", "dolt pull", "dolt remote", "hooks run"}
KINDS = {BOOL: "no value", VALUE: "value", MULTI: "value, repeats", OPTIONAL: "optional value with ="}
GLOBAL_HELP = {
    "json": "Print JSON output.",
    "actor": "Use this name as the actor for writes.",
    "cwd": "Run from this folder.",
    "quiet": "Accepted, no effect.",
    "verbose": "Accepted, no effect.",
    "sandbox": "Accepted, no effect.",
    "no_daemon": "Accepted, no effect.",
    "help": "Show help for the command.",
    "version": "Show the version when no command is given.",
}
BOARD_HELP = {
    ("start", ""): "Serve the board and print its address.",
    ("start", "--open"): "Serve the board, print its address and open it in a browser when a desktop is available.",
    ("stop", ""): "Turn the board off.",
    ("startup", "on"): "Serve the board when your computer starts. Leave the current board state as it is.",
    ("startup", "off"): "Keep the board off when your computer starts. Leave the current board state as it is.",
}


def flags_text(flags: dict, options: dict | None = None) -> str:
    aliases = {}
    for flag, (dest, kind) in flags.items():
        aliases.setdefault((dest, kind), []).append(flag)
    return "<br>".join(
        f"`{', '.join(names)}` ({KINDS[kind]})" + (f" {options[dest][1]}" if options is not None else "")
        for (dest, kind), names in aliases.items()) or "None"


def accepted_command(text: str) -> bool:
    words = []
    for word in text.split():
        if word.startswith(("<", '"')):
            break
        words.append(word)
        if len(words) == 2:
            break
    return " ".join(words) in COMMANDS or (
        len(words) == 2 and words[1] in GROUPS.get(words[0], ()))


def missing_tables() -> dict[str, str]:
    reference = json.loads((ROOT / "scripts" / "beads_1_3_1.json").read_text(encoding="utf-8"))
    flags = ["| Command | Refused flags |", "| --- | --- |"]
    for command, names in reference["flags"].items():
        refused = [f"`{flag}`" for flag in names if flag not in COMMANDS.get(command, {}) and flag not in GLOBAL]
        if refused:
            note = reference["flag_notes"].get(command, "")
            details = ", ".join(refused) + (f". {note}" if note else "")
            flags.append(f"| `{command}` | {details} |")
    replacements = ["| beads command | Use this |", "| --- | --- |"]
    for entry in reference["replacements"]:
        if not accepted_command(entry["beads"]):
            replacements.append(f"| `{entry['beads']}` | {entry['use']} |")
    missing = ["| Area | Missing commands |", "| --- | --- |"]
    for area, entries in reference["missing"].items():
        commands = [f"`{entry['command']}`" + (f" {entry['note']}" if entry.get("note") else "")
                    for entry in entries if not accepted_command(entry["command"])]
        if commands:
            missing.append(f"| {area} | {', '.join(commands)} |")
    return {"flags": "\n".join(flags), "replacements": "\n".join(replacements), "missing": "\n".join(missing)}


def generate() -> str:
    unknown = set(LOCAL) - NO_OPS - {"help", "version"}
    if unknown or NO_OPS - set(LOCAL):
        raise ValueError(f"review local command no-op classification: {sorted(unknown | (NO_OPS - set(LOCAL)))}")
    lines = ["## Command list", "", "Global flags work on each command and are listed once, under the table.", "",
             "| Command | What it does | Flags |", "| --- | --- | --- |"]
    for command, flags in COMMANDS.items():
        if command in NO_OPS:
            continue
        help = HELP.get(command)
        lines.append(f"| `{command}` | {help.summary if help else ''} | {flags_text(flags, help.options if help else None)} |")
    lines += ["", "### create --file", "", "`bd create --file <file>` reads a beads Markdown file. Each `## Title` line starts an issue. A `### Priority`, `### Type`, `### Description`, `### Acceptance`, `### Design`, `### Notes`, `### Labels`, `### Assignee` or `### Deps` section sets that field. Text right under the title and any other section go into the description. Example, one line each: `## Fix the login bug`, `### Priority`, `1`, `### Labels`, `bug, web`.",
              "", "## Global flags", "", "| Flags | What it does |", "| --- | --- |"]
    for dest in dict.fromkeys(dest for dest, kind in GLOBAL.values()):
        flags = {flag: spec for flag, spec in GLOBAL.items() if spec[0] == dest}
        lines.append(f"| {flags_text(flags)} | {GLOBAL_HELP[dest]} |")
    lines += ["", "## Command groups", ""]
    for group, subs in GROUPS.items():
        behavior = "also runs as a command" if group in COMMANDS else "runs only its subcommands"
        lines.append(f"- `{group}` {behavior}: {', '.join(f'`{group} {sub}`' for sub in subs)}.")
    lines += ["", "## Commands that do nothing", "", "If you come from beads: `bd dolt push`, `bd dolt pull`, `bd dolt remote` and `bd hooks run` do nothing, so old scripts and git hooks keep working. The dolt commands print `bd-lite: no sync needed` and exit 0. The hooks command prints nothing and exits 0. An unknown flag on these commands exits 1. Global flags are accepted, as are `dolt push --force` and `dolt pull --remote <name>`.", "", "## Read-only and unknown commands", "",
              "See [Move all repos](../../guides/switching/#move-all-repos) for how switching changes the native beads read-only setting.", "",
              "An unknown command exits 2. An unknown flag exits 1."]
    admin_commands = next(action for action in build_parser()._actions if isinstance(action, argparse._SubParsersAction))
    board = admin_commands.choices["board"]
    actions = next(action for action in board._actions if isinstance(action, argparse._SubParsersAction))
    lines += ["", "## Board commands", "", "| Command | Behavior |", "| --- | --- |",
              "| `bd-lite board` | Show board state, startup setting and address when on. |"]
    for name, parser in actions.choices.items():
        variants = [""]
        flags = []
        for action in parser._actions:
            if action.dest == "help":
                continue
            if action.option_strings:
                flags.append(action.option_strings[0] + (" <value>" if action.nargs != 0 else ""))
                if action.dest == "open":
                    variants.append(action.option_strings[0])
            elif action.choices:
                variants = list(action.choices)
        for variant in variants:
            command = " ".join(["bd-lite board", name, variant]).rstrip()
            details = BOARD_HELP[name, variant] + (" Flags: " + ", ".join(f"`{flag}`" for flag in flags) if flags else "")
            lines.append(f"| `{command}` | {details} |")
    text = replace_block(DOC.read_text(encoding="utf-8"), "\n".join(lines))
    for name, table in missing_tables().items():
        text = replace_block(text, table, name)
    return text


if __name__ == "__main__":
    write_doc(DOC, generate())
