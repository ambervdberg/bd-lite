# Upgrade and uninstall

## Upgrade

```bash
bd-lite upgrade
```

It asks uv whether a newer release exists. If there is none, it says so and leaves the server running. Otherwise it makes a local backup and runs these steps, which you can also run by hand:

```bash
bd-lite stop
uv tool upgrade bd-lite
bd-lite setup --yes
```

It then checks that `bd version` shows the new version. When a step fails, it names the step and the command that repairs it. If a step fails after the stop, the upgrade runs `bd-lite start`, so the old version comes back.

When a newer version is out, the board header shows it, and its popover has an Upgrade button that runs `bd-lite upgrade` on the server machine. The upgrade runs as its own process, so it keeps going while the server stops, and writes `upgrade.log` in the server logs folder. The board waits for the server and reloads on the new version. When the upgrade fails, the popover shows the end of that log. The button refuses an editable install, which needs a tag.

`uv tool upgrade` keeps the extras of your install. To add an extra later, run `uv tool install --reinstall 'bd-lite[azure,s3]'` with your extras between stop and setup. Setup warns when `backup.env` names a target whose extra is missing. See [Backup](/bd-lite/guides/backup/).

Do you run bd-lite from a git checkout? See [Upgrade a checkout install](#upgrade-a-checkout-install).

## Upgrade a checkout install

If you installed from a git checkout with `uv tool install --editable '<checkout>'`, you have an editable install. `bd-lite upgrade <tag-or-branch>` then takes a release tag or a branch on origin. A normal install refuses either argument.

```bash
bd-lite upgrade v1.4.0
bd-lite upgrade main
```

You have to name a tag or branch. If you name a branch, the command installs the newest commit of `origin/<branch>` with the checkout detached. The install then reports a dev version such as `1.1.0+g1a2b3c4`. The command works in this order:

1. It checks the tag or branch, that the checkout has no local changes and that the server answers.
2. It makes a local backup and stops the server.
3. It checks out the target commit detached and reinstalls with the same extras. Then it runs `bd-lite setup --yes`.
4. It checks the server health and `bd version` against the version the checkout reports. It also checks the board state and the extras.

When a step after the stop fails, it goes back to the old commit. If the database schema changed, it also restores the backup. It then exits 1 and prints `Rollback succeeded, bd-lite is back at <version>`, or `Rollback failed` with the advice to check `bd-lite status`.

## Version check

The server asks PyPI once a day for the newest bd-lite version. It sends only a plain request for the package page, which has none of your items, repo names or ids in it. If the internet is down or the check fails, it stays silent. `bd` makes no outside call.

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

Uninstall refuses while a repo is in tracker mode, since this machine would then have no `bd` for those items. The same goes for a client of a shared server. It also refuses when the server cannot report the modes. It tells you what to do first:

- With a beads `bd` on the machine: `bd-lite switch beads --all`, see [Going back to beads](/bd-lite/guides/switching/#going-back-to-beads).
- Without one: `bd export --all -o issues.jsonl` in each repo, to keep a JSONL copy.

`--force`, or `-f`, skips that check. The data stays on the server either way.

## Rare cases

### Upgrade on Windows

The upgrade steps run in a new window after `bd-lite upgrade` ends, since Windows cannot replace the tool's files while bd-lite runs from them. That window waits until no bd-lite program holds the files and keeps a log.

<span id="other-things-you-may-see"></span>

### After an uninstall

- On the server machine uninstall prints the command to remove a Tailscale mapping, in case you made one. See [Tailscale serve](/bd-lite/guides/several-machines/#tailscale-serve).
- On Windows, the command's own file goes away a moment after it ends.
- A line that starts with `Still in use:` names a file or folder that another program holds, and the exit code is then 1. Close that program and delete the path. Uninstall does not list the running `bd-lite.exe` in bin, since that file goes away with the bin folder right after uninstall ends.
- A setup after an uninstall connects your AI tools again, like a first setup.