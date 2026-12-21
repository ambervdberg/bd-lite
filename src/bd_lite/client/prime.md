# bd: the issue tracker for this repo

`bd` (bd-lite) tracks this repo. Other sessions see your changes at once, with nothing to sync. Run `bd prime` only if this guide is missing, e.g. after a reset without a hook.

## Rules

- Track all work in bd, not markdown lists or your todo tool.
- Create an issue before coding and claim it when you start.
- Pass `--actor "<your name>"` on each write for history.
- Give each issue its context and acceptance criteria, for another agent.
- `--json` gives parseable output.

## Find work

- `bd ready` lists open issues with no open blockers, priority first.
- `bd blocked` lists blocked issues and their blockers.
- `bd show <id>` shows the issue, deps and comments.
- `bd list --status in_progress` lists claimed work. `bd search <text>` searches titles and text, including closed issues. `--all` is a no-op.
- `bd query "status=open AND priority<=2"` filters issues.

## Claim

- `bd update <id> --claim --actor "<your name>"` assigns you and sets in_progress. Without `--actor`, it uses the agent or git user name. Fails if held by another.
- `bd update <id> --if-assignee "" --assignee <name>` assigns if unassigned. Mismatch exits 13, writing nothing.

## Create

- `bd create "Title" --type task --priority 2 --labels a,b --description "why and what" --acceptance "done if"`
- Types: task, bug, feature, chore, epic. Priority: 0 to 4, 0 most urgent.
- `--parent <id>` makes a child. `--body-file <file>` reads a description from a file (`-` reads stdin).

## Update and close

- `bd update <id> --parent <id>` sets or moves parent. `--parent ""` removes it.
- `bd update <id> --notes "context"` adds notes. Also use `--title`, `--description`, `--acceptance` and `--status` (open, in_progress, blocked, deferred, closed).
- `bd close <id> --reason "done"` closes one. `bd close <a> <b>` closes several.
- `bd delete <id>` previews removal. `--force` deletes, `--cascade --force` also deletes dependents. Only a backup brings it back.
- `bd reopen <id>` reopens. `bd defer <id> --until 2030-01-31` hides until that date. `bd undefer <id>` reopens it now.

## Deps

- `bd dep add <issue> <depends-on>` keeps the first out of `bd ready` until the second closes.
- `bd dep add <issue> <other> --type discovered-from` links found work without blocking.
- `bd dep list <id>` lists deps. `bd dep remove <issue> <depends-on>` removes one.
- `bd dep tree <id>` shows the dependency tree. `--direction up` shows dependents.
- `bd label list <id>` lists labels. `bd label list-all` counts labels across all items.
- `bd label add <id> <label>` adds a label. `bd label remove <id> <label>` removes it.

## Comments

- `bd comment <id> "text"` adds progress and decisions.
- `bd comment <id> --body-file <file>` reads a file (`-` reads stdin).
- `bd comments <id>` lists comments.

## Attachments

- `bd attach <id> <file>` attaches PNG, JPEG, WebP, GIF, PDF or UTF-8 Markdown (`.md`), up to 10 MB per file.
- `bd attachment list <id>` lists attachments. `bd show <id>` also lists them. `bd attachment get <id> <name> --out <path>` saves one.
- `bd attachment remove <id> <name>` removes old or wrong files before reusing a name.

## The human queue

The `human` label means waiting on a person.

- `bd create "Question" --labels human --description "context and options"` asks a person. Block your work on it with `bd dep add`.
- `bd human list` lists open questions. `bd human respond <id> --file <file>` comments with the answer and closes.

## Memories

Repo facts each agent gets at session start, under Saved memories.

- `bd remember "fact"` saves one. `bd remember --key <key> "new text"` replaces one.
- `bd memories <word>` searches. `bd forget <key>` removes one.

## Unsupported commands

For worktrees: `git worktree add <path> -b <branch>`. No bd worktree command needed.

`bd help` lists other commands. An unsupported command exits 2 with "not supported by bd-lite". Do not retry. Use an equivalent or tell the user what you needed.
