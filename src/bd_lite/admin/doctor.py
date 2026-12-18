"""Read-only checks of the local setup and current repo."""

import json
import os
import shutil
from pathlib import Path

from .. import agents_md
from ..client import console, repo, settings
from ..client.api import Api, ApiError, Unreachable
from . import agent_hooks, bd_path, claude_plugin

SETUP = "bd-lite setup"


def result(name: str, state: str, detail: str, fix: str = "") -> dict:
    return {"name": name, "state": state, "fix": fix, "detail": detail}


def check_server(api: Api, mode: str) -> dict:
    config = settings.load_config()
    try:
        health = api.get("/api/health")
    except (Unreachable, ApiError) as error:
        return result("server", "fail", f"{config.server_url}: {error}", "bd-lite start")
    if health.get("auth") == "token":
        return result("server", "fail", "client token is missing or wrong",
                      f'Set "token" in {settings.config_home() / "config.json"} to the server token')
    if health.get("writable") is False and mode == "tracker":
        return result("server", "warn", "tracker writes are off", "bd-lite writable on")
    return result("server", "ok", config.server_url)


def check_path() -> dict:
    bd = shutil.which("bd")
    if not bd_path.is_bd_lite(bd):
        detail = bd_path.bd_on_path_warning(bd, False).strip().removeprefix("warning: ")
        return result("bd on PATH", "fail", detail, SETUP)
    own = shutil.which("bd", path=str(settings.bin_dir()))
    if own and not os.path.samefile(bd, own):
        return result("bd on PATH", "warn", f"{bd} is a different install from {own}", SETUP)
    return result("bd on PATH", "ok", str(bd))


def check_mode() -> tuple[str, dict]:
    path = settings.config_home() / "mode"
    try:
        mode = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "tracker", result("mode", "ok", "no mode file, tracker is the default")
    except (OSError, UnicodeDecodeError) as error:
        return "tracker", result("mode", "fail", str(error), SETUP)
    if mode not in settings.MODES:
        return "tracker", result("mode", "fail", f"invalid mode: {mode!r}", SETUP)
    real_bd = settings.load_config().real_bd
    if mode == "beads" and not (real_bd and Path(real_bd).is_file()):
        return mode, result("mode", "fail", "beads mode needs an existing real_bd file", SETUP)
    return mode, result("mode", "ok", mode)


def check_agents() -> list[dict]:
    checks = []
    if claude_plugin.found():
        if claude_plugin.PLUGIN_ID in claude_plugin.enabled_plugins():
            checks.append(result("Claude Code", "ok", "bd-lite plugin is on"))
        elif claude_plugin.installed():
            checks.append(result("Claude Code", "warn", "bd-lite plugin is off",
                                 f"claude plugin enable {claude_plugin.PLUGIN_ID}"))
        else:
            checks.append(result("Claude Code", "warn", "bd-lite plugin is not installed", SETUP))
    for tool in agent_hooks.tools():
        if not agent_hooks.found(tool):
            continue
        try:
            present = agent_hooks.has_entry(tool)
            enabled = agent_hooks.read_codex_hooks(tool.folder / "config.toml")[1] if tool.name == "Codex" else None
        except (OSError, ValueError) as error:
            # Setup stops on a broken file too, so the user repairs it first.
            checks.append(result(tool.name, "fail", str(error), f"Repair {tool.file}, then run {SETUP}"))
            continue
        if not present:
            checks.append(result(tool.name, "warn", f"bd prime hook is missing in {tool.file}", SETUP))
        elif enabled is False:
            # An absent flag is fine: current Codex has hooks on by default.
            checks.append(result(tool.name, "warn", "hooks are turned off in config.toml", "codex features enable hooks"))
        else:
            checks.append(result(tool.name, "ok", f"bd prime hook in {tool.file}"))
    return checks


def check_beads_plugins(cwd: Path) -> list[dict]:
    plugins = claude_plugin.beads_plugins(cwd) if claude_plugin.PLUGIN_ID in claude_plugin.enabled_plugins() else []
    return [result("beads plugin", "warn", f"{plugin} at {scope} scope primes twice",
                   f"claude plugin disable {plugin} --scope {scope}") for plugin, scope in plugins] or [
        result("beads plugin", "ok", "no duplicate priming")]


def check_repo(api: Api, root: Path, mode: str) -> list[dict]:
    try:
        registered = any(entry["name"] == root.name for entry in api.get("/api/repos"))
    except (Unreachable, ApiError) as error:
        registration = result("repo registered", "warn", f"server could not be asked: {error}", "bd-lite start")
    else:
        if registered:
            registration = result("repo registered", "ok", root.name)
        elif mode == "beads":
            registration = result("repo registered", "warn", f"{root.name} is not registered",
                                  f"bd-lite switch tracker --repo {root}")
        else:
            registration = result("repo registered", "fail", f"{root.name} is not registered",
                                  repo.add_repo_command(root) if (root / ".beads").is_dir() else "bd init")
    if agents_md.is_bd_lite_checkout(root):
        section = result("AGENTS.md", "ok", "bd-lite source checkout is skipped")
    else:
        try:
            present = agents_md.has_section(root)
        except (OSError, UnicodeDecodeError) as error:
            section = result("AGENTS.md", "fail", str(error), f"Save {root / 'AGENTS.md'} as readable UTF-8")
        else:
            section = result("AGENTS.md", "ok", "bd prime section is present") if present else result(
                "AGENTS.md", "warn", "bd prime section is missing",
                "Add a line to AGENTS.md that says to run bd prime at the start of each session")
    return [registration, section]


def run(api: Api, as_json: bool) -> int:
    mode, mode_check = check_mode()
    checks = [check_server(api, mode), check_path(), mode_check, *check_agents(), *check_beads_plugins(Path.cwd())]
    root = repo.find_root(Path.cwd())
    note = ""
    if root is None:
        note = "Outside a git repo, skipping repo registered and AGENTS.md checks.\n"
    else:
        checks += check_repo(api, root, mode)
    if as_json:
        console.out(json.dumps(checks, indent=2) + "\n")
        console.err(note)
    else:
        console.out("\n".join(f"{check['state']} {check['name']}: {check['detail']}"
                              + (f". Fix: {check['fix']}" if check["fix"] else "") for check in checks) + "\n" + note)
    return 1 if any(check["state"] == "fail" for check in checks) else 0
