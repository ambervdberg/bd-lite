# Troubleshooting

Start with [`bd-lite status`](#status) and [`bd-lite doctor`](#doctor) when something looks off. Both only read.

If you have an error message, look it up under [Error messages](#error-messages).

## Status

`bd-lite status` shows the mode, the server and the last backup:

```text
$ bd-lite status
mode: tracker
server_url: http://127.0.0.1:8790
real_bd: none
bd_on_path: /home/you/.bd-lite/bin/bd
bd_is_bd_lite: True
reachable: True
writable: True
schema: 6
version: 1.0.0
repos: 3
backup: ok 2026-12-17 at 2026-12-17T02:30:31Z
```

It exits 0 when the server answers and accepts the token, otherwise 1. `--json` prints the same as JSON.

Below these lines it lists `bd` calls that bd-lite refused as unsupported. It reads them from `unsupported-calls.jsonl` in the client config folder.

## Doctor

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

## Start, stop and logs

```bash
bd-lite stop
bd-lite start
```

`stop` stops the server and a running backup and waits until the port is free. `start` starts the service and waits for its health check. These work the same on Linux, macOS and Windows.

| Message | What to do |
| --- | --- |
| `port 8790 is still in use after 15 s by <holder>. Stop it, then try again.` | Another process holds the port, often a server you started by hand. Stop that one |
| `server does not answer on <url> after 20 s. Read its log, then try again.` | Read the log as shown below |

To read the logs on Linux or restart the server directly:

```bash
journalctl --user -u bd-lite-server -u bd-lite-backup
systemctl --user restart bd-lite-server
```

On Windows the logs are in `%USERPROFILE%\.bd-lite\server\logs`. `serve.log` rolls at midnight into dated files and keeps 7 old ones. bd-lite keeps the `backup-<date>.log` files for 7 days.

Watch out for two things on Windows:

- The server task's Last Result can be 0 even when the server failed, since its launcher does not wait for the process. Trust the health check.
- `Stop-ScheduledTask` alone does not stop the server. Use `bd-lite stop`. To stop it by hand on the default port in PowerShell:

```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8790 -State Listen).OwningProcess -Force
bd-lite start
```

## Error messages

| Message | Where the fix is |
| --- | --- |
| `bd-lite setup asks questions, so it needs a terminal.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `bd-lite setup changed nothing: ...` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `bd-lite setup could not <step>: ...` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `warning: bd on PATH is <path>, not bd-lite's bd in <folder>.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `<folder> on the machine PATH holds a bd that wins over the user PATH.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `<file> is in use (...). Close running bd calls, then run setup again.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `<file> runs this setup, so setup cannot replace it. Run <path> setup instead.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `warning: run loginctl enable-linger <user> so the server runs without a login.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `Restart what started before setup, since it keeps its old PATH: open shells and agent sessions.` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `Executable already exists: bd` from `uv tool install` | [Install](/bd-lite/get-started/install/#when-setup-stops) |
| `not in a git repo: bd-lite reads the repo name from the git root` | [First repo](/bd-lite/get-started/first-repo/#when-bd-refuses) |
| `not in a bd-lite repo, run bd init` | [First repo](/bd-lite/get-started/first-repo/#when-bd-refuses) |
| `Error: repo "<name>" is already registered in bd-lite` | [First repo](/bd-lite/get-started/first-repo/#when-bd-refuses) |
| `<name> has a .beads folder, so it already holds beads data.` | [First repo](/bd-lite/get-started/first-repo/#when-bd-refuses) |
| `Error: tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on` | [First repo](/bd-lite/get-started/first-repo/#when-bd-refuses) |
| `bd-lite server not reachable at <address>` | [First repo](/bd-lite/get-started/first-repo/#when-bd-refuses) |
| `fail server: <url>: ...` | [Doctor](#doctor) |
| `fail server: client token is missing or wrong` | [Doctor](#doctor) |
| `warn server: tracker writes are off` | [Doctor](#doctor) |
| `fail bd on PATH: bd on PATH is <path>, not bd-lite's bd ...` | [Doctor](#doctor) |
| `fail repo registered: <name> is not registered` | [Doctor](#doctor) |
| `port 8790 is still in use after 15 s by <holder>. Stop it, then try again.` | [Start, stop and logs](#start-stop-and-logs) |
| `server does not answer on <url> after 20 s. Read its log, then try again.` | [Start, stop and logs](#start-stop-and-logs) |
| `no beads bd: real_bd is not set or missing in <config.json>` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `the switch asks to go on after its report. Run it in a terminal, or pass --yes.` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `no repo roots. Run bd-lite init-config --roots <folders> or set BD_LITE_ROOTS.` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `<repo>: found under two roots (...)` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `a switch is already running (lock <path>)` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `the last switch to tracker did not finish, run it again` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `<repo>: counts differ after the switch: ...` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `... Writes are still off: run bd-lite writable on.` | [Switching from beads](/bd-lite/guides/switching/#when-a-switch-stops) |
| `restore refused: no backup file at <path>` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore refused: <path> is the live tracker.db, not a backup` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore refused: <path>-wal holds writes that are not in <path> yet` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore refused: <path> is schema <n>, made by a newer bd-lite` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore refused: <path> is no bd-lite tracker DB` or `is no readable SQLite DB` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore refused: the server at <url> uses <home>, but this restore would replace <path>` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore refused: <reason>. Run bd-lite install-services first` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore stopped before any change: cannot stop the server` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore failed, the old DB is back in place` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `restore failed, server left stopped` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `the server did not start` | [Restore](/bd-lite/guides/restore/#when-it-refuses) |
| `host not allowed: <name>` | [Several machines](/bd-lite/guides/several-machines/#host-and-origin-checks) |
| `missing X-BD-Lite header` | [Several machines](/bd-lite/guides/several-machines/#host-and-origin-checks) |
| `origin not allowed: <origin>` | [Several machines](/bd-lite/guides/several-machines/#host-and-origin-checks) |
| `bad request: missing field: actor` | [HTTP API](/bd-lite/reference/http-api/#when-a-call-fails) |
| `token missing or wrong: set token in config.json to the server token` | [HTTP API](/bd-lite/reference/http-api/#when-a-call-fails) |
| `not in a bd-lite repo` | [HTTP API](/bd-lite/reference/http-api/#when-a-call-fails) |
| `unknown route: /api/nope` | [HTTP API](/bd-lite/reference/http-api/#when-a-call-fails) |
| `tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on` | [HTTP API](/bd-lite/reference/http-api/#when-a-call-fails) |