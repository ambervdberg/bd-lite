"""The one-switch-at-a-time lock, and the progress file for a dashboard that shows the switch."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from ..client.settings import config_home
from ..proc import NO_WINDOW

# Each progress save touches the lock. A lock with no save for this long is left over from a crash.
STALE_SECONDS = 30 * 60
# The lock file exists a moment before its pid is in it, and a reader must not take that for a crash.
HALF_WRITTEN_SECONDS = 60
REPLACE_TRIES = 5


class SwitchBusy(Exception):
    """Another switch holds the lock."""


def lock_path() -> Path:
    """The lock file in the bd-lite config folder."""
    return config_home() / "switch.lock"


def progress_path() -> Path:
    """The progress file in the bd-lite config folder."""
    return config_home() / "switch.json"


def acquire_lock(path: Path, now: float | None = None) -> None:
    """Take the lock, or raise SwitchBusy while a live switch holds it."""
    now = time.time() if now is None else now
    path.parent.mkdir(parents=True, exist_ok=True)
    if _create_exclusive(path, now):
        return
    if not _is_live(path, now) and _take_over_stale(path, now):
        return
    raise SwitchBusy(f"a switch is already running (lock {path})")


def _take_over_stale(path: Path, now: float) -> bool:
    """Replace a stale lock under a guard file, so two processes that both judged it stale cannot both take it."""
    guard = path.with_name(path.name + ".takeover")
    if not _create_exclusive(guard, now):
        # A fresh guard means another process is taking over. An old one was left by a crash mid-takeover.
        if _age(guard, now) < HALF_WRITTEN_SECONDS:
            return False
        _retry_on_windows_lock(lambda: guard.unlink(missing_ok=True))
        if not _create_exclusive(guard, now):
            return False
    try:
        # Another process may have finished its takeover between our look and the guard.
        if _is_live(path, now):
            return False
        _retry_on_windows_lock(lambda: path.unlink(missing_ok=True))
        return _create_exclusive(path, now)
    finally:
        _retry_on_windows_lock(lambda: guard.unlink(missing_ok=True))


def release_lock(path: Path) -> None:
    """Remove the lock when this process holds it. A page that shows the switch may hold it open for a read, so Windows can refuse the first try."""
    try:
        owner = json.loads(path.read_text(encoding="utf-8"))["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    if owner == os.getpid():
        _retry_on_windows_lock(lambda: path.unlink(missing_ok=True))


def _age(path: Path, now: float) -> float:
    """Seconds since the file was last written. A file gone counts as old."""
    try:
        return now - path.stat().st_mtime
    except OSError:
        return float("inf")


def pid_alive(pid: int) -> bool:
    """Whether a process with this pid runs. On Windows `os.kill(pid, 0)` would END it, so ask tasklist."""
    if sys.platform == "win32":
        return _pid_listed_by_tasklist(pid)
    return _pid_answers_signal_zero(pid)


def _create_exclusive(path: Path, now: float) -> bool:
    """Create the lock with this pid in it. False when the file already exists."""
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"pid": os.getpid(), "started": now}, handle)
    return True


def _is_live(path: Path, now: float) -> bool:
    """A lock is live when it is fresh and its pid runs. A half-written lock is live only while new."""
    try:
        age = now - path.stat().st_mtime
        pid = int(json.loads(path.read_text(encoding="utf-8"))["pid"])
    except (ValueError, KeyError, TypeError):
        return age < HALF_WRITTEN_SECONDS
    except OSError:
        return False
    return age < STALE_SECONDS and pid_alive(pid)


def _retry_on_windows_lock(action: Callable[[], None]) -> None:
    """Run a file action again while Windows refuses it, and raise on the last try."""
    for attempt in range(REPLACE_TRIES):
        try:
            action()
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(0.1)


def _pid_listed_by_tasklist(pid: int) -> bool:
    """Windows: whether tasklist lists the pid."""
    listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True,
                             text=True, check=False, creationflags=NO_WINDOW).stdout
    return f'"{pid}"' in listing


def _pid_answers_signal_zero(pid: int) -> bool:
    """POSIX: signal 0 checks that the pid exists without ending it."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def now_iso() -> str:
    """The current UTC time as `2026-10-15T08:00:00Z`."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Progress:
    """`switch.json`, rewritten whole after each step so a reader never sees half a file."""

    def __init__(self, path: Path, target: str, *, repos: list[str] | None = None, tracker_switch: str | None = None,
                 prior_mode: str | None = None, beads_switch: str | None = None):
        self.path = path
        self.state: dict = {"target": target, "started_at": now_iso(), "finished_at": None, "ok": None, "error": None,
                            "repos": []}
        if tracker_switch is not None:
            self.state["tracker_switch"] = tracker_switch
        if prior_mode is not None:
            self.state["prior_mode"] = prior_mode
        if beads_switch is not None:
            self.state["beads_switch"] = beads_switch
        if repos is None:
            self.save()
        else:
            self.set_repos(repos)

    def set_repos(self, names: list[str]) -> None:
        """List the repos of the switch, all waiting."""
        self.state["repos"] = [{"name": name, "state": "waiting", "error": None} for name in names]
        self.save()

    def repo(self, name: str, state: str, error: str | None = None) -> None:
        """Set the state of one repo."""
        for entry in self.state["repos"]:
            if entry["name"] == name:
                entry.update(state=state, error=error)
        self.save()

    def finish(self, ok: bool, error: str | None = None) -> None:
        """Mark the switch as done."""
        self.state.update(finished_at=now_iso(), ok=ok, error=error)
        self.save()

    def save(self) -> None:
        """Write the whole state to a temp file, then replace the progress file with it."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._renew_lock()
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        # Windows refuses the replace while a page that shows the switch has the file open for a read.
        _retry_on_windows_lock(lambda: os.replace(temp, self.path))

    def _renew_lock(self) -> None:
        """Touch the lock. A switch that still saves keeps its lock fresh, however long all repos take."""
        # Best effort: the lock may vanish between a check and the touch.
        try:
            os.utime(lock_path(), None)
        except OSError:
            pass
