---
title: Install
description: Install bd-lite with uv, answer the setup questions, check that it runs and fix the usual first problems.
---

Install is two commands. Setup then asks up to three questions and changes nothing before the last answer.

This page has four steps. The parts after the steps are for when something goes wrong.

## Requirements

[uv](https://docs.astral.sh/uv/) and git. uv downloads the Python version bd-lite needs (3.14 or newer) by itself.

bd-lite runs on Linux and Windows. It has code for macOS, but nobody has tested it on a real Mac.

## Step 1: install uv

Skip this step when `uv --version` already works. These lines come from the [uv install docs](https://docs.astral.sh/uv/getting-started/installation/).

Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Linux and macOS:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then open a new terminal, so it finds uv.

## Step 2: install bd-lite and set it up

On any system:

```bash
uv tool install bd-lite
bd-lite setup
```

When `uv tool install` stops with `Executable already exists: bd`, do not add `--force`. See [A beads bd in the uv bin folder](#a-beads-bd-in-the-uv-bin-folder).

Setup now asks its questions. Press Ctrl+C at a question to stop. Setup then prints `Stopped. Nothing changed.`

### Switch from beads?

This question comes only when setup finds a beads `bd` on a new install:

```text
You use beads now. Switch to bd-lite? [y/N]
```

- Yes makes bd-lite the tracker for new repos and turns off the beads plugin in Claude Code.
- No, the default, keeps beads in charge. You can [switch](../../guides/switching/) later.

### Which AI tools?

Setup lists the AI tools it finds on this machine:

```text
Which AI tools do you want to use with bd-lite?
> [x] Claude Code
  [x] Codex
Space to switch on or off, Enter to continue
```

The up and down arrows move the marker. [Agents](../../how-it-works/agents/) shows what setup adds for each tool.

### Board at startup?

The last question is about the [board](../../how-it-works/board/):

```text
Serve the board when your computer starts? [Y/n]
```

### What setup prints at the end

After the last answer setup does the work and ends like this:

```text
Done. bd-lite is running.

Board: http://127.0.0.1:8790/board
Stop the board: bd-lite board stop

Start in a repo: bd init
```

With the board off, the `Board:` line reads `Board: off`, the two start lines follow it and there is no stop line:

```text
Done. bd-lite is running.

Board: off
  Start it:          bd-lite board start
  Start and open it: bd-lite board start --open

Start in a repo: bd init
```

### Change your answers later

Run `bd-lite setup` again at any time to change your answers.

- `bd-lite setup --details` also prints each change with its file paths.
- `bd-lite setup --yes` asks nothing and takes the defaults, see [Run setup again](../../guides/operations/#setup-flags).

## Step 3: open a new terminal

Setup puts bd-lite's bin folder, `~/.bd-lite/bin`, first on PATH. A terminal or agent session that was open before setup keeps its old PATH. So open a new terminal and restart your agent sessions.

On a Linux desktop, also log out and in again once after setup. Setup writes the PATH line to your login files, and a terminal on a desktop reads these only at login. The login files are:

- `~/.profile`
- `~/.bash_profile` when it exists
- `~/.zprofile` for a zsh login shell
- `~/.config/fish/conf.d/bd-lite.fish` for fish

## Step 4: check that it runs

```bash
bd-lite status
```

```text
mode: tracker
server_url: http://127.0.0.1:8790
real_bd: 
bd_on_path: /home/you/.bd-lite/bin/bd
bd_is_bd_lite: True
reachable: True
writable: True
schema: 6
version: 0.7.1
repos: 0
backup: none yet
```

Look at two lines:

- `reachable: True` means the server answers.
- `bd_is_bd_lite: True` means the `bd` your shell finds is bd-lite's.

`bd-lite doctor` runs more checks, prints one line per check and names a fix next to each warning.

Now go to [First repo](../first-repo/).

## When setup stops

Setup names the step that failed and the reason, then says `Fix that, then run bd-lite setup again.` A second run is safe: it skips what is already done.

| Message | What to do |
| --- | --- |
| `bd-lite setup asks questions, so it needs a terminal.` | You ran setup from a script or an agent. Run it in a terminal, or pass `--yes`. |
| `warning: bd on PATH is <path>, not bd-lite's bd in <folder>.` | Open a new terminal. On a Linux desktop, log out and in. |
| `<folder> on the machine PATH holds a bd that wins over the user PATH.` | Windows only. Remove that folder from the machine PATH, then run setup again. |
| `<file> is in use (...). Close running bd calls, then run setup again.` | Windows only. An agent is running `bd` right now. Wait for it or close it, then run setup again. |
| `<file> runs this setup, so setup cannot replace it. Run <path> setup instead.` | Windows only. You ran setup from the bd-lite in `~\.bd-lite\bin` after an upgrade. Run the command it names. |
| `warning: run loginctl enable-linger <user> so the server runs without a login.` | Linux without a desktop. Run that command, or the server stops when you log out. |
| `Executable already exists: bd` from `uv tool install` | See [A beads bd in the uv bin folder](#a-beads-bd-in-the-uv-bin-folder). |

When port 8790 is taken, setup picks the next free port and saves it as `server_url` in `~/.bd-lite/config.json`. `bd-lite status` shows the address in use.

## A beads bd in the uv bin folder

uv installs bd-lite's `bd` into its bin folder, `~/.local/bin` on Linux. When a beads `bd` already sits there, `uv tool install bd-lite` stops with `Executable already exists: bd`.

Do not add `--force` yet. It overwrites the beads bd, and `bd-lite switch` needs that bd to read your beads data.

Move the beads bd to its own folder first, then install and pass its new path to setup:

```bash
mkdir -p ~/beads
mv ~/.local/bin/bd ~/beads/bd
uv tool install bd-lite
bd-lite setup --real-bd ~/beads/bd
```

## Backup extras

The base install makes local backups each night with no extra package. Install `bd-lite[azure]`, `bd-lite[s3]` or `bd-lite[azure,s3]` only when you want backups in Azure Blob or S3. See [Backup](../../guides/backup/).

## Upgrade and uninstall

Both are a few commands, and both start by stopping the server. See [Upgrade](../../guides/operations/#upgrade) and [Uninstall](../../guides/operations/#uninstall).
