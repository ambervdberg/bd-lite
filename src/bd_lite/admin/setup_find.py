"""What `bd-lite setup` looks for before it asks: a beads bd, the folders that hold repos and the repos in them."""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import proc
from ..client import settings

# The usual code folders under the home folder, suggested when they exist.
CODE_FOLDERS = ("repos", "code", "src", "projects", "dev", "git", "source/repos")


@dataclass(frozen=True)
class FoundRepo:
    name: str
    path: Path


def is_bd_lite_client(path: Path, tool_prefix: Path | None = None, runner=subprocess.run) -> bool:
    """True for a bd that is bd-lite's own: inside this install's venv, or one whose --version names bd-lite."""
    prefix = (tool_prefix or Path(sys.prefix)).resolve()
    resolved = path.resolve()
    if resolved.is_relative_to(prefix):
        return True
    try:
        answer = runner([str(path), "--version"], capture_output=True, text=True, timeout=10,
                        creationflags=proc.NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    return "bd-lite" in (answer.stdout or "")


def find_beads_bd(saved: str = "", search_path: str | None = None, runner=subprocess.run) -> str:
    """The beads bd: the saved real_bd while it exists, else the first bd on PATH that is not bd-lite's. "" when none."""
    if saved and Path(saved).is_file():
        return saved
    own = settings.bin_dir().resolve()
    for folder in (search_path if search_path is not None else os.environ.get("PATH", "")).split(os.pathsep):
        if not folder.strip() or Path(folder).resolve() == own:
            continue
        found = shutil.which("bd", path=folder)
        if found and not is_bd_lite_client(Path(found), runner=runner):
            return found
    return ""


def suggest_roots(cwd: Path, home: Path) -> list[Path]:
    """The current folder (its parent when it is a repo itself) and the usual code folders that exist."""
    start = cwd.parent if (cwd / ".git").exists() else cwd
    found = [start] if start != home else []
    for name in CODE_FOLDERS:
        folder = home / name
        if folder.is_dir() and folder not in found:
            found.append(folder)
    return found


def list_repos(roots: list[Path]) -> list[FoundRepo]:
    """The folders right under each root with a git root, in name order."""
    repos = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if child.is_dir() and (child / ".git").exists():
                repos.append(FoundRepo(child.name, child))
    return repos
