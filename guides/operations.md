# Operations

Start with `bd-lite status` and `bd-lite doctor` when something looks off. Both only read.

## Check and restart

### Status

`bd-lite status` shows the mode, the server and the last backup:

```text
$ bd-lite status
mode: tracker
server_url: http://127.0.0.1:8790
real_bd:
bd_on_path: /home/you/.bd-lite/bin/bd
bd_is_bd_lite: True
reachable: True
writable: True
schema: 6
version: 1.0.0
repos: 3
backup: ok 2026-12-17 at 2026-12-17T02:30:31Z
```

It exits 0 when the server answers and the token fits, otherwise 1. `--json` prints the same as JSON.

Below these lines it lists `bd` calls that bd-lite refused as unsupported, read from `unsupported-calls.jsonl` in the client config folder.

### Doctor

`bd-lite doctor` checks the server, `bd` on PATH, the mode, your AI tools and the repo you are in. A warning or failure names its fix:

```text
$ bd-lite doctor
ok server: http://127.0.0.1:8790
ok bd on PATH: /home/you/.bd-lite/bin/bd
ok mode: tracker
ok Claude Code: bd-lite plugin is on
ok beads plugin: no duplicate priming
ok repo registered: shop
warn AGENTS.md: bd prime section is missing. Fix: Add a line to AGENTS.md that says to run bd prime at the start of each session
```

It exits 1 when a check fails, otherwise 0. Outside a git repo it skips the two repo checks. `--json` prints the checks as a JSON list.

| Line | Fix |
| --- | --- |
| `fail server: <url>: ...` | `bd-lite start` |
| `fail server: client token is missing or wrong` | Set `token` in `config.json` to the server token, see [Token](/bd-lite/guides/several-machines/#token) |
| `warn server: tracker writes are off` | `bd-lite writable on` |
| `fail bd on PATH: bd on PATH is <path>, not bd-lite's bd ...` | Open a new terminal and restart agent sessions. If it stays, run `bd-lite setup` |
| `fail repo registered: <name> is not registered` | `bd init` in that repo, or the `bd-lite add-repo` line that doctor prints |

The server has a health route too:

```bash
curl http://127.0.0.1:8790/api/health
```

The examples use the default port. Setup picks another free port when 8790 is taken and saves it in `server_url` in `config.json`.

### Start, stop and logs

```bash
bd-lite stop
bd-lite start
```

`stop` stops the server and a running backup and waits until the port is free. `start` starts the service and waits for its health check. These work the same on Linux, macOS and Windows.

| Message | What to do |
| --- | --- |
| `port 8790 is still in use after 15 s by <holder>. Stop it, then try again.` | Another process holds the port, often a server you started by hand. Stop that one |
| `server does not answer on <url> after 20 s. Read its log, then try again.` | Read the log as shown below |

Linux logs and a direct restart:

```bash
journalctl --user -u bd-lite-server -u bd-lite-backup
systemctl --user restart bd-lite-server
```

On Windows the logs are in `%USERPROFILE%\.bd-lite\server\logs`. `serve.log` rolls at midnight into dated files and keeps 7 old ones. `backup-<date>.log` files are kept for 7 days.

Two Windows traps:

- The server task's Last Result can be 0 while the server failed, since its launcher does not wait for the process. Trust the health check.
- `Stop-ScheduledTask` alone does not stop the server. Use `bd-lite stop`. To stop it by hand on the default port in PowerShell:

```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8790 -State Listen).OwningProcess -Force
bd-lite start
```

## Setup and paths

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
- It saves `git config --global user.name` as the name the board writes under, when that is set.
- It connects the [AI tools](/bd-lite/how-it-works/agents/) you picked.

### When setup stops

| Message | What to do |
| --- | --- |
| `bd-lite setup asks questions, so it needs a terminal. Run bd-lite setup --yes to take the defaults.` | Add `--yes`. Nothing was changed |
| `bd-lite setup changed nothing: ...` | Fix the reason it names and run setup again |
| `bd-lite setup could not <step>: ...` | Fix the reason and run setup again. Earlier steps are done and are safe to repeat |
| `<folder> on the machine PATH holds a bd that wins over the user PATH.` | Windows only. Remove that folder from the machine PATH, then run setup again |
| `Restart what started before setup, since it keeps its old PATH: open shells and agent sessions.` | Open a new terminal and restart your agent sessions |
| `warning: run loginctl enable-linger <user> so the server runs without a login.` | Linux without a desktop. Run that command, or the server stops when you log out |

A first setup that stopped halfway still counts as a first setup the next time.

### Where things live

| Path | What |
| --- | --- |
| `~/.bd-lite/config.json` | Client config: `server_url`, `token`, `real_bd`, `roots` |
| `~/.bd-lite/mode` | This machine's mode, `tracker` or `beads` |
| `~/.bd-lite/bin/` | `bd`, `bd-lite` and `bd-lite-server`. Links on Linux and macOS, copies on Windows |
| `~/.bd-lite/server.env` | Environment of the Linux services |
| `~/.bd-lite/server/tracker.db` | All issues, repos, modes and attachments |
| `~/.bd-lite/server/backup.env` | Backup targets, see [Backup](/bd-lite/guides/backup/) |
| `~/.bd-lite/server/backups/` | Nightly local backups |
| `~/.bd-lite/server/token` | The optional server token |
| `~/.bd-lite/server/logs/` | Logs of runs without a console |

`BD_LITE_CONFIG_HOME` moves `~/.bd-lite`. `BD_LITE_HOME` moves `~/.bd-lite/server`.

## Board

Setup asks `Serve the board when your computer starts?`. You can change that later:

| Command | What it does |
| --- | --- |
| `bd-lite board` | Shows whether the board is on and whether it starts with your computer |
| `bd-lite board start` | Serves the board and prints its address. `--open` also opens it in a browser |
| `bd-lite board stop` | Stops serving the board. `bd` and the API keep working |
| `bd-lite board startup on` | Serves the board when your computer starts |
| `bd-lite board startup off` | Keeps it off then |

The two `startup` commands change only the startup setting. See [Board](/bd-lite/how-it-works/board/) for the board itself.

## Upgrade

```bash
bd-lite upgrade
```

It asks uv whether a newer release exists. With none, it says so and leaves the server running. Otherwise it makes a local backup and runs these steps, which you can also run by hand:

```bash
bd-lite stop
uv tool upgrade bd-lite
bd-lite setup --yes
```

It then checks that `bd version` shows the new version. On Windows the steps run in a new window after `bd-lite upgrade` ends, since Windows cannot replace the tool's files while bd-lite runs from them. That window waits until no bd-lite program holds the files and keeps a log. When a step fails, it names the step and the command that repairs it. A failed step after the stop runs `bd-lite start`, so the old version comes back.

When a newer version is out, the board header shows it, and its popover has an Upgrade button that runs `bd-lite upgrade` on the server machine. The upgrade runs as its own process, so it keeps going while the server stops, and writes `upgrade.log` in the server logs folder. The board waits for the server and reloads on the new version. When the upgrade fails, the popover shows the end of that log. The button refuses an editable install, which needs a tag.

`uv tool upgrade` keeps the extras of your install. To add an extra later, run `uv tool install --reinstall 'bd-lite[azure,s3]'` with your extras between stop and setup. Setup warns when `backup.env` names a target whose extra is missing. See [Backup](/bd-lite/guides/backup/).

### Upgrade a checkout install

`bd-lite upgrade <tag-or-branch>` takes a release tag or a branch on origin for an editable install from a git checkout, made with `uv tool install --editable '<checkout>'`. A normal install refuses either argument.

```bash
bd-lite upgrade v1.2.3
bd-lite upgrade develop
```

A tag or branch is required. A branch installs the newest commit of `origin/<branch>` with the checkout detached. The install then reports a dev version such as `1.1.0+g1a2b3c4`. The command works in this order:

1. It checks the tag or branch, that the checkout has no local changes and that the server answers.
2. It makes a local backup and stops the server.
3. It checks out the target commit detached, reinstalls with the same extras and runs `bd-lite setup --yes`.
4. It checks the server health and `bd version` against the version the checkout reports. It also checks the board state and the extras.

When a step after the stop fails, it goes back to the old commit, restores the backup if the database schema changed and exits 1. It then prints `Rollback succeeded, bd-lite is back at <version>`, or `Rollback failed` with the advice to check `bd-lite status`.

## Version check

The server asks PyPI once a day for the newest bd-lite version. It sends only a plain request for the package page. It sends no items, repo names or ids. With no internet or an error it stays silent. `bd` makes no outside call.

`bd-lite update-check off` turns the check off. `bd-lite update-check on` turns it back on. The check is off by default on an editable install from a git checkout.

## Uninstall

```bash
bd-lite uninstall
uv tool uninstall bd-lite
```

Run `bd-lite uninstall` first, since it stops the server. On Windows, `uv tool uninstall bd-lite` fails with "Access is denied" while the server runs.

### What it removes and keeps

Uninstall removes the PATH entry, the commands in `~/.bd-lite/bin` and the AI tool connections. [Agent removal](/bd-lite/how-it-works/agents/#removal) lists those files. On the server machine it also removes the services.

It keeps your config and all data, and says where:

```text
Kept the config in /home/you/.bd-lite and the server data in /home/you/.bd-lite/server.
Last step: uv tool uninstall bd-lite
```

To remove the data as well, delete those folders yourself.

### When it refuses

Uninstall refuses while a repo is in tracker mode, also on a client of a shared server, since those issues would have no `bd` on this machine. It refuses too when the server cannot report the modes. It tells you what to do first:

- With a beads `bd` on the machine: `bd-lite switch beads --all`, see [Going back to beads](/bd-lite/guides/switching/#going-back-to-beads).
- Without one: `bd export --all -o issues.jsonl` in each repo, to keep a JSONL copy.

`--force`, or `-f`, skips that check. The data stays on the server either way.

### Other things you may see

- On the server machine uninstall prints the command to remove a Tailscale mapping, in case you made one. See [Tailscale serve](/bd-lite/guides/several-machines/#tailscale-serve).
- On Windows, the command's own file goes away a moment after it ends.
- A line that starts with `Still in use:` names a file or folder that another program holds, and the exit code is then 1. Close that program and delete the path. The running `bd-lite.exe` in bin is not listed, since it is deleted with the bin folder right after uninstall ends.
- A setup after an uninstall connects your AI tools again, like a first setup.

## Service files

Setup and `bd-lite install-services` write the service files fresh on each run.

| System | What is installed |
| --- | --- |
| Linux | `bd-lite-server.service`, `bd-lite-backup.service` and `bd-lite-backup.timer` in `~/.config/systemd/user` |
| macOS | `bd-lite.server.plist` and `bd-lite.backup.plist` in `~/Library/LaunchAgents` |
| Windows | Scheduled tasks `BD_Lite_Server_<user>_<id>` and `BD_Lite_Backup_<user>_<id>`. `<id>` is an eight digit hex hash of the config folder. Their launchers and task XML sit in `~/.bd-lite/autostart` under the plain names `BD_Lite_Server` and `BD_Lite_Backup` |

On Windows, setup moves your own old `BD_Lite_Server` and `BD_Lite_Backup` tasks to the new names and leaves the tasks of other users alone. See [requirements](/bd-lite/get-started/install/#requirements) for how far each system is tested.

### Server environment

The Linux units load `~/.bd-lite/server.env`, one `KEY=VALUE` per line. Setup writes three lines there: `PATH`, `BD_LITE_FRAME_ANCESTORS` and `BD_LITE_ALLOWED_HOSTS`. It keeps lines it does not manage. Restart the service after you edit the file. On Windows and macOS the same values sit in the generated launcher and agent files.

- `BD_LITE_ALLOWED_HOSTS` holds extra host names the server answers to, see [Several machines](/bd-lite/guides/several-machines/#tailscale-serve).
- `BD_LITE_FRAME_ANCESTORS` holds origins that may show the board in a frame, separated by spaces. By default only the board itself may. Set it in `server.env` on Linux, or in the environment when you run setup.

A rerun of setup keeps the saved values of both on each system.

## Admin commands

| Command | What it does |
| --- | --- |
| `bd-lite status [--json]` | Mode, server health, repo count, last backup and refused `bd` calls |
| `bd-lite doctor [--json]` | Checks setup and the current repo without changing files |
| `bd-lite add-repo <name> <prefix>` | Registers a repo by its folder name. It takes no path and imports no issues |
| `bd-lite remove-repo <name>` | Unregisters a repo. It refuses while the repo has issues. `--force` removes the repo with its issues and history |
| `bd-lite writable on` or `off` | Lets the server take writes, or stops them |
| `bd-lite update-check on` or `off` | Turns the daily check for a new bd-lite version on or off, see [Version check](#version-check) |
| `bd-lite rule` | Write rules per repo, see [Board](/bd-lite/how-it-works/board/#write-rules) |
| `bd-lite switch` | Moves repos between bd-lite and beads, see [Switching from beads](/bd-lite/guides/switching/) |
| `bd-lite init-config` | Saves `--real-bd`, `--server-url` or `--roots` in `config.json` without a full setup |
| `bd-lite install-services [--yes]` | Installs and starts the user services. It stops the old server first. If the port stays taken it exits 1 and names the holder when it can |
| `bd-lite remove-services` | Stops and unregisters the services and removes their files. Data and config stay |
| `bd-lite stop` and `bd-lite start` | See [Start, stop and logs](#start-stop-and-logs) |
| `bd-lite-server serve [--host H] [--port P]` | Runs the server by hand. Without a subcommand it serves with the defaults. Read [Listen on the network](/bd-lite/guides/several-machines/#listen-on-the-network) before you change the host |

`bd-lite --version` and `bd-lite-server --version` print the installed version.