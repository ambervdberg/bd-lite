"""The agent onboarding part of `bd-lite setup` and `bd-lite uninstall`: wire each tool found to run `bd prime`.

`bd prime` is the one source of agent instructions. Setup connects the tools and uninstall also removes old AGENTS.md sections.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import agents_md
from ..client import repo, settings
from . import agent_hooks, claude_plugin, setup_find


@dataclass(frozen=True)
class Tool:
    name: str
    connected: bool
    connect: Callable[[], list[str]]
    disconnect: Callable[[], list[str]]
    detail: str


def tools(runner) -> list[Tool]:
    found = []
    if claude_plugin.found():
        found.append(Tool("Claude Code", claude_plugin.PLUGIN_ID in claude_plugin.enabled_plugins(),
                          lambda: claude_plugin.install(runner), lambda: claude_plugin.remove(runner),
                          f"Claude Code plugin {claude_plugin.PLUGIN_ID} in {claude_plugin.marketplace_dir()}"))
    for tool in agent_hooks.tools():
        if agent_hooks.found(tool):
            found.append(Tool(tool.name, agent_hooks.has_entry(tool),
                              lambda tool=tool: agent_hooks.install(tool),
                              lambda tool=tool: agent_hooks.remove(tool),
                              f"{tool.name} SessionStart hook in {tool.file}"))
    return found


def _repos_with_a_section(cwd: Path) -> list[Path]:
    """The repos under the saved roots, plus the one of the current folder."""
    roots = [Path(part).expanduser() for part in settings.load_config().roots]
    repos = [found.path for found in setup_find.list_repos(roots)]
    here = repo.find_root(cwd)
    return repos + ([here] if here is not None and here not in repos else [])


def remove_all(runner, cwd: Path) -> list[str]:
    """Take out the plugin, our hook entries and our AGENTS.md sections. Other entries stay as they are."""
    lines = claude_plugin.remove(runner)
    for tool in agent_hooks.tools():
        lines += agent_hooks.remove(tool)
    for folder in _repos_with_a_section(cwd):
        lines += agents_md.remove(folder)
    return lines
