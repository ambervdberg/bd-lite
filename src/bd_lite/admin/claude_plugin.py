"""The bd-lite Claude Code plugin: SessionStart and PreCompact hooks that run `bd prime`.

Setup copies the plugin from the package into the config home, so it outlives a `uv tool upgrade`, and installs it
with the `claude` CLI. The beads plugin runs `bd prime` too, so setup asks before it turns that one off.
PreCompact stays because Claude Code uses its stdout as instructions for the compaction summary (https://code.claude.com/docs/en/hooks).
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

from .. import proc
from ..client import repo, settings

PLUGIN_ID = "bd-lite@bd-lite"
MARKETPLACE = "bd-lite"
PACKAGED = Path(__file__).parents[1] / "agent_plugin"


class PluginError(Exception):
    """A `claude plugin` call failed. The message holds its output."""


def claude_home() -> Path:
    return Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home() / ".claude"


def marketplace_dir() -> Path:
    return settings.config_home() / "claude-plugin"


def claude_cli() -> str | None:
    """The claude command. which() also finds claude.cmd on Windows, which a bare name in a list would miss."""
    return shutil.which("claude")


def found() -> bool:
    return claude_home().is_dir() or claude_cli() is not None


def _plugin_switches(path: Path | None = None) -> dict:
    """enabledPlugins from the given file or user settings: plugin id to on or off. An unreadable file counts as none."""
    try:
        data = json.loads((path or claude_home() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    plugins = data.get("enabledPlugins") if isinstance(data, dict) else None
    return plugins if isinstance(plugins, dict) else {}


def enabled_plugins() -> list[str]:
    return sorted(key for key, on in _plugin_switches().items() if on is True)


def installed() -> bool:
    """Whether our plugin is installed, on or off."""
    return PLUGIN_ID in _plugin_switches()


def beads_plugins(cwd: Path | None = None) -> list[tuple[str, str]]:
    """Enabled beads ids and scopes, unless a higher scope turns the id off."""
    files = [("user", claude_home() / "settings.json")]
    root = repo.find_root(cwd or Path.cwd())
    if root is not None:
        files += [("project", root / ".claude" / "settings.json"),
                  ("local", root / ".claude" / "settings.local.json")]
    switches = [(scope, _plugin_switches(path)) for scope, path in files]
    effective = {}
    for _, plugins in switches:
        effective.update(plugins)
    return [(plugin, scope) for scope, plugins in switches for plugin in sorted(plugins)
            if plugin.split("@")[0] == "beads" and plugins[plugin] is True and effective[plugin] is True]


def _claude(runner, *args: str, cwd: Path | None = None) -> None:
    cli = claude_cli()
    if cli is None:
        raise PluginError("the claude command is not on PATH")
    done = runner([cli, "plugin", *args], capture_output=True, text=True, timeout=120,
                  creationflags=proc.NO_WINDOW, cwd=cwd)
    if done.returncode != 0:
        raise PluginError(f"claude plugin {' '.join(args)} failed: {(done.stderr or done.stdout or '').strip()}")


def install(runner=subprocess.run) -> list[str]:
    """Copy the plugin to the config home and install it. A rerun refreshes the copy and installs nothing twice."""
    target = marketplace_dir()
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(PACKAGED, target, ignore=shutil.ignore_patterns("__pycache__"))
    if installed():
        if PLUGIN_ID not in enabled_plugins():
            _claude(runner, "enable", PLUGIN_ID, "--scope", "user")
        return [f"Claude Code: plugin {PLUGIN_ID} already installed, refreshed {target}"]
    _claude(runner, "install", MARKETPLACE, "--marketplace", str(target), "--scope", "user")
    return [f"Claude Code: installed plugin {PLUGIN_ID} from {target}"]


def disable(plugin: str, runner=subprocess.run, *, scope: str = "user", cwd: Path | None = None) -> list[str]:
    _claude(runner, "disable", plugin, "--scope", scope, cwd=cwd)
    return [f"Claude Code: turned off {plugin} at {scope} scope. "
            f"Turn it on again with: claude plugin enable {plugin} --scope {scope}"]


def remove(runner=subprocess.run) -> list[str]:
    """Uninstall our plugin and its marketplace, and delete the copy. Other plugins stay as they are."""
    lines = []
    if installed():
        _claude(runner, "uninstall", PLUGIN_ID, "--scope", "user")
        _claude(runner, "marketplace", "remove", MARKETPLACE)
        lines.append(f"Claude Code: uninstalled plugin {PLUGIN_ID}")
    if marketplace_dir().exists():
        shutil.rmtree(marketplace_dir())
        lines.append(f"Claude Code: removed {marketplace_dir()}")
    return lines
