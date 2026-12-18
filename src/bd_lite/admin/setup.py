"""Set up bd-lite after asking all questions before any changes."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .. import services
from ..client import console, repo, settings
from ..client.api import ApiError, Unreachable
from ..server import backup, paths
from . import bd_path, board_link, claude_plugin, setup_agents, setup_config, setup_find, setup_path
from .board_link import START_LINES
from .setup_questions import Asker
from .setup_steps import Step, api, path_step, server_steps

ERRORS = (setup_config.SetupError, setup_path.PathError, services.ServiceError, OSError, ValueError,
          Unreachable, ApiError, claude_plugin.PluginError, subprocess.SubprocessError)


def add_parser(subparsers) -> None:
    parser = subparsers.add_parser("setup", help="set up bd-lite on this machine")
    parser.add_argument("--yes", action="store_true", help="take the defaults with no questions")
    parser.add_argument("--server-url", help="use the server at this URL and run none here. "
                                             "The token comes from BD_LITE_TOKEN with --yes")
    parser.add_argument("--real-bd", help="path to the beads bd (default: the saved one, else the first on PATH)")
    parser.add_argument("--roots", help="folders that hold the repos, PATH style (default: the saved ones)")
    parser.add_argument("--details", action="store_true", help="print each change with its file paths")


def _beads_steps(runner, cwd: Path, switch: bool, claude_on: bool, warnings: list[str]) -> list[Step]:
    steps = []
    root = repo.find_root(cwd)
    for plugin, scope in claude_plugin.beads_plugins(cwd):
        warning = (f"warning: beads plugin {plugin} stays on at {scope} scope. "
                   f"Run: claude plugin disable {plugin} --scope {scope}"
                   + (f" in repo folder {root}" if scope != "user" else ""))
        if switch:
            def disable(plugin=plugin, scope=scope, warning=warning):
                try:
                    return claude_plugin.disable(plugin, runner, scope=scope, cwd=root)
                except (claude_plugin.PluginError, OSError, subprocess.SubprocessError):
                    return [warning]
            steps.append(Step("turn off the beads plugin", f"Turn off {plugin} at {scope} scope" + (f" in {root}" if scope != "user" else ""), disable))
        elif claude_on:
            warnings.append(warning)
    return steps


def plan(args, asker: Asker, *, platform: str, registry, runner, cwd: Path,
         warnings: list[str]) -> tuple[list[Step], bool]:
    data = setup_config.read_config()
    saved = settings.load_config()
    first = setup_config.first_setup(data)
    here = args.server_url is None and setup_config.runs_server_here(data)
    if args.server_url is not None and (urlsplit(args.server_url).scheme not in ("http", "https")
                            or not urlsplit(args.server_url).hostname):
        raise setup_config.SetupError(f"server URL {args.server_url!r} needs http:// or https:// and a host")
    found = setup_agents.tools(runner)
    real_bd = args.real_bd or setup_find.find_beads_bd(saved.real_bd, runner=runner)
    mode = None
    if not (settings.config_home() / "mode").exists():
        mode = "tracker"
        if real_bd:
            mode = "tracker" if asker.yes_no("You use beads now. Switch to bd-lite?", False) else "beads"
    token = None
    if args.server_url is not None:
        default = (os.environ.get("BD_LITE_TOKEN") or saved.token) if asker.assume_yes else saved.token
        token = asker.secret("Server token", default)
    names = [tool.name for tool in found]
    wanted = asker.tools(names, set(names) if first else {tool.name for tool in found if tool.connected}, platform)
    board = True if first else None
    if here and not asker.assume_yes:
        if not first and services.own_server_answers(saved.server_url):
            try:
                current = api().get("/api/settings")
                board = current.get("board_startup", current.get("board", False))
            except (Unreachable, ApiError):
                board = None
        board = asker.yes_no("Serve the board when your computer starts?", board)
    roots = args.roots
    if roots is None and here and not saved.roots:
        roots = os.pathsep.join(str(path) for path in setup_find.suggest_roots(cwd, Path.home()))
    steps = _beads_steps(runner, cwd, mode == "tracker" and bool(real_bd), "Claude Code" in wanted, warnings)
    steps += [Step("save the config", f"Write config.json and the mode file in {settings.config_home()}",
                   lambda: setup_config.init_config(real_bd or None, args.server_url, roots, mode=mode, token=token,
                                                   setup_unfinished=first, server_elsewhere=args.server_url is not None)),
              Step("link the commands", f"Link bd, bd-lite and bd-lite-server into {settings.bin_dir()}",
                   lambda: [f"linked {name}" for name in setup_path.link_commands(platform)]),
              path_step(platform, registry)]
    if here:
        steps += server_steps(platform, runner, board)
    for tool in found:
        if tool.name in wanted:
            steps.append(Step(f"connect {tool.name}", f"Connect {tool.detail}", tool.connect))
        elif tool.connected:
            steps.append(Step(f"disconnect {tool.name}", f"Disconnect {tool.detail}", tool.disconnect))
    return steps, here


def _failure(goal: str, error) -> int:
    reason = error.error if isinstance(error, ApiError) else error
    console.err(f"bd-lite setup could not {goal}:\n{reason}\nFix that, then run bd-lite setup again.\n")
    return 1


def _stopped(goal: str) -> int:
    console.err(f"bd-lite setup stopped before it could {goal}. Run bd-lite setup again.\n")
    return 1


def _finish(here: bool, warnings: list[str]) -> None:
    config = settings.load_config()
    try:
        board = api().get("/api/settings").get("board", False)
    except (Unreachable, ApiError):
        if here:
            raise
        board = False
        warnings.append(f"warning: the server at {config.server_url} does not answer yet")
    console.out("Done. bd-lite is running.\n\n" if here else f"Done. bd-lite uses the server at {config.server_url}.\n\n")
    if board:
        console.out(f"Board: {board_link.board_url(config.server_url, config.token, None)}\n")
        if here:
            console.out("Stop the board: bd-lite board stop\n")
    elif here:
        console.out("Board: off\n" + START_LINES)
    if board or here:
        console.out("\n")
    console.out("Start in a repo: bd init\n")
    if here:
        for name in backup.missing_extras(backup.read_env(paths.env_file())):
            warnings.append(f"warning: backup.env sets the {name} target but the {name} extra is missing. "
                            f"Fix: uv tool install --reinstall 'bd-lite[{name}]'")
    if not bd_path.is_bd_lite(shutil.which("bd")):
        warnings.append(bd_path.RESTART_HINT)
    console.out("".join(line + "\n" for line in warnings))


def run(args, *, asker: Asker | None = None, platform: str = sys.platform, registry=None, runner=subprocess.run,
        cwd: Path | None = None, terminal=None) -> int:
    if platform not in services.PLATFORMS:
        console.err(f"bd-lite setup: {platform} is not supported\n")
        return 1
    terminal = terminal or (lambda: sys.stdin.isatty() and sys.stdout.isatty())
    if not args.yes and not terminal():
        console.err("bd-lite setup asks questions, so it needs a terminal. "
                    "Run bd-lite setup --yes to take the defaults.\n")
        return 1
    asker = asker or Asker(args.yes)
    warnings: list[str] = []
    try:
        if platform == "win32":
            registry = registry or setup_path.WindowsRegistry()
            setup_path.check_machine_path(registry)
        steps, here = plan(args, asker, platform=platform, registry=registry, runner=runner,
                           cwd=cwd or Path.cwd(), warnings=warnings)
    except (KeyboardInterrupt, EOFError):
        console.err("\nStopped. Nothing changed.\n")
        return 1
    except ERRORS as error:
        console.err(f"bd-lite setup changed nothing:\n{error}\nFix that, then run bd-lite setup again.\n")
        return 1
    for step in steps:
        try:
            if args.details:
                console.out(step.detail + "\n")
            lines = step.apply()
            found = [line for line in lines if line.startswith("warning: ")]
            warnings += found
            if args.details:
                console.out("".join(f"  {line}\n" for line in lines if line not in found))
        except KeyboardInterrupt:
            return _stopped(step.goal)
        except ERRORS as error:
            return _failure(step.goal, error)
    if args.details:
        console.out("\n")
    try:
        setup_config.mark_setup_unfinished(False)
        _finish(here, warnings)
    except KeyboardInterrupt:
        return _stopped("read the board state")
    except ERRORS as error:
        return _failure("read the board state", error)
    return 0
