---
title: First repo
description: Register a git repo with bd init, create and close a first item, or move a repo that already uses beads.
---

After [Install](../install/), a repo needs one command before `bd` works in it. Pick the part that fits:

- [A repo without beads](#a-repo-without-beads): register it with `bd init` and try a first item.
- [A repo that already uses beads](#a-repo-that-already-uses-beads): move it with `bd-lite switch`.

## A repo without beads

### 1. Register the repo

In the repo's folder:

```console
$ bd init
✓ bd-lite repo demo-shop registered with prefix demo-shop
AGENTS.md: added the bd prime section to /home/you/repos/demo-shop/AGENTS.md
```

The repo's name is the name of its git root folder. The prefix starts each item id and comes from that name, or from `bd init --prefix <prefix>`.

`bd init` writes nothing into the repo except a short section in `AGENTS.md`, which tells agents without a session hook to run `bd prime`. It creates the file when there is none. [Agents](../../how-it-works/agents/) explains that section.

### 2. Create two items

Create two items and make the first wait for the second. `--silent` prints only the new id:

```console
$ bd create "Add a search box to the product page" --type feature --priority 1 --silent
demo-shop-sza
$ bd create "Write the search query" --type task --silent
demo-shop-wj6
$ bd dep add demo-shop-sza demo-shop-wj6
$ bd ready
○ demo-shop-wj6 P2 Write the search query

--------------------------------------------------------------------------------
Ready: 1 issues with no active blockers
```

`bd ready` shows only the query task, since the search box waits for it.

Your ids will differ. The sample leaves out the line that `bd dep add` prints and the legend under the list.

### 3. Close one item

Close the task and the search box shows up:

```console
$ bd close demo-shop-wj6 --reason "Done"
$ bd ready
○ demo-shop-sza P1 Add a search box to the product page
```

### 4. Start an agent

Your agents need no further setup. Start a new agent session in the repo, and the session hook gives the agent its guide to `bd`.

### More commands

- `bd show <id>` prints one item in full.
- `bd list` lists the open items.
- `bd-lite board start` turns the [board](../../how-it-works/board/) on and prints a link that opens this repo's items in your browser.
- `bd <command> --help` shows the flags of one command. [Commands](../../reference/commands/) lists the rest.

## A repo that already uses beads

Before you start:

- Keep the beads `bd` on the machine, since bd-lite uses it to read your beads data. When it sits in the uv bin folder, move it first, see [A beads bd in the uv bin folder](../install/#a-beads-bd-in-the-uv-bin-folder).
- Setup finds the beads `bd` on PATH or takes `--real-bd '<beads bd path>'`.
- At the setup question `You use beads now. Switch to bd-lite?` you can answer no, the default. All your repos then stay on beads until you move one.

From the repo you want to move:

```bash
bd-lite switch tracker --repo .
```

The switch prints a report first, with the item counts and the `bd` calls in your repo that bd-lite does not support, and asks before it copies. Add `--dry-run` to see the counts and change nothing.

To go back:

```bash
bd-lite switch beads --repo .
```

[Switching from beads](../../guides/switching/) covers the report, the safety checks and how to move all repos at once.

## When bd refuses

| Message | What it means |
| --- | --- |
| `not in a git repo: bd-lite reads the repo name from the git root` | Run `bd` inside a git repo. Run `git init` first when the folder has none. |
| `not in a bd-lite repo, run bd init` | This repo is not registered yet. Run `bd init`. |
| `Error: repo "<name>" is already registered in bd-lite` | You or another checkout with the same folder name ran `bd init` before. `bd` already works here. See [repo identity](../../guides/several-machines/#repo-identity) when the other checkout is a different project. |
| `<name> has a .beads folder, so it already holds beads data.` | The repo uses beads. Move it with the steps in [A repo that already uses beads](#a-repo-that-already-uses-beads). |
| `Error: tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on` | Writes are off on the server. `bd-lite setup` turns them on. `bd-lite writable on` does it by hand. |
| `bd-lite server not reachable at <address>` | The server is down. Run `bd-lite start`. |
