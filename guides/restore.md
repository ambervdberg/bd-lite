# Restore

Pick your case:

| What happened | Go to |
| --- | --- |
| One repo is wrong or lost items and the other repos must stay as they are | [Put one repo back](#put-one-repo-back) |
| All data is wrong or gone and you have a backup `tracker.db` | [1. Put a backup tracker.db back](#1-put-a-backup-trackerdb-back) |
| `tracker.db` is lost and you only have the `<repo>.jsonl` files | [2. tracker.db is lost, the JSONL is there](#2-trackerdb-is-lost-the-jsonl-is-there) |
| The server is gone and you want a repo back in beads | [3. Put a repo back into beads](#3-put-a-repo-back-into-beads-from-the-jsonl-without-the-server) |
| A switch to tracker stopped halfway | [Interrupted switch to tracker](#interrupted-switch-to-tracker) |
| You want the server on another machine | [Move to another machine](#move-to-another-machine) |

[Backup](/bd-lite/guides/backup/) says what is in each backup file and where the copies are. The default server folder is `~/.bd-lite/server`. If you set `BD_LITE_HOME`, use that folder.

If you come from beads: there is no Dolt history here and no `bd dolt pull` from a remote. A restore of `tracker.db` puts back one whole copy of the database from one night, and writes made after that copy are gone in all repos. `bd-lite load-repo` puts back a single repo.

## Put one repo back

Each backup folder has one `<repo>.jsonl` file per repo. `bd-lite load-repo` replaces one repo with that file while the server keeps running. Changes made in that repo after the backup are gone. The other repos stay as they are.

1. Find the day folder. It is under `~/.bd-lite/server/backups/<date>/` or in one of your [other copies](/bd-lite/guides/backup/). A folder holds the data of the last backup on that date, normally the nightly one at 03:30. If you want today's folder, copy it somewhere else first, since the next step replaces it.

2. Make a backup of how things are now, so you can go back:

```bash
bd-lite-server backup
```

3. Find the repo's prefix. It is the part of an item ID before the last `-`. The ID `my-shop-k3f` has the prefix `my-shop`.

4. Turn writes off and load the repo. Then turn writes on again. You can run this from any folder. `<repo>` is the name of the `.jsonl` file. While writes are off, `bd` refuses changes in all repos.

```bash
bd-lite writable off
bd-lite load-repo <repo> <prefix> "<backup folder>/<repo>.jsonl"
bd-lite writable on
```

It asks before it replaces the repo, and `--yes` skips the question. It refuses a file with items of another prefix, and then nothing changes. The output shows how many of each it loaded:

```json
{"issues": 2, "memories": 0, "events": 0}
```

5. Run `bd list` in the repo and check the items.

Items, labels, dependencies, comments and memories come back from the file. The file does not include event history or attachments. If the server still has them, it keeps them.

## 1. Put a backup tracker.db back

1. Find the day folder. It is under `~/.bd-lite/server/backups/<date>/`, in your [backup folder](/bd-lite/guides/backup/#backup-folder), or downloaded from [Azure](/bd-lite/guides/backup/#get-a-day-back-from-azure) or S3.

2. Run this on the server machine, with a day folder or a `tracker.db` file:

```bash
bd-lite-server restore-backup "<backup folder>"
```

3. Read the check. It shows what is in the backup, and nothing has changed yet at this point:

```text
backup: /home/you/.bd-lite/server/backups/2026-03-14/tracker.db
schema: 6
repos: 2
issues: 3
comments: 0
deps: 0
events: 3
  shop: 2 issues
  website: 1 issues
This stops the server, moves /home/you/.bd-lite/server/tracker.db aside and puts the backup in its place. Writes made after the backup are lost.
Restore this backup? [y/N]
```

4. Compare the counts with what you expect and answer. Any answer but `y` or `yes` ends with `restore cancelled, nothing changed` and exits 0. `--yes` skips the question.

On yes it stops the server and moves the current `tracker.db`, `tracker.db-wal` and `tracker.db-shm` aside with a `.before-restore-<stamp>` suffix. Then it copies the backup in and starts the server again:

```text
kept /home/you/.bd-lite/server/tracker.db.before-restore-20260314-101500
restored /home/you/.bd-lite/server/backups/2026-03-14/tracker.db and started the server
```

Agents notice the missing writes on their next `bd` call.

### When it refuses

A refused restore changes nothing.

| Message | What to do |
| --- | --- |
| `restore refused: no backup file at <path>` | Check the path. A folder must have a `tracker.db` in it. |
| `restore refused: <path> is the live tracker.db, not a backup` | Point at a copy in `backups/`. |
| `restore refused: <path>-wal holds writes that are not in <path> yet` | You copied an open database by hand. Use a copy made by `bd-lite-server backup`. |
| `restore refused: <path> is schema <n>, made by a newer bd-lite` | [Upgrade](/bd-lite/guides/upgrade-and-uninstall/#upgrade) bd-lite, then restore. |
| `restore refused: <path> is no bd-lite tracker DB` or `is no readable SQLite DB` | The file is damaged or is something else. Take another day. |
| `restore refused: the server at <url> uses <home>, but this restore would replace <path>` | `BD_LITE_HOME` in your shell is different from the one the running server uses. Fix it and run again. |
| `restore refused: <reason>. Run bd-lite install-services first` | No server service is installed. Run `bd-lite install-services`, then restore. |
| `restore stopped before any change: cannot stop the server` | A server you started by hand is still using the port. Stop it and run again, or restore by hand as below. |

These messages can show up once the swap has started:

| Message | What to do |
| --- | --- |
| `restore failed, the old DB is back in place` | The copy failed, for example on a full disk. The server is running on the old data again. |
| `restore failed, server left stopped` | The copy failed and the old files could not all be moved back. The message names each file. Move the `.before-restore-<stamp>` files back by hand, then run `bd-lite start`. |
| `the server did not start` | The backup is in place but the service did not come up. Read the server log as in [Start, stop and logs](/bd-lite/guides/troubleshooting/#start-stop-and-logs). |

### A backup that stopped halfway

If a backup was cut off while it replaced a day folder, the dated folder can be missing, and there is a hidden `.<date>.previous` in the same place. That is the last complete copy of that day. Copy it somewhere safe and restore from the copy. `bd-lite switch beads --all --from-backup` already looks there on its own.

### Undo a restore

The files the restore moved aside are your old database. To go back, stop the server and set the restored files aside. Then give the old files their names back.

Linux and macOS:

```bash
bd-lite stop
cd ~/.bd-lite/server
stamp='<stamp>'
for name in tracker.db tracker.db-wal tracker.db-shm; do
  [ -e "$name" ] && mv "$name" "$name.unwanted"
  [ -e "$name.before-restore-$stamp" ] && mv "$name.before-restore-$stamp" "$name"
done
bd-lite start
```

Windows:

```powershell
bd-lite stop
Set-Location "$HOME\.bd-lite\server"
$stamp = "<stamp>"
foreach ($name in "tracker.db", "tracker.db-wal", "tracker.db-shm") {
    if (Test-Path $name) { Move-Item $name "$name.unwanted" }
    if (Test-Path "$name.before-restore-$stamp") { Move-Item "$name.before-restore-$stamp" $name }
}
bd-lite start
```

bd-lite never removes the `.before-restore-<stamp>` files. Delete them yourself once you are sure.

### By hand

Use this when you run the server yourself and not as a service.

1. Stop the server: `bd-lite stop` for the service, or end the process you started.

2. Move the current files aside and copy the backup in.

Linux and macOS:

```bash
server=~/.bd-lite/server
stamp="$(date +%Y%m%d-%H%M%S)"
for name in tracker.db tracker.db-wal tracker.db-shm; do
  [ -e "$server/$name" ] && mv "$server/$name" "$server/$name.before-restore-$stamp"
done
cp "<backup folder>/tracker.db" "$server/tracker.db"
```

Windows:

```powershell
$server = "$HOME\.bd-lite\server"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
foreach ($name in "tracker.db", "tracker.db-wal", "tracker.db-shm") {
    if (Test-Path "$server\$name") { Move-Item "$server\$name" "$server\$name.before-restore-$stamp" }
}
Copy-Item "<backup folder>\tracker.db" "$server\tracker.db"
```

3. Start the server again, with `bd-lite start` for the service, and check it:

```bash
bd-lite status
```

## 2. tracker.db is lost, the JSONL is there

Use this when you only have the [git target](/bd-lite/guides/backup/#git), or when the database copies are damaged. You start the server on an empty database and load each repo from its `<repo>.jsonl`. To replace one repo on a server that still has its data, see [Put one repo back](#put-one-repo-back).

What comes back: items, labels, dependencies, comments and memories. The event history does not, so the Changes tab starts empty for that repo. Attachments do not come back either.

1. Turn writes off:

```bash
bd-lite writable off
```

2. Load the repo with its original prefix, as in [Put one repo back](#put-one-repo-back). The commands are the same on Linux and Windows.

```bash
bd-lite load-repo <repo> <prefix> "<backup folder>/<repo>.jsonl"
```

It also registers a repo the server does not know yet.

3. Repeat step 2 for each repo.

4. Run `bd list` in one of the repos, check each repo's [mode](/bd-lite/guides/switching/#modes), and turn writes on again:

```bash
bd-lite writable on
```

## 3. Put a repo back into beads from the JSONL, without the server

Use this only when the repo's beads data is lost or older than the backup. `bd import` writes by ID, so it overwrites newer beads data with the backup's.

If the beads databases still exist in your checkouts, stop here and use [switch from a backup](/bd-lite/guides/switching/#switch-from-a-backup). It does the steps below for you and checks the counts.

1. For each repo, run the block for your system. It runs the real beads `bd` inside the repo. The path of that `bd` is `real_bd` in `~/.bd-lite/config.json`.

Linux and macOS:

```bash
real_bd=$(python3 -c 'import json, pathlib; print(json.loads((pathlib.Path.home() / ".bd-lite/config.json").read_text(encoding="utf-8"))["real_bd"])')
backup_file='<backup folder>/<repo>.jsonl'
cd "<repo folder>" &&
"$real_bd" export --all -o "$HOME/<repo>-before-restore.jsonl" &&
grep -v '"ephemeral":true' "$backup_file" | "$real_bd" import - &&
grep '"ephemeral":true' "$backup_file" | "$real_bd" import - &&
"$real_bd" dolt push
```

Windows:

```powershell
$realBd = (Get-Content -Raw "$HOME\.bd-lite\config.json" | ConvertFrom-Json).real_bd
Set-Location "<repo folder>"
& $realBd export --all -o "$HOME\<repo>-before-restore.jsonl"
Get-Content "<backup folder>\<repo>.jsonl" | Where-Object { $_ -notmatch '"ephemeral":true' } | & $realBd import -
Get-Content "<backup folder>\<repo>.jsonl" | Where-Object { $_ -match '"ephemeral":true' } | & $realBd import -
& $realBd dolt push
```

The block first exports what beads has now, so you can undo the import. Then it imports regular items first and [signals](/bd-lite/how-it-works/items/#ephemeral-items-and-signals) second, because beads skips a dependency from a signal to a regular item inside one batch.

2. When all repos are back, tell `bd` to hand each call to beads while the server is down. Write `beads` to the mode file and remove the cached modes.

Linux and macOS:

```bash
printf '%s' beads > "$HOME/.bd-lite/mode" &&
rm -f "$HOME/.bd-lite/modes.json"
```

Windows:

```powershell
Set-Content -NoNewline "$HOME\.bd-lite\mode" "beads"
Remove-Item -ErrorAction Ignore "$HOME\.bd-lite\modes.json"
```

A running server's [repo modes](/bd-lite/guides/switching/#modes) still win over this file.

## Interrupted switch to tracker

If a switch stops during the copy, run the same command again from the same client before you turn writes back on. The server can only resume while it still keeps writes off for that switch. If only the final reply got lost, the rerun sees the switch as done.

If the rerun says it cannot safely resume, do not replace the tracker with the old beads export. You would lose work on one side. Do this for each affected repo:

1. Save the tracker side from `/api/r/<repo>/export?all=1`.
2. Save the beads side with the real bd in that checkout: `export --all`.
3. Compare the two and bring over missing work without overwriting newer edits.

When you have checked each affected repo, move `switch.json` out of the client config folder (`~/.bd-lite`) and run the switch again. A new switch skips repos that are already in tracker mode. It does not merge them for you.

## Move to another machine

Do not copy the live `tracker.db` file. Recent writes can still be in `tracker.db-wal`, so a copy of the open file can miss them.

Stop your agents and other writers for the move, and keep the old server and its data until you have checked the new one.

1. On the old machine, make a clean copy while the server still runs, then stop it:

```bash
bd-lite-server backup
bd-lite stop
```

The backup prints the day folder. If a backup target failed, the command exits 1 but the local folder is still complete.

2. Copy the `tracker.db` from that day folder to the new machine as `bd-lite-move.db`.

3. On the new machine, install bd-lite and run `bd-lite setup` as the [Install](/bd-lite/get-started/install/) page shows.

4. Restore the file there.

Linux and macOS:

```bash
bd-lite-server restore-backup "$HOME/bd-lite-move.db"
bd-lite status
```

Windows:

```powershell
bd-lite-server restore-backup "$HOME\bd-lite-move.db"
bd-lite status
```

5. The repo list, repo modes, settings and attachments come with the database. Add or copy the rest yourself:

- `backup.env`: add your backup targets again and run `bd-lite-server backup` once before work resumes.
- The server `token` file and each client's `config.json`: see [several machines](/bd-lite/guides/several-machines/) to point the clients at the new server.
- `board-custom.css`, if you [themed the board](/bd-lite/guides/board-theming/).

6. Run `bd-lite remove-services` on the old machine so its server does not start again. It keeps the data.