"""The one owner of tracker.db.

Reads open their own connection, so they never wait on a write. All writes share one connection behind
one lock, so two writers never meet and nobody sees "database is locked".
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from . import schema
from .stream import Notifier


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=FULL")
    return conn


class Db:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self.notifier = Notifier()
        self._writer = _connect(path)
        self._writer.execute("PRAGMA journal_mode=WAL")
        schema.apply(self._writer)

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = _connect(self.path)
        try:
            conn.execute("BEGIN")
            yield conn
            conn.execute("COMMIT")
        finally:
            conn.close()

    def write[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        with self._lock:
            self._writer.execute("BEGIN IMMEDIATE")
            try:
                result = fn(self._writer)
                self._writer.execute("COMMIT")
            except BaseException:
                # A failed COMMIT can leave the transaction open, which would break every later write.
                if self._writer.in_transaction:
                    self._writer.execute("ROLLBACK")
                raise
            self.notifier.committed()
            return result

    def close(self) -> None:
        self.notifier.close()
        self._writer.close()
