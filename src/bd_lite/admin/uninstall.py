"""`bd-lite uninstall`: undo what `bd-lite setup` did on this machine and keep the data.

It stops the server and a running backup. It removes the autostart and the backup job, the PATH entry, the command
links, and the agent hooks and AGENTS.md sections setup added. The issues stay on the server, so it refuses
while a repo is in tracker mode: bd would lose its issues on this machine. `--force` skips that check.
"""

import subprocess
import sys
from pathlib import Path

from .. import services
from ..client import console, modes, settings
from ..client.api import Api, ApiError, Unreachable
from . import claude_plugin, locked_commands, setup_agents, setup_config, setup_find, setup_path, switch_safety

# The port the wiki uses for the tailscale mapping.
TAILNET_PORT = 2443


class Refused(Exception):
    """Uninstall would leave tracker-mode repos without a bd. The message says what to do first."""


def add_parser(subparsers) -> None:
    """Register the uninstall subcommand."""
    parser = subparsers.add_parser("uninstall", help="remove the autostart, backup job, PATH entry, command links "
                                                     "and agent hooks, keeping the data")
    parser.add_argument("-f", "--force", action="store_true", help="uninstall even while repos are in tracker mode")


def tracker_repos(api: Api) -> list[str]:
    """The repos the server keeps in tracker mode. Raises Unreachable or ApiError."""
    data = modes.fetch(api)
    return sorted(name for name, mode in data["repos"].items() if mode == "tracker")


def check_no_tracker_repos(config: settings.Config) -> None:
    """Raise Refused while the server holds a repo in tracker mode, or when it cannot say."""
    try:
        repos = tracker_repos(Api(config.server_url, config.token))
    except (Unreachable, ApiError) as error:
        detail = error.error if isinstance(error, ApiError) else error
        raise Refused(f"cannot read the repo modes from {config.server_url} ({detail}).\n"
                      "Start the server with bd-lite start, or pass --force to uninstall anyway.") from error
    if not repos:
        return
    if setup_find.find_beads_bd(config.real_bd):
        way = "Move them back to beads first: bd-lite switch beads --all"
    else:
        way = "Keep a JSONL copy first, in each repo: bd export --all -o issues.jsonl"
    raise Refused(f"these repos are in tracker mode: {', '.join(repos)}.\n{way}\n"
                  "Or pass --force to uninstall anyway. The issues stay on the server either way.")


def _remove_path(platform: str, registry) -> list[str]:
    if platform == "win32":
        return ["user PATH changed"] if setup_path.remove_from_user_path(registry) else []
    return [f"changed {path}" for path in setup_path.remove_from_profiles(platform)]


def run(args, *, platform: str = sys.platform, registry=None, runner=subprocess.run, cwd: Path | None = None) -> int:
    """Run uninstall and return its exit code."""
    if platform not in services.PLATFORMS:
        console.err(f"bd-lite uninstall: {platform} is not supported\n")
        return 1
    config = settings.load_config()
    if not args.force:
        try:
            check_no_tracker_repos(config)
        except Refused as error:
            console.err(f"bd-lite uninstall: {error}\n")
            return 1
    if platform == "win32":
        registry = registry or setup_path.WindowsRegistry()
    lines = []
    try:
        here = setup_config.runs_server_here(setup_config.read_config())
        if here:
            lines += services.remove(platform=platform, runner=runner)
        lines += _remove_path(platform, registry)
        held = setup_path.unlink_commands(platform)
        lines += setup_agents.remove_all(runner, cwd or Path.cwd())
        setup_config.mark_setup_unfinished(True)
    except (OSError, ValueError, setup_config.SetupError, services.ServiceError, setup_path.PathError,
            claude_plugin.PluginError) as error:
        console.err(f"bd-lite uninstall: {error}\nFix that, then run bd-lite uninstall again.\n")
        return 1
    if platform == "win32":
        try:
            locked_commands.start_late_delete()
        except OSError:
            held += [path for path in locked_commands.late_paths() if path not in held]
    if not any(path == settings.bin_dir() or settings.bin_dir() in path.parents for path in held):
        lines.append(f"removed the commands from {settings.bin_dir()}")
    if here:
        sudo = "sudo " if platform == "linux" else ""
        lines.append(f"If you mapped the tailnet, remove it: {sudo}tailscale serve --https={TAILNET_PORT} off")
    kept = f"{settings.config_home()} and the server data in {switch_safety.server_home()}"
    lines += [f"Still in use: {path}. Close the program that uses it, then delete it." for path in held]
    lines += [f"Kept the config in {kept if here else settings.config_home()}.",
              "Last step: uv tool uninstall bd-lite"]
    console.out("".join(f"{line}\n" for line in lines))
    return 1 if held else 0
