"""The Linux service environment saved by setup."""

import os
from pathlib import Path

from ..client import settings

SERVER_ENV_KEYS = ("PATH", "BD_LITE_FRAME_ANCESTORS", "BD_LITE_ALLOWED_HOSTS")


def server_env_path() -> Path:
    """The file the Linux units load, one KEY=VALUE line each."""
    return settings.config_home() / "server.env"


def write_server_env() -> bool:
    """Write server.env. A rerun keeps the frame list and the allowed hosts in the file and each line setup does not write.

    Returns False when the file already had this content. EnvironmentFile does not expand variables, so values are full.
    """
    path = server_env_path()
    hosts = os.environ.get("BD_LITE_ALLOWED_HOSTS", "")
    ancestors, extra = os.environ.get("BD_LITE_FRAME_ANCESTORS", ""), []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key = line.split("=", 1)[0]
            if key == "BD_LITE_FRAME_ANCESTORS" and line.split("=", 1)[1]:
                ancestors = line.split("=", 1)[1]
            elif key == "BD_LITE_ALLOWED_HOSTS" and not hosts:
                hosts = line.partition("=")[2]
            elif key not in SERVER_ENV_KEYS:
                extra.append(line)
    home = Path.home()
    lines = [f"PATH={settings.bin_dir()}:{home / '.local' / 'bin'}:/usr/local/bin:/usr/bin:/bin",
             f"BD_LITE_FRAME_ANCESTORS={ancestors}",
             # tailscale serve passes the browser's Host (the tailnet name) on, and the server refuses a host it does not know.
             f"BD_LITE_ALLOWED_HOSTS={hosts}", *extra]
    text = "\n".join(lines) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True
