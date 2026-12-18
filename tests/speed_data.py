"""Shared data for the speed test and benchmark."""

import json
import uuid

BEADS = 502


def synthetic_export(count: int = BEADS) -> list[str]:
    lines = []
    for n in range(count):
        record = {"_type": "issue", "id": f"gx-{n:04d}", "title": f"Bead number {n} with a normal length title",
                  "description": "Some text.\n" * 20, "status": ("open", "in_progress", "closed", "deferred")[n % 4],
                  "priority": n % 5, "issue_type": ("task", "bug", "feature")[n % 3], "created_at": "2026-01-01T00:00:00Z",
                  "updated_at": "2026-01-02T00:00:00Z", "labels": [f"area:{n % 7}", "team"]}
        # Every eighth bead has no blocker, so `bd ready` returns a real list to time.
        if n % 8:
            record["dependencies"] = [{"issue_id": record["id"], "depends_on_id": f"gx-{n - 1:04d}", "type": "blocks",
                                       "created_at": "2026-01-01T00:00:00Z", "created_by": "x", "metadata": "{}"}]
        if n % 3 == 0:
            record["comments"] = [{"id": str(uuid.uuid5(uuid.NAMESPACE_OID, f"c-{n}")), "issue_id": record["id"], "author": "x", "text": "note",
                                   "created_at": "2026-01-01T00:00:00Z"}]
        lines.append(json.dumps(record))
    return lines

