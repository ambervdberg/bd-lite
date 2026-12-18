"""Finds a beads bd for the round trip release step, without running any bd.

bd-lite's own bd must not run here: in tracker mode it would talk to this machine's live server.
"""

import os
import shutil
from pathlib import Path

# An install script of bd-lite's client names its package. A beads bd is a native binary.
_BD_LITE_MARK = b"bd_lite"


def is_bd_lite_client(path: Path) -> bool:
    try:
        with path.open("rb") as file:
            return _BD_LITE_MARK in file.read(64_000)
    except OSError:
        return True


def find_beads_bd(environ=os.environ, which=shutil.which) -> str | None:
    """`BD_LITE_REAL_BD` when set, otherwise the first bd on PATH that is no bd-lite client, or None."""
    chosen = environ.get("BD_LITE_REAL_BD") or which("bd")
    if not chosen or not Path(chosen).is_file() or is_bd_lite_client(Path(chosen).resolve()):
        return None
    return chosen
