"""Windows can rename files held by other programs when they allow delete sharing.

Our running uv launcher waits for Python, which reads its exe as a zip without delete sharing, so it cannot move.
Late deletion removes it from bin after exit, then removes the empty bin folder.
"""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from .. import proc
from ..client import settings

COMMANDS = ("bd", "bd-lite", "bd-lite-server")
MOVED_NAME = re.compile(r"(?:" + "|".join(re.escape(name) for name in COMMANDS) + r")\.exe\.[0-9a-fA-F]{32}\.old")
FILES_ENV = "BD_LITE_LOCKED_COMMANDS"
FOLDER_ENV = "BD_LITE_LOCKED_FOLDER"
SCRIPT = r"""
$paths = @($env:BD_LITE_LOCKED_COMMANDS -split '\|')
for ($i = 0; $i -lt 60; $i++) {
    $paths = @($paths | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    if ($paths.Count -eq 0) { break }
    Remove-Item -LiteralPath $paths -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
}
$folder = $env:BD_LITE_LOCKED_FOLDER
if ($folder -and (Test-Path -LiteralPath $folder -PathType Container)) {
    if (-not (Get-ChildItem -LiteralPath $folder -Force)) {
        Remove-Item -LiteralPath $folder -ErrorAction SilentlyContinue
    }
}
"""


def moved_files() -> list[Path]:
    home = settings.config_home()
    if not home.exists():
        return []
    return [path for path in home.iterdir() if MOVED_NAME.fullmatch(path.name) and path.is_file()]


def own_bin_files() -> list[Path]:
    paths = [settings.bin_dir() / f"{name}.exe" for name in COMMANDS]
    return [path for path in paths if path.is_file() and is_own_file(path)]


def late_paths() -> list[Path]:
    return moved_files() + own_bin_files()


def move_aside(path: Path) -> Path:
    moved = settings.config_home() / f"{path.name}.{uuid4().hex}.old"
    os.rename(path, moved)
    return moved


def is_own_file(path: Path) -> bool:
    try:
        return os.path.samefile(sys.orig_argv[1], path)
    except (IndexError, OSError):
        return False


def delete_moved_files() -> list[Path]:
    held = []
    for path in moved_files():
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            held.append(path)
    return held


def start_late_delete() -> None:
    paths = late_paths()
    if not paths:
        return
    env = proc.env_for_windows_powershell()
    # Absolute, since the child runs in another folder.
    env[FILES_ENV] = "|".join(os.path.abspath(path) for path in paths)
    env[FOLDER_ENV] = os.path.abspath(settings.bin_dir())
    # uv's launcher job kills its members on exit, but SILENT_BREAKAWAY_OK puts our children outside it.
    subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT], env=env,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, cwd=tempfile.gettempdir(), creationflags=proc.NO_WINDOW)
