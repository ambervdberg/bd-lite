"""User-level SessionStart hooks that run `bd prime` for Codex, Cursor and GitHub Copilot.

Our entry is found by its exact command, so other entries in the same file stay as they are and a rerun adds no
copy. Each tool reads its own JSON form of the prime text, which `bd prime --hook-json=<style>` prints.
"""

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HookTool:
    name: str
    folder: Path  # the tool's user folder. Its presence means the tool is on this machine.
    file: Path
    event: str
    entry: dict  # our entry in hooks[event]. Its command is the marker.
    file_keys: dict  # keys a new file starts with, such as the schema version
    cli: str  # the tool's command, a second sign it is installed

    @property
    def command(self) -> str:
        return command_of(self.entry)


def command_of(entry: dict) -> str:
    """The command of a flat entry, or of the first hook in a nested Claude-style entry."""
    if "command" in entry:
        return str(entry["command"])
    nested = entry.get("hooks") or [{}]
    return str(nested[0].get("command", "")) if isinstance(nested[0], dict) else ""


def _codex_home() -> Path:
    return Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else Path.home() / ".codex"


def _copilot_home() -> Path:
    return Path(os.environ["COPILOT_HOME"]) if os.environ.get("COPILOT_HOME") else Path.home() / ".copilot"


def tools() -> list[HookTool]:
    """The tools with a user-level hook file, in the order setup offers them."""
    codex, copilot, cursor = _codex_home(), _copilot_home(), Path.home() / ".cursor"
    return [
        # Codex project hooks need trust through /hooks first, so the user level is the default.
        HookTool("Codex", codex, codex / "hooks.json", "SessionStart",
                 {"hooks": [{"type": "command", "command": "bd prime --hook-json", "statusMessage": "Loading bd context"}]},
                 {}, "codex"),
        HookTool("Cursor", cursor, cursor / "hooks.json", "sessionStart",
                 {"command": "bd prime --hook-json=cursor"}, {"version": 1}, "cursor-agent"),
        # Copilot reads only the repo's .claude/settings.json, not ~/.claude or Claude plugins, so this file and the
        # Claude Code plugin never prime one session twice.
        HookTool("GitHub Copilot", copilot, copilot / "hooks" / "bd-lite.json", "sessionStart",
                 {"type": "command", "command": "bd prime --hook-json=copilot", "timeoutSec": 30}, {"version": 1},
                 "copilot"),
    ]


def found(tool: HookTool) -> bool:
    return tool.folder.is_dir() or shutil.which(tool.cli) is not None


def _read(path: Path) -> dict:
    """The hook file as a dict. An empty or missing file is an empty dict. Raises ValueError on broken JSON."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except UnicodeError as error:
        raise ValueError(f"{path}: {error}") from error
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    return data


def _has_entry(data: dict, tool: HookTool) -> bool:
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict) or not isinstance(hooks.get(tool.event, []), list):
        raise ValueError(f"{tool.file} has invalid hooks")
    return any(isinstance(entry, dict) and command_of(entry) == tool.command
               for entry in hooks.get(tool.event, []))


def has_entry(tool: HookTool) -> bool:
    """Whether the hook file has our command. Read and format errors reach the caller."""
    return _has_entry(_read(tool.file), tool)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def install(tool: HookTool) -> list[str]:
    """Add our entry to the tool's hook file, keeping the rest. Returns the lines to print."""
    data = _read(tool.file)
    for key, value in tool.file_keys.items():
        data.setdefault(key, value)
    if _has_entry(data, tool):
        return [f"{tool.name}: hook already in {tool.file}"] + (
            _turn_on_codex_hooks(tool.folder / "config.toml") if tool.name == "Codex" else [])
    entries = data.setdefault("hooks", {}).setdefault(tool.event, [])
    entries.append(tool.entry)
    _write(tool.file, data)
    lines = [f"{tool.name}: added the bd prime hook to {tool.file}"]
    if tool.name == "Codex":
        lines += _turn_on_codex_hooks(tool.folder / "config.toml")
    return lines


def remove(tool: HookTool) -> list[str]:
    """Take our entry out of the tool's hook file. A file left with nothing else in it goes."""
    data = _read(tool.file)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict) or not isinstance(hooks.get(tool.event), list):
        return []
    kept = [entry for entry in hooks[tool.event] if not (isinstance(entry, dict) and command_of(entry) == tool.command)]
    if len(kept) == len(hooks[tool.event]):
        return []
    if kept:
        hooks[tool.event] = kept
    else:
        del hooks[tool.event]
    if not hooks and set(data) <= {"hooks", *tool.file_keys}:
        tool.file.unlink()
        return [f"{tool.name}: removed {tool.file}"]
    _write(tool.file, data)
    return [f"{tool.name}: removed the bd prime hook from {tool.file}"]


def _turn_on_codex_hooks(config: Path) -> list[str]:
    """Codex runs hooks.json only with `hooks = true` under [features]. A user's own false stays as it is.

    Uninstall leaves the flag on, since other hooks may need it.
    """
    text, enabled = read_codex_hooks(config)
    if enabled is True:
        return []
    if enabled is False:
        return [f"warning: Codex: hooks are turned off in {config}. Set hooks = true under [features] to run the hook."]
    lines = text.splitlines()
    if "[features]" in (line.strip() for line in lines):
        at = [line.strip() for line in lines].index("[features]")
        lines.insert(at + 1, "hooks = true")
    else:
        lines += ([""] if lines else []) + ["[features]", "hooks = true"]
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return [f"Codex: turned on hooks in {config}"]


def read_codex_hooks(config: Path) -> tuple[str, bool | None]:
    """The config text and hooks flag. None means the flag is absent."""
    try:
        text = config.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
        elif section == "[features]" and stripped.partition("=")[0].strip() == "hooks":
            return text, stripped.partition("=")[2].strip() == "true"
    return text, None
