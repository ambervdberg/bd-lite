"""Where a windowless server or backup run writes its output.

The Windows tasks start bd-lite through pythonw, which gives the process no console:
sys.stdout and sys.stderr are None, so the first print or request log line would kill it.
The server writes to logs/serve.log under BD_LITE_HOME, which rolls over at midnight.
Any other command writes to logs/<command>-<date>.log.
A run with a console keeps it. BD_LITE_LOG=1 forces the log file, which is how tests drive this.
"""

import logging
import logging.handlers
import os
import sys
import time
from datetime import date
from pathlib import Path

from . import paths

RETENTION_DAYS = 7


class _HandlerStream:
    """stdout and stderr of the server: write into the rotating log's current file."""

    def __init__(self, handler: logging.handlers.TimedRotatingFileHandler):
        self.handler = handler

    def write(self, text: str) -> int:
        # The handler's lock, so a rollover never swaps the file mid-write.
        self.handler.acquire()
        try:
            self._reopen_if_closed()
            self.handler.stream.write(text)
            self.handler.stream.flush()
        finally:
            self.handler.release()
        return len(text)

    def _reopen_if_closed(self) -> None:
        # No stream after a close or a failed rollover, so open the file again as logging does.
        if self.handler.stream is None:
            self.handler.stream = self.handler._open()

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        # A library may ask sys.stderr.isatty() to pick colours, and a log file is no terminal.
        return False


def redirect_output(command: str, today: date | None = None) -> Path | None:
    """Point stdout and stderr at the log for `command` when this run has no console."""
    if not (sys.stdout is None or sys.stderr is None or os.environ.get("BD_LITE_LOG") == "1"):
        return None
    folder = paths.logs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    prune(folder)
    if command == "serve":
        return _rotate_server_log(folder)
    path = folder / f"{command}-{(today or date.today()).isoformat()}.log"
    # Line buffered, so a killed run still leaves what it said.
    handle = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = handle
    sys.stderr = handle
    print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {command} ===")
    return path


def _rotate_server_log(folder: Path) -> Path:
    path = folder / "serve.log"
    # The server runs for weeks, so one dated file held open would never be pruned.
    handler = logging.handlers.TimedRotatingFileHandler(
        path, when="midnight", backupCount=RETENTION_DAYS, encoding="utf-8", errors="replace")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    sys.stdout = sys.stderr = _HandlerStream(handler)
    print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} serve ===")
    return path


def prune(folder: Path, now: float | None = None) -> None:
    """Delete logs last written more than RETENTION_DAYS ago."""
    cutoff = (now or time.time()) - RETENTION_DAYS * 86400
    for path in folder.glob("*.log"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass  # held open by the running server, or already gone
