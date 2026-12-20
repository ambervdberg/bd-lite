"""bd-lite: a fast bd-compatible tracker on one SQLite DB."""

from importlib.metadata import version
from pathlib import Path


def dev_suffix(package_dir: Path) -> str:
    """Identify a checkout's commit using git files without starting a process."""
    gitdir = package_dir.parents[1] / ".git"
    try:
        if not gitdir.exists():
            return ""
        if gitdir.is_file():
            marker = gitdir.read_text(encoding="utf-8").strip()
            if not marker.startswith("gitdir: "):
                return "+dev"
            gitdir = gitdir.parent / marker.removeprefix("gitdir: ")
        sha = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        if sha.startswith("ref: "):
            ref = sha.removeprefix("ref: ")
            common = gitdir
            if (gitdir / "commondir").exists():
                common = gitdir / (gitdir / "commondir").read_text(encoding="utf-8").strip()
            try:
                sha = (common / ref).read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                sha = ""
                for line in (common / "packed-refs").read_text(encoding="utf-8").splitlines():
                    parts = line.split()
                    if len(parts) == 2 and parts[1] == ref:
                        sha = parts[0]
                        break
        if len(sha) in (40, 64) and all(char in "0123456789abcdef" for char in sha):
            return "+g" + sha[:7]
    except (OSError, UnicodeError, ValueError):
        pass
    return "+dev"


# pyproject.toml is the one place the version lives, so a release bumps only that file.
# The suffix distinguishes checkout commits that share a release version.
VERSION = version("bd-lite") + dev_suffix(Path(__file__).resolve().parent)

DOCS_URL = "https://ambervdberg.github.io/bd-lite/"
