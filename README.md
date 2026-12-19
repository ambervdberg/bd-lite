# bd-lite

A fast issue tracker for coding agents, compatible with [beads](https://beads.gascity.com/) and its `bd` command. It runs on your own machine as one small server with one SQLite file.

[![PyPI](https://img.shields.io/pypi/v/bd-lite)](https://pypi.org/project/bd-lite/) [![License](https://img.shields.io/github/license/ambervdberg/bd-lite)](https://github.com/ambervdberg/bd-lite/blob/main/LICENSE)

Read the docs: [Get started](https://ambervdberg.github.io/bd-lite/get-started/install/), [Commands](https://ambervdberg.github.io/bd-lite/reference/commands/) and the [full wiki](https://ambervdberg.github.io/bd-lite/).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://ambervdberg.github.io/bd-lite/images/board-wide-dark.png">
  <img src="https://ambervdberg.github.io/bd-lite/images/board-wide-light.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items">
</picture>

## Why bd-lite

- All agent sessions and worktrees of a repo share one list.
- Agents never work on the same item because of claims.
- `bd ready` answers two to three times as fast as native beads.
- You can follow and edit the same items on a built in board in your browser.
- Your other machines and your phone can use the same tracker over Tailscale, SSH or your own network, see [Several machines](https://ambervdberg.github.io/bd-lite/guides/several-machines/).
- Items can hold files such as screenshots and logs, and the board shows them on the item.

## Coming from beads

- Your agents keep their `bd` commands, and the JSON output matches beads 1.3.1.
- The move copies your issues, IDs, comments and history. Your `.beads` folder stays as it is.
- Easily switch to native beads and back again with one command.

## Install

```bash
uv tool install bd-lite
bd-lite setup
cd your-repo
bd init
```

Setup asks its questions first. It then puts `bd` on your PATH, starts the server as a user service on 127.0.0.1:8790, schedules a nightly backup and adds a session start hook to the agent tools you pick. To leave, run `bd-lite uninstall`, then `uv tool uninstall bd-lite`. Your items stay in `~/.bd-lite`.

`bd init` turns on bd-lite for that repo and adds a short section about `bd` to its `AGENTS.md`, so agents without a session hook find the guide.

To upgrade, run `bd-lite stop`, `uv tool upgrade bd-lite` and `bd-lite setup --yes`.

No uv yet? The [Install page](https://ambervdberg.github.io/bd-lite/get-started/install/) shows how to get it first.

## What an agent does with it

A hook gives each new agent session a short guide to `bd`. You or an agent files items and makes one wait on another. The agent then finds work that nothing blocks, reads it, claims it, leaves notes and closes it:

```console
$ bd create "Fix the price rounding on the cart page" --type bug --priority 0 --silent
demo-shop-sgg.1
$ bd create "Show prices with two decimals everywhere" --silent
demo-shop-pp6
$ bd dep add demo-shop-pp6 demo-shop-sgg.1
$ bd ready
○ demo-shop-sgg.1 P0 [bug] Fix the price rounding on the cart page
$ bd update demo-shop-sgg.1 --claim
$ bd comment demo-shop-sgg.1 "Rounding happens twice, in cart.js and in the API."
$ bd close demo-shop-sgg.1 --reason "Round once, in the API"
$ bd ready
○ demo-shop-pp6 P2 Show prices with two decimals everywhere
```

`bd ready` lists only items that no open item blocks. Closing an item makes the items that waited on it ready. The next session reads the same item, comments included, and picks up where this one stopped. [Your first repo](https://ambervdberg.github.io/bd-lite/get-started/first-repo/) walks through it step by step. The sample ids above are examples, so yours will differ.

You can follow the same item on the board while the agent works on it:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://ambervdberg.github.io/bd-lite/images/item-full-wide-dark.png">
  <img src="https://ambervdberg.github.io/bd-lite/images/item-full-wide-light.png" alt="One item page with its description, acceptance criteria, two attachments, three comments, a parent item and an item that waits on it">
</picture>

## Status

bd-lite runs on Linux and Windows. macOS should work but is untested. MIT licensed.

## Docs

Go to the wiki for the full documentation: [bd-lite wiki](https://ambervdberg.github.io/bd-lite/)
