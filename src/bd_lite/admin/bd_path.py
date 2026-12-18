"""Identify the bd command selected by PATH."""

import os
import shutil
from pathlib import Path

from ..client import settings
from . import setup_find

RESTART_HINT = "Restart what started before setup, since it keeps its old PATH: open shells and agent sessions."


def bd_on_path_warning(bd: str | None, is_bd_lite: bool) -> str:
    """Empty when bd on this PATH is bd-lite's. A process started before setup keeps its old PATH and the native bd."""
    if is_bd_lite:
        return ""
    found = f"bd on PATH is {bd}" if bd else "no bd on PATH"
    return f"warning: {found}, not bd-lite's bd in {settings.bin_dir()}. {RESTART_HINT}\n"


def is_bd_lite(bd: str | None) -> bool:
    own = shutil.which("bd", path=str(settings.bin_dir()))
    # samefile, since uv puts symlinks into the bin folder on Linux
    return bool(bd and ((own and os.path.samefile(bd, own)) or setup_find.is_bd_lite_client(Path(bd))))
