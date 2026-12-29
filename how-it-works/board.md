# Board

The board is a web page that the bd-lite server serves. It shows the same items `bd` works with, and you can edit them there. It is optional: `bd` does everything without it.

<figure class="board-figure">
<a href="../../images/board-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/board-phone-light.png" /><img src="../../images/board-wide-light.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items" loading="lazy" /></picture></a>
<a href="../../images/board-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/board-phone-dark.png" /><img src="../../images/board-wide-dark.png" alt="The bd-lite board with Open, Ready, In progress and Blocked columns of sample items" loading="lazy" /></picture></a>
<figcaption>The board with sample items. Open the picture to see it full size.</figcaption>
</figure>


[Items](/bd-lite/how-it-works/items/) explains what is on an item. To change colours and fonts, see [Board theming](/bd-lite/guides/board-theming/).

## Turn it on and off

Setup asks `Serve the board when your computer starts?`. You can change that answer at any time with these commands.

### Start

```console
$ bd-lite board start
http://127.0.0.1:8790/board?repo=demo-shop
```

Start serves the board and prints its address. If you run it inside a repo, the address opens that repo.

- `--repo <name>` picks another repo.
- `--all` shows all repos.
- `--open` also opens the address in a browser, when the machine has a desktop.
- `--base <url>` prints the address with another server address. Use it when your browser reaches the server under a different name than `server_url` in `config.json`.

On a server with a [token](/bd-lite/guides/several-machines/#token), the printed address goes through `/board/login` and has the token in it. Treat that link like a password.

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

In a new database the board and the startup setting are both off, and setup sets both from your answer.

## What you see

### Columns

The board has six columns: Deferred, Open, Ready, In progress, Blocked and Closed.

- Ready has the open items that `bd ready` returns, in the same order.
- Open has the other open items, such as those that wait for another item.
- Closed shows the last 7 days.
- Deferred and Closed start folded.

### Search and filters

Above the columns there is a repo dropdown, a search box and filters for label, type and priority.

The repo dropdown saves `?repo=` in the address, so a bookmark or shared link opens the same repo. A link to a repo the server does not know shows a note and all repos.

The `Needs you` button shows only the open items with the `human` label, which is how an agent asks a person something. Its count tells you how many wait. The board does not remember this button, so it is off each time you load the page.

### Items

The paperclip and number on a card show how many files are attached to the item.

Click a card to open the item. There you can:

- change its title, status, type, priority, assignee, labels, parent and dependencies
- edit the description and acceptance criteria
- add comments and files
- close it with a reason

<figure class="board-figure">
<a href="../../images/item-full-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><img src="../../images/item-full-wide-light.png" alt="An item page with description, acceptance criteria, attachments, comments, a parent and a linked item" loading="lazy" /></a>
<a href="../../images/item-full-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><img src="../../images/item-full-wide-dark.png" alt="An item page with description, acceptance criteria, attachments, comments, a parent and a linked item" loading="lazy" /></a>
<figcaption>A sample item while an agent works on it, with comments, a parent and an item that waits on it.</figcaption>
</figure>

The create button at the top adds a new item.

Drag a card to another column to change its status, or to another spot in its column to change the order. You cannot drag between Open and Ready, since the server works out which open items are ready.

### Changes from agents and from you

Changes that agents make with `bd` show up on the board without a reload.

The board saves your own edits under the board actor. That is the name setup took from `git config --global user.name`, or `board` when git has none. The item history shows that name.

### Read only

The board is read only and shows a banner while a switch to or from beads runs. The same goes for repos in beads mode.

## Metadata and write rules

### Metadata

Items can have [metadata](/bd-lite/how-it-works/items/#metadata), which is text you save under keys.

### Write rules

With a [write rule](/bd-lite/how-it-works/items/#write-rules), you can make a label require a metadata key.

## Attachments

To add [attachments](/bd-lite/how-it-works/items/#attachments) on the board, open the item and click `Add file`, or drop the files on it.

<figure class="board-figure">
<a href="../../images/item-attachments-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/item-attachments-phone-light.png" /><img src="../../images/item-attachments-wide-light.png" alt="A board item with an image and a Markdown file attached" loading="lazy" /></picture></a>
<a href="../../images/item-attachments-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/item-attachments-phone-dark.png" /><img src="../../images/item-attachments-wide-dark.png" alt="A board item with an image and a Markdown file attached" loading="lazy" /></picture></a>
<figcaption>A sample item with an image and a Markdown file attached.</figcaption>
</figure>

## Rare cases

When you upgrade from a version without the startup setting, bd-lite saves the state of the board at that moment as the startup setting. It does this once.