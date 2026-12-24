"""`bd-lite load-repo`: replace one repo in the tracker with the items of its backup `<repo>.jsonl`."""

import json
import sys
from pathlib import Path

from ..client import console, settings
from ..client.api import Api
from ..server import auth


def add_parser(sub) -> None:
    command = sub.add_parser("load-repo", help="replace one repo with the items of its backup JSONL file",
                             description="Replace one repo with the items and memories of a backup <repo>.jsonl. "
                                         "Other repos stay. Needs writes off: run bd-lite writable off first.")
    command.add_argument("name")
    command.add_argument("prefix")
    command.add_argument("file")
    command.add_argument("--yes", action="store_true", help="replace without asking")


def _id_prefix(issue_id: str) -> str:
    # bd ids are <prefix>-<hash>, with -wisp- or -mol- before the hash for those kinds. A prefix may hold a `-`.
    return issue_id.rsplit("-", 1)[0].removesuffix("-wisp").removesuffix("-mol")


def run(args) -> int:
    """Check the file, ask, then send it. ApiError and Unreachable go to the caller."""
    try:
        text = Path(args.file).read_text(encoding="utf-8")
        records = [json.loads(line) for line in text.split("\n") if line.strip()]
        ids = [record["id"] for record in records if record.get("_type") != "memory"]
        others = [issue_id for issue_id in ids if _id_prefix(issue_id) != args.prefix]
    except OSError as error:
        console.err(f"bd-lite load-repo: cannot read {args.file}: {error.strerror}\n")
        return 1
    except (ValueError, KeyError, TypeError, AttributeError):
        console.err(f"bd-lite load-repo: {args.file} is not a beads JSONL file\n")
        return 1
    if others:
        found = ", ".join(sorted({_id_prefix(issue_id) for issue_id in others}))
        console.err(f"bd-lite load-repo: {args.file} has items with another prefix than {args.prefix}: {found} "
                    f"(for example {others[0]}). Nothing changed.\n")
        return 1
    if not args.yes:
        console.out(f"This replaces the items and memories of repo {args.name} with {len(ids)} items and "
                    f"{len(records) - len(ids)} memories from {args.file}.\n")
        if not sys.stdin.isatty():
            console.err("bd-lite load-repo: run it in a terminal, or pass --yes\n")
            return 1
        if input("Replace this repo? [y/N] ").strip().lower() not in ("y", "yes"):
            console.out("load cancelled, nothing changed\n")
            return 0
    config = settings.load_config()
    # The token file is there on the server machine, config.json holds it on another one.
    api = Api(config.server_url, auth.read_token() or config.token)
    counts = api.post("/api/admin/replace-repo", {"name": args.name, "prefix": args.prefix, "issues_jsonl": text,
                                                  "events_jsonl": ""})
    console.out(json.dumps(counts) + "\n")
    return 0
