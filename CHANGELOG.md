# Changelog

All notable changes to this project are recorded here, following Keep a Changelog.

## [Unreleased]

## [1.7.0] - 2026-12-31

### Added

- The New bead panel lets you attach files, set an assignee and add dependencies before creating an item.
- You can paste an image to attach it, on an opened item and in the New bead panel. You can also drop files on the New bead panel.
- `bd-lite board --open` opens the board in a browser when the board is on and a desktop is available.

### Changed

- New installs now show the board by default. Existing installs keep their board settings.
- Board search now unfolds lanes that have matches. It also finds items closed more than seven days ago.
- `bd prime` tells agents to name items by title and link those titles when the board is on.

### Fixed

- Discard shows the current saved values, even if the item changed while you were editing.
- When a title or repo is missing, the board marks that field. The error goes away once you fix it.
- You can dismiss board errors without losing keyboard focus, and focus returns when you close the New bead panel.
- Keyboard focus stays visible near the panel bars and window edges, including when the save bar hides.
- The title, edit and add link controls are easier to tap, and they no longer overlap nearby links.
- Attachment names are easier to read, and file type icons stay clear of remove buttons.
- Lane counts have more space next to their fold buttons.
- If you add an unknown dependency id on an opened item, the board now says `No bead found with id <id>.` It also marks the link field it refused.

## [1.6.0] - 2026-12-29

### Added

- A short flag takes an attached value, such as `-p1` or `-p=1`.
- Cards show a paperclip with the number of attached files, and bugs get a red type chip.
- `bd status` also counts deferred issues, and counts status blocked apart from blocked by a dep.

### Changed

- Cards show the issue type before the id.
- The arrows on the Deferred and Closed lanes are larger.

### Fixed

- `bd blocked` says when issues have status blocked without an open dep, and `bd list` says when it hides closed issues.
- Long link rows on an opened item wrap and no longer run past the card edge.
- Escape cancels a drag, and the column buttons show their whole focus ring.
- Keyboard focus stays on an opened item after removing a link, and the top bar and error bar no longer cover it.
- The focus ring of a folded lane no longer overlaps its count.

## [1.5.0] - 2026-12-25

### Added

- `bd-lite load-repo` replaces one repo with the items of its backup JSONL file.
- `bd-lite rename-repo` renames a registered repo and keeps its prefix and data.
- `bd search` also matches comments and close reasons.
- `bd show` accepts `--include-comments`.
- `bd create` accepts `--label` as well as `--labels`.

### Fixed

- `bd attach` help names the allowed file types.

## [1.4.0] - 2026-12-22

### Added

- `bd search` takes `--status` and `all`, and `bd list` and `bd count` take the `all` status filter.

### Fixed

- An issue whose defer date has passed reads as open everywhere.

## [1.3.0] - 2026-12-21

### Added

- `bd blocked` lists blocked issues and their blockers.
- `bd dep tree` shows dependency trees in either direction.
- `bd delete` previews or permanently removes issues, with optional cascading.

### Fixed

- The board drops a deleted item's card without a reload.
- `bd` refuses a description that holds acceptance criteria without `--acceptance`.

## [1.2.0] - 2026-12-20

### Added

- The board version popover upgrades bd-lite with one click and shows the upgrade log path.
- `bd-lite upgrade <branch>` installs a branch on an editable install and reports a dev version.
- The release page publishes a public release with a live step list and folds the change list.
- `bd` warns when a description holds an Acceptance heading and no acceptance.

### Fixed

- `bd-lite upgrade` fetches the branch by refspec, so a single-branch clone finds it.
- The Windows steps window shows when the server starts an upgrade.
- The release page lists only public-file commits under Not yet public and returns dialog focus after a redraw.

## [1.1.0] - 2026-12-19

### Added

- `bd-lite upgrade` upgrades a normal install too, and on Windows it runs from outside the tool folder.

### Changed

- The Wiki team page builds from the tip of public main and not the newest release tag.

### Fixed

- The update check finds a newer build for a local folder or a source without a version.

## [1.0.0] - 2026-12-18

### Fixed

- The board header gives the repo select its own row at phone width, so a long repo name shows in full.
- New bead stays on the first header row at tablet widths when the version pill shows.
- The wiki build uses css-what 8.1.0, which clears the open security alerts.

## [0.7.1] - 2026-12-18

### Changed

- The README is the new front page for GitHub and PyPI, with a board picture that follows the reader's theme.

### Fixed

- The board starts with Needs you off on each load.

## [0.7.0] - 2026-12-18

Breaking: `bd-lite setup` picks AI tools from a list, and `bd-lite board start` serves the board and no longer opens the browser by default.

### Added

- The served wiki builds from the newest release tag and shows its version in the sidebar.
- A newer bd-lite version shows as a small pill in the board header with a popover, and in `bd prime`.
- `-f` for `bd-lite uninstall`.
- Each `bd` command has its own help through `--help`, `-h` and `bd help <command>`.
- A saved board startup setting with `bd-lite board startup on|off`.
- `bd-lite setup --details` prints each change with its file paths.
- `bd-lite board start --open` opens the board in a browser when a desktop is available.

### Changed

- `bd-lite board start` serves the board and always prints its address. It no longer opens the browser by default.
- An upgrade takes the saved board on or off state as the startup setting once.
- `bd-lite setup` is simpler. You pick your AI tools from a list, say whether to serve the board on startup, and it does the rest. A rerun shows what is connected, and switching a tool off disconnects it.
- `bd-lite setup --yes` on a rerun or upgrade keeps each AI tool and the board setting as they are.
- A machine set up with `--server-url` keeps that server on a later setup, also with an SSH tunnel.
- `bd-lite setup` without a terminal changes nothing and says to use `--yes`.

### Removed

- The board Signals view and its popover.
- BREAKING: --print is removed from bd-lite board, since start always prints the address.
- `bd-lite setup` no longer maps Tailscale. A saved tailnet name and an existing mapping stay. The Several machines page has the commands.
- `bd-lite setup` no longer adds the AGENTS.md section, since `bd init` does.

### Fixed

- Uninstall on Windows no longer stops on its own command file.
- A second Windows user of the same PC can run `bd-lite setup`, since each user gets their own scheduled task names. Setup moves your own old tasks to the new names.
- `bd-lite install-services` on Windows and macOS keeps the saved allowed hosts.
- When a system command fails, setup, upgrade and the service commands show what that command said.
- Uninstall on Windows deletes the running bd-lite.exe and the bin folder after it exits.
- Restore refuses before the swap when no service is installed.
- Error hints give a fix that works, and the upgrade help shows the three upgrade commands on a normal install.
- Windows PowerShell starts without the inherited PSModulePath.

## [0.6.0] - 2026-12-16

### Added

- `bd attachment list <id>` lists an item's files, with `--json`.
- `bd label list <id>` lists an item's labels and `bd label list-all` counts each label in the repo, both with `--json`.
- The unsupported-calls log records an unknown flag by its name, so `bd-lite status` shows the flags agents miss.
- The Commands page has an Exit codes section, and the Switching page has a Coming from beads section.

## [0.5.0] - 2026-12-16

### Added

- `bd-lite doctor` checks the install and prints what it finds, without changing anything.
- `bd init` adds the `bd prime` section to AGENTS.md.
- A write with no `--actor` uses the agent name, such as Claude Code or GitHub Copilot, when an agent runs `bd`.

### Changed

- The Signals section of the `bd prime` guide is two short lines, and the guide stays within its size limit.

## [0.4.0] - 2026-12-16

### Changed

- Breaking: new writes no longer accept the decision type.
- `bd prime` lets a `## <heading>` section in prime-local.md replace the guide section with the same heading, and the guide is shorter.

### Fixed

- The release check skips binary files in its name scan.

## [0.3.0] - 2026-12-14

### Added

- A wiki with a home page, guides and reference pages, board pictures and a Wiki team page.
- A board badge for human items, a "for human" box with an info note and a signals toggle.
- `bd-lite --version`, `bd-lite-server --version` and PyPI package metadata.

### Changed

- `bd worktree` points to `git worktree` and only suggests flipping to beads when `real_bd` is set.
- Dependency updates, including cryptography 51.

### Fixed

- Setup keeps its config private, writes the shell PATH files and keeps the installed extras on upgrade.
- The board phone column, saved view toggles, needs you and signals choice and for human note.

## [0.2.0] - 2026-12-12

### Added

- `bd prime` prints a machine's own notes from `prime-local.md` in the client config folder.
- A speed script that compares beads and bd-lite (`scripts/speed.py`).
- Guides, a generated command support table and an HTTP API reference.
- A license and this changelog.

### Changed

- The board can be framed only by itself unless more origins are set in `BD_LITE_FRAME_ANCESTORS`.

## [0.1.0] - 2026-12-12

### Added

- A beads-compatible `bd` client backed by a SQLite server and HTTP API, with switching between bd-lite and beads.
- Issue tracking with dependencies, labels, comments, memories, metadata rules and attachments.
- An optional web board with custom CSS themes.
- Setup for agent tools, support for several machines, backups and restore.
