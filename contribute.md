# Contribute

The code is [on GitHub](https://github.com/ambervdberg/bd-lite), under the MIT license.

## Report a bug

Open an [issue](https://github.com/ambervdberg/bd-lite/issues). Say what you ran, what you expected and what happened, and add:

- the output of `bd version`
- your operating system
- the output of `bd-lite status`

Remove paths, repo names and anything else you do not want in public before you post.

## Run from source

You need git and [uv](https://docs.astral.sh/uv/). The board tests also need Node.

```bash
git clone https://github.com/ambervdberg/bd-lite
cd bd-lite
uv sync --locked
```

`uv sync --locked` builds the environment from the lockfile. The code is in `src/bd_lite` and has four parts:

- `client/` is the `bd` command. It imports the standard library only, so `bd` starts fast. Keep it that way.
- `server/` is the HTTP API, the board and the backup. The server is the only process that opens `tracker.db`.
- `admin/` is the `bd-lite` command: setup, switch, doctor and uninstall.
- `services/` has the service templates for systemd, launchd and Windows.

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

Inside a bd-lite checkout, `bd init` skips the [AGENTS.md section](/bd-lite/how-it-works/agents/#the-agentsmd-section).

### Run your checkout as the installed tool

Use `uv tool install --force --editable '<checkout>'`, and add the backup extras you use, such as `'<checkout>[azure]'`. This replaces your normal install, and your live server then runs your working tree. To move your checkout to a newer release, see [Upgrade a checkout install](/bd-lite/guides/upgrade-and-uninstall/#upgrade-a-checkout-install).

## Checks

Run both before you open a pull request:

```bash
uv run --locked python -m pytest tests -q
uv run --locked ruff check src tests
```

The full test run takes more than five minutes. While you work, run the files that cover your change, for example `uv run --locked python -m pytest tests/test_init.py -q`. Search `tests` for the flag or text you changed to find them.

Some tests skip on their own:

- The board page script tests in `tests/page_scripts` need Node and npm. Use the Node version in `.nvmrc`.
- `tests/test_round_trip.py` needs a beads `bd`. See [Round trip test](#round-trip-test).

`tests/test_speed.py` fails when `bd list --json` of 502 items takes over half a second. A busy machine can cause that, so run it again before you look for another cause.

## Send a pull request

1. Fork the repo and make a branch from `main`.
2. Add tests for your change.
3. Write commit titles as [conventional commits](https://www.conventionalcommits.org/), such as `fix(setup): keep the saved port`.
4. Run the [checks](#checks) and open the pull request against `main`.

Each release replaces the files on `main` with those from the development repo. The maintainer copies an accepted change there, and it comes out with the next release. The maintainer may then close your pull request without a merge.

## Compatibility fixtures

The tests compare bd-lite's output with what beads bd 1.3.1 prints. The recorded output is in `tests/golden`.

### Record the output again

Use a real beads executable of that version:

```bash
uv run --locked python scripts/record_golden.py --bd '<beads bd path>'
```

The script stops when the executable is not 1.3.1.

### Round trip test

The round trip test takes a recorded beads repo to bd-lite and back and checks that beads exports the same items:

```bash
BD_LITE_REAL_BD='<beads bd path>' uv run --locked python -m pytest tests/test_round_trip.py -v
```

A normal test run skips this test when it finds no beads executable. The test refuses bd-lite's own `bd`. Run it before a release.

### Speed report

`uv run --locked python scripts/speed.py` measures both tools and prints the report for [Speed](/bd-lite/reference/speed/). Pass `--bd '<beads bd path>'` when the beads `bd` is not the one in your config.