"""Log refused commands and flag names so `bd-lite status` can show gaps found after a switch. Flag values are never logged."""

import json
import time
from pathlib import Path

from . import settings

# A loop of failing calls must not fill the disk: past this size the log keeps its newer half.
MAX_SIZE = 256_000


def log_path() -> Path:
    return settings.config_home() / "unsupported-calls.jsonl"


def record(command: str, repo: str | None, now: float | None = None) -> None:
    """Add one call to the log. A failed write is dropped, since the call already failed with its own message."""
    path = log_path()
    line = json.dumps({"time": time.time() if now is None else now, "command": command, "repo": repo or ""})
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > MAX_SIZE:
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text("".join(kept + "\n" for kept in lines[len(lines) // 2:]), encoding="utf-8")
        with path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    except OSError:
        pass


def summary() -> list[dict]:
    """Per command: how often it was called, the last time (UTC) and the repos, most called first."""
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found: dict[str, dict] = {}
    for line in lines:
        try:
            call = json.loads(line)
        except ValueError:
            continue  # a line cut short by a crash mid-write
        entry = found.setdefault(call["command"], {"command": call["command"], "calls": 0, "last": 0.0, "repos": []})
        entry["calls"] += 1
        entry["last"] = max(entry["last"], call["time"])
        if call["repo"] and call["repo"] not in entry["repos"]:
            entry["repos"].append(call["repo"])
    for entry in found.values():
        entry["last"] = time.strftime("%Y-%m-%d %H:%M", time.gmtime(entry["last"]))
    return sorted(found.values(), key=lambda entry: (-entry["calls"], entry["command"]))
