"""Render command help using the parser's flag names."""

from .argv import COMMANDS, GROUPS, OPTIONAL, group_usage
from .help_table import HELP


def command_help(name: str) -> str:
    help = HELP[name]
    lines = [help.summary, "", f"Usage: bd {help.usage}"]
    aliases: dict[str, list[str]] = {}
    kinds = {}
    for flag, (dest, kind) in COMMANDS[name].items():
        aliases.setdefault(dest, []).append(flag)
        kinds[dest] = kind
    options = []
    for dest, names in aliases.items():
        placeholder, text = help.options[dest]
        label = ", ".join(sorted(names, key=lambda flag: flag.startswith("--")))
        if placeholder:
            label += f"[=<{placeholder}>]" if kinds[dest] == OPTIONAL else f" <{placeholder}>"
        options.append((label, text))
    if options:
        width = max(len(label) for label, _ in options)
        lines += ["", "Options:"]
        lines += [f"  {label.ljust(width)}  {text}" for label, text in options]
    lines += ["", "bd help lists all commands and the options they share."]
    rendered = "\n".join(lines) + "\n"
    if name == "comments":
        rendered += "\n" + command_help("comments add")
    return rendered


def help_for_words(words: list[str]) -> str | None:
    name = " ".join(words)
    if name in COMMANDS:
        return command_help(name)
    if len(words) == 1 and words[0] in GROUPS:
        return group_usage(words[0])
    return None
