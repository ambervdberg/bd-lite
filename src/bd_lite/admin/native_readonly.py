"""Native beads bd refuses every write while `readonly: true` is in its user config.

Tracker mode sets it so a stray native `bd` cannot write into the Dolt data bd-lite replaced. The switch's own
bd calls pass `--readonly=false` (see bd_run.py). A future per-repo switch would need `readonly: false` in that
repo's `.beads/config.yaml`, since a repo setting wins over this user one.
"""

import re
from pathlib import Path

# A top-level key only: nested keys are indented, and the file has no YAML dependency to parse them.
READONLY_LINE = re.compile(r"^readonly:.*?(\r?\n|$)", re.MULTILINE)


def config_path() -> Path:
    """Native bd's user config."""
    return Path.home() / ".config" / "bd" / "config.yaml"


def set_native_readonly() -> None:
    """Put `readonly: true` in the config, creating the file when missing and keeping every other line."""
    path = config_path()
    text = _read(path)
    eol = "\r\n" if "\r\n" in text else "\n"

    if READONLY_LINE.search(text):
        text = READONLY_LINE.sub(lambda match: "readonly: true" + match.group(1), text, count=1)
    else:
        if text and not text.endswith("\n"):
            text += eol
        text += "readonly: true" + eol

    _write(path, text)


def clear_native_readonly() -> None:
    """Remove the `readonly` key and keep every other line. A missing file stays missing."""
    path = config_path()
    if not path.is_file():
        return

    text = _read(path)
    _write(path, READONLY_LINE.sub("", text, count=1))


def _read(path: Path) -> str:
    """The file text with its line endings untouched, empty when missing."""
    if not path.is_file():
        return ""

    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


def _write(path: Path, text: str) -> None:
    """Write the text with no line ending translation."""
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)
