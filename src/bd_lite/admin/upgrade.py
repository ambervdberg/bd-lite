"""Upgrade an editable uv tool install with a backup and rollback on failure."""

import shlex
import subprocess
import sys
import time
import tomllib
from datetime import date
from pathlib import Path

from .. import proc
from ..client import console, settings
from ..client.api import Api, Unreachable
from ..server.backup import snapshot_from_server

EXTRA_MODULES = {"azure": "azure.storage.blob", "s3": "boto3"}
UPGRADE_COMMANDS = """To upgrade bd-lite, run:
  bd-lite stop
  uv tool upgrade bd-lite
  bd-lite setup --yes
"""


def add_parser(commands) -> None:
    """Register the upgrade subcommand."""
    parser = commands.add_parser(
        "upgrade", help="upgrade an editable uv tool install from a git checkout to a release tag",
        description="Check the editable install, release tag, clean checkout and server health. "
                    "Make a local backup before stopping the server. "
                    "Install the tag with the current extras and run bd-lite setup --yes. "
                    "Check the version, board and extra imports. "
                    "On failure, rollback to the old commit and restore the backup if needed. "
                    "On a normal install it prints the commands bd-lite stop, uv tool upgrade bd-lite "
                    "and bd-lite setup --yes and exits 1, since uv tool upgrade keeps the extras.")
    parser.add_argument("tag", nargs="?", default=None,
                        help="release tag to install, for example v1.2.3 (editable install only)")


def _run(args, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, creationflags=proc.NO_WINDOW, capture_output=True, text=True)


def _checked(run, args, cwd=None) -> subprocess.CompletedProcess:
    try:
        result = run(args, cwd=cwd)
    except OSError as error:
        raise RuntimeError(f"{shlex.join(args)}: {error}") from error
    if result.returncode:
        raise RuntimeError(f"{shlex.join(args)} failed with exit code {result.returncode}\n{proc.failure_text(args, result)}")
    return result


def read_receipt(run) -> tuple[Path, dict]:
    tool_dir = Path(_checked(run, ["uv", "tool", "dir"]).stdout.strip())
    receipt_path = tool_dir / "bd-lite" / "uv-receipt.toml"
    try:
        with receipt_path.open("rb") as source:
            return tool_dir, tomllib.load(source)["tool"]
    except FileNotFoundError:
        raise RuntimeError(f"no uv tool receipt at {receipt_path}. Upgrade needs a uv tool install.") from None


def _requirement(tool: dict) -> dict:
    return next((item for item in tool["requirements"] if item["name"] == "bd-lite"), {})


def _health() -> dict | None:
    config = settings.load_config()
    try:
        return Api(f"http://127.0.0.1:{settings.server_port()}", config.token).get("/api/health")
    except Unreachable:
        return None


def _wait_health(health, sleep, version, board) -> dict | None:
    last = None
    for attempt in range(21):
        answer = health()
        if answer is not None:
            last = answer
            if answer.get("version") == version and answer.get("board") == board:
                return answer
        if attempt < 20:
            sleep(1)
    return last


def _check_health(answer, version, board) -> None:
    if answer is None:
        raise RuntimeError("server health did not answer")
    for key, expected in (("version", version), ("board", board)):
        if answer.get(key) != expected:
            raise RuntimeError(f"server health {key}: expected {expected!r}, got {answer.get(key)!r}")
    if "schema" not in answer:
        raise RuntimeError("server health is missing schema")


def upgrade(tag: str | None, *, run, health, backup, sleep, home: Path) -> int:
    """Check, back up, install and verify a release, rolling back after any stopped-server failure."""
    try:
        tool_dir, tool = read_receipt(run)
        requirement = _requirement(tool)
        if not requirement.get("editable"):
            console.out(UPGRADE_COMMANDS)
            return 1
        if tag is None:
            console.err("bd-lite upgrade: a release tag is required on an editable install, "
                        "for example bd-lite upgrade v1.2.3\n")
            return 2
        checkout = str(Path(requirement["editable"]))
        git = ["git", "-C", checkout]
        if _checked(run, [*git, "rev-parse", "--is-inside-work-tree"]).stdout.strip() != "true":
            raise RuntimeError(f"checkout {checkout} is not a git work tree")
        extras = requirement.get("extras", [])
        editable = checkout + (f"[{','.join(extras)}]" if extras else "")
        install = ["uv", "tool", "install", "--force", "--editable", editable]
        entries = {item["name"]: item["install-path"] for item in tool["entrypoints"]}
        admin, bd, server = (entries[name] for name in ("bd-lite", "bd", "bd-lite-server"))
        python = str(tool_dir / "bd-lite" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))
        _checked(run, [*git, "fetch", "--tags", "origin"])
        _checked(run, [*git, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"])
        dirty = _checked(run, [*git, "status", "--porcelain"]).stdout
        if any(line != "?? AGENTS.md" for line in dirty.splitlines()):
            raise RuntimeError(f"checkout has local changes:\n{dirty}")
        old = health()
        if old is None:
            raise RuntimeError("server health did not answer before upgrade")
        if any(key not in old for key in ("version", "schema", "board")):
            raise RuntimeError(f"server health is missing version, schema or board: {old}")
        old_commit = _checked(run, [*git, "rev-parse", "HEAD"]).stdout.strip()
        version = tag.removeprefix("v")
        if version == old["version"]:
            console.out(f"bd-lite is already at {version}, nothing to do\n")
            return 0
        folder = backup()
    except Exception as error:
        console.err(f"bd-lite upgrade: {error}\n")
        return 1

    setup_ran = False
    new = None
    try:
        _checked(run, [admin, "stop"])
        _checked(run, [*git, "checkout", "--quiet", tag])
        _checked(run, install)
        setup_ran = True
        setup = _checked(run, [admin, "setup", "--yes"], cwd=home)
        new = _wait_health(health, sleep, version, old.get("board_startup", old["board"]))
        _check_health(new, version, old.get("board_startup", old["board"]))
        result = _checked(run, [bd, "version"])
        if version not in result.stdout:
            raise RuntimeError(f"{shlex.join([bd, 'version'])}: expected {version!r} in stdout, got {result.stdout!r}")
        for extra in extras:
            if extra in EXTRA_MODULES:
                _checked(run, [python, "-c", f"import {EXTRA_MODULES[extra]}"])
    except Exception as error:
        console.err(f"bd-lite upgrade: {error}\n")
        if setup_ran and new is None:
            # A failed setup may still have started the server and migrated its data.
            try:
                new = health()
            except Exception:
                pass
        try:
            _checked(run, [admin, "stop"])
            _checked(run, [*git, "checkout", "--quiet", old_commit])
            _checked(run, install)
            if setup_ran and (new is None or new.get("schema") != old["schema"]):
                _checked(run, [server, "restore-backup", str(folder), "--yes"])
            _checked(run, [admin, "setup", "--yes"], cwd=home)
            restored = _wait_health(health, sleep, old["version"], old.get("board_startup", old["board"]))
            _check_health(restored, old["version"], old.get("board_startup", old["board"]))
            console.err(f"Rollback succeeded, bd-lite is back at {old['version']}. Backup: {folder}\n")
        except Exception as rollback_error:
            console.err(f"Rollback failed: {rollback_error}\n"
                        "The tracker may be down. Check bd-lite status.\n")
        return 1

    warnings = [line for line in (setup.stdout + "\n" + setup.stderr).splitlines() if line.startswith("warning")]
    console.out(f"Upgraded bd-lite {old['version']} to {version}\n"
                f"Schema: {old['schema']} to {new['schema']}\nBackup: {folder}\n"
                + "".join(line + "\n" for line in warnings))
    return 0


def run(args) -> int:
    """Run upgrade with the installed commands and the local server."""
    return upgrade(args.tag, run=_run, health=_health,
                   backup=lambda: snapshot_from_server(date.today().isoformat()), sleep=time.sleep, home=Path.home())
