"""A short marked section in a repo's AGENTS.md that tells agents to run `bd prime` at start.

It is for the tools with no session hook: Antigravity CLI, Windsurf, Aider, opencode and others. The section sits
between our own begin and end markers, so a rerun replaces it and removal leaves the rest of the file as it was.
"""

from pathlib import Path

BEGIN = "<!-- BEGIN BD-LITE -->"
END = "<!-- END BD-LITE -->"
SECTION = f"""{BEGIN}
## Issue tracking

This repo tracks work with bd (bd-lite). Run `bd prime` at the start of each session and after a compaction, and follow what it prints.
{END}
"""


def _span(text: str) -> tuple[int, int] | None:
    """Where our section starts and ends, with the line break after END. None without both markers in order."""
    start = text.find(BEGIN)
    end = text.find(END, start + len(BEGIN)) if start >= 0 else -1
    if start < 0 or end < 0:
        return None
    end += len(END)
    if text.startswith("\r\n", end):
        end += 2
    elif text.startswith("\n", end):
        end += 1
    return start, end


def add(repo: Path) -> list[str]:
    """Add or refresh our section at the end of the repo's AGENTS.md. Returns the lines to print."""
    path = repo / "AGENTS.md"
    text = path.read_bytes().decode("utf-8") if path.exists() else ""  # bytes keep CRLF files as they are
    span = _span(text)
    if span:
        if text[span[0]:span[1]].rstrip("\r\n") == SECTION.rstrip("\n"):
            return [f"AGENTS.md: section already in {path}"]
        text = text[:span[0]] + SECTION + text[span[1]:]
    else:
        text = text + ("\n" if text and not text.endswith("\n") else "") + ("\n" if text else "") + SECTION
    path.write_bytes(text.encode("utf-8"))
    return [f"AGENTS.md: added the bd prime section to {path}"]


def remove(repo: Path) -> list[str]:
    """Cut our section out of the repo's AGENTS.md. A file left empty goes."""
    path = repo / "AGENTS.md"
    if not path.exists():
        return []
    text = path.read_bytes().decode("utf-8")
    span = _span(text)
    if span is None:
        return []
    before, after = text[:span[0]], text[span[1]:]
    # add() put one blank line in front of the section. Take it out again.
    if before.endswith("\n\n") and not after.strip():
        before = before[:-1]
    rest = before + after
    if not rest.strip():
        path.unlink()
        return [f"AGENTS.md: removed {path}"]
    path.write_bytes(rest.encode("utf-8"))
    return [f"AGENTS.md: removed the bd prime section from {path}"]


def is_bd_lite_checkout(root: Path) -> bool:
    """True for a bd-lite source checkout, where an untracked AGENTS.md would dirty the tree."""
    return (root / "src" / "bd_lite" / "__init__.py").is_file()


def has_section(repo: Path) -> bool:
    """Whether AGENTS.md holds both markers in order. Read errors reach the caller."""
    try:
        text = (repo / "AGENTS.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    return _span(text) is not None
