"""Install and remove the current user's server and nightly backup services."""

import getpass
import hashlib
import http.client
import json
import os
import plistlib
import socket
import subprocess
import sys
import time
import unicodedata
import urllib.request
from importlib.resources import files
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from .. import proc
from ..client import settings
from ..server import auth, paths

UNITS = ("bd-lite-server.service", "bd-lite-backup.service", "bd-lite-backup.timer")
# Older versions registered tasks under these plain file names.
TASK_FILES = ("BD_Lite_Server", "BD_Lite_Backup")
AGENTS = ("bd-lite.server", "bd-lite.backup")
PLATFORMS = ("linux", "win32", "darwin")
# An old server can take a while to exit, and a new one to bind the port.
PORT_WAIT_SECONDS = 15
SERVER_WAIT_SECONDS = 20
POLL_SECONDS = 0.5
PYTHON_IMAGES = ("python.exe", "pythonw.exe")


class ServiceError(Exception):
    """A service step that cannot finish. The message says what to fix."""


def _run(runner, command, *, check=True, env=None):
    """Run a service manager without opening a console window."""
    extra = {} if env is None else {"env": env}
    done = runner(command, check=False, capture_output=True, text=True, errors="replace", creationflags=proc.NO_WINDOW,
                  **extra)
    if check and done.returncode != 0:
        raise ServiceError(proc.failure_text(command, done))
    return done


def task_names() -> tuple[str, str]:
    """Registered names stay distinct even when account names match or clean to the same value."""
    user = "".join("_" if char in '\\/:*?"<>|' or unicodedata.category(char) == "Cc" else char
                   for char in getpass.getuser())
    home = os.path.normcase(os.path.abspath(settings.config_home()))
    identity = hashlib.sha256(home.encode("utf-8")).hexdigest()[:8]
    return (f"{TASK_FILES[0]}_{user}_{identity}", f"{TASK_FILES[1]}_{user}_{identity}")


def _launcher_path(task: str) -> Path:
    return settings.config_home() / "autostart" / (task + ".vbs")


def _owns_old_task(runner, task: str) -> bool:
    """True only when the old task starts this user's own launcher. An unreadable task counts as another user's."""
    done = runner(["schtasks", "/Query", "/TN", task, "/XML"], check=False,
                  capture_output=True, creationflags=proc.NO_WINDOW)
    if done.returncode != 0:
        return False
    expected = os.path.normcase(f'//B //Nologo "{_launcher_path(task)}"')
    # schtasks can claim UTF-16 while emitting the console code page.
    for encoding in ("utf-16", "oem", "mbcs", "utf-8"):
        try:
            root = ElementTree.fromstring(done.stdout.decode(encoding).strip("\ufeff\r\n "))
        except (LookupError, UnicodeError, ElementTree.ParseError):
            continue
        actions = root.findall("./{*}Actions/{*}Exec")
        if len(actions) == 1:
            arguments = actions[0].findall("{*}Arguments")
            if len(arguments) == 1 and os.path.normcase(arguments[0].text or "") == expected:
                return True
    return False


def _job_task_names(runner, job: int) -> tuple[str, ...]:
    old = TASK_FILES[job]
    return (task_names()[job], old) if _owns_old_task(runner, old) else (task_names()[job],)


def health_url() -> str:
    """The health check URL of this user's server."""
    return f"http://127.0.0.1:{settings.server_port()}/api/health"


def port_taken() -> bool:
    """True while something accepts connections on the server port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", settings.server_port())) == 0


def _answered_home(url: str) -> str:
    try:
        # With a token the server hides its home from callers without it.
        token = auth.read_token()
        request = urllib.request.Request(url + "/api/health", headers={"Authorization": f"Bearer {token}"} if token else {})
        with urllib.request.urlopen(request, timeout=2) as response:
            body = json.load(response)
        home = body.get("home") if isinstance(body, dict) else None
        return home if isinstance(home, str) else ""
    # A program that does not speak HTTP raises HTTPException, which is no OSError.
    except (OSError, ValueError, http.client.HTTPException):
        return ""


def _is_own_home(home: str) -> bool:
    try:
        return Path(home).resolve() == paths.server_home().resolve()
    except (OSError, ValueError):
        return False


def own_server_answers(url: str) -> bool:
    """Match server homes so another user's server cannot keep a stale port."""
    home = _answered_home(url)
    return bool(home) and _is_own_home(home)


def server_answers() -> bool:
    """True when the server answers its health check."""
    try:
        with urllib.request.urlopen(health_url(), timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def _listener_pid(runner) -> str:
    """Return the pid listening on the server port on Windows, or "" when netstat shows none."""
    wildcard = ""
    for line in _run(runner, ["netstat", "-ano", "-p", "tcp"], check=False).stdout.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[2] == "0.0.0.0:0" and parts[-1].isdigit():
            if parts[1] == f"127.0.0.1:{settings.server_port()}":
                return parts[-1]
            if parts[1] == f"0.0.0.0:{settings.server_port()}":
                wildcard = parts[-1]
    return wildcard


def _image_name(runner, pid: str) -> str:
    """Return the executable name of a Windows pid, or "" when tasklist finds none."""
    line = _run(runner, ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], check=False).stdout.strip()
    return line.split(",")[0].strip('"') if line.startswith('"') else ""


def _port_holder(runner, platform: str) -> str:
    """Name the process holding the server port, or "" when the OS tool cannot say."""
    try:
        if platform == "win32":
            pid = _listener_pid(runner)
            return f"pid {pid} ({_image_name(runner, pid)})" if pid else ""
        if platform == "darwin":
            command = ["lsof", "-nP", f"-iTCP:{settings.server_port()}", "-sTCP:LISTEN"]
            return " ".join(_run(runner, command, check=False).stdout.split()[9:])
        return " ".join(_run(runner, ["ss", "-H", "-ltnp", f"sport = :{settings.server_port()}"], check=False).stdout.split())
    except OSError:
        return ""


def _wait_for_port_free(runner, platform: str, limit: float) -> None:
    """Wait for the old server to let go of the port, and name its holder when it does not."""
    deadline = time.monotonic() + limit
    while port_taken():
        if time.monotonic() >= deadline:
            holder = _port_holder(runner, platform) or "a process that cannot be named"
            raise ServiceError(f"port {settings.server_port()} is still in use after {limit:g} s by {holder}. "
                               "Stop it, then try again.")
        time.sleep(POLL_SECONDS)


def _wait_for_server(limit: float) -> None:
    """Wait until the server answers its health check, or fail with the log to read."""
    deadline = time.monotonic() + limit
    while not server_answers():
        if time.monotonic() >= deadline:
            raise ServiceError(f"server does not answer on {health_url()} after {limit:g} s. "
                               "Read its log, then try again.")
        time.sleep(POLL_SECONDS)


def _runs_own_server(runner, pid: str) -> bool:
    """An owner that cannot be read counts as another user's."""
    script = (f"$ErrorActionPreference = 'Stop'; $process = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; "
              "if ($process.CommandLine -match 'bd_lite\\.server\\.serve|bd-lite-server' -and "
              "(Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid).Sid -eq "
              "[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value) { 'own' }")
    try:
        done = _run(runner, ["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=False,
                    env=proc.env_for_windows_powershell())
    except OSError:
        return False
    return done.returncode == 0 and done.stdout.strip() == "own"


def _stop_own_server_process(runner) -> None:
    """Windows: end this user's server process, since schtasks /End stops only the launcher.

    A server with an old token or a hung one names no home, so check its process owner too.
    Another user's server or another program on the port is left alone.
    """
    home = _answered_home(f"http://127.0.0.1:{settings.server_port()}")
    if home and not _is_own_home(home):
        return
    pid = _listener_pid(runner)
    if pid and _image_name(runner, pid).lower() in PYTHON_IMAGES:
        if not home and not _runs_own_server(runner, pid):
            return
        _run(runner, ["taskkill", "/PID", pid, "/F"], check=False)


def _render(name: str, values: dict[str, str]) -> str:
    """Fill package templates without interpreting platform braces or percent signs."""
    text = files(__package__).joinpath(name).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("@" + key + "@", value)
    return text


def _write(path: Path, text: str, encoding="utf-8") -> None:
    """Keep unchanged files intact on repeated installs."""
    content = text.encode(encoding)
    if path.exists() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _unit_dir() -> Path:
    """Return the systemd user unit directory."""
    return Path.home() / ".config" / "systemd" / "user"


def _systemd(value: str) -> str:
    """Escape literal values inside quoted systemd directives."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def _unit_path(value: str) -> str:
    """Escape specifiers in an EnvironmentFile path."""
    # EnvironmentFile expands percent specifiers but takes spaces and backslashes literally.
    return value.replace("%", "%%")


def _install_linux(runner, port_wait: float) -> None:
    """Write user units, stop the old server, wait for its port, then start the services."""
    values = {"PYTHON": _systemd(sys.executable), "SERVER_HOME": _systemd(str(paths.server_home())),
              "CONFIG_HOME": _systemd(str(settings.config_home())),
              # systemd ignores a relative EnvironmentFile path.
              "CONFIG_PATH": _unit_path(str(settings.config_home().absolute()))}
    for name in UNITS:
        _write(_unit_dir() / name, _render(name, values))
    _run(runner, ["systemctl", "--user", "daemon-reload"])
    # A failed unit from an earlier try refuses to start until it is reset.
    _run(runner, ["systemctl", "--user", "reset-failed", UNITS[0]], check=False)
    _run(runner, ["systemctl", "--user", "stop", UNITS[0]], check=False)
    _wait_for_port_free(runner, "linux", port_wait)
    _run(runner, ["systemctl", "--user", "enable", "--now", UNITS[0], UNITS[2]])


def linger_hint(runner) -> list[str]:
    """Without a desktop and without linger, systemd stops the user's services at logout, so say how to keep them."""
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return []
    user = getpass.getuser()
    try:
        linger = _run(runner, ["loginctl", "show-user", user, "-p", "Linger", "--value"], check=False).stdout.strip()
    except OSError:
        linger = ""
    if linger == "yes":
        return []
    return [f"warning: run `loginctl enable-linger {user}` so the server runs without a login."]


def _vbs(value: str) -> str:
    """Escape a value embedded in a VBScript string."""
    return value.replace('"', '""').replace("\r", "").replace("\n", "")


def _launcher_variable(path: Path, variable: str) -> str:
    """The variable in the launcher an earlier setup wrote."""
    try:
        text = path.read_text(encoding="utf-16")
    except FileNotFoundError:
        return ""
    prefix = f'shell.Environment("Process")("{variable}") = "'
    for line in text.splitlines():
        if line.startswith(prefix) and line.endswith('"'):
            return line[len(prefix):-1].replace('""', '"')
    return ""


def _install_windows(runner, port_wait: float) -> None:
    """Register hidden tasks, stop the old server, wait for its port, then start the server."""
    autostart = settings.config_home() / "autostart"
    pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
    names = task_names()
    for task, name in zip(TASK_FILES, names):
        mode = "serve" if task == TASK_FILES[0] else "backup"
        launcher = _launcher_path(task)
        values = {"PYTHONW": _vbs(pythonw), "COMMAND": mode,
                  "WAIT": "False" if mode == "serve" else "True",
                  "SERVER_HOME": _vbs(str(paths.server_home())),
                  "CONFIG_HOME": _vbs(str(settings.config_home())),
                  "ANCESTORS": _vbs(os.environ.get("BD_LITE_FRAME_ANCESTORS", _launcher_variable(launcher, "BD_LITE_FRAME_ANCESTORS"))),
                  "HOSTS": _vbs((os.environ.get("BD_LITE_ALLOWED_HOSTS") or _launcher_variable(launcher, "BD_LITE_ALLOWED_HOSTS")))}
        _write(launcher, _render("launcher.vbs", values), "utf-16")
        xml = autostart / (task + ".xml")
        _write(xml, _render(task + ".xml", {
            "USER": escape(getpass.getuser()), "LAUNCHER": escape(str(launcher)),
            "WSCRIPT": escape(str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "wscript.exe")),
        }), "utf-16")
        _run(runner, ["schtasks", "/Create", "/TN", name, "/XML", str(xml), "/F"])
    for task in TASK_FILES:
        if _owns_old_task(runner, task):
            _run(runner, ["schtasks", "/Delete", "/TN", task, "/F"])
    _run(runner, ["schtasks", "/End", "/TN", names[0]], check=False)
    _stop_own_server_process(runner)
    _wait_for_port_free(runner, "win32", port_wait)
    _run(runner, ["schtasks", "/Run", "/TN", names[0]])


def _agent_dir() -> Path:
    """Return the launchd user agent directory."""
    return Path.home() / "Library" / "LaunchAgents"


def _domain() -> str:
    """The launchd domain of this user's GUI session."""
    return f"gui/{os.getuid()}"


def _agent_variable(path: Path, variable: str) -> str:
    """The variable in the agent an earlier setup wrote."""
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return ""
    return plistlib.loads(content).get("EnvironmentVariables", {}).get(variable, "")


def _install_darwin(runner, port_wait: float) -> None:
    """Write launchd agents, unload the old ones, wait for the port, then load both."""
    values = {"PYTHON": escape(sys.executable), "SERVER_HOME": escape(str(paths.server_home())),
              "CONFIG_HOME": escape(str(settings.config_home())),
              "ANCESTORS": escape(os.environ.get("BD_LITE_FRAME_ANCESTORS",
                                        _agent_variable(_agent_dir() / (AGENTS[0] + ".plist"), "BD_LITE_FRAME_ANCESTORS"))),
              "HOSTS": escape((os.environ.get("BD_LITE_ALLOWED_HOSTS") or
                               _agent_variable(_agent_dir() / (AGENTS[0] + ".plist"), "BD_LITE_ALLOWED_HOSTS")))}
    (paths.server_home() / "logs").mkdir(parents=True, exist_ok=True)
    for label in AGENTS:
        _write(_agent_dir() / (label + ".plist"), _render(label + ".plist", values))
        # bootstrap refuses a label that is still loaded, so a rerun unloads first.
        _run(runner, ["launchctl", "bootout", f"{_domain()}/{label}"], check=False)
    _wait_for_port_free(runner, "darwin", port_wait)
    for label in AGENTS:
        _run(runner, ["launchctl", "bootstrap", _domain(), str(_agent_dir() / (label + ".plist"))])


def _check_platform(platform: str) -> None:
    if platform not in PLATFORMS:
        raise ValueError(f"services are not supported on {platform}")


def server_service_missing(platform=None) -> str:
    """Return why the server service file is missing, or an empty string when it exists."""
    platform = platform or sys.platform
    _check_platform(platform)
    if platform == "linux":
        service = _unit_dir() / UNITS[0]
    elif platform == "darwin":
        service = _agent_dir() / (AGENTS[0] + ".plist")
    else:
        service = _launcher_path(TASK_FILES[0])
    return "" if service.is_file() else f"no server service file at {service}"


def stop_server(*, platform=None, runner=None, port_wait: float = PORT_WAIT_SECONDS) -> None:
    """Stop this user's server service and wait until its port is free.

    Raises ServiceError when the port stays taken, for example by a server started by hand.
    """
    platform = platform or sys.platform
    runner = runner or subprocess.run
    _check_platform(platform)
    if platform == "win32":
        for name in _job_task_names(runner, 0):
            _run(runner, ["schtasks", "/End", "/TN", name], check=False)
        _stop_own_server_process(runner)
    elif platform == "linux":
        _run(runner, ["systemctl", "--user", "stop", UNITS[0]], check=False)
    else:
        # A loaded agent with KeepAlive comes back after a kill, so unload it. start_server loads it again.
        _run(runner, ["launchctl", "bootout", f"{_domain()}/{AGENTS[0]}"], check=False)
    _wait_for_port_free(runner, platform, port_wait)


def _backup_launcher_pids(runner) -> list[str]:
    """Match the launcher inside PowerShell so the console code page cannot mangle its path."""
    launcher = str(_launcher_path(TASK_FILES[1]))
    for quote in "'‘’‚‛":
        launcher = launcher.replace(quote, quote * 2)
    script = ("$ErrorActionPreference = 'Stop'; $launcher = '" + launcher + "'.ToLower(); "
              "Get-CimInstance Win32_Process -Filter 'Name=''wscript.exe''' | "
              "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($launcher) } | "
              "ForEach-Object { $_.ProcessId }")
    try:
        done = _run(runner, ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                    env=proc.env_for_windows_powershell())
    except (OSError, ServiceError) as error:
        raise ServiceError(f"cannot check for a running backup: {error}") from error
    return [line.strip() for line in done.stdout.splitlines() if line.strip().isdigit()]


def stop_backup(*, platform=None, runner=None) -> None:
    """Stop a running backup so uv can replace the tool venv.

    Windows must kill the launcher tree before /End leaves pythonw without a parent to find it by.
    """
    platform = platform or sys.platform
    runner = runner or subprocess.run
    _check_platform(platform)
    if platform == "win32":
        try:
            for pid in _backup_launcher_pids(runner):
                _run(runner, ["taskkill", "/PID", pid, "/T", "/F"], check=False)
        finally:
            for name in _job_task_names(runner, 1):
                _run(runner, ["schtasks", "/End", "/TN", name], check=False)
    elif platform == "linux":
        _run(runner, ["systemctl", "--user", "stop", UNITS[1]], check=False)
    else:
        _run(runner, ["launchctl", "kill", "SIGTERM", f"{_domain()}/{AGENTS[1]}"], check=False)


def start_server(*, platform=None, runner=None, server_wait: float = SERVER_WAIT_SECONDS) -> None:
    """Start this user's server service and wait until it answers its health check."""
    platform = platform or sys.platform
    runner = runner or subprocess.run
    _check_platform(platform)
    if platform == "win32":
        try:
            _run(runner, ["schtasks", "/Run", "/TN", task_names()[0]])
        except ServiceError:
            if not _owns_old_task(runner, TASK_FILES[0]):
                raise
            _run(runner, ["schtasks", "/Run", "/TN", TASK_FILES[0]])
    elif platform == "linux":
        _run(runner, ["systemctl", "--user", "start", UNITS[0]])
    else:
        # bootstrap fails while the agent is still loaded, and kickstart starts it in both cases.
        _run(runner, ["launchctl", "bootstrap", _domain(), str(_agent_dir() / (AGENTS[0] + ".plist"))], check=False)
        _run(runner, ["launchctl", "kickstart", f"{_domain()}/{AGENTS[0]}"])
    _wait_for_server(server_wait)


def install(*, platform=None, runner=None, port_wait: float = PORT_WAIT_SECONDS,
            server_wait: float = SERVER_WAIT_SECONDS) -> list[str]:
    """Install this user's server and the nightly backup. The backup needs no backup.env: it keeps a local copy."""
    platform = platform or sys.platform
    runner = runner or subprocess.run
    _check_platform(platform)
    hints = []
    if platform == "win32":
        _install_windows(runner, port_wait)
    elif platform == "darwin":
        _install_darwin(runner, port_wait)
    else:
        _install_linux(runner, port_wait)
        hints = linger_hint(runner)
    _wait_for_server(server_wait)
    return ["Services installed.", *hints]


def remove(*, platform=None, runner=None, port_wait: float = PORT_WAIT_SECONDS) -> list[str]:
    """Stop and unregister services, keeping configuration and server data."""
    platform = platform or sys.platform
    runner = runner or subprocess.run
    warnings = []
    if platform == "win32":
        # A running backup talks to the server, so end it before taking the server away.
        try:
            stop_backup(platform=platform, runner=runner)
        except ServiceError as error:
            warnings.append(f"warning: {error}")
        try:
            stop_server(platform=platform, runner=runner, port_wait=port_wait)
        except ServiceError:
            holder = _port_holder(runner, platform) or "a process that cannot be named"
            warnings.append(f"warning: port {settings.server_port()} is still in use by {holder}. "
                            "If that is your own bd-lite server, end it before you remove bd-lite, "
                            'or uv fails with "Access is denied". '
                            "Leave another program or another user's server alone.")
        for job, task in enumerate(TASK_FILES):
            for name in _job_task_names(runner, job):
                _run(runner, ["schtasks", "/Delete", "/TN", name, "/F"], check=False)
            for suffix in (".xml", ".vbs"):
                (settings.config_home() / "autostart" / (task + suffix)).unlink(missing_ok=True)
    elif platform == "linux":
        _run(runner, ["systemctl", "--user", "disable", "--now", UNITS[0], UNITS[2]], check=False)
        _run(runner, ["systemctl", "--user", "stop", UNITS[1]], check=False)
        for name in UNITS:
            (_unit_dir() / name).unlink(missing_ok=True)
        _run(runner, ["systemctl", "--user", "daemon-reload"])
    elif platform == "darwin":
        for label in AGENTS:
            _run(runner, ["launchctl", "bootout", f"{_domain()}/{label}"], check=False)
            (_agent_dir() / (label + ".plist")).unlink(missing_ok=True)
    else:
        raise ValueError(f"services are not supported on {platform}")
    return ["Services removed.", *warnings]
