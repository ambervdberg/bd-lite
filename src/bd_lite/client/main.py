"""The `bd` command. A repo in beads mode hands the call to the real bd, tracker mode answers it from the bd-lite server.

The mode is per repo and comes from the server through the cache in `modes.py`.
"""

import sys
from pathlib import Path

from . import commands, console, modes, passthrough, repo, settings, unsupported_log
from .api import Api, ApiError, Unreachable
from .argv import ArgvError, GroupUsage, UnknownFlag, Unsupported, group_usage, parse
from .help_render import command_help


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    config = settings.load_config()
    root = repo.find_root(_start_folder(args))
    if modes.mode_for(root.name if root else None, Api(config.server_url, config.token)) == "beads":
        return passthrough.run_real_bd(args, config.real_bd)
    return _run_tracker(args, config, root)


def _start_folder(args: list[str]) -> Path:
    """The folder of the call: the `-C` folder when given and present, else the working folder.

    Only for the mode lookup, which runs before the full parse, since beads takes calls bd-lite cannot parse.
    """
    for index, word in enumerate(args):
        if word == "-C":
            folder = args[index + 1] if index + 1 < len(args) else ""
        elif word.startswith("-C"):
            folder = word[2:].removeprefix("=")
        else:
            continue
        if folder and (start := Path(folder)).is_dir():
            return start.resolve()
    return Path.cwd().resolve()


def _run_tracker(args: list[str], config: settings.Config, call_root: Path | None) -> int:
    """`call_root` is the repo root of the call's folder, for the log of unsupported calls."""
    try:
        call = parse(args)
    except Unsupported as error:
        unsupported_log.record(error.command, call_root.name if call_root else None)
        if error.command == "worktree":
            console.err("worktree: bd-lite needs no bd worktree. Use git worktree instead, such as git worktree add <path> -b <branch>.\n")
        else:
            hint = " Flip to beads if you need it." if _has_real_bd(config) else ""
            console.err(f"{error.command}: not supported by bd-lite.{hint}\n")
        return 2
    except GroupUsage as error:
        if error.help:
            console.out(group_usage(error.group))
            return 0
        if error.unknown:
            unsupported_log.record(f"{error.group} {error.unknown}", call_root.name if call_root else None)
        said = f"{error.group} {error.unknown}".strip()
        console.err(f"{said}: not a bd-lite subcommand\n{group_usage(error.group)}")
        return 2
    except ArgvError as error:
        if isinstance(error, UnknownFlag) and error.command and error.flag:
            unsupported_log.record(f"{error.command} {error.flag}", call_root.name if call_root else None)
        console.err(f"Error: {error}\n")
        return 1
    if call.flags.get("help") and call.command != "help":
        console.out(command_help(call.command))
        return 0
    # resolve() gives the folder's real letter case on Windows, and the repo name comes from it.
    start = (Path(call.cwd) if call.cwd else Path.cwd()).resolve()
    if call.cwd and not start.is_dir():
        console.err(f'Error: cannot use -C directory "{call.cwd}": no such directory\n')
        return 1
    if call.command in commands.LOCAL:
        return commands.finish(commands.run_local(call))
    root = repo.find_root(start)
    if root is None:
        if call.command == "prime":
            # The session hook runs prime in every folder. A hook that reads JSON gets its no-op answer.
            style = call.flags.get("hook_json")
            try:
                return commands.finish(commands.Outcome(commands.hook_json("", str(style)) if style is not None else ""))
            except ArgvError as error:
                console.err(f"Error: {error}\n")
                return 1
        console.err("not in a git repo: bd-lite reads the repo name from the git root\n")
        return 1
    ctx = commands.Context(api=Api(config.server_url, config.token), repo=root.name, root=root, cwd=start,
                           explicit_actor=call.actor)
    try:
        outcome = commands.run(call, ctx)
    except Unreachable as error:
        outcome = commands.Outcome(stderr=f"bd-lite server not reachable at {error.url}\n", code=1)
    except ApiError as error:
        if _in_beads_mode(error):
            # Another machine switched this repo to beads within the cache time. The write saved nothing here.
            modes.refresh(ctx.api)
            if _beads_can_take(config, ctx):
                return passthrough.run_real_bd(args, config.real_bd)
        outcome = commands.from_api_error(call, error)
        # The server answers 404 for a repo it has no row for. A .beads folder means native bd set it up.
        if error.status == 404 and outcome.stderr == "not in a bd-lite repo\n":
            if _beads_can_answer(root, config, ctx):
                console.err(repo.beads_handoff_note(root))
                return passthrough.run_real_bd(args, config.real_bd)
            outcome.stderr = repo.unregistered_hint(root) or repo.NOT_REGISTERED
    except ArgvError as error:
        outcome = commands.Outcome(stderr=f"Error: {error}\n", code=error.code)
    return commands.finish(outcome)


def _in_beads_mode(error: ApiError) -> bool:
    return error.status == 409 and isinstance(error.json_body, dict) and error.json_body.get("mode") == "beads"


def _has_real_bd(config: settings.Config) -> bool:
    return bool(config.real_bd) and Path(config.real_bd).is_file()


def _beads_can_take(config: settings.Config, ctx: commands.Context) -> bool:
    """True when a beads bd is set up and the call can still go to it.

    A call that already read stdin stays here: beads would get an empty stdin and save an empty text.
    """
    return _has_real_bd(config) and not ctx.read_stdin


def _beads_can_answer(root: Path, config: settings.Config, ctx: commands.Context) -> bool:
    """True when beads holds this repo and can take the call. The 404 means nothing was written here."""
    return (root / ".beads").is_dir() and _beads_can_take(config, ctx)


if __name__ == "__main__":
    sys.exit(main())
