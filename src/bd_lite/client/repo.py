"""Which repo a call is for: the folder name of the git root, the same name the server knows the repo by."""

import re
import subprocess
from pathlib import Path

from ..proc import NO_WINDOW

# A `issue-prefix: abc` line in .beads/config.yaml. The value may be quoted or have a trailing comment.
_PREFIX_LINE = re.compile(r"""^\s*(?:issue[-_]prefix|prefix)\s*:\s*(?:"([^"]+)"|'([^']+)'|([^\s#'"]+))""")


def _main_root(git_file: Path) -> Path | None:
    # A worktree's .git file points at <main>/.git/worktrees/<name>, and its beads are the main repo's.
    try:
        text = git_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    gitdir = Path(text.removeprefix("gitdir:").strip())
    if not gitdir.is_absolute():
        gitdir = (git_file.parent / gitdir).resolve()
    if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
        return gitdir.parent.parent.parent
    return None


def find_root(start: Path) -> Path | None:
    for folder in (start, *start.parents):
        git = folder / ".git"
        if git.is_dir():
            return folder
        if git.is_file():
            return _main_root(git) or folder
    return None


def repo_name(start: Path) -> str | None:
    root = find_root(start)
    return root.name if root else None


def beads_prefix(root: Path) -> str | None:
    return _prefix_from_config(root) or _prefix_from_last_touched(root)


def _prefix_from_config(root: Path) -> str | None:
    # Textual match: the client imports the standard library only, so no YAML parser.
    try:
        lines = (root / ".beads" / "config.yaml").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        found = _PREFIX_LINE.match(line)
        if found:
            return found.group(1) or found.group(2) or found.group(3)
    return None


def _prefix_from_last_touched(root: Path) -> str | None:
    # Native bd keeps the prefix in Dolt but writes the last bead id here. Cutting the last `-suffix` leaves the prefix.
    try:
        bead_id = (root / ".beads" / "last-touched").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    prefix, dash, _ = bead_id.rpartition("-")
    return prefix if dash and prefix else None


def default_prefix(name: str) -> str:
    """A bead prefix from a folder name, as beads' bd init picks one. The server allows letters, digits, _ and -."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", name)
    return re.sub(r"^[^A-Za-z0-9]+", "", cleaned).rstrip("-")


def add_repo_command(root: Path) -> str:
    return f"bd-lite add-repo {root.name} {beads_prefix(root) or '<prefix>'}"


def beads_folder_hint(root: Path) -> str | None:
    """What to do in a folder that native bd set up, or None when it has no .beads folder. bd init and bd ready share it."""
    if not (root / ".beads").is_dir():
        return None
    return (f"Register it empty with: {add_repo_command(root)} (it imports no beads). To copy its beads, set the beads bd "
            f"with `bd-lite init-config --real-bd <path>`, then run: bd-lite switch tracker --repo {root}\n")


def unregistered_hint(root: Path) -> str | None:
    hint = beads_folder_hint(root)
    return f"not in a bd-lite repo. {hint}" if hint else None


NOT_REGISTERED = "not in a bd-lite repo, run bd init\n"


def beads_handoff_note(root: Path) -> str:
    """The one line printed when bd hands a call for a repo bd-lite does not know to beads."""
    return f"bd-lite: {root.name} is not in bd-lite, so beads answers. Move it with: bd-lite switch tracker --repo {root}\n"


def git_config(start: Path, key: str) -> str:
    try:
        result = subprocess.run(["git", "config", "--get", key], cwd=start, capture_output=True, text=True,
                                encoding="utf-8", timeout=10, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip()
