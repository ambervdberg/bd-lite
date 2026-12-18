"""How `bd-lite setup` puts bd-lite's own bd first on PATH, and how `bd-lite uninstall` takes it off again.

The commands live in the uv tool venv. Setup links them into `settings.bin_dir()`, which goes first on PATH, so a
beads bd elsewhere on PATH loses. Windows gets copies, since its uv launchers carry the venv python's full path.
"""

import ntpath
import os
import shutil
import sys
import sysconfig
from pathlib import Path

from ..client import settings
from . import locked_commands
from .locked_commands import COMMANDS

# The line the old setup script wrote, so a rerun and uninstall find it on machines set up before.
PROFILE_LINE = 'export PATH="$HOME/.bd-lite/bin:$PATH"'
WINDOWS_ENTRY = r"%USERPROFILE%\.bd-lite\bin"
WINDOWS_SUFFIXES = (".exe", ".cmd", ".bat", ".com", "")


class PathError(Exception):
    """A PATH problem setup cannot fix on its own. The message says what to do."""


def scripts_dir() -> Path:
    """The folder of this install's commands, inside the uv tool venv."""
    return Path(sysconfig.get_path("scripts"))


def command_names(platform: str) -> list[str]:
    return [name + ".exe" for name in COMMANDS] if platform == "win32" else list(COMMANDS)


def link_commands(platform: str = sys.platform, source: Path | None = None) -> list[str]:
    """Link or copy the commands into the bin folder. Returns the names it changed. A rerun changes nothing."""
    if platform == "win32":
        locked_commands.delete_moved_files()
    source = source or scripts_dir()
    target = settings.bin_dir()
    target.mkdir(parents=True, exist_ok=True)
    changed = []
    for name in command_names(platform):
        origin, link = source / name, target / name
        if not origin.is_file():
            raise PathError(f"{origin} is missing. Install with `uv tool install bd-lite`, then run setup again.")
        if platform == "win32":
            if link.is_file() and link.read_bytes() == origin.read_bytes():
                continue
            try:
                shutil.copy2(origin, link)
            except PermissionError:
                try:
                    locked_commands.move_aside(link)
                    shutil.copy2(origin, link)
                except OSError as error:
                    if locked_commands.is_own_file(link):
                        raise PathError(f"{link} runs this setup, so setup cannot replace it. Run {origin} setup instead.") from error
                    raise PathError(f"{link} is in use ({error}). Close running bd calls, then run setup again.") from error
        else:
            if link.is_symlink() and link.resolve() == origin.resolve():
                continue
            link.unlink(missing_ok=True)
            link.symlink_to(origin)
        changed.append(name)
    return changed


def unlink_commands(platform: str = sys.platform) -> list[Path]:
    """Remove the commands from the bin folder, and the folder when nothing else is in it."""
    if platform == "win32":
        return _unlink_windows_commands()
    target = settings.bin_dir()
    for name in command_names(platform):
        (target / name).unlink(missing_ok=True)
    if target.is_dir() and not any(target.iterdir()):
        target.rmdir()
    return []


def _unlink_windows_commands() -> list[Path]:
    held = locked_commands.delete_moved_files()
    target = settings.bin_dir()
    for name in command_names("win32"):
        path = target / name
        own = locked_commands.is_own_file(path)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            try:
                moved = locked_commands.move_aside(path)
            except OSError:
                if not own:
                    held.append(path)
            else:
                # Our launcher releases this file on exit, so it needs no manual cleanup.
                if not own:
                    held.append(moved)
    if target.is_dir() and not any(target.iterdir()):
        try:
            target.rmdir()
        except OSError:
            held.append(target)
    return held


def login_shell() -> str:
    """The user's login shell from the passwd entry, which a desktop terminal's $SHELL may not match."""
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_shell
    except KeyError:
        # A container user can lack a passwd entry.
        return os.environ.get("SHELL", "")


def profile_files(platform: str, home: Path) -> list[Path]:
    """The login files that set PATH. bash reads ~/.bash_profile instead of ~/.profile when it exists."""
    if platform == "darwin":
        return [home / ".zprofile"]
    files = [home / ".profile"]
    if (home / ".bash_profile").exists():
        files.append(home / ".bash_profile")
    if platform == "linux":
        shell = Path(login_shell()).name
        if shell == "zsh":
            files.append(home / ".zprofile")
        elif shell == "fish":
            files.append(home / ".config/fish/conf.d/bd-lite.fish")
    return files


def profile_line() -> str:
    """The PATH line. A custom BD_LITE_CONFIG_HOME gets its full path."""
    if settings.bin_dir() == Path.home() / ".bd-lite" / "bin":
        return PROFILE_LINE
    return f'export PATH="{settings.bin_dir()}:$PATH"'


def add_to_profiles(platform: str) -> list[Path]:
    """Append the PATH line to each login file that lacks it. Returns the files it changed."""
    changed = []
    for path in profile_files(platform, Path.home()):
        line = profile_line()
        if path.suffix == ".fish":
            bin_dir = "$HOME/.bd-lite/bin" if settings.bin_dir() == Path.home() / ".bd-lite/bin" else str(settings.bin_dir())
            line = f'fish_add_path --global --move --path "{bin_dir}"'
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if line in text.splitlines():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + ("" if not text or text.endswith("\n") else "\n") + line + "\n", encoding="utf-8")
        changed.append(path)
    return changed


def remove_from_profiles(platform: str) -> list[Path]:
    """Remove the PATH line from each login file. Returns the files it changed."""
    line = profile_line()
    changed = []
    home = Path.home()
    for path in (home / ".profile", home / ".bash_profile", home / ".zprofile"):
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [entry for entry in lines if entry.rstrip("\r\n") != line]
        if kept != lines:
            path.write_text("".join(kept), encoding="utf-8")
            changed.append(path)
    fish = home / ".config/fish/conf.d/bd-lite.fish"
    if fish.exists():
        fish.unlink()
        changed.append(fish)
    return changed


class WindowsRegistry:
    """The user and machine PATH values in the Windows registry. Tests pass a fake with the same methods."""

    def read_user(self) -> str:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            try:
                # Raw value: expanding %VARS% and writing that back would freeze them.
                return str(winreg.QueryValueEx(key, "Path")[0])
            except FileNotFoundError:
                return ""

    def write_user(self, value: str) -> None:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ, value)
        _broadcast_environment_change()

    def read_machine(self) -> str:
        import winreg
        name = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, name) as key:
            return str(winreg.QueryValueEx(key, "Path")[0])


def _broadcast_environment_change() -> None:
    """Tell running programs the environment changed, so new shells started from Explorer see the new PATH."""
    import ctypes
    hwnd_broadcast, wm_settingchange, smto_abortifhung = 0xFFFF, 0x001A, 0x0002
    result = ctypes.c_ulong()
    ctypes.windll.user32.SendMessageTimeoutW(hwnd_broadcast, wm_settingchange, 0, "Environment",
                                             smto_abortifhung, 5000, ctypes.byref(result))


def _windows_entry() -> str:
    return WINDOWS_ENTRY if settings.bin_dir() == Path.home() / ".bd-lite" / "bin" else str(settings.bin_dir())


def _same_folder(entry: str, folder: Path) -> bool:
    # ntpath, so the Windows rules (%VARS%, any case, either slash) hold in tests on Linux too.
    expanded = ntpath.expandvars(entry).rstrip("\\/")
    return bool(expanded) and ntpath.normcase(expanded) == ntpath.normcase(str(folder))


def machine_path_bd(registry) -> str:
    """The first machine PATH folder with a bd in it. Windows puts the machine PATH first, so that bd would win."""
    for entry in registry.read_machine().split(";"):
        folder = ntpath.expandvars(entry.strip())
        if folder and any(Path(folder, "bd" + suffix).is_file() for suffix in WINDOWS_SUFFIXES):
            return folder
    return ""


def check_machine_path(registry) -> None:
    """Refuse before any change when a bd on the machine PATH would win over the user PATH."""
    folder = machine_path_bd(registry)
    if folder:
        raise PathError(f"{folder} on the machine PATH holds a bd that wins over the user PATH. "
                        "Remove it from the machine PATH, then run setup again.")


def put_first_on_user_path(registry) -> bool:
    """Put the bin folder first on the user PATH. Returns False when it was first already."""
    parts = [part for part in registry.read_user().split(";") if part]
    rest = [part for part in parts if not _same_folder(part, settings.bin_dir())]
    if parts and _same_folder(parts[0], settings.bin_dir()) and len(rest) == len(parts) - 1:
        return False
    registry.write_user(";".join([_windows_entry(), *rest]))
    return True


def remove_from_user_path(registry) -> bool:
    """Take the bin folder off the user PATH. Returns False when it was not there."""
    parts = [part for part in registry.read_user().split(";") if part]
    rest = [part for part in parts if not _same_folder(part, settings.bin_dir())]
    if len(rest) == len(parts):
        return False
    registry.write_user(";".join(rest))
    return True
