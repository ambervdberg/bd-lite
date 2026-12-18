"""`bd-lite-server restore-backup <file>`: put a backup tracker.db in place of the live one.

The server is the only writer of tracker.db, so the restore stops it first and starts it again after.
The current files move aside with a `.before-restore-<stamp>` suffix, so a restore can be undone by hand.
"""

import os
import shutil
import sqlite3
import stat
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import services
from ..client.api import Api, ApiError, Unreachable
from ..client import settings
from . import auth, paths, schema

# The tables a restore needs to call a file a tracker DB. Counted and shown before the user says yes.
COUNTED = ("repos", "issues", "comments", "deps", "events")
DB_FILES = ("tracker.db", "tracker.db-wal", "tracker.db-shm")


class RestoreError(Exception):
    """The backup cannot be restored, or a step failed. The message says why."""


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    schema: int
    counts: dict[str, int]
    repos: list[tuple[str, int]]


def backup_file(argument: str) -> Path:
    """The tracker.db a restore argument names: the file itself or a backup day folder holding one."""
    path = Path(argument)
    return path / "tracker.db" if path.is_dir() else path


def check_backup(path: Path) -> BackupInfo:
    """Open `path` read only and check it is a tracker DB this bd-lite can serve. Raises RestoreError."""
    if not path.is_file():
        raise RestoreError(f"no backup file at {path}")
    if path.resolve() == paths.db_path().resolve():
        raise RestoreError(f"{path} is the live tracker.db, not a backup")
    wal = path.with_name(path.name + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        # The check reads and the restore copies the main file only, so writes still in the -wal would be lost.
        raise RestoreError(f"{wal} holds writes that are not in {path} yet. Use a copy made by "
                           "`bd-lite-server backup`, which has no -wal file.")
    # immutable: never writes a -wal or -shm file next to the backup, and never takes a lock.
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    except sqlite3.Error as error:
        raise RestoreError(f"cannot open {path}: {error}") from None
    try:
        check = conn.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise RestoreError(f"{path} fails the SQLite check: {check}")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > schema.SCHEMA_VERSION:
            raise RestoreError(f"{path} is schema {version}, made by a newer bd-lite (this one is schema "
                               f"{schema.SCHEMA_VERSION}). Upgrade bd-lite first.")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = [name for name in COUNTED if name not in tables]
        if version < 1 or missing:
            raise RestoreError(f"{path} is no bd-lite tracker DB (schema {version}, missing tables: "
                               f"{', '.join(missing) or 'none'})")
        counts = {name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in COUNTED}
        repos = conn.execute("SELECT r.name, count(i.id) FROM repos r LEFT JOIN issues i ON i.prefix = r.prefix "
                             "GROUP BY r.name ORDER BY r.name").fetchall()
    except sqlite3.DatabaseError as error:
        raise RestoreError(f"{path} is no readable SQLite DB: {error}") from None
    finally:
        conn.close()
    return BackupInfo(path, version, counts, [(name, count) for name, count in repos])


def describe(info: BackupInfo) -> str:
    lines = [f"backup: {info.path}", f"schema: {info.schema}"]
    lines += [f"{name}: {count}" for name, count in info.counts.items()]
    lines += [f"  {name}: {count} issues" for name, count in info.repos]
    return "\n".join(lines)


def server_home_mismatch(url: str) -> str:
    """Why this restore must not go on against the running server, or "" when it may.

    A server with another BD_LITE_HOME would keep running on its own DB while the restore swaps a file
    it never reads.
    """
    try:
        home = Api(url, auth.read_token()).get("/api/health").get("home", "")
    except Unreachable:
        return ""
    except ApiError as error:
        return f"the server at {url} answered its health check with an error: {error.error}"
    ours = str(paths.server_home().resolve())
    if home and os.path.normcase(home) != os.path.normcase(ours):
        return f"the server at {url} uses {home}, but this restore would replace {paths.db_path()}"
    return ""


def put_in_place(backup: Path, stamp: str) -> list[Path]:
    """Stage the backup, move the current files aside, then install the backup as tracker.db."""
    db = paths.db_path()
    temp: Path | None = None
    moved = []
    try:
        with (
            backup.open("rb") as source,
            tempfile.NamedTemporaryFile(
                dir=db.parent, prefix="tracker.db.restore-", suffix=".tmp", delete=False
            ) as staged,
        ):
            temp = Path(staged.name)
            shutil.copyfileobj(source, staged)
        for name in DB_FILES:
            current = db.with_name(name)
            try:
                current.stat()
            except FileNotFoundError:
                continue
            aside = current.with_name(f"{name}.before-restore-{stamp}")
            os.replace(current, aside)
            moved.append((current, aside))
        os.replace(temp, db)
    except OSError as error:
        rollback_errors = []
        for current, aside in reversed(moved):
            try:
                os.replace(aside, current)
            except OSError as rollback_error:
                rollback_errors.append(f"cannot move {aside} back to {current}: {rollback_error}")
        try:
            if not stat.S_ISREG(db.stat().st_mode):
                rollback_errors.append(f"not a regular database file at {db}")
        except FileNotFoundError:
            rollback_errors.append(f"no database in place at {db}")
        except OSError as check_error:
            rollback_errors.append(f"cannot check database at {db}: {check_error}")
        cleanup_error = ""
        try:
            if temp is not None:
                temp.unlink(missing_ok=True)
        except OSError as cleanup:
            cleanup_error = f"\ncannot remove staged backup {temp}: {cleanup}"
        if rollback_errors:
            raise RestoreError("\n".join([str(error), *rollback_errors]) + cleanup_error) from error
        if cleanup_error:
            raise OSError(f"{error}{cleanup_error}") from error
        raise
    return [aside for _, aside in moved]


def main(argument: str, *, yes: bool = False, ask: Callable[[str], str] = input,
         stop: Callable[[], None] = services.stop_server, start: Callable[[], None] = services.start_server,
         check_service: Callable[[], str] = services.server_service_missing,
         url: str | None = None, stamp: str | None = None) -> int:
    """The `bd-lite-server restore-backup` command."""
    url = url or f"http://127.0.0.1:{settings.server_port()}"
    try:
        info = check_backup(backup_file(argument))
    except RestoreError as error:
        print(f"restore refused: {error}", file=sys.stderr)
        return 1
    print(describe(info))
    mismatch = server_home_mismatch(url)
    if mismatch:
        print(f"restore refused: {mismatch}", file=sys.stderr)
        return 1
    missing = check_service()
    if missing:
        print(f"restore refused: {missing}. Run bd-lite install-services first, "
              "since the server could not start again after the swap.", file=sys.stderr)
        return 1
    print(f"This stops the server, moves {paths.db_path()} aside and puts the backup in its place. "
          "Writes made after the backup are lost.")
    if not yes and ask("Restore this backup? [y/N] ").strip().lower() not in ("y", "yes"):
        print("restore cancelled, nothing changed")
        return 0
    try:
        stop()
    except (OSError, ValueError, services.ServiceError) as error:
        print(f"restore stopped before any change: cannot stop the server: {error}", file=sys.stderr)
        return 1
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        moved = put_in_place(info.path, stamp)
    except RestoreError as error:
        print(f"restore failed, server left stopped: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"restore failed, the old DB is back in place: {error}", file=sys.stderr)
        _start(start)
        return 1
    for aside in moved:
        print(f"kept {aside}")
    if _start(start):
        return 1
    print(f"restored {info.path} and started the server")
    return 0


def _start(start: Callable[[], None]) -> int:
    """Start the server again. 0 when it answers, 1 with the reason printed when not."""
    try:
        start()
    except (OSError, ValueError, services.ServiceError) as error:
        print(f"the server did not start: {error}", file=sys.stderr)
        return 1
    return 0
