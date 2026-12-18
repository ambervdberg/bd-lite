"""Where the server keeps its files. BD_LITE_HOME moves all of them, which tests use."""

import os
from pathlib import Path


def server_home() -> Path:
    return Path(os.environ.get("BD_LITE_HOME") or Path.home() / ".bd-lite" / "server")


def db_path() -> Path:
    return server_home() / "tracker.db"


def backups_dir() -> Path:
    return server_home() / "backups"


def backup_git_dir() -> Path:
    """The clone the git backup target commits to."""
    return server_home() / "backup-git"


def logs_dir() -> Path:
    return server_home() / "logs"


def env_file() -> Path:
    return server_home() / "backup.env"


def token_file() -> Path:
    """The optional server token, one line. With it set, every API call must send it."""
    return server_home() / "token"
