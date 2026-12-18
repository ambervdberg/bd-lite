"""Nightly backup: a SQLite copy of tracker.db plus each repo's beads JSONL, kept in BD_LITE_HOME/backups.

The server writes the copy (write_snapshot, behind POST /api/admin/backup) because only the server opens
tracker.db. The `backup` command asks for it over HTTP, sends the folder to the targets set in backup.env
and prunes old days. The local copy needs no account. The JSONL lets a repo go back into beads even when
tracker.db is lost (wiki/src/content/docs/guides/restore.md). Each run writes last-backup.json, which
`bd-lite status` shows, and a failure runs NOTIFY_COMMAND from backup.env, since nobody reads a 03:30 log.
"""

import importlib.util
import json
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from threading import Lock

from ..client.api import Api, Unreachable
from ..proc import NO_WINDOW
from . import auth, backup_targets, clock, jsonl, paths

KEEP_DAYS = 7
FOLDER_KEY = "BACKUP_FOLDER"
NOTIFY_KEY = "NOTIFY_COMMAND"
NOTIFY_TIMEOUT = 30
STATUS_FILE = "last-backup.json"
# A run started late by the scheduler can beat the server, so it waits up to 5 minutes.
SERVER_RETRIES = 30
SERVER_PAUSE = 10
DAY_FOLDER = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
PREVIOUS_FOLDER = re.compile(r"\.([0-9]{4}-[0-9]{2}-[0-9]{2})\.previous")
UPLOAD_DIR = re.compile(r"\.backup-upload-[a-zA-Z0-9_]+")
_snapshot_lock = Lock()


class BackupError(Exception):
    """A backup step that cannot go on. The message says what is missing."""


class BackupBusy(BackupError):
    """Another backup command holds the publish lock."""


def previous_snapshot(folder: Path) -> Path:
    return folder.with_name(f".{folder.name}.previous")


def write_snapshot(source: sqlite3.Connection, folder: Path, upload_folder: Path | None = None) -> None:
    """Build the whole snapshot before replacing the day folder, with a private copy for targets if requested."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with _snapshot_lock:
        # A retry after a lost reply uses the same private path. It only exists after a complete publish.
        if upload_folder is not None and upload_folder.is_dir() and not upload_folder.is_symlink():
            return
        with tempfile.TemporaryDirectory(prefix=".staging-", dir=folder.parent) as temp:
            staged = Path(temp)
            _build_snapshot(source, staged)
            _replace_snapshot(staged, folder)
        if upload_folder is not None:
            with tempfile.TemporaryDirectory(prefix=".staging-", dir=upload_folder.parent) as temp:
                copy = Path(temp) / folder.name
                shutil.copytree(folder, copy)
                copy.rename(upload_folder)


def _build_snapshot(source: sqlite3.Connection, folder: Path) -> None:
    with closing(sqlite3.connect(folder / "tracker.db")) as copy:
        source.backup(copy)
        copy.row_factory = sqlite3.Row
        # Read from the copy, so the JSONL matches the backed up tracker.db exactly.
        for repo in copy.execute("SELECT name, prefix FROM repos ORDER BY name").fetchall():
            file_name = f"{repo['name']}.jsonl"
            target = folder / file_name
            # A name such as `C:` or `a:b` would leave the folder or write an NTFS stream on Windows.
            # Checked on the string: pathlib splits a drive off `C:.jsonl`, so the Path no longer shows the colon.
            if ":" in file_name or target.resolve().parent != folder.resolve():
                raise BackupError(f"repo name {repo['name']!r} cannot be a file name")
            if target.exists():
                raise BackupError(f"repo name {repo['name']!r} conflicts with another export")
            lines = jsonl.export_lines(copy, repo["prefix"], include_all=True)
            text = "".join(line + "\n" for line in lines)
            target.write_text(text, encoding="utf-8", newline="\n")


def _replace_snapshot(staged: Path, folder: Path) -> None:
    # A nonempty directory cannot be replaced in one rename. Keep the old copy until the new one is in place.
    previous = previous_snapshot(folder)
    if previous.exists():
        if folder.exists():
            shutil.rmtree(previous)
        else:
            previous.rename(folder)
    if folder.exists():
        folder.rename(previous)
    try:
        staged.rename(folder)
    except OSError:
        if previous.exists():
            previous.rename(folder)
        raise
    if previous.exists():
        shutil.rmtree(previous)


def snapshot_from_server(day: str, base_url: str | None = None, retries: int = SERVER_RETRIES,
                         pause: float = SERVER_PAUSE, sleep: Callable[[float], None] = time.sleep, *,
                         upload_dir: str | None = None) -> Path:
    """Ask the running server to write today's snapshot. Gives the folder it made."""
    # Imported here: serve imports backup through the command dispatch.
    from ..client import settings
    from .serve import DEFAULT_HOST

    url = base_url or f"http://{DEFAULT_HOST}:{settings.server_port()}"
    api = Api(url, auth.read_token())
    body = {"day": day}
    if upload_dir is not None:
        body["upload_dir"] = upload_dir
    for attempt in range(retries + 1):
        try:
            answer = api.post("/api/admin/backup", body)
            return Path(answer["folder"])
        except Unreachable:
            if attempt == retries:
                raise BackupError(f"server not answering at {url}") from None
            sleep(pause)


def prune_local(root: Path, keep: int, protect: Path | None = None) -> None:
    """Keep the newest `keep` days and their previous snapshots, plus `protect` and its previous."""
    if not root.exists():
        return
    days = sorted(p for p in root.iterdir() if p.is_dir() and DAY_FOLDER.fullmatch(p.name))
    for old in days[:-keep]:
        # A clock that runs behind can make this run's folder the oldest, and it may be the only good copy.
        if protect is None or old.resolve() != protect.resolve():
            shutil.rmtree(old)
    kept = {day.name for day in days[-keep:]}
    protected_previous = previous_snapshot(protect).resolve() if protect is not None else None
    for folder in root.iterdir():
        match = PREVIOUS_FOLDER.fullmatch(folder.name)
        if match and folder.is_dir() and match[1] not in kept and folder.resolve() != protected_previous:
            shutil.rmtree(folder)


def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of an env file. A missing file is empty."""
    if not path.exists():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        # Only a matching pair comes off, so a command value such as `x --to 'a b'` keeps its own quotes.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def notify_command_args(command: str, text: str, windows: bool = os.name == "nt") -> list[str]:
    """The NOTIFY_COMMAND line split into arguments, with `text` added as the last one."""
    if not windows:
        return [*shlex.split(command), text]
    # posix mode would eat the backslashes of a Windows path, so split the Windows way and drop the quotes.
    return [*(part.strip('"') for part in shlex.split(command, posix=False)), text]


def notify(text: str, run=None) -> bool:
    """Run NOTIFY_COMMAND from backup.env with `text`. Whether it ran and exited 0, never an exception."""
    run = run or subprocess.run
    try:
        command = read_env(paths.env_file()).get(NOTIFY_KEY, "")
        if not command:
            return False
        done = run(notify_command_args(command, text), capture_output=True, text=True,
                   timeout=NOTIFY_TIMEOUT, creationflags=NO_WINDOW)
        if done.returncode != 0:
            print(f"notify command exited {done.returncode}: {done.stderr.strip()}", file=sys.stderr)
        return done.returncode == 0
    except Exception as error:
        # A broken notifier must not hide the backup error it was reporting.
        print(f"notify command failed: {error}", file=sys.stderr)
        return False


def status_path() -> Path:
    return paths.backups_dir() / STATUS_FILE


def write_status(day: str, error: str | None, at: str) -> None:
    """Record how the last run went, for `bd-lite status`. Written whole, so a reader never sees half a file."""
    target = status_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{STATUS_FILE}.{os.getpid()}.tmp")
    temp.write_text(json.dumps({"ok": error is None, "day": day, "at": at, "error": error or ""}), encoding="utf-8")
    os.replace(temp, target)


def read_status() -> dict | None:
    """The last run's record, None before the first run. An unreadable file reads as a failure that says so."""
    try:
        data = json.loads(status_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        return {"ok": False, "day": "", "at": "", "error": f"cannot read {status_path()}: {error}"}
    if not isinstance(data, dict):
        return {"ok": False, "day": "", "at": "", "error": f"cannot read {status_path()}: not a JSON object"}
    return data


def send_to_folder(folder: Path, env: dict[str, str]) -> None:
    """Copy the day folder into BACKUP_FOLDER, such as a OneDrive, Dropbox or NAS folder, and keep 7 days there."""
    root = Path(env[FOLDER_KEY]).expanduser().resolve()
    if not root.is_dir():
        # A sync folder or NAS share that is not mounted must fail loudly, not grow a new local folder.
        raise BackupError(f"backup folder {root} does not exist")
    target = root / folder.name
    source_stat = folder.stat()
    try:
        target_stat = target.stat()
    except FileNotFoundError:
        target_stat = None
    if target_stat is not None and os.path.samestat(source_stat, target_stat):
        raise BackupError(f"BACKUP_FOLDER points to the local snapshot {folder}; choose a different folder")
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(folder, target)
    prune_local(root, KEEP_DAYS, protect=target)


# Name, the backup.env key that turns the target on, and the sender. Run in this order.
TARGETS: tuple[tuple[str, str, Callable[[Path, dict[str, str]], None]], ...] = (
    ("folder", FOLDER_KEY, send_to_folder),
    ("azure", "AZURE_STORAGE_CONNECTION_STRING", backup_targets.send_azure),
    ("s3", "S3_BUCKET", backup_targets.send_s3),
    ("git", "GIT_REMOTE", backup_targets.send_git),
)


def missing_extras(env: dict[str, str]) -> list[str]:
    """Names of set targets whose extra package is missing, in target order."""
    missing = []
    for name, key, _ in TARGETS:
        if name not in backup_targets.EXTRA_MODULES or not env.get(key):
            continue
        try:
            spec = importlib.util.find_spec(backup_targets.EXTRA_MODULES[name])
        except (ModuleNotFoundError, ValueError):
            spec = None
        if spec is None:
            missing.append(name)
    return missing


def send_to_targets(folder: Path) -> list[str]:
    """Send `folder` to each target set in backup.env. Gives the names it reached.

    One failed target does not stop the others. Raises BackupError naming each failure after all have run.
    """
    env = read_env(paths.env_file())
    sent, failed = [], []
    for name, key, send in TARGETS:
        if not env.get(key):
            continue
        try:
            send(folder, env)
            sent.append(name)
        except Exception as error:
            failed.append(f"{name}: {error}")
    if failed:
        reached = f" (sent to {', '.join(sent)})" if sent else ""
        raise BackupError("; ".join(failed) + reached)
    return sent


@contextmanager
def _publish_lock() -> Generator[None]:
    """Keep local backup commands from writing the same target keys at the same time."""
    home = paths.server_home()
    home.mkdir(parents=True, exist_ok=True)
    # Keep the lock file: removing it could let two processes lock different files by the same name.
    with (home / "backup.lock").open("a+b") as handle:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as error:
            raise BackupBusy("another backup command is already running") from error
        yield


def main(today: date | None = None, alert: Callable[[str], bool] = notify,
         upload: Callable[[Path], list[str]] = send_to_targets, snapshot: Callable[[str], Path] | None = None,
         now: Callable[[], str] = clock.now) -> int:
    """The `bd-lite-server backup` command."""
    day = (today or date.today()).isoformat()
    try:
        with _publish_lock():
            try:
                with tempfile.TemporaryDirectory(prefix=".backup-upload-", dir=paths.server_home()) as temp:
                    if snapshot is None:
                        folder = snapshot_from_server(day, upload_dir=Path(temp).name)
                        upload_folder = Path(temp) / day
                        if not upload_folder.is_dir():
                            raise BackupError("the server did not create an upload copy, restart the backup with the current server")
                    else:
                        folder = upload_folder = snapshot(day)
                    try:
                        sent = upload(upload_folder)
                    finally:
                        prune_local(folder.parent, KEEP_DAYS, protect=folder)
            except Exception as error:
                write_status(day, str(error), now())
                raise
            write_status(day, None, now())
    except BackupBusy as error:
        print(f"bd-lite backup: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        message = f"bd-lite backup failed on {socket.gethostname()}: {error}"
        print(message, file=sys.stderr)
        alert(message)
        return 1
    print(f"backup written to {folder}" + (f" and sent to {', '.join(sent)}" if sent else ""))
    return 0
