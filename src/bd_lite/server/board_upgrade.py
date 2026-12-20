"""Start one upgrade from the board and report its progress."""

import os
import shutil
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from .. import VERSION
from . import paths, update_check
from .errors import BdError

_process: subprocess.Popen | None = None
_lock = threading.Lock()


def log_path() -> Path:
    return paths.logs_dir() / "upgrade.log"


def shown_log_path() -> str:
    path = log_path()
    try:
        relative = path.relative_to(Path.home())
    except ValueError:
        return str(path)
    return os.path.join("~", str(relative))


def start(*, popen=subprocess.Popen, platform=sys.platform, environ=os.environ, which=shutil.which,
          editable=update_check.is_editable) -> dict:
    global _process
    with _lock:
        if is_running(platform):
            raise BdError("an upgrade is already running", status=409)
        if editable():
            raise BdError("this is an editable install: run bd-lite upgrade <tag> on the server", status=409)
        command = [sys.executable, "-m", "bd_lite.admin.cli", "upgrade"]
        env = dict(environ)
        env["BD_LITE_UPGRADE_LOG"] = str(log_path())
        local_bin = str(Path.home() / ".local" / "bin")
        # The service manager's PATH often lacks the folder where uv and its tools live.
        # shortcut: only ~/.local/bin is added, read uv's real folder when a user installs uv elsewhere.
        if local_bin not in env.get("PATH", "").split(os.pathsep):
            env["PATH"] = local_bin + (os.pathsep + env["PATH"] if env.get("PATH") else "")
        if platform == "linux" and "INVOCATION_ID" in environ and which("systemd-run"):
            # Stopping the server unit also kills its process group, so the upgrade needs its own scope.
            command = ["systemd-run", "--user", "--scope", "--quiet", "--", *command]
        if platform == "win32":
            options = {"creationflags": getattr(subprocess, "DETACHED_PROCESS", 0)
                       | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        else:
            options = {"start_new_session": True}
        log_path().parent.mkdir(parents=True, exist_ok=True)
        with log_path().open("w", encoding="utf-8") as log:
            _process = popen(command, env=env, cwd=Path.home(), stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT, **options)
        return {"started": True, "log": shown_log_path()}


def is_running(platform=sys.platform) -> bool:
    if _process is None:
        return False
    code = _process.poll()
    # Windows exits successfully after handing the steps to a new console that soon stops this server.
    return code is None or (platform == "win32" and code == 0)


def state() -> dict:
    try:
        with log_path().open(encoding="utf-8", errors="replace") as log:
            tail = "".join(deque(log, maxlen=20))
    except FileNotFoundError:
        tail = ""
    return {"running": is_running(), "version": VERSION, "log": tail}
