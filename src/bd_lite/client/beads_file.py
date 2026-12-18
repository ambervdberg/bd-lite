"""`bd create -f`: one bead per `## ` heading, fields from its `### ` sections, as bd reads the file."""

import re

_SECTIONS = {"priority": "priority", "type": "issue_type", "description": "description",
             "acceptance criteria": "acceptance_criteria", "acceptance": "acceptance_criteria", "design": "design",
             "notes": "notes", "labels": "labels", "assignee": "assignee", "dependencies": "deps", "deps": "deps"}


class BeadsFileError(ValueError):
    pass


def _bead(title: str, body: str) -> dict:
    bead: dict = {"title": title.strip()}
    parts = re.split(r"(?m)^### (.+)$", body)
    intro, extra = parts[0].strip(), []
    for name, content in zip(parts[1::2], parts[2::2]):
        key, value = _SECTIONS.get(name.strip().lower()), content.strip()
        if key and not value:
            continue
        if key in ("labels", "deps"):
            bead[key] = [item for item in re.split(r"[,\s]+", value) if item]
        elif key:
            bead[key] = value
        else:
            # bd 1.3.1 drops unknown sections, we keep them in the description so no text is lost.
            extra.append(f"### {name.strip()}\n{value}")
    description = "\n\n".join(part for part in (intro, bead.get("description"), *extra) if part)
    if description:
        bead["description"] = description
    return bead


def parse_beads_file(text: str) -> list[dict]:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    # bd 1.3.1 does not track code fences either, so a fenced `## ` line starts a new bead there too.
    before, *blocks = re.split(r"(?m)^## (?=\S)", text)
    if before.strip() and blocks:
        raise BeadsFileError(f"text before the first ## title: {before.strip().splitlines()[0].strip()}")
    if not blocks:
        raise BeadsFileError("no issues found in the file (each bead needs a '## Title' line)")
    return [_bead(*block.partition("\n")[::2]) for block in blocks]
