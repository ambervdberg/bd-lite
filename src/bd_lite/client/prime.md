# bd: the issue tracker for this repo

`bd` (bd-lite) tracks this repo. Other sessions see your changes at once, with nothing to sync. Run `bd prime` only if this guide is missing.

## Rules

- Track all work in bd, not markdown lists or your todo tool.
- Create an issue before coding and claim it when you start.
- Pass `--actor "<your name>"` on each write for history.
- Give each issue context and acceptance criteria for the next agent.
- `--json` gives parseable output.
- {item_rule}

## Find work

- `bd ready` lists open issues with no open blockers, priority first.
- `bd blocked` lists issues waiting on a dep. `bd list --status blocked` lists issues marked blocked.
- `bd show <id>` shows the issue, deps and comments.
- `bd list` hides closed issues. `bd list --all` shows them. `bd list --status in_progress` lists claimed work.
- `bd search <text>` searches titles and text, closed included. `--all` is a no-op here.
- `bd query "status=open AND priority<=2"` filters issues.

## Claim

- `bd update <id> --claim --actor "<your name>"` assigns you and sets in_progress. Without `--actor`, it uses the agent or git user name. Fails if held by another.
- `bd update <id> --if-assignee "" --assignee <name>` assigns if unassigned. Mismatch exits 13, writing nothing.

## Create

- `bd create "Title" --type task --priority 2 --description "why and what" --acceptance "done if"`
- Types: task, bug, feature, chore, epic. Priority: 0 (highest) to 4.
- `--parent <id>` makes a child. `--body-file <file>` reads a description from a file (`-` reads stdin).
- Leave new issues `open`. If one waits on another, add a dep and don't change its status.

## Update and close

- `bd update <id> --parent <id>` sets or moves parent. `--parent ""` removes it.
- `bd update <id> --notes "context"` adds notes. Also use `--title`, `--description`, `--acceptance` and `--status` (open, in_progress, blocked, deferred, closed).
- Use `blocked` only for a cause outside bd, and name it in a comment. Use `deferred` only when the user puts work aside.
- `bd close <id> --reason "done"` closes one. `bd close <a> <b>` closes several.
- `bd delete <id>` previews removal. `--force` deletes, `--cascade --force` also deletes dependents. Only a backup brings it back.
- `bd reopen <id>` reopens. `bd defer <id> --until 2030-01-31` hides until then. `bd undefer <id>` reopens now.

## Deps

- Group work with `--parent`. Add a `blocks` dep where order matters.
- `bd dep add <issue> <depends-on>` keeps the first out of `bd ready` until the second closes.
- `bd dep add <issue> <other> --type discovered-from` links found work without blocking.
- `bd dep list <id>` lists deps. `bd dep remove <issue> <depends-on>` removes one.
- `bd dep tree <id>` shows the tree. `--direction up` shows dependents.
- `bd label list <id>` lists labels. `bd label list-all` counts them across items.
- `bd label add <id> <label>` and `bd label remove <id> <label>` change labels.
- Labels are optional filters. Don't repeat status, parent or deps in them. Children copy their parent's labels.

## Comments

- `bd comment <id> "text"` adds progress and decisions.
- `bd comment <id> --body-file <file>` reads a file (`-` reads stdin).
- `bd comments <id>` lists comments.

## Attachments

- `bd attach <id> <file>` attaches PNG, JPEG, WebP, GIF, PDF or UTF-8 Markdown (`.md`), up to 10 MB per file.
- `bd attachment list <id>` and `bd show <id>` list files. `bd attachment get <id> <name> --out <path>` saves one.
- `bd attachment remove <id> <name>` frees a name for reuse.

## The human queue

- `bd create "Question" --labels human --description "context and options"` asks a person. Block your work on it with `bd dep add`.
- `bd human list` lists open questions. `bd human respond <id> --file <file>` answers and closes one.
- Not approved yet? Create an approval issue with the `human` label and make the epic depend on it. Its children stay out of `bd ready` until it closes.

## Memories

Agents get repo facts under Saved memories at session start.

- `bd remember "fact"` saves one. `bd remember --key <key> "new text"` replaces one.
- `bd memories <word>` searches. `bd forget <key>` removes one.

## Unsupported commands

For worktrees, use `git worktree add <path> -b <branch>`.

`bd help` lists commands. An unsupported command exits 2 with "not supported by bd-lite". Do not retry. Find an equivalent or tell the user.
