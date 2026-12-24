# Backup

bd-lite backs itself up each night at 03:30, from the moment `bd-lite setup` finishes on the server machine. It works without an account or any settings.

That copy is on the same disk as the database, so you may also want to [send a second copy somewhere else](#settings).

If you come from beads: there your items are in a Dolt database in each repo and travel with `bd dolt push`. In bd-lite all items of all repos are in one SQLite file, `~/.bd-lite/server/tracker.db`, on the machine that runs the server. There is no Dolt history to roll back through, so the nightly copies are your way back. The [git target](#git) comes closest to what you had: one commit of beads JSONL per changed day.

## What is saved

A backup is one folder per day:

```text
~/.bd-lite/server/backups/
  2026-03-14/
    tracker.db
    shop.jsonl
    website.jsonl
  last-backup.json
```

| File | What is in it |
| --- | --- |
| `tracker.db` | The whole database, copied with SQLite's online backup while the server keeps running. Items, comments, dependencies, labels, memories, the event history behind the Changes tab, attachments, the repo list, repo modes and server settings. |
| `<repo>.jsonl` | One file per registered repo in the format of `bd export`. Items ([signals](/bd-lite/how-it-works/items/#ephemeral-items-and-signals) included) with their labels, dependencies and comments, plus memories. The event history and attachment content are not in it. |
| `last-backup.json` | How the last run went. `bd-lite status` reads it. |

bd-lite writes the JSONL from the copied `tracker.db`, so the two always match. It is there so you can go back to beads even when the database is lost.

These files are not in a backup: `backup.env`, the server `token` file, `board-custom.css` and the client `config.json`. Keep your own copy of those if you would miss them.

If you set `BD_LITE_HOME`, that folder takes the place of `~/.bd-lite/server`.

## When it runs

`bd-lite setup` installs a nightly job next to the server: a systemd user timer on Linux, a scheduled task on Windows and a launchd agent on macOS. [Service files](/bd-lite/reference/admin-commands/#service-files) lists their names. If you already have a config and only the services are missing, run `bd-lite install-services`.

- The job runs `bd-lite-server backup` at 03:30 local time.
- If a Linux or Windows machine was off or asleep at that time, the job runs at the next start or wake. A Mac only catches up when it was asleep.
- The job asks the running server for the copy, because only the server opens `tracker.db`. If the server does not answer, the job retries for 5 minutes and then fails with `server not answering at <url>`.
- bd-lite keeps the 7 newest day folders.
- A second run on the same day replaces that day's folder, and only after the new copy is complete.

A restore can cost you the writes since the last run. Run a backup by hand before anything risky.

## Run one and check it

```bash
bd-lite-server backup
```

```text
backup written to /home/you/.bd-lite/server/backups/2026-03-14
```

Then check the last line of `bd-lite status`:

```text
backup: ok 2026-03-14 at 2026-03-14T02:30:07Z
```

Before the first run it says `backup: none yet`. The time is UTC. On Linux you can see the next run with `systemctl --user list-timers bd-lite-backup.timer`.

Two backup commands cannot run at once. The second one prints `bd-lite backup: another backup command is already running` and exits 1.

To put a backup back, see [Restore](/bd-lite/guides/restore/).

## When a backup fails

A failed run exits 1 and `bd-lite status` shows the reason:

```text
backup: failed 2026-03-14 at 2026-03-14T02:30:09Z: folder: backup folder /mnt/nas/bd-lite does not exist
```

The same line goes to the log: `journalctl --user -u bd-lite-backup` on Linux, `~/.bd-lite/server/logs/backup-<date>.log` on Windows and `~/.bd-lite/server/logs/backup-launchd.log` on macOS. bd-lite keeps dated backup logs for 7 days.

Nobody reads a log at 03:30, so you can have bd-lite tell you. Add this to `backup.env`:

- `NOTIFY_COMMAND=<command line>`: run this command when a backup fails. Example: `NOTIFY_COMMAND="/path/to/notify --channel ops"`.

bd-lite adds the message as the last argument, such as `bd-lite backup failed on <host>: server not answering at http://127.0.0.1:8790`. It splits the line into arguments and runs it without a shell. The command gets 30 seconds.

## Settings

The local copy is on the same disk as the database. To survive a lost disk, add one or more targets.

| Target | Gets | Old days |
| --- | --- | --- |
| [Folder](#backup-folder) | `tracker.db` and JSONL | 7 newest kept |
| [Azure Blob](#azure-blob) | `tracker.db` and JSONL | You set a lifecycle rule |
| [S3 and friends](#s3-cloudflare-r2-backblaze-b2-minio) | `tracker.db` and JSONL | You set a lifecycle rule |
| [Git](#git) | JSONL only | Git history |

1. Put the keys of each target in `~/.bd-lite/server/backup.env`, one `KEY=VALUE` per line. The sections below list the keys.

```ini
BACKUP_FOLDER=/mnt/nas/bd-lite
GIT_REMOTE=git@example.com:you/tracker-backup.git
NOTIFY_COMMAND="/path/to/notify"
```

2. Run `bd-lite-server backup` once. A run that reached its targets says so:

```text
backup written to /home/you/.bd-lite/server/backups/2026-03-14 and sent to folder, git
```

3. Check `bd-lite status`.

How the file is read:

- It is read on each run, so a change needs no restart.
- bd-lite skips lines that start with `#`.
- bd-lite removes one matching pair of quotes around a value. It does not expand anything, so write full paths.
- The file can have secrets in it. Keep it out of your repos, and on Linux and macOS run `chmod 600` on it.

A target runs when its first key is set, in this order: folder, Azure, S3, git. A target that fails does not stop the others. The run then fails and names each failed target, and the local copy is still there.

## Backup folder

- `BACKUP_FOLDER=<path>`: copy each day folder into this folder too. bd-lite keeps the 7 newest day folders there.

Use a folder that leaves the machine, such as a OneDrive or Dropbox folder or a NAS share.

The folder must exist. An unmounted share fails the run with `backup folder <path> does not exist`, so a missing mount never fills a local folder by mistake.

## Azure Blob

- `AZURE_STORAGE_CONNECTION_STRING=<connection string>`: upload each day as `<date>/<file>` into the container `bd-lite-backup`.

Azure needs the `azure` extra:

- On a new install: `uv tool install 'bd-lite[azure]'`.
- On an existing install, add it as in [upgrade](/bd-lite/guides/upgrade-and-uninstall/#upgrade): `bd-lite stop`, `uv tool install --reinstall 'bd-lite[azure]'`, `bd-lite setup --yes`. A reinstall drops extras you do not name, so write `'bd-lite[azure,s3]'` if you use both.

Without the extra the run fails with `the azure target needs the azure extra`, and `bd-lite setup` warns about it.

### Create the storage account

bd-lite never deletes in Azure. This one-time setup creates a storage account with a rule that deletes backups after 30 days, and soft delete that keeps a deleted or overwritten blob 14 more days. The last lines write the connection string to `backup.env` for you.

It needs the Azure CLI (`az`) and a signed-in account. A storage account costs money, so check the pricing first.

1. Save this as `azure-lifecycle.json` in the current folder:

```json
{
  "rules": [
    {
      "enabled": true,
      "name": "delete-backups-after-30-days",
      "type": "Lifecycle",
      "definition": {
        "actions": { "baseBlob": { "delete": { "daysAfterModificationGreaterThan": 30 } } },
        "filters": { "blobTypes": ["blockBlob"], "prefixMatch": ["bd-lite-backup/"] }
      }
    }
  ]
}
```

2. Check that `az` points at the subscription you want. Switch with `az account set --subscription <name>` if it does not.

```bash
az account show -o table
```

3. Create the account. `--auth-mode key` lets `az` look up the account key itself, so the key stays off the command line.

Linux and macOS:

```bash
account="bdlite$RANDOM$RANDOM" &&
az group create --name rg-bd-lite --location westeurope &&
az storage account create --name "$account" --resource-group rg-bd-lite --location westeurope --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 --allow-blob-public-access false &&
az storage account blob-service-properties update --account-name "$account" --resource-group rg-bd-lite --enable-delete-retention true --delete-retention-days 14 &&
connection=$(az storage account show-connection-string --name "$account" --resource-group rg-bd-lite --query connectionString -o tsv) &&
az storage container create --name bd-lite-backup --account-name "$account" --auth-mode key &&
az storage account management-policy create --account-name "$account" --resource-group rg-bd-lite --policy "@azure-lifecycle.json" &&
mkdir -p "$HOME/.bd-lite/server" &&
touch "$HOME/.bd-lite/server/backup.env" &&
chmod 600 "$HOME/.bd-lite/server/backup.env" &&
printf 'AZURE_STORAGE_CONNECTION_STRING=%s\n' "$connection" >> "$HOME/.bd-lite/server/backup.env"
```

Windows:

```powershell
$account = "bdlite$(Get-Random -Maximum 99999)"
az group create --name rg-bd-lite --location westeurope
az storage account create --name $account --resource-group rg-bd-lite --location westeurope --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 --allow-blob-public-access false
az storage account blob-service-properties update --account-name $account --resource-group rg-bd-lite --enable-delete-retention true --delete-retention-days 14
$connection = az storage account show-connection-string --name $account --resource-group rg-bd-lite --query connectionString -o tsv
az storage container create --name bd-lite-backup --account-name $account --auth-mode key
az storage account management-policy create --account-name $account --resource-group rg-bd-lite --policy "@azure-lifecycle.json"
New-Item -ItemType Directory -Force "$HOME\.bd-lite\server" | Out-Null
"AZURE_STORAGE_CONNECTION_STRING=$connection" | Out-File -Append -Encoding utf8NoBOM "$HOME\.bd-lite\server\backup.env"
```

### Get a day back from Azure

1. List the storage account names to find `<account>`:

```bash
az storage account list --resource-group rg-bd-lite --query "[].name" -o tsv
```

2. Download the day.

Linux and macOS:

```bash
mkdir -p "$HOME/bd-lite-restore" &&
az storage blob download-batch --destination "$HOME/bd-lite-restore" --source bd-lite-backup --pattern "<date>/*" --account-name "<account>" --auth-mode key
```

Windows:

```powershell
New-Item -ItemType Directory -Force "$HOME\bd-lite-restore" | Out-Null
az storage blob download-batch --destination "$HOME\bd-lite-restore" --source bd-lite-backup --pattern "<date>/*" --account-name <account> --auth-mode key
```

3. The day is now in `bd-lite-restore/<date>/`. Use that folder in the steps on [Restore](/bd-lite/guides/restore/).

## S3, Cloudflare R2, Backblaze B2, MinIO

S3 needs the `s3` extra. Install it the same way as the Azure extra above, with `'bd-lite[s3]'`.

- `S3_BUCKET=<bucket>`: upload each day as `<prefix>/<date>/<file>` into this bucket.
- `S3_ENDPOINT_URL=<url>`: the endpoint for R2, B2 or MinIO, for example `https://<account>.r2.cloudflarestorage.com`. Leave it out for AWS.
- `S3_REGION=<region>`: `auto` for R2. Optional for the others.
- `S3_ACCESS_KEY_ID=<key id>` and `S3_SECRET_ACCESS_KEY=<secret>`: the access key. Without them boto3 uses its own credential chain, such as `~/.aws/credentials`.
- `S3_PREFIX=<prefix>`: the folder in the bucket. The default is `bd-lite-backup`.

bd-lite never deletes in the bucket. Set a lifecycle rule on it to remove old days.

## Git

- `GIT_REMOTE=<url>`: commit each repo's `<repo>.jsonl` to this git repo and push.
- `GIT_BRANCH=<branch>`: the branch. The default is `main`.

Make the repo private, since all your items are in it. `tracker.db` stays out of git, so attachments and the event history are not in this target.

What a run does:

- It makes one commit named `backup <date>` by the author `bd-lite`. If nothing changed that day, it does not commit.
- If you removed a repo from the tracker, the next run removes it from the git repo too.
- The push uses your own git credentials, such as an SSH key. A remote that asks for a password fails the run at once, because nobody is there to type it.
- The clone is in `~/.bd-lite/server/backup-git`. Each run first resets it to the remote branch, so a commit pushed from elsewhere does not block it.

The JSONL is the beads format, so you can also use this repo to go back to beads when the database is gone. See [Restore](/bd-lite/guides/restore/), case 3.

## Rare cases

### The log on macOS

launchd sends stdout and stderr to `backup-launchd.log`. That file keeps the same name and does not rotate. The backup writes its own `~/.bd-lite/server/logs/backup-<date>.log` only when stdout or stderr is absent or `BD_LITE_LOG=1` is set.

### Old JSONL files in Azure or S3

This matters only when you removed or renamed a repo and want to import JSONL from a downloaded day.

A second run on the same day overwrites the files it uploads and leaves the others alone. So the old `<repo>.jsonl` of a repo you removed or renamed between two runs is still in that day's folder in the cloud. The local folder and the backup folder target do not have this problem.

Before you import, see which repos the day's `tracker.db` knows. The restore check prints them and changes nothing when you answer `n`:

```bash
bd-lite-server restore-backup "<downloaded day folder>"
```

Use only the `<repo>.jsonl` files whose names match that list exactly, case included.

On a filesystem that ignores case, download `tracker.db` first and then fetch only the matching JSONL files. Otherwise an old name that differs only in case can overwrite the current file during the download.