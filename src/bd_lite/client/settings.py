"""The client's own files: config.json and the mode file, in BD_LITE_CONFIG_HOME or ~/.bd-lite.

Other tools read the same mode file to pick which board they frame, so its path and format are a contract.
"""

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

MODES = ("tracker", "beads")
# Windows lets SO_REUSEADDR steal a held port; Unix needs it for TIME_WAIT restarts.
REUSE_ADDRESS = sys.platform in ("linux", "darwin")
DEFAULT_PORT = 8790
DEFAULT_SERVER_URL = f"http://127.0.0.1:{DEFAULT_PORT}"
_REPLACE_TRIES = 20


@dataclass(frozen=True)
class Config:
    server_url: str = DEFAULT_SERVER_URL
    real_bd: str = ""
    # The folders `bd-lite switch --all` scans for repos, saved by `bd-lite init-config --roots`.
    roots: tuple[str, ...] = ()
    # The server token, sent on each call. Empty when the server runs without one.
    token: str = ""


def config_home() -> Path:
    return Path(os.environ.get("BD_LITE_CONFIG_HOME") or Path.home() / ".bd-lite")


def bin_dir() -> Path:
    """The folder `bd-lite setup` links bd-lite's own bd into and put first on PATH."""
    return config_home() / "bin"


def load_config() -> Config:
    try:
        data = json.loads((config_home() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Config()
    if not isinstance(data, dict):
        return Config()
    roots = data.get("roots")
    return Config(server_url=data.get("server_url") or DEFAULT_SERVER_URL, real_bd=data.get("real_bd") or "",
                  roots=tuple(str(root) for root in roots) if isinstance(roots, list) else (),
                  token=str(data.get("token") or "").strip())


def port_of(server_url: str) -> int:
    """The port a server URL names. Each user on one machine saves their own in config.json."""
    return urlsplit(server_url).port or DEFAULT_PORT


def server_port() -> int:
    """The port this user's server listens on, from config.json."""
    return port_of(load_config().server_url)


def read_mode() -> str:
    try:
        text = (config_home() / "mode").read_text(encoding="utf-8").strip()
    except OSError:
        return "tracker"
    return text if text in MODES else "tracker"


def write_mode(mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    home = config_home()
    home.mkdir(parents=True, exist_ok=True)
    # One temp name per process, so two writers never share a temp file.
    temp = home / f"mode.{os.getpid()}.tmp"
    temp.write_text(mode + "\n", encoding="utf-8")
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(temp, home / "mode")
            return
        except PermissionError:
            # Windows refuses to replace a file another process has open (WinError 5), so wait for the reader.
            if attempt == _REPLACE_TRIES - 1:
                temp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)
