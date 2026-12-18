"""Commit notifications for the board's Server-Sent Events connection."""

import threading
from collections.abc import Iterator
from typing import TYPE_CHECKING

from .errors import BdError

if TYPE_CHECKING:
    from .db import Db

MAX_STREAMS = 8
PING_SECONDS = 15


class Notifier:
    def __init__(self, ping_seconds: float = PING_SECONDS):
        self.condition = threading.Condition()
        self.counter = 0
        self.closed = False
        self.ping_seconds = ping_seconds
        self._streams = 0

    def committed(self) -> None:
        with self.condition:
            self.counter += 1
            self.condition.notify_all()

    def close(self) -> None:
        with self.condition:
            self.closed = True
            self.condition.notify_all()

    def open(self, db: "Db") -> "Stream":
        with self.condition:
            if self.closed:
                raise BdError("stream notifier is closed", status=503)
            if self._streams >= MAX_STREAMS:
                raise BdError("too many open streams", status=503)
            self._streams += 1
            return Stream(self, db)


class Stream(Iterator[bytes]):
    def __init__(self, notifier: Notifier, db: "Db"):
        self._notifier = notifier
        self._db = db
        self._counter = notifier.counter
        self._first = True
        self._closed = False

    def __next__(self) -> bytes:
        notifier = self._notifier
        with notifier.condition:
            if not self._first:
                notifier.condition.wait_for(
                    lambda: self._closed or notifier.closed or notifier.counter != self._counter,
                    timeout=notifier.ping_seconds,
                )
            if self._closed or notifier.closed:
                self.close()
                raise StopIteration
            if not self._first and notifier.counter == self._counter:
                return b": ping\n\n"
            self._first = False
            self._counter = notifier.counter
        try:
            with self._db.read() as conn:
                seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
            return f'event: change\ndata: {{"seq": {seq}}}\n\n'.encode()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        with self._notifier.condition:
            if not self._closed:
                self._closed = True
                self._notifier._streams -= 1
                self._notifier.condition.notify_all()
