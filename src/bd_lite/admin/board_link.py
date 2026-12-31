"""`bd-lite board`: show board state, serve it, or stop it."""

import argparse
import os
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlencode

from ..client import console, repo, settings
from ..client.api import Api, ApiError, Unreachable

START_LINES = ("  Start it:          bd-lite board start\n"
               "  Start and open it: bd-lite board start --open\n")
STOP_LINE = "  Stop it:           bd-lite board stop\n"


def add_parser(subparsers) -> None:
    """Register the board subcommand."""
    parser = subparsers.add_parser("board", help="switch the board on or off, or show its state and link")
    _add_link_flags(parser)
    actions = parser.add_subparsers(dest="board_action")
    start = actions.add_parser("start", help="serve the board and print its address")
    _add_link_flags(start)
    actions.add_parser("stop", help="turn the board off")
    startup = actions.add_parser("startup", help="serve the board when your computer starts or keep it off")
    startup.add_argument("state", choices=("on", "off"))


def _add_link_flags(parser) -> None:
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--repo", help="the repo to show (default: the repo of this folder)")
    which.add_argument("--all", action="store_true", help="show all repos")
    parser.add_argument("--base", help="the server address the browser uses (default: server_url in config.json)")
    parser.add_argument("--open", action="store_true", default=argparse.SUPPRESS, help="open the board in a browser")


def board_url(base: str, token: str, repo_name: str | None) -> str:
    """The board link. `repo_name` "" means all repos and None leaves the choice to the browser's last one.

    With a token the link goes through /board/login, which swaps the token for the board cookie.
    """
    query = {} if repo_name is None else {"repo": repo_name}
    if token:
        return base.rstrip("/") + "/board/login?" + urlencode({"token": token, **query})
    return base.rstrip("/") + "/board" + ("?" + urlencode(query) if query else "")


def chosen_repo(args, cwd: Path) -> str | None:
    """The repo the flags ask for, else the repo of `cwd`, else None outside a git repo."""
    if args.all:
        return ""
    if args.repo:
        return args.repo
    root = repo.find_root(cwd)
    return root.name if root else None


def has_desktop() -> bool:
    """False on a Linux box with no display, where webbrowser would start a text browser inside this terminal."""
    return sys.platform in ("win32", "darwin") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def run(args) -> int:
    """Show board state, change startup, serve the board, or stop it."""
    config = settings.load_config()
    api = Api(config.server_url, config.token)
    try:
        if args.board_action == "startup":
            api.post("/api/admin/board-startup", {"startup": args.state == "on"})
            console.out(f"Board on startup: {args.state}\n")
            if args.state == "off":
                console.out(START_LINES)
            return 0
        if args.board_action == "stop":
            api.post("/api/admin/board", {"board": False})
            console.out("Board off.\n")
            console.out(START_LINES)
            return 0
        if args.board_action == "start":
            api.post("/api/admin/board", {"board": True})
        else:
            saved = api.get("/api/settings")
            on = saved.get("board", False)
            startup = "on" if saved.get("board_startup", False) else "off"
            console.out(f"Board: {'on' if on else 'off'}\nBoard on startup: {startup}\n")
            if not on:
                console.out("Turn it on with: bd-lite board start\n")
                return 0
        url = board_url(args.base or config.server_url, config.token, chosen_repo(args, Path.cwd().resolve()))
        console.out(url + "\n")
        if getattr(args, "open", False) and has_desktop():
            webbrowser.open(url)
        return 0
    except Unreachable as error:
        console.err(f"bd-lite server not reachable at {error.url}\n")
        return 1
    except ApiError as error:
        console.err(f"Error: {error.error}\n")
        return error.exit_code
