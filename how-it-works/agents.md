# Agents

An agent learns `bd` from a guide that a hook prints at the start of each session. `bd-lite setup` adds that hook, so your agents can start right after setup.

## A session from the agent's side

### 1. The session starts

The hook runs `bd prime`. It prints a guide of about 75 lines and the repo's saved memories into the agent's context. With the board off, the guide starts like this:

```text
# bd: the issue tracker for this repo

`bd` (bd-lite) tracks this repo. Other sessions see your changes at once, with nothing to sync. Run `bd prime` only if this guide is missing.

## Rules

- Track all work in bd, not markdown lists or your todo tool.
- Create an issue before coding and claim it when you start.
- Pass `--actor "<your name>"` on each write for history.
- Give each issue context and acceptance criteria for the next agent.
- `--json` gives parseable output.
- When you name an item to the user, write its title, never only its id.
```

The rest lists the commands by task: find work, claim, create, update and close, deps, comments, attachments, the human queue and memories. [Items](/bd-lite/how-it-works/items/) explains what is on an item. Run `bd prime` in a registered repo to read all of it.

### 2. It finds work

```console
$ bd ready
○ demo-shop-fm5 P0 [bug] Fix the price rounding on the cart page
○ demo-shop-wj6 P2 Write the search query

--------------------------------------------------------------------------------
Ready: 2 issues with no active blockers
```

`bd ready` lists open items with no open blockers and puts the highest priority first. A third item, the search box, is missing from the list because it depends on the query task.

With `--json` the agent gets the same list as JSON. `bd show <id>` gives the description, the acceptance criteria, the deps and the comments of one item.

### 3. It claims an item

```console
$ bd update demo-shop-fm5 --claim --actor "Demo agent"
```

The claim sets the assignee and moves the item to in progress. The server takes one claim per item. A second agent that tries gets this error, with exit code 1:

```text
Error updating demo-shop-fm5: issue already claimed by Demo agent
```

### 4. It leaves a trail

```console
$ bd comment demo-shop-fm5 "Rounding happens twice, in cart.js and in the API."
$ bd create "Cart total ignores the coupon" --type bug --deps discovered-from:demo-shop-fm5
```

The agent writes its progress and decisions in comments. Work the agent finds on the way becomes a new item, so it is not lost when the session ends. `discovered-from` is a [dep type](/bd-lite/how-it-works/items/#dependencies) that links the new item to the old one and blocks nothing.

If the session dies here, the next one sees the claimed item with `bd list --status in_progress` and reads the comments.

### 5. It closes the item

```console
$ bd close demo-shop-fm5 --reason "Round once, in the API"
```

Items that waited for this one now show up in `bd ready`.

### Questions for you

An agent that needs a decision creates an item with the `human` label and makes its own item depend on it:

```console
$ bd create "Round prices up or to nearest?" --labels human --description "The cart and the invoice differ."
```

You find these under `Needs you` on the [board](/bd-lite/how-it-works/board/) or with `bd human list`. `bd human respond <id> --file <file>` adds your answer as a comment and closes the question, which frees the agent's item.

### Facts for later sessions

```console
$ bd remember "Run the tests with make test"
Remembered [run-the-tests-with-make-test]: Run the tests with make test
```

The next session gets that line under `Saved memories` at the end of its guide. `bd forget <key>` removes one.

### Commands bd-lite does not have

An agent trained on beads may try a command that bd-lite leaves out:

```console
$ bd mol list
mol: not supported by bd-lite.
```

That call exits with code 2, and the guide tells the agent not to retry. `bd-lite status` lists such calls with a count per command, so you can see which commands your agents try.

### Who did it

Each write records an actor. `bd` takes the first one it finds in this order:

1. `--actor`
2. `BEADS_ACTOR`
3. The agent tool it runs in (Claude Code, GitHub Copilot or Codex)
4. The git user name
5. `USERNAME` and `USER`

## Setup

`bd-lite setup` lists the agent tools it finds on this machine and connects the ones you leave on. It finds a tool by its user folder or by its command on PATH. This works the same on a machine that runs the server and on one that uses a server elsewhere.

- On a first setup each tool is on.
- Run setup again to change that. The list then shows what is connected now.
- Switching a tool off takes out only the bd-lite entry.
- A tool you installed later shows as off until you switch it on.
- `bd-lite setup --yes` on a rerun keeps each tool as it is.
- `--details` prints the files it changes.

Restart open agent sessions after setup, since an agent tool reads its hooks when a session starts.

`bd-lite doctor` checks each connection and prints a line such as `ok Codex: bd prime hook in <file>`.

## Files and hooks

| Tool | Files | What bd-lite adds |
| --- | --- | --- |
| Claude Code | `~/.bd-lite/claude-plugin/`, including `plugins/bd-lite/.claude-plugin/plugin.json` | A copy of the bundled marketplace and plugin `bd-lite@bd-lite`, installed at user scope through the Claude CLI. SessionStart and PreCompact run `bd prime`. |
| Codex | `~/.codex/hooks.json` and `~/.codex/config.toml` | SessionStart runs `bd prime --hook-json`. Setup adds `hooks = true` under `[features]` when the setting is missing. If it is already false, setup leaves it that way and prints a warning. |
| Cursor | `~/.cursor/hooks.json` | `sessionStart` runs `bd prime --hook-json=cursor`. A new file has `version: 1`. |
| GitHub Copilot | `~/.copilot/hooks/bd-lite.json` | `sessionStart` runs `bd prime --hook-json=copilot` with a 30 s timeout. A new file has `version: 1`. |
| Tools that read AGENTS.md | `<git root>/AGENTS.md`, written by `bd init` | A section between `<!-- BEGIN BD-LITE -->` and `<!-- END BD-LITE -->` asks the agent to run `bd prime` at session start and after compaction. |

Other entries in a hook file stay as they are. bd-lite finds its own entry by the exact `bd prime` command.

### The AGENTS.md section

The AGENTS.md section is for tools without a session hook, such as Windsurf and opencode. `bd init` adds it to the repo it registers, and setup leaves AGENTS.md alone. This is the whole section:

```markdown
<!-- BEGIN BD-LITE -->
## Issue tracking

This repo tracks work with bd (bd-lite). Run `bd prime` at the start of each session and after a compaction, and follow what it prints.
<!-- END BD-LITE -->
```

Aider reads AGENTS.md only with `read: AGENTS.md` in the repo's `.aider.conf.yml`, which you add yourself.

### Folders in other places

- `BD_LITE_CONFIG_HOME` moves the plugin copy away from `~/.bd-lite`.
- `CODEX_HOME` and `COPILOT_HOME` move those tools' folders.
- `CLAUDE_CONFIG_DIR` changes the Claude settings folder, normally `~/.claude`, where bd-lite reads `enabledPlugins` from `settings.json`. The Claude CLI keeps the plugin registration in its own files.

## Existing beads plugin

The beads plugin for Claude Code runs `bd prime` too, so with both plugins on a session gets the guide twice.

Setup looks for an enabled beads plugin in Claude's user `settings.json` and in the current repo's `.claude/settings.json` and `.claude/settings.local.json`. A higher scope that disables the plugin wins.

- When you answer yes to `You use beads now. Switch to bd-lite?`, setup turns the beads plugin off in each scope where it is on.
- Otherwise setup leaves the beads plugin alone, also with `--yes`. While both plugins are on it prints a warning with the exact `claude plugin disable <plugin> --scope <scope>` command. Run a project or local scope command in that repo.

To turn the plugin on again, run `claude plugin enable <plugin> --scope <scope>`.

## What bd prime prints

In a repo that bd-lite tracks, `bd prime` prints the packaged guide and then the repo's saved memories.

The guide's Rules section asks the agent to tell you an item's title when it mentions one, and to link that title to the board when the board is on.

- Outside a git repo, and in a repo the tracker does not know, it prints nothing. The hook runs in each folder you start a session in, so this keeps other projects clean.
- When the server is down, it still prints the guide, with a warning.
- `--no-memories` leaves the memories out. `BD_PRIME_MAX_MEMORIES` set to a whole number caps how many it prints.
- Claude Code cuts hook output at 10,000 characters, so `bd prime` keeps the guide and the memories together within 9,000 characters. One line then says how many memories it left out and points to `bd memories`.
- `--hook-json` wraps the text in the JSON that the tool reads.

### Your own notes in the guide

Put machine notes in `prime-local.md` in the client config folder (`BD_LITE_CONFIG_HOME` or `~/.bd-lite`).

- A `## ` heading in that file that matches a heading in the guide replaces that section, with its body and `###` subsections.
- Text under other headings goes at the end under `## Local notes`, in the order you wrote it.

### Repos in beads mode

In beads mode `bd prime` and `bd hooks run` go to the beads `bd`. In tracker mode `bd hooks run` does nothing and exits with code 0, so git hooks that beads installed keep working and do not block a commit. See [Switching from beads](/bd-lite/guides/switching/).

## Removal

To disconnect one tool, run `bd-lite setup` again and switch it off.

`bd-lite uninstall` disconnects all of them, after the safety check described in [Uninstall](/bd-lite/guides/upgrade-and-uninstall/#uninstall). It removes:

- the Claude Code plugin and marketplace
- the matching hook entries
- the marked AGENTS.md sections in the current repo and in repos under the saved roots

Other entries stay. Uninstall deletes a hook file or AGENTS.md that ends up empty. Codex keeps `hooks = true`, since other hooks may use it. Uninstall does not turn a beads plugin on again.

To remove the parts by hand:

1. Remove the `bd prime` entries from the hook files in the table.
2. Remove the marked section from AGENTS.md in each repo.
3. For Claude Code, run `claude plugin uninstall bd-lite@bd-lite --scope user`, then `claude plugin marketplace remove bd-lite`, and delete `~/.bd-lite/claude-plugin/`.
4. Leave `hooks = true` in `~/.codex/config.toml` when other Codex hooks need it.
5. Turn a beads plugin on again with `claude plugin enable <plugin> --scope <scope>` when you want it back.

Restart agent sessions after the change.