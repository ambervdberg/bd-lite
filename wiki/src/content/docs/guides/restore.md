---
title: Restore
description: Put a backup back, rebuild from JSONL, return to beads, finish a stopped switch or move the server to another machine.
---

Pick your case:

| What happened | Go to |
| --- | --- |
| The data is wrong or gone and you have a backup `tracker.db` | [1. Put a backup tracker.db back](#1-put-a-backup-trackerdb-back) |
| `tracker.db` is lost and you only have the `<repo>.jsonl` files | [2. tracker.db is lost, the JSONL is there](#2-trackerdb-is-lost-the-jsonl-is-there) |
| The server is gone and you want a repo back in beads | [3. Put a repo back into beads](#3-put-a-repo-back-into-beads-from-the-jsonl-without-the-server) |
| A switch to tracker stopped halfway | [Interrupted switch to tracker](#interrupted-switch-to-tracker) |
| You want the server on another machine | [Move to another machine](#move-to-another-machine) |

[Backup](../backup/) says what each backup file holds and where the copies are. The paths below use the default server folder `~/.bd-lite/server`. When `BD_LITE_HOME` is set, use that folder.

If you come from beads: there is no Dolt history here and no `bd dolt pull` from a remote. A restore puts back one whole copy of the database from one night. Writes made after that copy are gone.

## 1. Put a backup tracker.db back

1. Find the day folder. It is under `~/.bd-lite/server/backups/<date>/`, in your [backup folder](../backup/#backup-folder), or downloaded from [Azure](../backup/#get-a-day-back-from-azure) or S3.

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

On yes it stops the server, moves the current `tracker.db`, `tracker.db-wal` and `tracker.db-shm` aside with a `.before-restore-<stamp>` suffix, copies the backup in and starts the server again:

```text
kept /home/you/.bd-lite/server/tracker.db.before-restore-20260314-101500
restored /home/you/.bd-lite/server/backups/2026-03-14/tracker.db and started the server
```

Agents notice the missing writes on their next `bd` call.

### When it refuses

A refused restore changes nothing.

| Message | What to do |
| --- | --- |
| `restore refused: no backup file at <path>` | Check the path. A folder must hold a `tracker.db`. |
| `restore refused: <path> is the live tracker.db, not a backup` | Point at a copy in `backups/`. |
| `restore refused: <path>-wal holds writes that are not in <path> yet` | You copied an open database by hand. Use a copy made by `bd-lite-server backup`. |
| `restore refused: <path> is schema <n>, made by a newer bd-lite` | [Upgrade](../operations/#upgrade) bd-lite, then restore. |
| `restore refused: <path> is no bd-lite tracker DB` or `is no readable SQLite DB` | The file is damaged or is something else. Take another day. |
| `restore refused: the server at <url> uses <home>, but this restore would replace <path>` | Your shell has another `BD_LITE_HOME` than the running server. Fix it and run again. |
| `restore refused: <reason>. Run bd-lite install-services first` | No server service is installed. Run `bd-lite install-services`, then restore. |
| `restore stopped before any change: cannot stop the server` | A server you started by hand keeps the port. Stop it and run again, or restore by hand as below. |

These come after the swap started:

| Message | What to do |
| --- | --- |
| `restore failed, the old DB is back in place` | The copy failed, for example on a full disk. The old data is serving again. |
| `restore failed, server left stopped` | The copy failed and the old files could not all be moved back. The message names each file. Move the `.before-restore-<stamp>` files back by hand, then run `bd-lite start`. |
| `the server did not start` | The backup is in place but the service did not come up. Read the server log as in [check and restart](../operations/#check-and-restart). |

### A backup that stopped halfway

If a backup was cut off while it replaced a day folder, the dated folder can be missing and a hidden `.<date>.previous` sits beside it. That is the last complete copy of that day. Copy it somewhere safe and restore from the copy. `bd-lite switch beads --all --from-backup` already looks there on its own.

### Undo a restore

The files the restore moved aside are your old database. To go back, stop the server, set the restored files aside and give the old ones their names again.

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

This is the case when you only have the [git target](../backup/#git), or the database copies are damaged. You start the server on an empty database and load each repo from its `<repo>.jsonl`.

What comes back: items, labels, dependencies, comments and memories. The event history does not, so the Changes tab starts empty for that repo. Attachments do not come back either.

1. Find the repo's original prefix. It is the part of an item ID before the last `-`. The ID `my-shop-k3f` has the prefix `my-shop`.

2. Fill in `<repo>`, `<prefix>` and `<backup folder>` and run the block for your system. It turns writes off, registers the repo and loads the JSONL.

Linux and macOS:

```bash
repo='<repo>'
prefix='<prefix>'
backup_file="<backup folder>/$repo.jsonl"
bd-lite writable off &&
bd-lite add-repo "$repo" "$prefix" &&
python3 - "$repo" "$prefix" "$backup_file" <<'PYTHON' | curl -sS --fail-with-body http://127.0.0.1:8790/api/admin/replace-repo -H 'X-BD-Lite: 1' -H 'Content-Type: application/json' --data-binary @-
import json
import sys
from pathlib import Path

print(json.dumps({
    "name": sys.argv[1],
    "prefix": sys.argv[2],
    "issues_jsonl": Path(sys.argv[3]).read_text(encoding="utf-8"),
    "events_jsonl": "",
}))
PYTHON
```

Windows:

```powershell
$headers = @{ "X-BD-Lite" = "1" }
$repo = "<repo>"
$prefix = "<prefix>"
bd-lite writable off
bd-lite add-repo $repo $prefix
$body = @{
    name = $repo
    prefix = $prefix
    issues_jsonl = (Get-Content -Raw "<backup folder>\$repo.jsonl")
    events_jsonl = ""
} | ConvertTo-Json
Invoke-RestMethod -Method Post http://127.0.0.1:8790/api/admin/replace-repo -Headers $headers -ContentType "application/json" -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

3. Check the answer. It counts what went in:

```json
{"issues": 2, "memories": 0, "events": 0}
```

4. Repeat steps 1 to 3 for each repo.

5. Run `bd list` in one of the repos, check each repo's [mode](../switching/#modes), and turn writes on again:

```bash
bd-lite writable on
```

Two things to know about step 2:

- The server replaces a repo only while writes are off, and setup turns them on. That is why the block starts with `bd-lite writable off`. With writes on the server answers `replace-repo needs writes off: run bd-lite writable off first`.
- The examples call the API without a token. If your server has one, add the `Authorization` header from [Token](../several-machines/#token).

## 3. Put a repo back into beads from the JSONL, without the server

Use this only when the repo's beads data is lost or older than the backup. `bd import` writes by ID, so it overwrites newer beads data with the backup's.

If the beads databases still exist in your checkouts, stop here and use [switch from a backup](../switching/#switch-from-a-backup). It does the steps below for you and checks the counts.

1. For each repo, run the block for your system. It uses the real beads `bd`, whose path is `real_bd` in `~/.bd-lite/config.json`, inside the repo.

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

The block first exports what beads holds now, so you can undo the import. Then it imports regular items first and signals second, because beads skips a dependency from a signal to a regular item inside one batch.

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

A running server's [repo modes](../switching/#modes) still win over this file.

## Interrupted switch to tracker

If a switch stops during the copy, run the same command again from the same client before you turn writes back on. The server can resume only while it still holds that switch's write freeze. If only the final reply got lost, the rerun sees the switch as done.

If the rerun says it cannot safely resume, do not replace the tracker with the old beads export. You would lose work on one side. Do this for each affected repo:

1. Save the tracker side from `/api/r/<repo>/export?all=1`.
2. Save the beads side with the real bd in that checkout: `export --all`.
3. Compare the two and bring over missing work without overwriting newer edits.

When each affected repo is checked, move `switch.json` out of the client config folder (`~/.bd-lite`) and run the switch again. A new switch skips repos that are already in tracker mode. It does not merge them for you.

## Move to another machine

Do not copy the live `tracker.db` file. Recent writes can still sit in `tracker.db-wal`, so a copy of the open file can miss them.

Stop your agents and other writers for the move, and keep the old server and its data until the new one is checked.

1. On the old machine, make a clean copy while the server still runs, then stop it:

```bash
bd-lite-server backup
bd-lite stop
```

The backup prints the day folder. If a backup target failed, the command exits 1 but the local folder is still complete.

2. Copy the `tracker.db` from that day folder to the new machine as `bd-lite-move.db`.

3. On the new machine, install bd-lite and run `bd-lite setup` as in the [quick start](../../get-started/install/).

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

5. Set up what the database does not bring. It brings the repo list, repo modes, settings and attachments. These you add again or copy yourself:

- `backup.env`: add your backup targets again and run `bd-lite-server backup` once before work resumes.
- The server `token` file and each client's `config.json`: see [several machines](../several-machines/) to point the clients at the new server.
- `board-custom.css`, if you [themed the board](../board-theming/).

6. Run `bd-lite remove-services` on the old machine so its server does not start again. It keeps the data.
