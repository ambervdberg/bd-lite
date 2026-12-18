"""The one clock. bd prints second precision UTC in its reads, so we store that."""

from datetime import UTC, datetime, timedelta

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now() -> str:
    return datetime.now(UTC).strftime(FORMAT)


def ago(**delta: int) -> str:
    """now() minus a timedelta. Raises OverflowError when that falls before year 1."""
    return (datetime.strptime(now(), FORMAT) - timedelta(**delta)).strftime(FORMAT)
