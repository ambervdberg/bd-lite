"""Daily package version checks shared by the board and bd prime."""

import functools
import importlib.metadata
import json
import logging
import re
import sqlite3
import threading
import time
import urllib.request

from .. import VERSION
from . import writes
from .db import Db

log = logging.getLogger("bd_lite.server")


def fetch_newest(timeout=5) -> str | None:
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/bd-lite/json", timeout=timeout) as response:
            releases = json.load(response)["releases"]
        versions = [version for version, files in releases.items()
                    if re.fullmatch(r"\d+(\.\d+)*", version)
                    and any(file.get("yanked") is False for file in files)]
        return max(versions, key=lambda version: tuple(map(int, version.split("."))), default=None)
    except Exception:
        return None


def is_newer(candidate: str, current: str) -> bool:
    if not re.fullmatch(r"\d+(\.\d+)*", candidate):
        return False
    leading = re.match(r"\d+(\.\d+)*", current)
    return bool(leading and tuple(map(int, candidate.split("."))) > tuple(map(int, leading[0].split("."))))


# Cached: the board reads settings on each poll, and the install kind does not change while the server runs.
@functools.cache
def is_editable() -> bool:
    try:
        direct_url = importlib.metadata.distribution("bd-lite").read_text("direct_url.json")
        return json.loads(direct_url).get("dir_info", {}).get("editable") is True
    except Exception:
        return False


def is_on(conn: sqlite3.Connection) -> bool:
    saved = writes.get_setting(conn, "update_check")
    return saved == "1" if saved else not is_editable()


def check_once(db: Db, fetch=fetch_newest, now=time.time) -> None:
    def reserve(conn):
        if not is_on(conn):
            return False
        at = now()
        previous = writes.get_setting(conn, "update_check_at")
        if previous and at - float(previous) < 24 * 60 * 60:
            return False
        writes.set_setting(conn, "update_check_at", str(at))
        return True

    if not db.write(reserve):
        return
    newest = fetch()
    if newest is not None:
        db.write(lambda conn: writes.set_setting(conn, "update_newest", newest))


def new_version(conn: sqlite3.Connection) -> str | None:
    newest = writes.get_setting(conn, "update_newest")
    return newest if is_on(conn) and is_newer(newest, VERSION) else None


def start(db: Db) -> None:
    def run():
        while True:
            try:
                check_once(db)
            except Exception:
                log.exception("bd-lite update check failed")
            time.sleep(60 * 60)

    threading.Thread(target=run, daemon=True).start()
