# bd-lite

A fast issue tracker for coding agents, compatible with [beads](https://beads.gascity.com/) and its `bd` command. It runs on your own machine as one small server with one SQLite file.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://ambervdberg.github.io/bd-lite/images/board-wide-dark.png">
  <img src="https://ambervdberg.github.io/bd-lite/images/board-wide-light.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items">
</picture>

## Why bd-lite

- All agent sessions and worktrees of a repo share one list.
- Agents never work on the same item because of claims.
- `bd ready` answers two to three times as fast as native beads.
- You can follow and edit the same items on a built in board in your browser.
- Items can hold files such as screenshots and logs, and the board shows them on the item.

## Coming from beads

- Your agents keep their `bd` commands, and the JSON output matches beads 1.3.1.
- The move copies your issues, IDs, comments and history. Your `.beads` folder stays as it is.
- Easily switch to native beads and back again with one command.

## Install

```bash
uv tool install bd-lite
bd-lite setup
```

Setup asks its questions first. It then puts `bd` on your PATH, starts the server as a user service on 127.0.0.1:8790, schedules a nightly backup and adds a session start hook to the agent tools you pick. To leave, run `bd-lite uninstall`, then `uv tool uninstall bd-lite`. Your items stay in `~/.bd-lite`.

No uv yet? The [Install page](https://ambervdberg.github.io/bd-lite/get-started/install/) shows how to get it first.

## What an agent does with it

A hook gives each new agent session a short guide to `bd`. The agent then finds work, reads it, claims it, leaves notes and closes it:

```console
$ bd ready
○ demo-shop-fm5 P0 [bug] Fix the price rounding on the cart page
$ bd show demo-shop-fm5
$ bd update demo-shop-fm5 --claim
$ bd comment demo-shop-fm5 "Rounding happens twice, in cart.js and in the API."
$ bd close demo-shop-fm5 --reason "Round once, in the API"
```

The next session reads the same item, comments included, and picks up where this one stopped.

## Status

bd-lite runs on Linux and Windows. macOS should work but is untested. It is in beta: commands may still change before 1.0.0. MIT licensed.

## Docs

Go to the wiki for the full documentation: [bd-lite wiki](https://ambervdberg.github.io/bd-lite/)
