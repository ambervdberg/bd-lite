# Commands

`bd` is the command your agents call. This page lists what it runs in bd-lite. If you use beads today, start at [Coming from beads](#coming-from-beads). The admin command `bd-lite` has its own list under [Admin commands](/bd-lite/guides/operations/#admin-commands).

The client prints the help for one command itself:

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

From 1.0.0 on, commands, flags, exit codes and `--json` fields change or go away only in a major version. New ones come in a minor version. Other printed text may change in any release. Releases below 1.0.0 make no such promise.

## Coming from beads

bd-lite follows beads 1.3.1. It runs the daily part of `bd` and refuses the rest with a clear error. For the choice between the two tools, see [Switching from beads](/bd-lite/guides/switching/). The beads side of this section comes from the beads 1.3.1 command reference.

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

| Command | What bd-lite does |
| --- | --- |
| `init` | Registers the git repo with the server and adds a bd-lite section to `AGENTS.md`. It takes `--prefix` and no other beads flag. A repo with a `.beads` folder is refused with a pointer to `bd-lite switch tracker`. |
| `version` | Prints the bd-lite version. |
| `prime` | Prints bd-lite's own agent guide. It takes `--no-memories` and `--hook-json`. The beads flags `--full`, `--mcp`, `--memories-only`, `--export` and `--stealth` are refused. |
| `dolt push`, `dolt pull`, `dolt remote` | Print `bd-lite: no sync needed` and exit 0. A flag such as `--remote` or `--force` exits 1. Other `dolt` subcommands exit 2. |
| `hooks run` | Prints nothing and exits 0, so the beads git hooks keep passing. `hooks install`, `hooks list` and `hooks uninstall` exit 2. |
| `ready` | Shows 10 rows unless you pass `--limit`. The beads reference gives 100 as its default. |
| `close` | Needs at least one ID. beads closes the last touched item when you give none. `--force` closes an item that another assignee holds. The short form `-f` is refused. |
| `reopen` | Accepts `--reason` and drops it. |
| `defer` | `--until` takes a date such as `2027-01-31` or an ISO timestamp. `tomorrow` or `+1h` exits 1 with `Error: invalid date: tomorrow`. `--reason` is saved as a comment that starts with `Deferred:`. beads appends it to the notes. |
| `human respond` | Takes the answer as an argument or from `--file`. `--response` is refused. |
| `create`, `update`, `list` with metadata | bd-lite uses `--meta key=value`, `--meta-file` and `--unset-meta`. The beads flags `--metadata`, `--set-metadata`, `--unset-metadata` and `--metadata-field` are refused. |
| `events export`, `events tail` | Work without setup. bd 1.3.1 keeps its event journal only when `.beads/config.yaml` has `events-journal: true`. |

`bd blocked` counts only `blocks` and `parent-child` dependencies. Beads also counts `waits-for` and `conditional-blocks`. `bd dep tree` has no `--status`, `--format` or `--max-rows`. `bd delete` also removes attachments, which beads does not have. Its dependents refusal uses a period where beads uses a semicolon.

Global flags differ too. `-C` works and its long form `--directory` is refused. `--quiet`, `--verbose`, `--sandbox` and `--no-daemon` are accepted and change nothing. `--db`, `--readonly`, `--global`, `--profile`, `--dolt-auto-commit` and `--ignore-schema-skew` are refused.

The beads aliases `done`, `new` and `view` are refused. Write `close`, `create` and `show`.

### Flags that are missing

A flag bd-lite does not know exits 1 and names the flag:

```text
Error: unknown flag: --priority
```

These flags are in the beads 1.3.1 reference and are refused here. A command named in neither this table nor the one above takes the same flags in both tools.

<!-- generated:flags:start -->
| Command | Refused flags |
| --- | --- |
| `ready` | `--assignee`, `--unassigned`, `--priority`, `--type`, `--exclude-type`, `--parent`, `--label-any`, `--sort`, `--offset`, `--claim`, `--explain`, `--include-deferred`, `--include-ephemeral`, `--has-metadata-key`, `--metadata-field`, `--gated`, `--mol`, `--mol-type`, `--plain`, `--pretty` |
| `list` | `--priority`, `--priority-min`, `--priority-max`, `--sort`, `--reverse`, `--offset`, `--id`, `--title`, `--desc-contains`, `--notes-contains`, `--empty-description`, `--no-assignee`, `--no-labels`, `--no-parent`, `--label-pattern`, `--label-regex`, `--exclude-type`, `--created-before`, `--closed-before`, `--updated-after`, `--updated-before`, `--defer-after`, `--defer-before`, `--due-after`, `--due-before`, `--overdue`, `--deferred`, `--ready`, `--pinned`, `--no-pinned`, `--has-metadata-key`, `--metadata-field`, `--spec`, `--mol-type`, `--wisp-type`, `--include-gates`, `--include-infra`, `--include-templates`, `--skip-labels`, `--format`, `--long`, `--flat`, `--tree`, `--pretty`, `--no-pager`, `--watch` |
| `show` | `--children`, `--refs`, `--thread`, `--include-comments`, `--short`, `--long`, `--id`, `--as-of`, `--current`, `--local-time`, `--watch` |
| `search` | `--query`, `--type`, `--assignee`, `--no-assignee`, `--label`, `--label-any`, `--no-labels`, `--priority-min`, `--priority-max`, `--desc-contains`, `--notes-contains`, `--external-contains`, `--empty-description`, `--created-after`, `--created-before`, `--updated-after`, `--updated-before`, `--closed-after`, `--closed-before`, `--has-metadata-key`, `--metadata-field`, `--sort`, `--reverse`, `--long` |
| `query` | `--sort`, `--reverse`, `--offset`, `--long`, `--parse-only` |
| `count` | `--by-status`, `--by-priority`, `--by-type`, `--by-assignee`, `--by-label`, `--priority`, `--priority-min`, `--priority-max`, `--id`, `--title`, `--title-contains`, `--desc-contains`, `--notes-contains`, `--empty-description`, `--label-any`, `--no-assignee`, `--no-labels`, `--created-after`, `--created-before`, `--updated-after`, `--updated-before`, `--closed-after`, `--closed-before`, `--include-infra` |
| `create` | `--id`, `--due`, `--defer`, `--estimate`, `--append-notes`, `--dry-run`, `--validate`, `--force`, `--graph`, `--repo`, `--context`, `--skills`, `--spec-id`, `--mol-type`, `--wisp-type`, `--waits-for`, `--waits-for-gate`, `--no-history`, `--no-inherit-labels`, `--event-actor`, `--event-category`, `--event-payload`, `--event-target` |
| `update` | `--append-notes`, `--set-labels`, `--due`, `--defer`, `--estimate`, `--ephemeral`, `--persistent`, `--allow-empty-description`, `--await-id`, `--spec-id`, `--session`, `--history`, `--no-history` |
| `close` | `--reason-file`, `--suggest-next`, `--claim-next`, `--continue`, `--no-auto`, `--session` |
| `dep add` | `--blocked-by`, `--depends-on`, `--file`, `--no-cycle-check` |
| `import` | `--input`, `--dry-run`, `--dedup`, `--allow-stale` |
| `export` | `--include-memories`, `--include-infra`, `--scrub`. Here `export --all` adds the memories. |
| `history` | `--limit` |
| `children` | `--pretty` |
| `comments` | `--local-time` |
| `comments add` | `--author` |
| `human list` | `--status` |
| `status` | `--all`, `--assigned`, `--no-activity` |
| `help` | `--all`, `--doc`, `--list`, `--docs-root`, `--docs-version` |
| `dep tree` | `--status`, `--format`, `--max-rows` |
<!-- generated:flags:end -->

### Commands that are missing

A command bd-lite does not run exits 2:

```text
mail: not supported by bd-lite.
```

When a beads `bd` is set as `real_bd` in the client config, the line ends with `Flip to beads if you need it.`

Some of them have a direct replacement:

<!-- generated:replacements:start -->
| beads command | Use this |
| --- | --- |
| `assign <id> <name>` | `update <id> --assignee <name>` |
| `priority <id> <n>` | `update <id> --priority <n>` |
| `tag <id> <label>` | `label add <id> <label>` |
| `link <id1> <id2>` | `dep add <id1> <id2>` |
| `q "<title>"` | `create "<title>" --silent` |
| `worktree` | `git worktree add <path> -b <branch>` |
| `doctor` | `bd-lite doctor` |
| `backup` | The nightly backup, see [Backup](/bd-lite/guides/backup/) |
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

`bd delete` removes items for good. The [nightly backup](/bd-lite/guides/backup/) holds the older copy, and [restoring it](/bd-lite/guides/restore/) is the way back. `bd update <id> --notes` replaces the notes, where the beads `note` command appends to them.

### Find the calls your agents make

Before a switch, `bd-lite switch tracker` prints each `bd` call in your agent files and scripts that bd-lite cannot run, then asks whether to go on. [Review before copying](/bd-lite/guides/switching/#review-before-copying) lists the files it reads.

After a switch, the client logs each refused command and flag name. Flag values are not logged. `bd-lite status` shows the log:

```text
unsupported calls (log: /home/you/.bd-lite/unsupported-calls.jsonl):
  bd mail: 1 calls, last 2026-12-17 21:57 UTC, in demo
  bd list --priority: 1 calls, last 2026-12-17 21:57 UTC, in demo
```

If a repo needs a missing command, move that repo back with `bd-lite switch beads --repo .` and leave the others in bd-lite. See [Going back to beads](/bd-lite/guides/switching/#going-back-to-beads).

### Only in bd-lite

`attach` and the `attachment` commands put files on an item. beads has no such command. The board shows the files, see [Files on an item](/bd-lite/guides/switching/#files-on-an-item).

<!-- generated:start -->
## Command list

Global flags work on each command and are listed once, under the table.

| Command | What it does | Flags |
| --- | --- | --- |
| `help` | List commands or show help for one command. | None |
| `init` | Register this git repo with bd-lite. | `--prefix, -p` (value) use this issue ID prefix<br>`--non-interactive` (no value) accepted for compatibility, has no effect |
| `version` | Print the client version. | None |
| `prime` | Print the agent guide and saved memories. | `--no-memories` (no value) omit saved memories from the guide<br>`--hook-json` (optional value with =) wrap the guide in hook JSON, style is default, cursor or copilot |
| `ready` | List open issues with no blocking dependencies. | `-n, --limit` (value) maximum rows, 0 for all<br>`--label, --labels, -l` (value, repeats) require all of these labels, comma separated or repeated<br>`--exclude-label` (value, repeats) exclude any of these labels, comma separated or repeated |
| `blocked` | List issues with blocking dependencies. | `--parent` (value) show descendants of this issue<br>`--label, -l` (value, repeats) require all of these labels, comma separated or repeated<br>`--label-any` (value, repeats) require any of these labels, comma separated or repeated<br>`--exclude-label` (value, repeats) exclude any of these labels, comma separated or repeated |
| `list` | List issues that match the filters. | `-n, --limit` (value) maximum rows, 0 for all<br>`--label, --labels, -l` (value, repeats) require all of these labels, comma separated or repeated<br>`--status, -s` (value, repeats) match these statuses, comma separated or repeated, all means every status, closed included<br>`--exclude-label` (value, repeats) exclude any of these labels, comma separated or repeated<br>`--type, -t` (value) match this issue type<br>`--include-ephemeral` (no value) include ephemeral issues<br>`--ephemeral` (no value) show only ephemeral issues<br>`--all` (no value) include closed issues when no status filter is given<br>`--created-after` (value) show issues created after this date or ISO timestamp<br>`--closed-after` (value) show issues closed after this date or ISO timestamp, use --all to include closed issues<br>`--title-contains` (value) match title text without case sensitivity<br>`--assignee, -a` (value) match this assignee<br>`--parent` (value) show children of this issue<br>`--label-any` (value, repeats) require any of these labels, comma separated or repeated<br>`--external-contains` (value) match text in the external reference, case sensitive<br>`--brief` (no value) omit description, design, acceptance criteria and notes from JSON<br>`--meta` (value, repeats) require a metadata value, may be repeated |
| `show` | Show one or more issues. | `--include-dependents` (no value) include dependents in JSON, text always includes them<br>`--brief-deps` (no value) accepted for compatibility, has no effect |
| `attach` | Attach a file of up to 10 MB to an issue. | None |
| `attachment list` | List files attached to an issue. | None |
| `attachment get` | Save an attached file. | `--out` (value) save here instead of using the attachment name<br>`--force` (no value) overwrite an existing file |
| `attachment remove` | Remove an attached file. | None |
| `search` | Search issue titles and descriptions, including closed issues. | `-n, --limit` (value) maximum rows, 0 for all<br>`--status, -s` (value, repeats) match these statuses, comma separated or repeated, all means every status, closed included<br>`--all, -a` (no value) accepted for compatibility, search already includes closed issues |
| `query` | Find issues using a query expression. | `-n, --limit` (value) maximum rows, 0 for all<br>`--all, -a` (no value) include closed issues |
| `stale` | List issues with no recent updates. | `-n, --limit` (value) maximum rows, 0 for all<br>`--days, -d` (value) minimum days since the last update, default 30<br>`--status, -s` (value, repeats) match these statuses, comma separated or repeated |
| `history` | Show an issue's change history. | None |
| `children` | List an issue's children. | None |
| `comments` | List an issue's comments. | None |
| `comments add` | Add a comment to an issue. | `--file, -f` (value) read the text from a file, or - for stdin<br>`--stdin` (no value) read the text from stdin and trim trailing whitespace<br>`--body-file` (value) read the text from a file, with LF line endings |
| `comment` | Add a comment to an issue. | `--file, -f` (value) read the text from a file, or - for stdin<br>`--stdin` (no value) read the text from stdin and trim trailing whitespace<br>`--body-file` (value) read the text from a file, with LF line endings |
| `human list` | List open issues that need a human response. | None |
| `human respond` | Add a response and close the issue. | `--file, -f` (value) read the text from a file, or - for stdin |
| `stats` | Show repo issue totals. | None |
| `status` | Show repo issue totals. | None |
| `count` | Count matching issues, including closed issues by default. A query expression takes precedence over filters. | `--label, --labels, -l` (value, repeats) require all of these labels, comma separated or repeated<br>`--status, -s` (value, repeats) match these statuses, comma separated or repeated, all means every status, closed included<br>`--type, -t` (value) match this issue type<br>`--assignee, -a` (value) match this assignee |
| `memories` | List saved memories, optionally matching text. | None |
| `remember` | Save a repo memory. | `--key` (value) use this memory key instead of generating one |
| `forget` | Remove a saved memory. | None |
| `create` | Create one or more issues. | `--file, -f` (value) create issues from a beads Markdown file, or - for stdin<br>`--title` (value) set the title<br>`--description, -d` (value) set the description<br>`--acceptance` (value) set the acceptance criteria<br>`--design` (value) set the design<br>`--notes` (value) set the notes<br>`--body-file` (value) read the description from a file, with LF line endings<br>`--design-file` (value) read the design from a file, or - for stdin<br>`--priority, -p` (value) set priority from 0 to 4<br>`--type, -t` (value) set the issue type<br>`--assignee, -a` (value) set the assignee<br>`--external-ref` (value) set the external reference<br>`--labels, -l` (value, repeats) add labels, comma separated or repeated<br>`--parent` (value) create this issue under a parent<br>`--silent` (no value) print only the created IDs<br>`--deps` (value, repeats) add dependencies, comma separated or repeated, type defaults to blocks<br>`--ephemeral` (no value) create an ephemeral issue<br>`--stdin` (no value) read the description from stdin<br>`--meta` (value, repeats) set a metadata value, may be repeated<br>`--meta-file` (value) read metadata from a JSON object with text values, --meta takes precedence |
| `update` | Update one or more issues. | `--title` (value) set the title<br>`--description, -d` (value) set the description<br>`--acceptance` (value) set the acceptance criteria<br>`--design` (value) set the design<br>`--notes` (value) set the notes<br>`--body-file` (value) read the description from a file, with LF line endings<br>`--design-file` (value) read the design from a file, or - for stdin<br>`--priority, -p` (value) set priority from 0 to 4<br>`--type, -t` (value) set the issue type<br>`--assignee, -a` (value) set the assignee<br>`--external-ref` (value) set the external reference<br>`--claim` (no value) assign to the actor and set in_progress, refuse if claimed by someone else<br>`--status, -s` (value) set the status<br>`--if-assignee` (value) update only when the current assignee matches, empty matches unassigned<br>`--if-status` (value) update only when the current status matches<br>`--parent` (value) set the parent, empty removes it<br>`--add-label` (value, repeats) add labels, comma separated or repeated<br>`--remove-label` (value, repeats) remove labels, comma separated or repeated<br>`--stdin` (no value) read the description from stdin<br>`--meta` (value, repeats) set a metadata value, may be repeated<br>`--unset-meta` (value, repeats) remove a metadata key, may be repeated |
| `close` | Close one or more issues. | `--reason, -r` (value) why it is closed<br>`--force` (no value) close it even when another person holds it as assignee |
| `reopen` | Reopen one or more issues. | `--reason, -r` (value) accepted for compatibility, has no effect |
| `defer` | Defer one or more issues. | `--until` (value) wake at this date or ISO timestamp, omit to defer indefinitely<br>`--reason, -r` (value) add the reason as a comment prefixed with Deferred: |
| `undefer` | Remove deferral from one or more issues. | None |
| `delete` | Preview or permanently delete issues. | `-f, --force` (no value) perform the deletion and orphan dependents unless cascading<br>`--dry-run` (no value) preview without changing any rows<br>`--cascade` (no value) include all dependent issues, transitively<br>`--from-file` (value) read additional IDs from a file, one per line |
| `dep add` | Add a dependency between issues. | `--type, -t` (value) dependency type, default blocks |
| `dep remove` | Remove a dependency between issues. | None |
| `dep tree` | Show an issue's dependency tree. | `-d, --max-depth` (value) show depths 0 through n minus 1, default 50<br>`--direction` (value) down, up or both, default down<br>`--reverse` (no value) show dependents, the same as --direction up<br>`--show-all-paths` (no value) accepted for compatibility, has no effect |
| `dep list` | List issue dependencies. | `--direction` (value) down for dependencies, up for dependents, default down<br>`--type, -t` (value) show only this dependency type |
| `label list` | List an issue's labels. | None |
| `label list-all` | Count each label across all repo issues. | None |
| `label add` | Add a label to one or more issues. | None |
| `label remove` | Remove a label from one or more issues. | None |
| `events export` | Print all repo events as JSON lines. | None |
| `events tail` | Print repo events after a sequence number as JSON lines. | `--since` (value) show events after this event sequence number, default 0 for all events |
| `export` | Export repo issues as beads JSON lines. | `--all` (no value) include ephemeral issues and memories<br>`--output, -o` (value) write to this file instead of stdout |
| `import` | Import beads JSON lines from a file or stdin. | None |

### create --file

`bd create --file <file>` reads a beads Markdown file. Each `## Title` line starts an issue. A `### Priority`, `### Type`, `### Description`, `### Acceptance`, `### Design`, `### Notes`, `### Labels`, `### Assignee` or `### Deps` section sets that field. Text right under the title and any other section go into the description. Example, one line each: `## Fix the login bug`, `### Priority`, `1`, `### Labels`, `bug, web`.

## Global flags

| Flags | What it does |
| --- | --- |
| `--json` (no value) | Print JSON output. |
| `--actor` (value) | Use this name as the actor for writes. |
| `-C` (value) | Run from this folder. |
| `--quiet, -q` (no value) | Accepted, no effect. |
| `--verbose, -v` (no value) | Accepted, no effect. |
| `--sandbox` (no value) | Accepted, no effect. |
| `--no-daemon` (no value) | Accepted, no effect. |
| `--help, -h` (no value) | Show help for the command. |
| `--version` (no value) | Show the version when no command is given. |

## Command groups

- `attachment` runs only its subcommands: `attachment list`, `attachment get`, `attachment remove`.
- `comments` also runs as a command: `comments add`.
- `human` runs only its subcommands: `human list`, `human respond`.
- `dep` runs only its subcommands: `dep add`, `dep remove`, `dep list`, `dep tree`.
- `label` runs only its subcommands: `label add`, `label remove`, `label list`, `label list-all`.
- `events` runs only its subcommands: `events export`, `events tail`.
- `dolt` runs only its subcommands: `dolt push`, `dolt pull`, `dolt remote`.
- `hooks` runs only its subcommands: `hooks run`.

## Commands that do nothing

If you come from beads: `bd dolt push`, `bd dolt pull`, `bd dolt remote` and `bd hooks run` do nothing, so old scripts and git hooks keep working. The dolt commands print `bd-lite: no sync needed` and exit 0. The hooks command prints nothing and exits 0. An unknown flag on these commands exits 1. Global flags are accepted, as are `dolt push --force` and `dolt pull --remote <name>`.

## Read-only and unknown commands

See [Move all repos](/bd-lite/guides/switching/#move-all-repos) for how switching changes the native beads read-only setting.

An unknown command exits 2. An unknown flag exits 1.

## Board commands

| Command | Behavior |
| --- | --- |
| `bd-lite board` | Show board state, startup setting and address when on. |
| `bd-lite board start` | Serve the board and print its address. Flags: `--repo <value>`, `--all`, `--base <value>`, `--open` |
| `bd-lite board start --open` | Serve the board, print its address and open it in a browser when a desktop is available. Flags: `--repo <value>`, `--all`, `--base <value>`, `--open` |
| `bd-lite board stop` | Turn the board off. |
| `bd-lite board startup on` | Serve the board when your computer starts. Leave the current board state as it is. |
| `bd-lite board startup off` | Keep the board off when your computer starts. Leave the current board state as it is. |
<!-- generated:end -->

Regenerate this reference with `uv run --locked python scripts/gen_support.py`. [Contribute](/bd-lite/contribute/) says when.

## Exit codes

- `0`: The call worked. An empty result also exits 0.
- `1`: The call failed. Read stderr for the cause, such as an unknown flag, a missing item, a claim held by another actor, or a server that is down.
- `2`: bd-lite does not run this command or subcommand, or two inputs clash, such as text as an argument together with `--body-file`. Change the call. A retry gives the same answer.
- `13`: An `--if-assignee` or `--if-status` guard did not match, and that item was not written. Read the item again before you decide what to do.
- `130`: A call handed to the beads `bd` was interrupted with Ctrl+C. Check what was saved before you run it again.

An update of several items can save some and refuse others. The exit code is then 1 or 13. Stdout lists the items that were saved and stderr the ones that were not. This is the stderr of `bd update dm-7dd dm-zzz --priority 3`, where only the first item exists:

```text
Error resolving dm-zzz: no issue found matching "dm-zzz"
Error: 1 of 2 issues failed to update
  dm-zzz: resolving issue: no issue found matching "dm-zzz"
```

A repo in beads mode hands the whole call to the beads `bd` and returns its exit code, which can be a code not listed here.

## Errors that are about setup

| stderr | Exit | What to do |
| --- | --- | --- |
| `bd-lite server not reachable at <url>` | 1 | Start the server with `bd-lite start`. See [Start, stop and logs](/bd-lite/guides/operations/#start-stop-and-logs). |
| `not in a git repo: bd-lite reads the repo name from the git root` | 1 | Run `bd` inside a git repo. The folder name of the git root is the repo name. |
| `not in a bd-lite repo, run bd init` | 1 | Run `bd init` once in that repo. See [First repo](/bd-lite/get-started/first-repo/). |
| `Error: tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on` | 1 | A switch is running or writes are off. Wait for the switch, or run `bd-lite writable on`. |