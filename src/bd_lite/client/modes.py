"""Which mode a repo is in: the server holds each repo's mode and a default, and the client keeps a short cache.

The cache sits in `modes.json` next to the mode file, so `bd` does not ask the server on each call.
"""

import json
import os
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from . import settings
from .api import Api, ApiError, Unreachable

CACHE_SECONDS = 30


def cache_path() -> Path:
    return settings.config_home() / "modes.json"


def read_cache() -> dict | None:
    """The cached modes, or None when there is no readable cache."""
    try:
        data = json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("repos"), dict) or data.get("default") not in settings.MODES:
        return None
    return data


def fetch(api: Api, now: float | None = None) -> dict:
    """Ask the server for every repo's mode and save the answer as the cache. Raises Unreachable or ApiError."""
    generation = _mode_generation()
    answer = api.get("/api/modes")
    if not isinstance(answer, dict) or not isinstance(answer.get("repos"), dict):
        raise ApiError(200, "bd-lite server sent modes that are not a map", 1, [], None)
    data = {"fetched_at": time.time() if now is None else now, "server_url": api.base_url, "default": answer.get("default") or "tracker",
            "repos": answer["repos"]}
    _write_cache(data, generation)
    return data


def _mode_generation() -> tuple[int, int, int] | None:
    try:
        info = (settings.config_home() / "mode").stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns


@contextmanager
def _cache_lock() -> Generator[None]:
    home = settings.config_home()
    home.mkdir(parents=True, exist_ok=True)
    # Keep the lock file: removing it could let two processes lock different files.
    with (home / "modes.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def use_beads_after_backup() -> None:
    """Commit the local mode and drop the old cache, or leave both as they were."""
    cache = cache_path()
    with (
        _cache_lock(),
        tempfile.TemporaryDirectory(prefix=".modes-", dir=cache.parent, ignore_cleanup_errors=True) as temp,
    ):
        saved = Path(temp) / cache.name
        try:
            cache.rename(saved)
        except FileNotFoundError:
            pass
        try:
            settings.write_mode("beads")
        except OSError, ValueError:
            if saved.exists():
                saved.rename(cache)
            raise


def _write_cache(data: dict, generation: tuple[int, int, int] | None) -> None:
    # Best effort: a cache that cannot be saved costs one more server call next time, nothing else.
    try:
        with _cache_lock():
            if generation != _mode_generation():
                return
            cache = cache_path()
            temp = cache.with_name(f"modes.{os.getpid()}.tmp")
            try:
                temp.write_text(json.dumps(data), encoding="utf-8")
                os.replace(temp, cache)
            finally:
                temp.unlink(missing_ok=True)
    except OSError:
        pass


def mode_for(repo: str | None, api: Api, now: float | None = None) -> str:
    """The mode of `repo` (None outside a git repo means the default mode).

    A cache younger than CACHE_SECONDS for the same server answers. Else the server answers and the cache is saved.
    When the server cannot answer, the last cache of any age answers, and with no cache the mode file does.
    """
    now = time.time() if now is None else now
    cache = read_cache()
    if cache is not None and cache.get("server_url") != api.base_url:
        cache = None
    if cache is None or not now - float(cache.get("fetched_at") or 0) < CACHE_SECONDS:
        try:
            cache = fetch(api, now)
        except (Unreachable, ApiError):
            if cache is None:
                return settings.read_mode()
    mode = cache["repos"].get(repo) if repo else None
    return mode if mode in settings.MODES else cache["default"]


def refresh(api: Api) -> None:
    """Fetch the modes now, after the server said a repo is in beads mode. A failed fetch keeps the old cache."""
    try:
        fetch(api)
    except (Unreachable, ApiError):
        pass
