"""What keeps a switch from losing data: the beads export kept before a switch to tracker, and the count checks.

A count check runs after each switch, both ways. A mismatch raises, and the switch puts the mode back.
"""

import json
import os
import time
from pathlib import Path

# Compared both ways. Events are only compared on the way to tracker, see `check_tracker_counts`.
COMPARED = ("issues", "labels", "deps", "comments")


class CountMismatch(Exception):
    """The two sides hold different counts after a switch. The message names the repo and the numbers."""


def server_home() -> Path:
    """The server's data folder. The same rule as `bd_lite.server.paths.server_home`, on the machine that switches."""
    return Path(os.environ.get("BD_LITE_HOME") or Path.home() / ".bd-lite" / "server")


def switch_backups_root() -> Path:
    return server_home() / "switch-backups"


def keep_beads_export(repo: str, issue_lines: list[str], event_lines: list[str], now: float | None = None) -> Path:
    """Write a repo's beads export and events journal to `switch-backups/<repo>/<time>/` and answer the folder.

    The folders are kept until the user removes them, they are small.
    """
    # No colons: Windows refuses them in a folder name.
    stamp = time.strftime("%Y-%m-%dT%H-%M-%SZ", time.gmtime(time.time() if now is None else now))
    folder = switch_backups_root() / repo / stamp
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "issues.jsonl").write_text("".join(line + "\n" for line in issue_lines), encoding="utf-8")
    (folder / "events.jsonl").write_text("".join(line + "\n" for line in event_lines), encoding="utf-8")
    return folder


def count_lines(issue_lines: list[str], events: int) -> dict:
    """Issues, labels, deps and comments in an export, plus the events count given."""
    counts = {"issues": 0, "labels": 0, "deps": 0, "comments": 0, "events": events}
    for line in issue_lines:
        record = json.loads(line)
        if record.get("_type", "issue") != "issue":
            continue
        counts["issues"] += 1
        counts["labels"] += len(record.get("labels") or [])
        counts["deps"] += len(record.get("dependencies") or [])
        counts["comments"] += len(record.get("comments") or [])
    return counts


def check_tracker_counts(repo: str, beads_lines: list[str], tracker_lines: list[str], events_added: int,
                         events_reported: int) -> None:
    """After a switch to tracker: bd-lite holds what beads held, and each new beads event landed.

    Totals of events never match, since bd-lite only adds the part of the beads journal past the last seq it took.
    So `events_added` (bd-lite's events after the copy minus before) must equal `events_reported`, the new beads
    events the copy says it took.
    """
    _compare(repo, "beads", count_lines(beads_lines, 0), "bd-lite", count_lines(tracker_lines, 0))
    if events_added != events_reported:
        raise CountMismatch(f"{repo}: events added in bd-lite {events_added}, new beads events {events_reported}")


def check_beads_counts(repo: str, tracker_lines: list[str], beads_lines: list[str]) -> None:
    """After a switch to beads: beads holds what bd-lite held.

    Only beads bd-lite holds are counted on the beads side, so a bead that lives only in Dolt does not count.
    """
    ids = {json.loads(line).get("id") for line in tracker_lines}
    held = [line for line in beads_lines if json.loads(line).get("id") in ids]
    _compare(repo, "bd-lite", count_lines(tracker_lines, 0), "beads", count_lines(held, 0))


def _compare(repo: str, from_name: str, want: dict, to_name: str, have: dict) -> None:
    differs = [f"{key} {from_name} {want[key]}, {to_name} {have[key]}" for key in COMPARED if want[key] != have[key]]
    if differs:
        raise CountMismatch(f"{repo}: counts differ after the switch: {'; '.join(differs)}")
