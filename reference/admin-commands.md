# Admin commands and files

## Admin commands

| Command | What it does |
| --- | --- |
| `bd-lite status [--json]` | Mode, server health, repo count, last backup and refused `bd` calls |
| `bd-lite doctor [--json]` | Checks setup and the current repo without changing files |
| `bd-lite add-repo <name> <prefix>` | Registers a repo by its folder name. It takes no path and imports no items |
| `bd-lite remove-repo <name>` | Unregisters a repo. It refuses while the repo has items. `--force` removes the repo with its items and history |
| `bd-lite rename-repo <old> <new>` | Renames a registered repo. Use it when the repo's folder moves. The prefix, items, history, mode and write rules stay |
| `bd-lite load-repo <name> <prefix> <file> [--yes]` | Replaces one repo with the items of its backup `<repo>.jsonl`, see [Put one repo back](/bd-lite/guides/restore/#put-one-repo-back). Writes must be off |
| `bd-lite writable on` or `off` | Lets the server take writes, or stops them |
| `bd-lite update-check on` or `off` | Turns the daily check for a new bd-lite version on or off, see [Version check](/bd-lite/guides/upgrade-and-uninstall/#version-check) |
| `bd-lite rule` | Write rules per repo, see [Items](/bd-lite/how-it-works/items/#write-rules) |
| `bd-lite switch` | Moves repos between bd-lite and beads, see [Switching from beads](/bd-lite/guides/switching/) |
| `bd-lite init-config` | Saves `--real-bd`, `--server-url` or `--roots` in `config.json` without a full setup |
| `bd-lite install-services [--yes]` | Installs and starts the user services. It stops the old server first. If the port stays taken it exits 1 and names the holder when it can |
| `bd-lite remove-services` | Stops and unregisters the services and removes their files. Data and config stay |
| `bd-lite stop` and `bd-lite start` | See [Start, stop and logs](/bd-lite/guides/troubleshooting/#start-stop-and-logs) |
| `bd-lite-server serve [--host H] [--port P]` | Runs the server by hand. Without a subcommand it serves with the defaults. Read [Listen on the network](/bd-lite/guides/several-machines/#listen-on-the-network) before you change the host |

`bd-lite --version` and `bd-lite-server --version` print the installed version.

See [Turn it on and off](/bd-lite/how-it-works/board/#turn-it-on-and-off) for the board commands.

## Setup

[Install](/bd-lite/get-started/install/) covers the first setup. You can run `bd-lite setup` again at any time. It asks its questions first and makes the changes after the last answer. A rerun shows which tools are connected and the saved board choice.

A rerun keeps your saved settings: the mode, server URL, token, roots, allowed hosts and `backup.env`. One exception: beads mode falls back to tracker when the beads `bd` is gone.

### Setup flags

| Flag | What it does |
| --- | --- |
| `--yes` | Asks nothing. On a first setup it connects each AI tool it finds and serves the board when your computer starts. With a beads `bd` on the machine it stays in beads mode. On a rerun it keeps each tool and the board setting as they are, so a tool you switched off stays off |
| `--details` | Prints each change with its file paths |
| `--real-bd <path>` | Names the beads `bd`. Without it setup uses the saved one, or the first `bd` on PATH that is not bd-lite's own |
| `--roots <folders>` | Sets the repo parent folders, in PATH format. Without it setup keeps the saved roots. A first setup saves the current folder and the usual code folders under your home that exist, such as `~/repos` |
| `--server-url <url>` | Makes this machine a client of a server elsewhere, see [Several machines](/bd-lite/guides/several-machines/) |

Roots only matter for `bd-lite switch --all`, see [Switching from beads](/bd-lite/guides/switching/). `bd init` works in any folder.

### What setup does on the server machine

- It links the three commands into `~/.bd-lite/bin` and puts that folder first on PATH. [Install](/bd-lite/get-started/install/) lists the login files it changes on Linux. On macOS it is `~/.zprofile`, on Windows the user PATH.
- It installs the server autostart and the nightly backup schedule, see [Backup](/bd-lite/guides/backup/).
- It turns writes on in tracker mode.
- If `git config --global user.name` is set, it saves that name as the one the board writes under.
- It connects the [AI tools](/bd-lite/how-it-works/agents/) you picked.

See [When setup stops](/bd-lite/get-started/install/#when-setup-stops) for each message and its fix.

## Where things live

| Path | What |
| --- | --- |
| `~/.bd-lite/config.json` | Client config: `server_url`, `token`, `real_bd`, `roots` |
| `~/.bd-lite/mode` | This machine's mode, `tracker` or `beads` |
| `~/.bd-lite/bin/` | `bd`, `bd-lite` and `bd-lite-server`. Links on Linux and macOS, copies on Windows |
| `~/.bd-lite/server.env` | Environment of the Linux services |
| `~/.bd-lite/server/tracker.db` | All items, repos, modes and attachments |
| `~/.bd-lite/server/backup.env` | Backup targets, see [Backup](/bd-lite/guides/backup/) |
| `~/.bd-lite/server/backups/` | Nightly local backups |
| `~/.bd-lite/server/token` | The optional server token |
| `~/.bd-lite/server/logs/` | Logs of runs without a console |

`BD_LITE_CONFIG_HOME` moves `~/.bd-lite`. `BD_LITE_HOME` moves `~/.bd-lite/server`.

## Service files

Setup and `bd-lite install-services` write the service files fresh on each run.

| System | What is installed |
| --- | --- |
| Linux | `bd-lite-server.service`, `bd-lite-backup.service` and `bd-lite-backup.timer` in `~/.config/systemd/user` |
| macOS | `bd-lite.server.plist` and `bd-lite.backup.plist` in `~/Library/LaunchAgents` |
| Windows | Scheduled tasks `BD_Lite_Server_<user>_<id>` and `BD_Lite_Backup_<user>_<id>`. `<id>` is an eight digit hex hash of the config folder. Their launchers and task XML are in `~/.bd-lite/autostart` under the plain names `BD_Lite_Server` and `BD_Lite_Backup` |

[Requirements](/bd-lite/get-started/install/#requirements) says which systems are tested.

### Server environment

The Linux units load `~/.bd-lite/server.env`, one `KEY=VALUE` per line. Setup writes three lines there: `PATH`, `BD_LITE_FRAME_ANCESTORS` and `BD_LITE_ALLOWED_HOSTS`. It keeps lines it does not manage. Restart the service after you edit the file. On Windows and macOS the same values are in the generated launcher and agent files.

- `BD_LITE_ALLOWED_HOSTS` is the list of extra host names the server answers to. See [Several machines](/bd-lite/guides/several-machines/#tailscale-serve).
- `BD_LITE_FRAME_ANCESTORS` is the list of origins that may show the board in a frame, separated by spaces. By default only the board itself may. Set it in `server.env` on Linux, or in the environment when you run setup.

A rerun of setup keeps the saved values of both on each system.

## Environment variables

| Variable | What it is for |
| --- | --- |
| `BD_LITE_CONFIG_HOME` | [Client config folder](#where-things-live) |
| `BD_LITE_HOME` | [Server folder](#where-things-live) |
| `BD_LITE_ALLOWED_HOSTS` | [Extra host names the server answers to](#server-environment) |
| `BD_LITE_FRAME_ANCESTORS` | [Origins that may show the board in a frame](#server-environment) |
| `BD_LITE_TOKEN` | [Server token for setup on a client](/bd-lite/guides/several-machines/#set-up-each-client) |
| `BD_LITE_ROOTS` | [Repo parent folders for a switch](/bd-lite/guides/switching/#move-all-repos) |
| `BD_LITE_LOG` | [Log file for a backup run](/bd-lite/guides/backup/#the-log-on-macos) |
| `BD_LITE_REAL_BD` | [Beads `bd` for the round trip test](/bd-lite/contribute/#round-trip-test) |
| `BD_PRIME_MAX_MEMORIES` | [Number of memories `bd prime` prints](/bd-lite/how-it-works/agents/#what-bd-prime-prints) |
| `BEADS_ACTOR`, `USERNAME`, `USER` | [Name on each write](/bd-lite/how-it-works/agents/#who-did-it) |
| `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `COPILOT_HOME` | [Folders of the AI tools](/bd-lite/how-it-works/agents/#folders-in-other-places) |

These go in `backup.env`:

| Variable | What it is for |
| --- | --- |
| `NOTIFY_COMMAND` | [Command to run when a backup fails](/bd-lite/guides/backup/#when-a-backup-fails) |
| `BACKUP_FOLDER` | [Second folder for the copies](/bd-lite/guides/backup/#backup-folder) |
| `AZURE_STORAGE_CONNECTION_STRING` | [Azure Blob account](/bd-lite/guides/backup/#azure-blob) |
| `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_PREFIX` | [S3 bucket and its access](/bd-lite/guides/backup/#s3-cloudflare-r2-backblaze-b2-minio) |
| `GIT_REMOTE`, `GIT_BRANCH` | [Git repo for the JSONL files](/bd-lite/guides/backup/#git) |

## Rare cases

On Windows, setup moves your own old `BD_Lite_Server` and `BD_Lite_Backup` tasks to the new names. It leaves the tasks of other users alone.