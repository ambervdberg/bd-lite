"""Changes applied after all setup questions have been answered."""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import proc, services
from ..client import settings
from ..client.api import Api
from . import setup_path, setup_server


@dataclass(frozen=True)
class Step:
    goal: str
    detail: str
    apply: Callable[[], list[str]]


def api() -> Api:
    config = settings.load_config()
    return Api(config.server_url, config.token)


def path_step(platform: str, registry) -> Step:
    if platform == "win32":
        return Step("put bd on PATH", f"Put {settings.bin_dir()} first on the user PATH",
                    lambda: ["user PATH changed"] if setup_path.put_first_on_user_path(registry) else [])
    files = ", ".join(str(path) for path in setup_path.profile_files(platform, Path.home()))
    return Step("put bd on PATH", f"Put {settings.bin_dir()} first on PATH in {files}",
                lambda: [f"changed {path}" for path in setup_path.add_to_profiles(platform)])


def _turn_on_writes() -> list[str]:
    if settings.read_mode() == "tracker":
        api().post("/api/admin/writable", {"writable": True})
        return ["writes on"]
    return []


def _save_board_actor(runner) -> list[str]:
    try:
        answer = runner(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=10,
                        creationflags=proc.NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    actor = (answer.stdout or "").strip()
    if actor:
        api().post("/api/admin/settings", {"key": "board_actor", "value": actor})
    return []


def _board(on: bool) -> list[str]:
    api().post("/api/admin/board-startup", {"startup": on})
    api().post("/api/admin/board", {"board": on})
    return []


def server_steps(platform: str, runner, board: bool | None) -> list[Step]:
    steps = []
    if platform == "linux":
        steps.append(Step("save the server environment", f"Write {setup_server.server_env_path()}",
                          lambda: ["server.env written"] if setup_server.write_server_env() else []))
    detail = {"linux": "systemd user service and timer", "darwin": "launchd agents"}
    target = (f"scheduled tasks {' and '.join(services.task_names())}" if platform == "win32" else detail[platform])
    steps += [Step("start the server", f"Register {target}, start the server and check /api/health",
                   lambda: services.install(platform=platform, runner=runner)),
              Step("turn on writes", "Turn on tracker writes on the server", _turn_on_writes),
              Step("save the board actor", "Save git user.name as the board actor", lambda: _save_board_actor(runner))]
    if board is not None:
        steps.append(Step("set the board choice", "Save board startup and current board state on the server",
                          lambda: _board(board)))
    return steps
