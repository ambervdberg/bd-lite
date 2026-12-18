---
title: Switching from beads
description: What you keep and what you lose when you move from beads to bd-lite, and the commands to move a repo there and back.
---

You keep the `bd` command, your issue IDs and your history. Your agents keep running `bd ready`, `bd update --claim` and `bd close` as before. The issues move out of the Dolt database in each repo and into one SQLite database behind a small server on your machine.

The move is a copy. Your `.beads` folder stays as it is, and one command copies a repo back to beads.

The first half of this page helps you decide. The commands start at [What a trial costs you](#what-a-trial-costs-you).

## What stays the same

- The `bd` commands agents use day to day. [Commands](../../reference/commands/) has the full list of commands and flags. The JSON output matches beads 1.3.1.
- Issue IDs, prefixes, labels, deps, comments, memories and the event history. The switch copies all of them.
- The export format. `bd export` writes the same JSONL as beads, which is also your way out.
- Old scripts and git hooks. `bd dolt push`, `bd dolt pull` and `bd dolt remote` print `bd-lite: no sync needed` and exit 0. `bd hooks run` exits 0 without output.

## What changes

| | beads | bd-lite |
| --- | --- | --- |
| Where items are kept | A Dolt database in each repo, or a Dolt server | One SQLite database on one server, by default in `~/.bd-lite/server/tracker.db` |
| What must run | Nothing | The bd-lite server. Setup installs it as a user service |
| Several machines | Dolt push and pull, or a shared server | All machines talk to the same server. See [Several machines](../several-machines/) |
| Backups | To a folder or DoltHub | Nightly to a local folder. You can add [Azure](../backup/#azure-blob), [S3](../backup/#s3-cloudflare-r2-backblaze-b2-minio) or [git](../backup/#git) |
| Issue types and statuses | You can add your own | Types are `task`, `bug`, `feature`, `chore`, `epic` and `signal`. Statuses are `open`, `in_progress`, `blocked`, `deferred` and `closed` |

## What you lose

Stay on beads if you depend on one of these. bd-lite is a plain tracker and leaves them out on purpose.

| beads feature | In bd-lite |
| --- | --- |
| Workflows: molecules, formulas, gates and the wisp commands | Not there. Parents group steps and deps put them in order. A dep on an item labeled `human` is a wait on a person, and `bd human list` shows those. Ephemeral items (`bd create --ephemeral`) still exist and stay out of normal lists |
| Branches, merges and federation of the item data | Not there. One server holds the data, so there is nothing to sync or merge. `bd dolt` subcommands other than `push`, `pull` and `remote` are refused |
| Sync with GitHub, GitLab, Jira, Linear, Azure DevOps and Notion | Not there |
| Messages between agents | Not there |
| Work without a running server | Not possible. With the server down, `bd` prints `bd-lite server not reachable at http://127.0.0.1:8790` and exits 1 |
| Issues that travel with the git repo | Issues live on your server. Someone who clones the repo gets none of them |
| Custom issue types and statuses | Items with such a value are copied as they are. `bd create` refuses a type outside the fixed list |
| Compaction and history squash | Not there. The SQLite database stays small without it |
| `bd worktree` | Refused with a pointer to `git worktree`, which does the job |

A command bd-lite does not know fails with exit code 2 and a clear line:

```text
$ bd mol list
mol: not supported by bd-lite.
$ echo $?
2
```

bd-lite logs each of these calls, and `bd-lite status` lists them, so you can see what your agents still try. The [report before the copy](#review-before-copying) finds such calls in your repo files before you move.

## What you gain

- A board in your browser, built in, where you follow and edit the work. See [Board](../../how-it-works/board/).
- Files on an item: images, PDFs and Markdown. See [attachments](../../how-it-works/board/#attachments).
- Speed. `bd list` and `bd ready` ran two to three times as fast as beads 1.3.1 on the same data. [Speed](../../reference/speed/) has the numbers and the script to measure your own machine.
- No Dolt sync to run or repair.

### Files on an item

The board shows the files attached to an item as a row of previews. Open the picture to see it full size.

<figure class="board-figure">
<a href="../../images/item-attachments-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/item-attachments-phone-light.png" /><img src="../../images/item-attachments-wide-light.png" alt="A board item with an image and a Markdown file attached" loading="lazy" /></picture></a>
<a href="../../images/item-attachments-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/item-attachments-phone-dark.png" /><img src="../../images/item-attachments-wide-dark.png" alt="A board item with an image and a Markdown file attached" loading="lazy" /></picture></a>
<figcaption>A sample item with an image and a Markdown file attached.</figcaption>
</figure>

## What a trial costs you

You can run both side by side. A repo is in tracker mode or in beads mode. In tracker mode `bd` keeps its items in bd-lite. In beads mode `bd` passes each call on to your beads `bd`. So you can move one repo, work in it for a week and leave the others on beads.

What you need first:

- bd-lite installed, see [Install](../../get-started/install/). At setup, answer no to `You use beads now. Switch to bd-lite?` to keep all repos on beads until you move them yourself.
- Your beads `bd` kept on the machine. The switch uses it to read and write the Dolt data. If it sits in the uv bin folder, [move it first](../../get-started/install/#a-beads-bd-in-the-uv-bin-folder).
- The path of that beads `bd` saved as `real_bd`. Setup finds it on PATH. To set it by hand, run `bd-lite init-config --real-bd '<beads bd path>'`. bd-lite's own `bd` is refused in that role.

Run switches on the machine that holds the repo checkouts. The server stores each repo's mode, so one switch holds for the clients on all your machines.

## Look first, change nothing

```bash
bd-lite switch tracker --repo . --dry-run
```

`--repo` takes the path of the repo root. The dry run prints the counts on both sides and changes nothing.

```text
repo                     side     issues labels   deps comments events
shop                     beads       214     96    131       58   1840
shop                     tracker       -      -      -        -      -  not in bd-lite
```

For a repo that is on both sides, the last column says `differs` when the counts are not equal.

The dry run needs a running server and a beads database in the checkout. It does not pull from a Dolt remote, so the beads side is your local data.

## Move one repo

```bash
bd-lite switch tracker --repo .
```

1. It prints a report, see [Review before copying](#review-before-copying).
2. It asks `Go on with the switch? [y/N]`.
3. It copies the repo. Expect a wait of about half a minute before the copy starts.
4. It ends with `bd-lite: switched 1 repos to tracker`.

From then on `bd` in that repo talks to bd-lite, on each of your machines.

## Review before copying

Before a switch to tracker changes anything, it prints a report per repo:

```text
shop: 214 issues, 96 labels, 131 deps, 58 comments, 1840 events in beads
  bd mol: bd-lite cannot run it, used in CLAUDE.md:41, scripts/release.sh:12
  types bd-lite does not know: spike
user hook files:
  bd compact: bd-lite cannot run it, used in /home/you/.claude/settings.json:27
Go on with the switch? [y/N]
```

Fix the listed lines, or accept that those calls will exit 2. [Commands](../../reference/commands/) lists what bd-lite runs.

The report looks for `bd` calls in these places:

- In each repo: `AGENTS.md`, `CLAUDE.md`, `.claude/`, `.codex/` and `scripts/`.
- In your user hook files: `~/.claude/settings.json`, `~/.claude/settings.local.json`, `~/.codex/hooks.json` and `~/.codex/config.toml`.

Answer no and you get `bd-lite: switch stopped, nothing changed`. `--yes` skips the question and still prints the report. Without a terminal `--yes` is required:

```bash
bd-lite switch tracker --repo . --yes
```

## Move all repos

Save the parent folders that hold your repos, then switch:

```bash
bd-lite init-config --roots '<repo parent folder>'
bd-lite switch tracker --all
```

How `--all` finds your repos:

- It looks one level below each root for folders with a beads database (`.beads/metadata.json`).
- Join several roots with the PATH separator of your system: a colon on Linux and macOS, a semicolon on Windows.
- `BD_LITE_ROOTS` overrides the saved roots. `switch --roots '<folders>'` overrides both for that call.
- Two repos with the same folder name under different roots are refused.

A successful `--all` switch also changes these:

- The server's default mode, which is the mode for repos it does not know yet.
- This machine's `mode` file.
- `~/.config/bd/config.yaml` gets `readonly: true`, so a stray beads `bd` cannot write into Dolt data that bd-lite replaced. Switching all repos back to beads removes that key. A one-repo switch leaves it alone.

Repos still in beads mode keep working, since calls that bd-lite passes on to beads carry `--readonly=false`.

## What the switch does

You do not need this section to switch. It is here for when you want to know what happens to your data.

On the way to tracker:

1. The server stops taking writes and sets the target modes. A `bd` write in these seconds gets `tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on`.
2. The switch waits 32 s, until no client on any machine can still hold an old mode in its cache.
3. It pulls each repo that has a Dolt remote, then exports its issues and events with your beads `bd`.
4. It saves that export as `issues.jsonl` and `events.jsonl` under `~/.bd-lite/server/switch-backups/<repo>/<time>/` on the machine that runs the switch. `BD_LITE_HOME` moves that base folder. The files stay until you delete them.
5. It copies all selected repos in one server transaction.
6. It compares the counts of issues, labels, deps and comments on both sides, and the number of new events. A difference stops the switch.

When a step fails, the switch puts the old modes back and turns writes on again, as long as the server confirms that. If it cannot, the message says so.

`--no-sync` skips the Dolt pull and push. Use it for a rehearsal on copies of your repos.

None of this removes your Dolt data. The `.beads` folder stays in the repo.

## When a switch stops

| Message | What to do |
| --- | --- |
| `no beads bd: real_bd is not set or missing in <config.json>` | Run `bd-lite init-config --real-bd '<beads bd path>'`. Nothing was changed |
| `the switch asks to go on after its report. Run it in a terminal, or pass --yes.` | Add `--yes` |
| `no repo roots. Run bd-lite init-config --roots <folders> or set BD_LITE_ROOTS.` | Save the roots, or use `--repo` |
| `<repo>: found under two roots (...)` | Rename or move one of the two folders |
| `a switch is already running (lock <path>)` | Wait for the other switch. A lock whose process is gone is taken over |
| `the last switch to tracker did not finish, run it again` | Rerun the same command from the same machine |
| `<repo>: counts differ after the switch: ...` | The modes are back as they were. Rerun, and compare the two sides with `--dry-run` if it happens again |
| `... Writes are still off: run bd-lite writable on.` | Read the rest of the message first, then run that command |

Progress is kept in `switch.json` in the client config folder, normally `~/.bd-lite`.

- A switch to tracker that stopped mid-copy: follow [Interrupted switch to tracker](../restore/#interrupted-switch-to-tracker) and keep both copies until that is done.
- A stopped switch to beads: run it again. Its imports update by ID.

## Going back to beads

```bash
bd-lite switch beads --repo .
bd-lite switch beads --all
```

The first copies one repo back, the second all of them. Both need the beads `bd` saved as `real_bd`. With `--all`, each repo in bd-lite needs a checkout under your roots, or the switch stops with `in bd-lite but not under the roots: <names>`.

Know this before you go back:

- Attachments stay behind in `tracker.db`. The JSONL that goes to beads does not hold them. Save the ones you need with `bd attachment get <id> <name> --out <path>`.
- A repo you created in bd-lite has no beads database. The switch runs the beads `bd init --prefix` for it, with the prefix from the server.
- The switch adds `signal` to `types.custom` in beads, since beads refuses to import a type it does not know.
- Labels, deps and memories you removed in bd-lite are removed in beads too, for the items bd-lite holds. Items that exist only in Dolt are left alone.
- If beads has a newer version of an item, the switch stops with `beads has newer rows than bd-lite, not imported: <ids>`.

The switch can end with a warning such as `no Dolt remote, push skipped` or `push failed: ...`. The copy is then in your local Dolt database and goes out with the next push.

To remove bd-lite after that, see [Uninstall](../operations/#uninstall).

## Switch from a backup

When the server is down or its database is lost, you can still get back to beads from a nightly backup:

```bash
bd-lite switch beads --all --from-backup
bd-lite switch beads --repo . --from-backup '<backup day folder>'
```

Without a folder it takes the newest local nightly backup under `~/.bd-lite/server/backups`. That includes a complete older snapshot left by a backup that was interrupted. Run it on a machine where that backup folder is present.

- It imports the JSONL by issue ID and checks the counts.
- It cannot make a new beads database, since a backup holds no prefix. A repo that was created in bd-lite and never had a `.beads` folder is refused.
- It refuses rows that beads reports as newer. Keep your current exports and sort out those items before you try again.
- A server that does answer is left read only.
- With `--all`, the local `mode` file becomes `beads` and the old mode cache is removed.

[Restore](../restore/) has the same steps by hand, and the other recovery cases.

## Modes

The server stores a mode per repo and a default for repos it does not know. This is where `bd` sends a call:

| Repo | What `bd` does |
| --- | --- |
| In tracker mode | Sends the call to the bd-lite server |
| In beads mode | Hands the whole call to your beads `bd` |
| Unknown to the server, has a `.beads` folder, a beads `bd` is set | Prints a note and hands the call to beads |
| Unknown to the server, no `.beads` folder | Says `not in a bd-lite repo, run bd init` |

The server refuses writes to a repo in beads mode, and the board shows it read only.

How the client caches modes:

- It keeps them for 30 s in `modes.json` in the client config folder.
- It asks again at once when a write comes back with the news that the repo moved to beads.
- When the server does not answer, it uses its last cache for that server. With no cache it reads the local `mode` file.
