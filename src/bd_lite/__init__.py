"""bd-lite: a fast bd-compatible tracker on one SQLite DB."""

from importlib.metadata import version

# pyproject.toml is the one place the version lives, so a release bumps only that file.
VERSION = version("bd-lite")

DOCS_URL = "https://ambervdberg.github.io/bd-lite/"
