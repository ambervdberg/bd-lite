---
title: Contribute
description: Run bd-lite from a source checkout, try a change on a scratch server, run the checks and update generated docs, fixtures and dependencies.
---

This page is for work on bd-lite itself. You need git, [uv](https://docs.astral.sh/uv/) and, for the board tests and the wiki, Node.

The usual round: [work from source](#work-from-source), [try the change on a scratch server](#try-a-change-on-a-scratch-server), then run the [checks](#checks). The parts after that are for changes to the wiki, the generated docs, the fixtures and the dependencies.

## Work from source

Clone the repo and let uv build the environment from the lockfile:

```bash
uv sync --locked
```

The code sits in `src/bd_lite` in four parts:

- `client/` is the `bd` command. It imports the standard library only, so `bd` starts fast. Keep it that way.
- `server/` is the HTTP API, the board and the backup. The server is the only process that opens `tracker.db`.
- `admin/` is the `bd-lite` command: setup, switch, doctor and uninstall.
- `services/` holds the service templates for systemd, launchd and Windows.

## Try a change on a scratch server

Do not test against your live tracker.

1. Give the server and the client their own folders and a free port, and start the server:

   ```bash
   export BD_LITE_HOME=/tmp/bd-lite-scratch/server
   export BD_LITE_CONFIG_HOME=/tmp/bd-lite-scratch/config
   mkdir -p "$BD_LITE_CONFIG_HOME"
   echo '{"server_url": "http://127.0.0.1:8899"}' > "$BD_LITE_CONFIG_HOME/config.json"
   uv run --locked bd-lite-server serve --port 8899
   ```

   The server logs one line when it listens:

   ```text
   INFO bd-lite server on 127.0.0.1:8899, db /tmp/bd-lite-scratch/server/tracker.db, token off
   ```

2. In a second terminal, export the same two variables.
3. A new database starts with writes off, so turn them on once. Then use `bd` in any git repo:

   ```bash
   uv run --locked bd-lite writable on
   uv run --locked bd init
   uv run --locked bd ready
   ```

4. Stop the server with Ctrl+C and delete `/tmp/bd-lite-scratch` when you are done.

`uv run` needs the checkout as its project, so from another folder add `--project <checkout>`.

In a bd-lite source checkout, `bd init` skips the [AGENTS.md section](../how-it-works/agents/#the-agentsmd-section).

### Run your checkout as the installed tool

Use `uv tool install --force --editable '<checkout>[azure]'` with only the backup extras you need. This replaces your normal install, and your live server then runs your working tree.

## Checks

There is no CI. Run both before a pull request:

```bash
uv run --locked python -m pytest tests -q
uv run --locked ruff check src tests
```

The full test run takes more than five minutes. While you work, run the files that cover your change, for example `uv run --locked python -m pytest tests/test_init.py -q`. Grep `tests` for the flag or text you changed to find them.

Some tests skip on their own:

- The board page script tests in `tests/page_scripts` need Node and npm. Use the Node version that `.nvmrc` selects.
- `tests/test_round_trip.py` needs a beads `bd`, see [Compatibility fixtures](#compatibility-fixtures).

`tests/test_speed.py` holds `bd list --json` of 502 items to half a second. It can fail on a busy machine, so run it again before you look for a cause.

### Branches and commits

Branches start from `develop` and are named `feat/`, `fix/`, `chore/` or `docs/`. Commit titles follow conventional commits, such as `fix(setup): keep the saved port`.

## Wiki

The dashboard serves the wiki built from the tip of `main` on the public repo and shows `Latest release: x.y.z` at the top of the sidebar, read from `pyproject.toml` on that commit. A docs change appears once it is on public main. The server checks for a new commit every 10 minutes. When the fetch fails it keeps the last site, and with no site yet it builds the newest local release tag.

The wiki is an Astro Starlight site in `wiki/`, with its pages in `wiki/src/content/docs` and its sidebar in `wiki/sidebar.json`. Use the Node version selected by `.nvmrc` (`nvm use` if you use nvm). From the repo root, install, build and preview:

```bash
npm ci --prefix wiki
npm run build --prefix wiki
npm run preview --prefix wiki
```

`npm run build --prefix wiki` builds the checkout, so it previews `develop` and shows no release line. Open the local URL that preview prints.

These environment variables control the build and preview:

- `WIKI_BASE` sets the URL path prefix and defaults to `/`.
- `WIKI_SITE` sets the site origin and defaults to `http://localhost:4321`. When it is unset, the links in `llms.txt` are relative.
- `WIKI_RELEASE` sets the release version shown in the sidebar. When it is unset, no release line is shown.

`uv run --locked python scripts/build_pages.py <folder>` builds the public site into a folder. The folder must be on the same filesystem as `wiki/`. The script publishes nothing.

## Generated docs

Two reference pages hold blocks that scripts write. Do not edit between the generator markers.

| After a change to | Run | It updates |
| --- | --- | --- |
| Client commands, aliases, flags, command groups or local commands | `uv run --locked python scripts/gen_support.py` | `reference/commands.md` |
| HTTP routes, request fields, response shapes or API rules | `uv run --locked python scripts/gen_api_docs.py` | `reference/http-api.md` |

Check in the generated pages with the code change. Text outside the generated blocks is written by hand. `uv run --locked python -m pytest tests/test_generated_docs.py -q` checks that both pages match the code.

Two cases need more than a run of the script:

- A changed local command. Review whether `scripts/gen_support.py` still lists it correctly as a command that does nothing.
- A new route. It needs its stability, input and output text in `ROUTE_DOCS` in `scripts/gen_api_docs.py`. Routes that the server wires by hand go in `HAND_WIRED` in the same file. The shared text about API rules lives there too. The script refuses to run with a missing or stale route entry.

## Compatibility fixtures

bd-lite's output is compared with what beads bd 1.3.1 prints. The recorded output lives in `tests/golden`.

### Record the output again

Use a real beads executable of that version:

```bash
uv run --locked python scripts/record_golden.py --bd '<beads bd path>'
```

The script stops when the executable is not 1.3.1.

### Round trip test

The round trip test takes a recorded beads repo to bd-lite and back and checks that beads exports the same issues:

```bash
BD_LITE_REAL_BD='<beads bd path>' uv run --locked python -m pytest tests/test_round_trip.py -v
```

A normal test run skips it when it finds no beads executable. It refuses bd-lite's own `bd`. Run it before a release.

### Speed report

`uv run --locked python scripts/speed.py` measures both tools and prints the report for [Speed](../reference/speed/). Pass `--bd '<beads bd path>'` when the beads `bd` is not the one in your config.

## Updating dependencies

Installs use the lockfiles only, `uv sync --locked` and `npm ci`. A major update goes in its own change.

Both package managers skip releases younger than 7 days: `exclude-newer = "7 days"` under `[tool.uv]` in `pyproject.toml`, and `min-release-age=7` in each `.npmrc`. The `.npmrc` files also set `ignore-scripts=true`, so no install script runs.

### Python

```bash
uv lock --upgrade
uv sync --locked
uv export --locked --all-extras --all-groups --no-emit-project -o req.txt
uvx pip-audit --disable-pip -r req.txt
```

`uv lock --upgrade` picks the newest versions that `pyproject.toml` allows. The last two lines audit them. Commit `uv.lock`.

### Wiki packages

```bash
npm outdated --prefix wiki
npm update --prefix wiki
npm ci --prefix wiki
npm audit signatures --prefix wiki
npm audit --prefix wiki
npm run build --prefix wiki
```

`npm update` stays inside the `^` ranges in `wiki/package.json`. To move a range, run `npm install --prefix wiki '<name>@^<version>'`. Commit `wiki/package.json` and `wiki/package-lock.json`.

`npm audit --prefix wiki` reports moderate findings in `css-what`, `css-select`, `svgo`, `astro`, `@astrojs/mdx`, `@astrojs/starlight` and `starlight-llms-txt`. They are one chain that starts at `css-what`. They touch the build only, since the published wiki is static files and runs none of this code.

### Page script tests

```bash
npm outdated --prefix tests/page_scripts
npm install --prefix tests/page_scripts --save-exact <name>@<version>
npm ci --prefix tests/page_scripts
npm audit signatures --prefix tests/page_scripts
npm audit --prefix tests/page_scripts
```

The versions here are exact, so move each package with its own `npm install` line. Commit `tests/page_scripts/package.json` and `tests/page_scripts/package-lock.json`.
