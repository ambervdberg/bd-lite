"""`bd-lite init-config`: the client config and the first mode file, for `bd-lite setup`.

The rules live here, in one copy that the tests cover.
"""

import json
import os
import socket
from pathlib import Path
from urllib.parse import urlsplit

from .. import services
from ..client import console, settings

# No beads bd is a normal install: bd-lite owns the bd command then, so this is a note.
NO_REAL_BD_NOTE = "no beads bd found, bd-lite runs on its own"
# A second user on the same machine takes the next free port after the first user's.
PORT_TRIES = 100
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class SetupError(Exception):
    """A setup input that would leave `bd` broken. The message says what to fix."""


def pick_port() -> int:
    """Start from the default port so each user gets a free port."""
    for port in range(settings.DEFAULT_PORT, settings.DEFAULT_PORT + PORT_TRIES):
        if _port_free(port):
            return port
    raise SetupError(f"no free port from {settings.DEFAULT_PORT} to {settings.DEFAULT_PORT + PORT_TRIES - 1}. "
                     "Stop a server that holds one, then run init-config again.")


def _port_free(port: int) -> bool:
    """True when the server can bind, allowing TIME_WAIT reuse but refusing live listeners."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if settings.REUSE_ADDRESS:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def init_config(real_bd: str | None, server_url: str | None = None, roots: str | None = None, *,
                mode: str | None = None, token: str | None = None,
                setup_unfinished: bool = False, server_elsewhere: bool = False) -> list[str]:
    """Keep saved settings unless another process holds the local server port. `roots` is PATH style.

    `mode` is used only when no mode file exists yet. `token` replaces the saved one when given.
    """
    home = settings.config_home()
    path = home / "config.json"
    data = read_config()
    if setup_unfinished:
        data["setup_unfinished"] = True
    if server_elsewhere:
        data["server_elsewhere"] = True
    if roots is not None:
        # Absolute, so `bd-lite switch --all` finds them from any folder.
        data["roots"] = [str(Path(part).expanduser().resolve()) for part in roots.split(os.pathsep) if part.strip()]

    real = real_bd or data.get("real_bd", "")
    if real:
        _check_real_bd(Path(real), settings.bin_dir())
        # Absolute, so a relative path still works when bd runs from another folder.
        data["real_bd"] = str(Path(real).resolve())

    url = server_url or data.get("server_url")
    if url and not server_url:
        saved = urlsplit(url)
        if runs_server_here(data) and saved.hostname in LOOPBACK:
            port = saved.port or (443 if saved.scheme == "https" else 80)
            # A stale port may belong to another user after a failed install.
            if not _port_free(port) and not services.own_server_answers(url):
                url = None
    data["server_url"] = url or f"http://127.0.0.1:{pick_port()}"
    if token is not None:
        data["token"] = token
    _write_config(path, data)

    lines = [f"config: {path} (server_url {data['server_url']}, real_bd {data.get('real_bd', 'none')}, "
             f"roots {os.pathsep.join(data.get('roots') or []) or 'none'})"]
    has_real_bd = bool(data.get("real_bd")) and Path(data["real_bd"]).is_file()
    if not has_real_bd:
        lines.append(NO_REAL_BD_NOTE)
    lines.append(_ensure_mode(home, has_real_bd, mode))
    return lines


def read_config() -> dict:
    """Return the saved config, or an empty one when none exists yet."""
    path = settings.config_home() / "config.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SetupError(f"{path} is not valid JSON ({error}). Fix or delete it, then run again.") from error
    if not isinstance(data, dict):
        raise SetupError(f"{path} is not a JSON object. Fix or delete it, then run again.")
    return data


def _write_config(path: Path, data: dict) -> None:
    """Replace config.json in one step, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    text = json.dumps(data, indent=2) + "\n"
    if os.name != "nt" and data.get("token"):
        with os.fdopen(os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as source:
            os.fchmod(source.fileno(), 0o600)
            source.write(text)
    else:
        temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _ensure_mode(home: Path, has_real_bd: bool, wanted: str | None = None) -> str:
    """Choose the mode for a new install. Beads mode without a working real bd moves to tracker."""
    if not (home / "mode").exists():
        mode = wanted or ("beads" if has_real_bd else "tracker")
        if mode == "beads" and not has_real_bd:
            mode = "tracker"
        settings.write_mode(mode)
        return f"mode: {mode} (new)"
    # A rerun keeps beads mode only while real bd exists, since every bd call would fail otherwise.
    if settings.read_mode() == "beads" and not has_real_bd:
        settings.write_mode("tracker")
        return "mode: tracker (was beads, no real bd found, so switched)"
    return f"mode: {settings.read_mode()} (kept)"


def _check_real_bd(real: Path, bin_dir: Path) -> None:
    """Refuse a path that is missing or points at bd-lite's own bd."""
    if not real.is_file():
        raise SetupError(f"real bd not found at {real}")

    resolved = real.resolve()
    # In beads mode the client starts real_bd, so its own bd would start itself forever.
    if resolved.parent == bin_dir.resolve():
        raise SetupError(f"{real} is bd-lite's own bd. Point --real-bd at the beads bd.")


def add_parser(subparsers) -> None:
    """Register the init-config subcommand."""
    parser = subparsers.add_parser("init-config", help="write ~/.bd-lite/config.json and the first mode file")
    parser.add_argument("--real-bd", help="path to the beads bd (kept from the config when left out)")
    parser.add_argument("--server-url", help="bd-lite server URL (kept from the config when left out)")
    parser.add_argument("--roots", help="folders that hold the repos, PATH style, for `bd-lite switch --all` "
                                        "(kept from the config when left out, BD_LITE_ROOTS overrides)")


def run(args) -> int:
    """Run init-config from the command line and return its exit code."""
    try:
        lines = init_config(args.real_bd, args.server_url, args.roots)
    except SetupError as error:
        console.err(f"bd-lite init-config: {error}\n")
        return 1

    console.out("\n".join(lines) + "\n")
    return 0


def first_setup(data: dict) -> bool:
    """An interrupted first setup still needs to connect the tools."""
    return not (settings.config_home() / "config.json").exists() or data.get("setup_unfinished") is True


def runs_server_here(data: dict) -> bool:
    """False on a machine set up with --server-url. An SSH tunnel has a loopback URL too, so the URL alone cannot tell."""
    return not data.get("server_url") or (not data.get("server_elsewhere")
                                         and urlsplit(data["server_url"]).hostname in LOOPBACK)


def mark_setup_unfinished(unfinished: bool) -> None:
    """The next setup counts as a first setup while this is on. A machine without a config has nothing to mark."""
    path = settings.config_home() / "config.json"
    data = read_config()
    if not path.exists() or bool(data.get("setup_unfinished")) == unfinished:
        return
    data.pop("setup_unfinished", None)
    _write_config(path, {**data, "setup_unfinished": True} if unfinished else data)
