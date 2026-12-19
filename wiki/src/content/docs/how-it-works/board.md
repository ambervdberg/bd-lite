---
title: Board
description: Turn the board on and off, see what you can do on it, and use metadata, write rules and attachments on items.
---

The board is a web page that the bd-lite server serves. It shows the same items `bd` works with, and you can edit them there. It is optional: `bd` does everything without it.

<figure class="board-figure">
<a href="../../images/board-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/board-phone-light.png" /><img src="../../images/board-wide-light.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items" loading="lazy" /></picture></a>
<a href="../../images/board-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/board-phone-dark.png" /><img src="../../images/board-wide-dark.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items" loading="lazy" /></picture></a>
<figcaption>The board with sample items. Open the picture to see it full size.</figcaption>
</figure>


This page also covers what an item can hold next to its text: [metadata](#metadata), [write rules](#write-rules) and [attachments](#attachments). To change colours and fonts, see [Board theming](../../guides/board-theming/).

## Turn it on and off

Setup asks `Serve the board when your computer starts?`. You can change that answer at any time with these commands.

### Start

```console
$ bd-lite board start
http://127.0.0.1:8790/board?repo=demo-shop
```

Start serves the board and prints its address. Run inside a repo, the address opens that repo.

- `--repo <name>` picks another repo.
- `--all` shows all repos.
- `--open` also opens the address in a browser, when the machine has a desktop.
- `--base <url>` prints the address with another server address. Use it when your browser reaches the server under a different name than `server_url` in `config.json`.

On a server with a [token](../../guides/several-machines/#token), the printed address goes through `/board/login` and holds the token. Treat that link like a password.

### See the state

```console
$ bd-lite board
Board: on
Board on startup: off
http://127.0.0.1:8790/board?repo=demo-shop
```

Without a subcommand it shows whether the board is served now, the startup setting and the address.

### Stop

```console
$ bd-lite board stop
Board off.
  Start it:          bd-lite board start
  Start and open it: bd-lite board start --open
```

Stop turns the board off while `bd` and the API keep working. `/board` then answers 404 with a note that says how to start it.

### At startup

Start and stop change the board now. They leave the startup setting alone, so after a restart of the server the board is back to what that setting says.

Change the startup setting with `bd-lite board startup on` or `bd-lite board startup off`.

A fresh database starts with both off, and setup sets both from your answer. An upgrade from a version without the startup setting takes the board's state at that moment as the startup setting, once.

## What you see

### Columns

The board has six columns: Deferred, Open, Ready, In progress, Blocked and Closed.

- Ready holds the open items that `bd ready` returns, in the same order.
- Open holds the other open items, such as those that wait for another item.
- Closed shows the last 7 days.
- Deferred and Closed start folded.

### Search and filters

Above the columns sit a repo dropdown, a search box and filters for label, type and priority.

The repo dropdown saves `?repo=` in the address, so a bookmark or shared link opens the same repo. A link to a repo the server does not know shows a note and all repos.

The `Needs you` button shows only the open items with the `human` label, which is how an agent asks a person something. Its count tells you how many wait. The button starts off on each load and the board does not remember it.

### Items

Click a card to open the item. There you can:

- change its title, status, type, priority, assignee, labels, parent and dependencies
- edit the description and acceptance criteria
- add comments and files
- close it with a reason

The create button at the top adds a new item.

Drag a card to another column to change its status, or to another spot in its column to change the order. You cannot drag between Open and Ready, since the server works out which open items are ready.

### Changes from agents and from you

Changes that agents make with `bd` show up on the board without a reload.

Your own edits are saved under the board actor. That is the name setup took from `git config --global user.name`, or `board` when git has none. The item history shows that name.

### Read only

The board turns read only, with a banner, while a switch to or from beads runs and for repos in beads mode.

## Metadata and write rules

### Metadata

Each item can hold text keys with text values, for facts that do not fit a label.

- `bd create "Title" --meta key=value` sets a key. Repeat `--meta` for more keys. `--meta-file <file>` reads a JSON object, and a `--meta` on the command line wins over the file.
- `bd update <id> --meta key=value` sets a key and `--unset-meta key` removes one.
- `bd list --meta key=value` filters. Repeated filters must all match.

`bd show` prints a METADATA section. `bd show --json`, `bd list --json` and `bd export` include `metadata` when it is not empty, and imports keep it.

### Write rules

A write rule makes a label demand a metadata key. It is for teams whose tools depend on that key being there.

```console
$ bd-lite rule set demo-shop --label release --key version --hint "Use the version from package.json"
$ bd create "Ship it" --labels release
Error: <item>: label "release" needs metadata key "version" with a value
Hint: Use the version from package.json
```

The line before the colon names the item, and a create has no id yet, so a fixed phrase for a new item stands there. The create exits with code 1 and saves nothing. With `--meta version=1.2.0` it passes.

- `--values a,b,c` limits the key to those values. Without it any text that is not empty passes.
- `--hint` is optional.
- `bd-lite rule list <repo>` prints the rules as JSON.
- `bd-lite rule remove <repo> --label X --key Y` removes one.

When a rule is checked:

- On `bd create`, `bd update` and `bd label add`, and only when the write adds the label or touches the key.
- Items that broke the rule before it existed stay as they are, and other writes to them pass.
- Imports and switches skip the check.

Rules belong to a repo and go when the repo is removed. The [HTTP API](../../reference/http-api/) has the rule routes.

## Attachments

```bash
bd attach <id> <file>
```

An item takes PNG, JPEG, GIF, WebP, PDF and UTF-8 Markdown (`.md`) files, up to 10 MB per file. The server looks at the content of the file as well as its name. Two real refusals:

```text
Error: unknown file type for "notes.txt": only PNG, JPEG, WebP, GIF, PDF and UTF-8 Markdown (.md) are allowed
Error: attachment "notes.md" already exists on demo-shop-sza: rename the file before attaching it
```

<figure class="board-figure">
<a href="../../images/item-attachments-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/item-attachments-phone-light.png" /><img src="../../images/item-attachments-wide-light.png" alt="A board item with an image and a Markdown file attached" loading="lazy" /></picture></a>
<a href="../../images/item-attachments-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/item-attachments-phone-dark.png" /><img src="../../images/item-attachments-wide-dark.png" alt="A board item with an image and a Markdown file attached" loading="lazy" /></picture></a>
<figcaption>A sample item with an image and a Markdown file attached.</figcaption>
</figure>

<figure class="board-figure">
<a href="../../images/item-full-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><img src="../../images/item-full-wide-light.png" alt="An item page with description, acceptance criteria, attachments, comments, a parent and a linked item" loading="lazy" /></a>
<a href="../../images/item-full-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><img src="../../images/item-full-wide-dark.png" alt="An item page with description, acceptance criteria, attachments, comments, a parent and a linked item" loading="lazy" /></a>
<figcaption>A sample item while an agent works on it, with comments, a parent and an item that waits on it.</figcaption>
</figure>

The other attachment commands:

- `bd show <id>` and `bd attachment list <id>` list the files of an item.
- `bd attachment get <id> <name> --out <path>` saves one. It refuses to overwrite a file unless you pass `--force`.
- `bd attachment remove <id> <name>` removes one.

On the board you add files in the item with `Add file` or by dropping them on it. [Switching from beads](../../guides/switching/#files-on-an-item) has a picture of that.

Attachments live in the database. [Backup](../../guides/backup/) says which backups include them, and the [HTTP API](../../reference/http-api/) has the attachment routes.
