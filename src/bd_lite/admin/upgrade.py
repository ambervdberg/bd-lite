"""Upgrade a uv tool install to the newest release or an editable checkout to a tag or origin branch with rollback."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import date
from pathlib import Path

from .. import VERSION, proc
from ..client import console, settings
from ..client.api import Api, Unreachable
from ..server.backup import snapshot_from_server
from . import upgrade_steps

EXTRA_MODULES = {"azure": "azure.storage.blob", "s3": "boto3"}
# Shows a console window for the Windows handoff, so the user sees the steps after bd-lite upgrade exits.
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)


def add_parser(commands) -> None:
    """Register the upgrade subcommand."""
    parser = commands.add_parser(
        "upgrade", help="upgrade bd-lite: a normal install to the newest release, an editable install to a tag or branch",
        description="On a normal uv tool install, ask uv whether a newer release exists and stop when none does. "
                    "Otherwise make a local backup, then run bd-lite stop, uv tool upgrade bd-lite "
                    "(it keeps the extras) and bd-lite setup --yes and check the new version. "
                    "On Windows these steps run in a new window after bd-lite upgrade exits, since uv cannot "
                    "replace files a running bd-lite holds. A failed step is named with its repair command. "
                    "On an editable install from a git checkout, check the release tag or branch on origin, clean checkout and "
                    "server health. Make a local backup before stopping the server. "
                    "Install the tag or branch commit with the current extras and run bd-lite setup --yes. "
                    "Check the version, board and extra imports. "
                    "On failure, rollback to the old commit and restore the backup if needed.")
    parser.add_argument("ref", metavar="ref", nargs="?", default=None,
                        help="release tag or branch on origin to install, for example v1.2.3 or develop (editable install only)")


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


def requirement_text(requirement: dict) -> str:
    """The receipt's requirement as uv takes it on the command line, with its extras and source."""
    extras = requirement.get("extras", [])
    name = "bd-lite" + (f"[{','.join(extras)}]" if extras else "")
    if requirement.get("git"):
        return f"{name} @ git+{requirement['git']}"
    if requirement.get("url"):
        return f"{name} @ {requirement['url']}"
    for key in ("path", "directory"):
        if requirement.get(key):
            return f"{name} @ {Path(requirement[key]).as_uri()}"
    # shortcut: a receipt index is not passed on, add --index when an install from another index shows up.
    return name + requirement.get("specifier", "")


def _tool_python(tool_dir: Path) -> str:
    return str(tool_dir / "bd-lite" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))


def newer_version(run, python: str, requirement: dict) -> str | None:
    """The version uv tool upgrade would install, "" for a newer build that uv shows without a version,
    or None when the install is already the newest."""
    folder = requirement.get("directory") or requirement.get("path")
    if folder and (Path(folder) / "pyproject.toml").is_file():
        # uv rebuilds a local folder on each dry run, so only the folder's own version tells whether it is newer.
        with (Path(folder) / "pyproject.toml").open("rb") as source:
            version = tomllib.load(source)["project"]["version"]
        return None if version == VERSION else version
    result = _checked(run, ["uv", "pip", "install", "--dry-run", "--python", python,
                            "--upgrade-package", "bd-lite", requirement_text(requirement)])
    found = re.search(r"^ \+ bd-lite(?:==(\S+)| @ )", result.stdout + "\n" + result.stderr, re.MULTILINE)
    return (found.group(1) or "") if found else None


def hand_off(plan: dict, home: Path, *, popen=subprocess.Popen) -> int:
    """Start the steps from a copy outside the uv tool folder with the base Python, so this process can exit first."""
    folder = Path(tempfile.mkdtemp(prefix="bd-lite-upgrade-"))
    script = folder / "upgrade_steps.py"
    shutil.copyfile(upgrade_steps.__file__, script)
    if os.environ.get("BD_LITE_UPGRADE_LOG"):
        plan = {**plan, "log": os.environ["BD_LITE_UPGRADE_LOG"]}
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    python = Path(getattr(sys, "_base_executable", sys.executable))
    # The server runs as pythonw, which has no console, so the window would not show and its closing prompt would fail.
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    popen([str(python), "-I", str(script), str(folder / "plan.json")],
          cwd=home, creationflags=NEW_CONSOLE)
    console.out(f"The upgrade goes on in a new window once this command ends. Log: {plan.get('log') or folder / 'upgrade.log'}\n")
    return 0


def upgrade_normal(tool_dir: Path, tool: dict, requirement: dict, *, run, health, backup, home: Path,
                   platform: str = sys.platform, popen=subprocess.Popen) -> int:
    """Check for a newer release, back up, then stop, upgrade, set up and check, outside the tool folder on Windows."""
    newest = newer_version(run, _tool_python(tool_dir), requirement)
    if newest is None:
        console.out(f"bd-lite {VERSION} is the newest version, nothing to do\n")
        return 0
    if health() is not None:
        console.out(f"Backup: {backup()}\n")
    else:
        console.out("The server is not running, so no backup was made\n")
    plan = {"entries": {item["name"]: item["install-path"] for item in tool["entrypoints"]},
            "requirement": requirement_text(requirement), "version": newest, "old": VERSION, "tool_folder": str(tool_dir / "bd-lite")}
    if platform == "win32":
        return hand_off(plan, home, popen=popen)
    return upgrade_steps.run_steps(plan, run=lambda args: run(args, cwd=home), out=lambda text: console.out(text + "\n"))


def upgrade(ref: str | None, *, run, health, backup, sleep, home: Path) -> int:
    """Check, back up, install and verify a tag or branch, rolling back after any stopped-server failure."""
    try:
        tool_dir, tool = read_receipt(run)
        requirement = _requirement(tool)
        if not requirement.get("editable"):
            if ref is not None:
                console.err("bd-lite upgrade: a tag or branch works only on an editable install. "
                            "Run bd-lite upgrade without one for the newest release\n")
                return 2
            return upgrade_normal(tool_dir, tool, requirement, run=run, health=health, backup=backup, home=home)
        if ref is None:
            console.err("bd-lite upgrade: a release tag or branch is required on an editable install, "
                        "for example bd-lite upgrade v1.2.3 or bd-lite upgrade develop\n")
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
        python = _tool_python(tool_dir)
        _checked(run, [*git, "fetch", "--tags", "origin"])
        target = run([*git, "rev-parse", "--verify", "--quiet", f"refs/tags/{ref}^{{commit}}"])
        if target.returncode:
            # A single-branch clone has no origin/<ref> from the tag fetch, so ask for the branch itself.
            # A failed fetch means the branch is missing on origin: the lookup below then fails the same way.
            run([*git, "fetch", "origin", f"+refs/heads/{ref}:refs/remotes/origin/{ref}"])
            target = run([*git, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{ref}^{{commit}}"])
        if target.returncode:
            raise RuntimeError(f"no tag or branch {ref!r} on origin")
        target_commit = target.stdout.strip()
        dirty = _checked(run, [*git, "status", "--porcelain"]).stdout
        if any(line != "?? AGENTS.md" for line in dirty.splitlines()):
            raise RuntimeError(f"checkout has local changes:\n{dirty}")
        old = health()
        if old is None:
            raise RuntimeError("server health did not answer before upgrade")
        if any(key not in old for key in ("version", "schema", "board")):
            raise RuntimeError(f"server health is missing version, schema or board: {old}")
        old_commit = _checked(run, [*git, "rev-parse", "HEAD"]).stdout.strip()
        if target_commit == old_commit:
            console.out(f"bd-lite is already at {ref} ({old['version']}), nothing to do\n")
            return 0
        folder = backup()
    except Exception as error:
        console.err(f"bd-lite upgrade: {error}\n")
        return 1

    setup_ran = False
    new = None
    try:
        _checked(run, [admin, "stop"])
        _checked(run, [*git, "checkout", "--quiet", target_commit])
        _checked(run, install)
        version = _checked(run, [python, "-c", "from bd_lite import VERSION; print(VERSION)"]).stdout.strip()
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
    return upgrade(args.ref, run=_run, health=_health,
                   backup=lambda: snapshot_from_server(date.today().isoformat()), sleep=time.sleep, home=Path.home())
