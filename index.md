# bd-lite

bd-lite is an issue tracker that coding agents use through the `bd` command. It follows [beads](https://beads.gascity.com/), the tracker Steve Yegge made for agents, and runs on your own machine as one small server with one SQLite file.

To try it, [install](/bd-lite/get-started/install/) it and register your [first repo](/bd-lite/get-started/first-repo/). [What a trial changes on your machine](#what-a-trial-changes-on-your-machine) lists what setup touches and how to leave.

See [What is new](https://github.com/ambervdberg/bd-lite/blob/main/CHANGELOG.md) for the changes in each release.

## What an agent does with it

A new agent session knows nothing about the last one. With bd-lite, a hook prints a short guide to `bd` when the session starts, and the agent picks up the work from there:

```console
$ bd ready
○ demo-shop-fm5 P0 [bug] Fix the price rounding on the cart page
○ demo-shop-wj6 P2 Write the search query

$ bd update demo-shop-fm5 --claim
$ bd comment demo-shop-fm5 "Rounding happens twice, in cart.js and in the API."
$ bd close demo-shop-fm5 --reason "Round once, in the API"
```

- `bd ready` lists the open items that no other item blocks, most urgent first.
- The claim puts the agent's name on the item. A second agent that tries the same claim gets `issue already claimed by <name>` and moves on.
- The comment and the close reason stay on the item, so the next session can read why the work ended the way it did.

[Agents](/bd-lite/how-it-works/agents/) walks through a whole session.

You follow and edit the same items on a [board](/bd-lite/how-it-works/board/) in your browser.

<figure class="board-figure">
<a href="images/board-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="images/board-phone-light.png" /><img src="images/board-wide-light.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items" loading="lazy" /></picture></a>
<a href="images/board-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="images/board-phone-dark.png" /><img src="images/board-wide-dark.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items" loading="lazy" /></picture></a>
<figcaption>The board with sample items. Open the picture to see it full size.</figcaption>
</figure>

## If you want a tracker for your agents

### Compared with a todo file

A todo file works for one agent in one checkout. With a second session it breaks down: both agents start on the same line, and their edits to the file collide across branches and worktrees.

bd-lite keeps the items on the server, outside the git tree, so all sessions and worktrees of a repo share one list. The server checks each claim, which means two agents cannot hold the same item. An item can depend on another one, and `bd ready` leaves it out until that other item is closed.

### Compared with GitHub Issues

GitHub Issues is made for people, and you reach it over the network. An agent needs a token for it and waits on an API call for each read.

`bd ready` answers from your own machine, in about 55 ms on our Linux test machine ([Speed](/bd-lite/reference/speed/)). Half-done plans and agent notes stay on your machine too. GitHub Issues remains a good place for the bug reports of your users.

<span id="what-an-item-holds"></span>

### What an item has

Items have a type, a priority from 0 to 4, labels, a parent, comments and file attachments. `bd` calls them issues in its output.

Agents can also save facts about the repo, such as `bd remember "Run the tests with make test"`. Each later session gets those facts at its start.

## If you use beads now

Your agents keep typing `bd`, and your hooks and scripts keep calling it. bd-lite answers the commands of beads 1.3.1 that a plain tracker needs. [Commands](/bd-lite/reference/commands/) lists them. A command it does not have exits with code 2 and `not supported by bd-lite`.

**What changes.** Your items move from a Dolt database in each repo to one SQLite database behind a local server. There is nothing left to sync. In our measurements `bd list` and `bd ready` run two to three times as fast ([Speed](/bd-lite/reference/speed/)). You also get the board and file attachments on items.

**What you lose.**

- Molecules, formulas, gates and wisps
- Dolt branches and sync
- Links to trackers such as GitHub, Jira and Linear
- Messages between agents
- Work without a running server

**How you move.** You move one repo at a time with `bd-lite switch tracker --repo .`, and `bd-lite switch beads --repo .` copies it back. Repos you have not moved stay on beads and keep working.

[Switching from beads](/bd-lite/guides/switching/) has the full comparison and the steps.

## What a trial changes on your machine

You need [uv](https://docs.astral.sh/uv/) and git, on Linux or Windows. bd-lite is free and MIT licensed.

`bd-lite setup` asks its questions first and then does this:

- It puts `~/.bd-lite/bin` first on your PATH. That folder has `bd`, `bd-lite` and `bd-lite-server` in it.
- It starts the server as a user service on `http://127.0.0.1:8790`. The server listens on your own machine only and keeps its data in `~/.bd-lite/server/tracker.db`.
- It schedules a backup each night at 03:30 into `~/.bd-lite/server/backups/` and keeps the newest 7 days.
- It adds a session start hook to the agent tools you pick, such as Claude Code or Codex.

To leave, run `bd-lite uninstall` and then `uv tool uninstall bd-lite`. Your items stay in `~/.bd-lite` until you delete that folder. [Uninstall](/bd-lite/guides/upgrade-and-uninstall/#uninstall) explains the check it runs first.

## Where to start

[Install](/bd-lite/get-started/install/), then [First repo](/bd-lite/get-started/first-repo/). Agents can read the whole wiki through [`llms.txt`](/bd-lite/llms.txt).