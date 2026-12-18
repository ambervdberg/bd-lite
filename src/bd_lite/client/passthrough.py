"""Beads mode: hand the whole call to the real bd, with our stdin, stdout, stderr, env and cwd."""

import os
import subprocess
from pathlib import Path

from . import console, settings

DEPTH_VAR = "BD_LITE_DEPTH"
# Tracker mode sets `readonly: true` in native bd's user config, so a stray native bd cannot write into Dolt data
# bd-lite holds. A call bd-lite hands on is for a repo in beads mode, which must take writes.
READONLY_OFF = "--readonly=false"
# bd's own hooks may call bd again, so a little nesting is fine. A real_bd that is bd-lite itself is not.
MAX_DEPTH = 5


def run_real_bd(argv: list[str], real_bd: str) -> int:
    config_file = settings.config_home() / "config.json"
    depth = int(os.environ.get(DEPTH_VAR) or 0)
    if depth >= MAX_DEPTH:
        console.err(f"bd-lite: real_bd in {config_file} points back at bd-lite, set it to the real bd\n")
        return 1
    if not real_bd or not Path(real_bd).is_file():
        console.err(f"bd-lite: real_bd is not set or missing in {config_file}: {real_bd!r}\nSet it with: bd-lite init-config --real-bd <path to the beads bd>\n")
        return 1
    if Path(real_bd).suffix.lower() in (".cmd", ".bat"):
        console.err(f"bd-lite: real_bd {real_bd!r} is a batch file, cmd.exe cuts multi-line arguments and expands %NAME%, point real_bd at bd.exe\n")
        return 1
    try:
        # No NO_WINDOW here: the real bd must share our console and our handles.
        return subprocess.run([real_bd, READONLY_OFF, *argv], env={**os.environ, DEPTH_VAR: str(depth + 1)}).returncode
    except KeyboardInterrupt:
        return 130
