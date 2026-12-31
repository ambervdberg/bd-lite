# Commands

`bd` is the command your agents call. If you use beads today, start at [Coming from beads](#coming-from-beads). Further down are [Global flags](#global-flags), [Query expressions](#query-expressions) and [Exit codes](#exit-codes). The admin command `bd-lite` has its own list under [Admin commands](/bd-lite/reference/admin-commands/#admin-commands).

You can print the help for one command:

```bash
bd close --help
```

```text
Close one or more issues.

Usage: bd close <id> [<id>...] [options]

Options:
  -r, --reason <text>  why it is closed
  --force              close it even when another person holds it as assignee

bd help lists all commands and the options they share.
```

`bd help close` prints the same text. `bd dep --help` lists the subcommands of a group.

From 1.0.0 on, commands, flags, exit codes and `--json` fields change or go away only in a major version. New ones come in a minor version. Other printed text may change in any release. Before 1.0.0, any of these can change in any release.

<!-- generated:start -->
## Command list

Global flags work on each command. You can find them under [Global flags](#global-flags).

### `attach`

Attach a file of up to 10 MB to an issue. Allowed: PNG, JPEG, WebP, GIF, PDF and UTF-8 Markdown (.md).

```text
bd attach <id> <file>
```

### `attachment get`

Save an attached file.

```text
bd attachment get <id> <name> [--out
    <path>] [--force]
```

| Flag | What it does |
| --- | --- |
| `--out` (value) | save here instead of using the attachment name |
| `--force` (no&nbsp;value) | overwrite an existing file |

### `attachment list`

List files attached to an issue.

```text
bd attachment list <id>
```

### `attachment remove`

Remove an attached file.

```text
bd attachment remove <id> <name>
```

### `blocked`

List issues with blocking dependencies.

```text
bd blocked [options]
```

| Flag | What it does |
| --- | --- |
| `--parent` (value) | show descendants of this issue |
| `--label, -l` (value,&nbsp;repeats) | require all of these labels, comma separated or repeated |
| `--label-any` (value,&nbsp;repeats) | require any of these labels, comma separated or repeated |
| `--exclude-label` (value,&nbsp;repeats) | exclude any of these labels, comma separated or repeated |

### `children`

List an issue's children.

```text
bd children <id>
```

### `close`

Close one or more issues.

```text
bd close <id> [<id>...] [options]
```

| Flag | What it does |
| --- | --- |
| `--reason, -r` (value) | why it is closed |
| `--force` (no&nbsp;value) | close it even when another person holds it as assignee |

### `comment`

Add a comment to an issue.

```text
bd comment <id> "text" (or --file
    <file>, --stdin, --body-file
    <file>)
```

| Flag | What it does |
| --- | --- |
| `--file, -f` (value) | read the text from a file, or - for stdin |
| `--stdin` (no&nbsp;value) | read the text from stdin and trim trailing whitespace |
| `--body-file` (value) | read the text from a file, with LF line endings |

### `comments`

List an issue's comments.

```text
bd comments <id>
```

### `comments add`

Add a comment to an issue.

```text
bd comments add <id> "text" (or -f
    <file>, --stdin, --body-file
    <file>)
```

| Flag | What it does |
| --- | --- |
| `--file, -f` (value) | read the text from a file, or - for stdin |
| `--stdin` (no&nbsp;value) | read the text from stdin and trim trailing whitespace |
| `--body-file` (value) | read the text from a file, with LF line endings |

### `count`

Count matching issues, including closed issues by default. A query expression takes precedence over filters.

```text
bd count ["<expr>"] [options]
```

| Flag | What it does |
| --- | --- |
| `--label, --labels, -l` (value,&nbsp;repeats) | require all of these labels, comma separated or repeated |
| `--status, -s` (value,&nbsp;repeats) | match these statuses, comma separated or repeated, all means every status, closed included |
| `--type, -t` (value) | match this issue type |
| `--assignee, -a` (value) | match this assignee |

### `create`

Create one or more issues.

```text
bd create [<title>...] [options]
```

| Flag | What it does |
| --- | --- |
| `--file, -f` (value) | create issues from a beads Markdown file, or - for stdin |
| `--title` (value) | set the title |
| `--description, -d` (value) | set the description |
| `--acceptance` (value) | set the acceptance criteria |
| `--design` (value) | set the design |
| `--notes` (value) | set the notes |
| `--body-file` (value) | read the description from a file, with LF line endings |
| `--design-file` (value) | read the design from a file, or - for stdin |
| `--priority, -p` (value) | set priority from 0 to 4 |
| `--type, -t` (value) | set the issue type |
| `--assignee, -a` (value) | set the assignee |
| `--external-ref` (value) | set the external reference |
| `--label, --labels, -l` (value,&nbsp;repeats) | add labels, comma separated or repeated |
| `--parent` (value) | create this issue under a parent |
| `--silent` (no&nbsp;value) | print only the created IDs |
| `--deps` (value,&nbsp;repeats) | add dependencies, comma separated or repeated, type defaults to blocks |
| `--ephemeral` (no&nbsp;value) | create an ephemeral issue |
| `--stdin` (no&nbsp;value) | read the description from stdin |
| `--meta` (value,&nbsp;repeats) | set a metadata value, may be repeated |
| `--meta-file` (value) | read metadata from a JSON object with text values, `--meta` takes precedence |

#### `create --file`

`bd create --file <file>` reads a beads Markdown file. Each `## Title` line starts an item. A `###` heading under it sets a field: `Priority`, `Type`, `Description`, `Acceptance`, `Design`, `Notes`, `Labels`, `Assignee` or `Deps`. Text right under the title and any other section go into the description.

```markdown
## Fix the login bug

### Priority
1

### Labels
bug, web
```

### `defer`

Defer one or more issues.

```text
bd defer <id> [<id>...] [options]
```

| Flag | What it does |
| --- | --- |
| `--until` (value) | wake at this date or ISO timestamp, omit to defer indefinitely |
| `--reason, -r` (value) | add the reason as a comment prefixed with Deferred: |

### `delete`

Preview or permanently delete issues.

```text
bd delete [<id>...] [options]
```

| Flag | What it does |
| --- | --- |
| `-f, --force` (no&nbsp;value) | perform the deletion and orphan dependents unless cascading |
| `--dry-run` (no&nbsp;value) | preview without changing any rows |
| `--cascade` (no&nbsp;value) | include all dependent issues, transitively |
| `--from-file` (value) | read additional IDs from a file, one per line |

### `dep add`

Add a dependency between issues.

```text
bd dep add <issue> <depends-on>
    [--type <type>]
```

| Flag | What it does |
| --- | --- |
| `--type, -t` (value) | dependency type, default blocks |

### `dep list`

List issue dependencies.

```text
bd dep list <id> [<id>...]
    [--direction <dir>] [--type
    <type>]
```

| Flag | What it does |
| --- | --- |
| `--direction` (value) | down for dependencies, up for dependents, default down |
| `--type, -t` (value) | show only this dependency type |

### `dep remove`

Remove a dependency between issues.

```text
bd dep remove <issue> <depends-on>
```

### `dep tree`

Show an issue's dependency tree.

```text
bd dep tree <id> [options]
```

| Flag | What it does |
| --- | --- |
| `-d, --max-depth` (value) | show depths 0 through n minus 1, default 50 |
| `--direction` (value) | down, up or both, default down |
| `--reverse` (no&nbsp;value) | show dependents, the same as `--direction` up |
| `--show-all-paths` (no&nbsp;value) | accepted for compatibility, has no effect |

### `events export`

Print all repo events as JSON lines.

```text
bd events export
```

### `events tail`

Print repo events after a sequence number as JSON lines.

```text
bd events tail [--since <seq>]
```

| Flag | What it does |
| --- | --- |
| `--since` (value) | show events after this event sequence number, default 0 for all events |

### `export`

Export repo issues as beads JSON lines.

```text
bd export [options]
```

| Flag | What it does |
| --- | --- |
| `--all` (no&nbsp;value) | include ephemeral issues and memories |
| `--output, -o` (value) | write to this file instead of stdout |

### `forget`

Remove a saved memory.

```text
bd forget <key>
```

### `help`

List commands or show help for one command.

```text
bd help [<command>...]
```

### `history`

Show an issue's change history.

```text
bd history <id>
```

### `human list`

List open issues that need a human response.

```text
bd human list
```

### `human respond`

Add a response and close the issue.

```text
bd human respond <id> --file <file>
```

| Flag | What it does |
| --- | --- |
| `--file, -f` (value) | read the text from a file, or - for stdin |

### `import`

Import beads JSON lines from a file or stdin.

```text
bd import [<file>]
```

### `init`

Register this git repo with bd-lite.

```text
bd init [options]
```

| Flag | What it does |
| --- | --- |
| `--prefix, -p` (value) | use this issue ID prefix |
| `--non-interactive` (no&nbsp;value) | accepted for compatibility, has no effect |

### `label add`

Add a label to one or more issues.

```text
bd label add <id> [<id>...] <label>
```

### `label list`

List an issue's labels.

```text
bd label list <id>
```

### `label list-all`

Count each label across all repo issues.

```text
bd label list-all
```

### `label remove`

Remove a label from one or more issues.

```text
bd label remove <id> [<id>...]
    <label>
```

### `list`

List issues that match the filters.

```text
bd list [options]
```

| Flag | What it does |
| --- | --- |
| `-n, --limit` (value) | maximum rows, 0 for all |
| `--label, --labels, -l` (value,&nbsp;repeats) | require all of these labels, comma separated or repeated |
| `--status, -s` (value,&nbsp;repeats) | match these statuses, comma separated or repeated, all means every status, closed included |
| `--exclude-label` (value,&nbsp;repeats) | exclude any of these labels, comma separated or repeated |
| `--type, -t` (value) | match this issue type |
| `--include-ephemeral` (no&nbsp;value) | include ephemeral issues |
| `--ephemeral` (no&nbsp;value) | show only ephemeral issues |
| `--all` (no&nbsp;value) | include closed issues when no status filter is given |
| `--created-after` (value) | show issues created after this date or ISO timestamp |
| `--closed-after` (value) | show issues closed after this date or ISO timestamp, use `--all` to include closed issues |
| `--title-contains` (value) | match title text without case sensitivity |
| `--assignee, -a` (value) | match this assignee |
| `--parent` (value) | show children of this issue |
| `--label-any` (value,&nbsp;repeats) | require any of these labels, comma separated or repeated |
| `--external-contains` (value) | match text in the external reference, case sensitive |
| `--brief` (no&nbsp;value) | omit description, design, acceptance criteria and notes from JSON |
| `--meta` (value,&nbsp;repeats) | require a metadata value, may be repeated |

### `memories`

List saved memories, optionally matching text.

```text
bd memories [<text>...]
```

### `prime`

Print the agent guide and saved memories.

```text
bd prime [options]
```

| Flag | What it does |
| --- | --- |
| `--no-memories` (no&nbsp;value) | omit saved memories from the guide |
| `--hook-json` (optional value with =) | wrap the guide in hook JSON, style is default, cursor or copilot |

### `query`

Find issues using a query expression.

```text
bd query "<expr>" [options]
```

| Flag | What it does |
| --- | --- |
| `-n, --limit` (value) | maximum rows, 0 for all |
| `--all, -a` (no&nbsp;value) | include closed issues |

See [Query expressions](#query-expressions) for what you can write in `<expr>`.

### `ready`

List open issues with no blocking dependencies.

```text
bd ready [options]
```

| Flag | What it does |
| --- | --- |
| `-n, --limit` (value) | maximum rows, 0 for all |
| `--label, --labels, -l` (value,&nbsp;repeats) | require all of these labels, comma separated or repeated |
| `--exclude-label` (value,&nbsp;repeats) | exclude any of these labels, comma separated or repeated |

### `remember`

Save a repo memory.

```text
bd remember "text" [options]
```

| Flag | What it does |
| --- | --- |
| `--key` (value) | use this memory key instead of generating one |

### `reopen`

Reopen one or more issues.

```text
bd reopen <id> [<id>...] [options]
```

| Flag | What it does |
| --- | --- |
| `--reason, -r` (value) | accepted for compatibility, has no effect |

### `search`

Search titles, descriptions, IDs, comments and close reasons, including closed issues.

```text
bd search <text> [options]
```

| Flag | What it does |
| --- | --- |
| `-n, --limit` (value) | maximum rows, 0 for all |
| `--status, -s` (value,&nbsp;repeats) | match these statuses, comma separated or repeated, all means every status, closed included |
| `--all, -a` (no&nbsp;value) | accepted for compatibility, search already includes closed issues |

### `show`

Show one or more issues.

```text
bd show <id> [<id>...] [options]
```

| Flag | What it does |
| --- | --- |
| `--include-dependents` (no&nbsp;value) | include dependents in JSON, text always includes them |
| `--brief-deps` (no&nbsp;value) | accepted for compatibility, has no effect |
| `--include-comments` (no&nbsp;value) | include comments in JSON, text always includes them |

### `stale`

List issues with no recent updates.

```text
bd stale [options]
```

| Flag | What it does |
| --- | --- |
| `-n, --limit` (value) | maximum rows, 0 for all |
| `--days, -d` (value) | minimum days since the last update, default 30 |
| `--status, -s` (value,&nbsp;repeats) | match these statuses, comma separated or repeated |

### `stats`

Show repo issue totals.

```text
bd stats
```

### `status`

Show repo issue totals.

```text
bd status
```

### `undefer`

Remove deferral from one or more issues.

```text
bd undefer <id> [<id>...]
```

### `update`

Update one or more issues.

```text
bd update <id> [<id>...] [options]
```

| Flag | What it does |
| --- | --- |
| `--title` (value) | set the title |
| `--description, -d` (value) | set the description |
| `--acceptance` (value) | set the acceptance criteria |
| `--design` (value) | set the design |
| `--notes` (value) | set the notes |
| `--body-file` (value) | read the description from a file, with LF line endings |
| `--design-file` (value) | read the design from a file, or - for stdin |
| `--priority, -p` (value) | set priority from 0 to 4 |
| `--type, -t` (value) | set the issue type |
| `--assignee, -a` (value) | set the assignee |
| `--external-ref` (value) | set the external reference |
| `--claim` (no&nbsp;value) | assign to the actor and set in_progress, refuse if claimed by someone else |
| `--status, -s` (value) | set the status |
| `--if-assignee` (value) | update only when the current assignee matches, empty matches unassigned |
| `--if-status` (value) | update only when the current status matches |
| `--parent` (value) | set the parent, empty removes it |
| `--add-label` (value,&nbsp;repeats) | add labels, comma separated or repeated |
| `--remove-label` (value,&nbsp;repeats) | remove labels, comma separated or repeated |
| `--stdin` (no&nbsp;value) | read the description from stdin |
| `--meta` (value,&nbsp;repeats) | set a metadata value, may be repeated |
| `--unset-meta` (value,&nbsp;repeats) | remove a metadata key, may be repeated |

### `version`

Print the client version.

```text
bd version
```

## Global flags

| Flag | What it does |
| --- | --- |
| `--json` (no&nbsp;value) | Print JSON output. |
| `--actor` (value) | Use this name as the actor for writes. |
| `-C` (value) | Run from this folder. |
| `--quiet, -q` (no&nbsp;value) | Accepted, no effect. |
| `--verbose, -v` (no&nbsp;value) | Accepted, no effect. |
| `--sandbox` (no&nbsp;value) | Accepted, no effect. |
| `--no-daemon` (no&nbsp;value) | Accepted, no effect. |
| `--help, -h` (no&nbsp;value) | Show help for the command. |
| `--version` (no&nbsp;value) | Show the version when no command is given. |

## Command groups

- `attachment` runs only with a subcommand: `attachment list`, `attachment get`, `attachment remove`.
- `comments` runs on its own and with a subcommand: `comments add`.
- `human` runs only with a subcommand: `human list`, `human respond`.
- `dep` runs only with a subcommand: `dep add`, `dep remove`, `dep list`, `dep tree`.
- `label` runs only with a subcommand: `label add`, `label remove`, `label list`, `label list-all`.
- `events` runs only with a subcommand: `events export`, `events tail`.
- `dolt` runs only with a subcommand: `dolt push`, `dolt pull`, `dolt remote`.
- `hooks` runs only with a subcommand: `hooks run`.

## Commands that do nothing

If you come from beads: `bd dolt push`, `bd dolt pull`, `bd dolt remote` and `bd hooks run` do nothing, so old scripts and git hooks keep working. The dolt commands print `bd-lite: no sync needed` and exit 0. The hooks command prints nothing and exits 0. An unknown flag on these commands exits 1. These commands accept global flags, and bd-lite also accepts `dolt push --force` and `dolt pull --remote <name>`. Other `dolt` subcommands exit 2, and so do `hooks install`, `hooks list` and `hooks uninstall`.

## Board commands

- `bd-lite board`: Show board state, startup setting and address when on. Flags: `--repo <value>`, `--all`, `--base <value>`, `--open`
- `bd-lite board --open`: Show the same information and open the board in a browser if it is on and a desktop is available. Flags: `--repo <value>`, `--all`, `--base <value>`, `--open`
- `bd-lite board start`: Serve the board and print its address. Flags: `--repo <value>`, `--all`, `--base <value>`, `--open`
- `bd-lite board start --open`: Serve the board, print its address and open it in a browser when a desktop is available. Flags: `--repo <value>`, `--all`, `--base <value>`, `--open`
- `bd-lite board stop`: Turn the board off.
- `bd-lite board startup on`: Serve the board when your computer starts. Leave the current board state as it is.
- `bd-lite board startup off`: Keep the board off when your computer starts. Leave the current board state as it is.
<!-- generated:end -->

## Query expressions

`bd query "<expr>"` lists the items that match an expression. A comparison is a field, an operator and a value, such as `priority<=1`.

This one lists open bugs and tasks with a high priority:

```bash
bd query "(type=bug OR type=task) AND priority<=1"
```

- `status`, `type`, `assignee` and `id` compare the whole value. Use `=` or `!=`.
- `priority` takes a number, and you can put a `P` in front of it. Use `=`, `!=`, `<`, `<=`, `>` or `>=`.
- `title`, `description` and `notes` take `=` and `!=`. `=` matches when the text contains the value. Upper and lower case count as the same.
- `label` and `parent` take `=` and `!=`. `label=bug` matches an item that has that label. `parent=<id>` matches the children of that item.
- `created`, `updated` and `closed` take all six operators. The value is a date such as `2027-01-31`, an ISO time or an age. `12h`, `30d` and `2w` mean that long ago, so `updated<30d` matches items with no update in the last 30 days.

You can join comparisons with `AND` and `OR` and group them with brackets. Put `NOT` in front of one to reverse it. bd-lite works out `AND` before `OR`, so use brackets when you mix them. Quote a value that has spaces, and put the whole expression in quotes for your shell.

`bd query` leaves out closed items unless your expression names `status` or you pass `--all`. `bd query` shows 50 rows unless you pass `--limit`.

More samples. Items with "log in" in the title and without the `ui` label:

```bash
bd query "title='log in' AND NOT label=ui"
```

Items closed in the last week:

```bash
bd query "status=closed AND closed>7d"
```

## Exit codes

- `0`: The call worked. An empty result also exits 0.
- `1`: The call failed. Read stderr for the cause, such as an unknown flag, a missing item, a claim held by another actor, or a server that is down.
- `2`: bd-lite does not run this command or subcommand, or two inputs clash, such as text as an argument together with `--body-file`. Change the call. A retry gives the same answer.
- `13`: An `--if-assignee` or `--if-status` guard did not match, so bd-lite did not change that item. Read the item again before you decide what to do.
- `130`: Ctrl+C interrupted a call that bd-lite handed to the beads `bd`. Check what the call saved before you run it again.

An update of several items can save some and refuse others. The exit code is then 1 or 13. Stdout lists the items bd-lite saved, and stderr lists the ones it did not save. This is the stderr of `bd update dm-7dd dm-zzz --priority 3`, where only the first item exists:

```text
Error resolving dm-zzz: no issue found matching "dm-zzz"
Error: 1 of 2 issues failed to update
  dm-zzz: resolving issue: no issue found matching "dm-zzz"
```

A repo in beads mode hands the whole call to the beads `bd` and returns its exit code, which can be a code not listed here.

## Errors that are about setup

```text
bd-lite server not reachable at <url>
```

Exit 1. Start the server with `bd-lite start`. See [Start, stop and logs](/bd-lite/guides/troubleshooting/#start-stop-and-logs).

```text
not in a git repo: bd-lite reads the repo name from the git root
```

Exit 1. Run `bd` inside a git repo. The folder name of the git root is the repo name.

```text
not in a bd-lite repo, run bd init
```

Exit 1. Run `bd init` once in that repo. See [First repo](/bd-lite/get-started/first-repo/).

```text
Error: tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on
```

Exit 1. A switch is running or writes are off. Wait for the switch, or run `bd-lite writable on`.

## Coming from beads

bd-lite follows beads 1.3.1. It runs the `bd` commands you use day to day and refuses the rest with a clear error. For the choice between the two tools, see [Switching from beads](/bd-lite/guides/switching/). The beads side of this section comes from the beads 1.3.1 command reference.

### Commands that work the same

bd-lite's tests replay a script of `bd` calls and compare the result with what bd 1.3.1 printed for the same calls. The check covers exit codes, error text and `--json` output. These commands are in that script:

| Area | Commands |
| --- | --- |
| Items | `create`, `update`, `close`, `reopen`, `defer`, `show`, `list`, `ready`, `search`, `children` |
| Comments | `comment`, `comments`, `comments add` |
| Dependencies and labels | `dep add`, `dep remove`, `dep list`, `label add`, `label remove` |
| Questions for a person | `human list`, `human respond` |
| Memories | `remember`, `memories`, `forget` |
| Data | `import`, `export`, `events export`, `events tail`, `stats` |

`query`, `stale`, `history`, `count`, `undefer`, `status`, `label list` and `label list-all` exist in both tools. That script does not call them, so check their output before a script of yours depends on it.

Claims work as in beads. `bd update <id> --claim` by a second actor exits 1:

```text
Error updating dm-ica: issue already claimed by Claude
Error: 1 of 1 issues failed to update
  dm-ica: updating issue: issue already claimed by Claude
```

### Commands that work differently

- `init`: Registers the git repo with the server and adds a bd-lite section to `AGENTS.md`. It takes `--prefix` and no other beads flag. It refuses a repo with a `.beads` folder and points you to `bd-lite switch tracker`.
- `version`: Prints the bd-lite version.
- `prime`: Prints bd-lite's own agent guide. It takes `--no-memories` and `--hook-json`. It refuses the beads flags `--full`, `--mcp`, `--memories-only`, `--export` and `--stealth`.
- `ready`: Shows 10 rows unless you pass `--limit`. The beads reference gives 100 as its default.
- `close`: Needs at least one ID. beads closes the last touched item when you give none. `--force` closes an item that another assignee holds. bd-lite refuses the short form `-f`.
- `reopen`: Accepts `--reason` and drops it.
- `defer`: `--until` takes a date such as `2027-01-31` or an ISO timestamp. `tomorrow` or `+1h` exits 1 with `Error: invalid date: tomorrow`. bd-lite saves `--reason` as a comment that starts with `Deferred:`. beads appends it to the notes.
- `human respond`: Takes the answer as an argument or from `--file`. It refuses `--response`.
- `create`, `update`, `list` with metadata: bd-lite uses `--meta key=value`, `--meta-file` and `--unset-meta`. It refuses the beads flags `--metadata`, `--set-metadata`, `--unset-metadata` and `--metadata-field`.
- `events export`, `events tail`: Work without setup. bd 1.3.1 keeps its event journal only when `.beads/config.yaml` has `events-journal: true`.

The `dolt` commands and `hooks run` are under [Commands that do nothing](#commands-that-do-nothing).

`bd blocked` counts only `blocks` and `parent-child` dependencies. Beads also counts `waits-for` and `conditional-blocks`. `bd dep tree` has no `--status`, `--format` or `--max-rows`. `bd delete` also removes attachments, which beads does not have. When it refuses because an item has dependents, the error text has a period where beads has a semicolon.

Global flags differ too. `-C` works, but bd-lite refuses its long form `--directory`. You can pass `--quiet`, `--verbose`, `--sandbox` and `--no-daemon`, but they change nothing. bd-lite also refuses `--db`, `--readonly`, `--global`, `--profile`, `--dolt-auto-commit` and `--ignore-schema-skew`. A short flag that takes a value accepts it attached or as the next word, for example `-n0` or `-n 0`.

bd-lite refuses the beads aliases `done`, `new` and `view`. Write `close`, `create` and `show`.

### Flags that are missing

A flag bd-lite does not know exits 1 and names the flag:

```text
Error: unknown flag: --priority
```

These flags are in the beads 1.3.1 reference, and bd-lite refuses them. If a command is in neither this list nor the one above, it takes the same flags in both tools.

<!-- generated:flags:start -->
- `ready`: `--assignee`, `--unassigned`, `--priority`, `--type`, `--exclude-type`, `--parent`, `--label-any`, `--sort`, `--offset`, `--claim`, `--explain`, `--include-deferred`, `--include-ephemeral`, `--has-metadata-key`, `--metadata-field`, `--gated`, `--mol`, `--mol-type`, `--plain`, `--pretty`
- `list`: `--priority`, `--priority-min`, `--priority-max`, `--sort`, `--reverse`, `--offset`, `--id`, `--title`, `--desc-contains`, `--notes-contains`, `--empty-description`, `--no-assignee`, `--no-labels`, `--no-parent`, `--label-pattern`, `--label-regex`, `--exclude-type`, `--created-before`, `--closed-before`, `--updated-after`, `--updated-before`, `--defer-after`, `--defer-before`, `--due-after`, `--due-before`, `--overdue`, `--deferred`, `--ready`, `--pinned`, `--no-pinned`, `--has-metadata-key`, `--metadata-field`, `--spec`, `--mol-type`, `--wisp-type`, `--include-gates`, `--include-infra`, `--include-templates`, `--skip-labels`, `--format`, `--long`, `--flat`, `--tree`, `--pretty`, `--no-pager`, `--watch`
- `show`: `--children`, `--refs`, `--thread`, `--short`, `--long`, `--id`, `--as-of`, `--current`, `--local-time`, `--watch`
- `search`: `--query`, `--type`, `--assignee`, `--no-assignee`, `--label`, `--label-any`, `--no-labels`, `--priority-min`, `--priority-max`, `--desc-contains`, `--notes-contains`, `--external-contains`, `--empty-description`, `--created-after`, `--created-before`, `--updated-after`, `--updated-before`, `--closed-after`, `--closed-before`, `--has-metadata-key`, `--metadata-field`, `--sort`, `--reverse`, `--long`
- `query`: `--sort`, `--reverse`, `--offset`, `--long`, `--parse-only`
- `count`: `--by-status`, `--by-priority`, `--by-type`, `--by-assignee`, `--by-label`, `--priority`, `--priority-min`, `--priority-max`, `--id`, `--title`, `--title-contains`, `--desc-contains`, `--notes-contains`, `--empty-description`, `--label-any`, `--no-assignee`, `--no-labels`, `--created-after`, `--created-before`, `--updated-after`, `--updated-before`, `--closed-after`, `--closed-before`, `--include-infra`
- `create`: `--id`, `--due`, `--defer`, `--estimate`, `--append-notes`, `--dry-run`, `--validate`, `--force`, `--graph`, `--repo`, `--context`, `--skills`, `--spec-id`, `--mol-type`, `--wisp-type`, `--waits-for`, `--waits-for-gate`, `--no-history`, `--no-inherit-labels`, `--event-actor`, `--event-category`, `--event-payload`, `--event-target`
- `update`: `--append-notes`, `--set-labels`, `--due`, `--defer`, `--estimate`, `--ephemeral`, `--persistent`, `--allow-empty-description`, `--await-id`, `--spec-id`, `--session`, `--history`, `--no-history`
- `close`: `--reason-file`, `--suggest-next`, `--claim-next`, `--continue`, `--no-auto`, `--session`
- `dep add`: `--blocked-by`, `--depends-on`, `--file`, `--no-cycle-check`
- `import`: `--input`, `--dry-run`, `--dedup`, `--allow-stale`
- `export`: `--include-memories`, `--include-infra`, `--scrub`. Here `export --all` adds the memories.
- `history`: `--limit`
- `children`: `--pretty`
- `comments`: `--local-time`
- `comments add`: `--author`
- `human list`: `--status`
- `status`: `--all`, `--assigned`, `--no-activity`
- `help`: `--all`, `--doc`, `--list`, `--docs-root`, `--docs-version`
- `dep tree`: `--status`, `--format`, `--max-rows`
<!-- generated:flags:end -->

### Commands that are missing

A command bd-lite does not run exits 2:

```text
mail: not supported by bd-lite.
```

When `real_bd` in the client config points at a beads `bd`, the line ends with `Flip to beads if you need it.`

Some of them have a direct replacement. Each line names the beads command, then what to use:

<!-- generated:replacements:start -->
- `assign <id> <name>`: `update <id> --assignee <name>`
- `priority <id> <n>`: `update <id> --priority <n>`
- `tag <id> <label>`: `label add <id> <label>`
- `link <id1> <id2>`: `dep add <id1> <id2>`
- `q "<title>"`: `create "<title>" --silent`
- `worktree`: `git worktree add <path> -b <branch>`
- `doctor`: `bd-lite doctor`
- `backup`: The nightly backup, see [Backup](/bd-lite/guides/backup/)
<!-- generated:replacements:end -->

The rest have no replacement:

<!-- generated:missing:start -->
| Area | Missing commands |
| --- | --- |
| Items | `edit`, `note`, `create-form`, `todo`, `rename`, `promote`, `duplicate`, `supersede`, `state`, `set-state`, `label propagate`, `human dismiss`, `human stats` |
| Views and reports | `epic`, `graph`, `dep cycles`, `dep relate`, `dep unrelate`, `duplicates`, `find-duplicates`, `orphans`, `lint`, `diff`, `statuses`, `types`, `info`, `where`, `context`, `audit`, `metrics` |
| Workflows | `mol`, `formula`, `cook`, `gate`, `merge-slot`, `swarm`, `ship` |
| Dolt and stored data | `dolt` apart from the three above, `branch`, `vc`, `federation`, `compact`, `flatten`, `gc`, `prune`, `purge`, `recompute-blocked`, `restore`, `migrate`, `rename-prefix`, `sql`, `batch` |
| Other trackers | `github`, `gitlab`, `jira`, `linear`, `ado`, `notion`, `mail` |
| Setup and config | `setup`, `upgrade`, `config`, `kv`, `recall`, `rules`, `repo`, `admin`, `bootstrap`, `onboard`, `quickstart`, `init-safety`, `preflight`, `ping`, `completion` |
<!-- generated:missing:end -->

`bd delete` removes items for good. The [nightly backup](/bd-lite/guides/backup/) has the older copy, and you can get the items back by [restoring it](/bd-lite/guides/restore/). `bd update <id> --notes` replaces the notes, where the beads `note` command appends to them.

### Find the calls your agents make

Before a switch, `bd-lite switch tracker` prints each `bd` call in your agent files and scripts that bd-lite cannot run, then asks whether to go on. [Review before copying](/bd-lite/guides/switching/#review-before-copying) lists the files it reads.

After a switch, the client logs each refused command and flag name. It does not log flag values. `bd-lite status` shows the log:

```text
unsupported calls (log: /home/you/.bd-lite/unsupported-calls.jsonl):
  bd mail: 1 calls, last 2026-12-17 21:57 UTC, in demo
  bd list --priority: 1 calls, last 2026-12-17 21:57 UTC, in demo
```

If a repo needs a missing command, move that repo back with `bd-lite switch beads --repo .` and leave the others in bd-lite. See [Going back to beads](/bd-lite/guides/switching/#going-back-to-beads).

### Only in bd-lite

`attach` and the `attachment` commands put files on an item. beads has no such command. The board shows the files. See [Attachments](/bd-lite/how-it-works/items/#attachments).