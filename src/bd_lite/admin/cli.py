"""`bd-lite`: status and admin calls against the server named in the client config."""

import argparse
import functools
import json
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

from .. import DOCS_URL, VERSION, services
from ..client import console, modes, settings, unsupported_log
from ..client.api import Api, ApiError, Unreachable
from . import board_link, doctor, load_repo, native_readonly, setup, setup_config, switch, uninstall, upgrade
from .bd_run import run_bd
from .bd_path import bd_on_path_warning, is_bd_lite


def _status(api: Api, as_json: bool) -> int:
    config = settings.load_config()
    bd = shutil.which("bd")
    report: dict = {"mode": settings.read_mode(), "server_url": config.server_url, "real_bd": config.real_bd,
                    "bd_on_path": bd, "bd_is_bd_lite": is_bd_lite(bd)}
    console.err(bd_on_path_warning(bd, report["bd_is_bd_lite"]))
    try:
        health = api.get("/api/health")
        if health.get("auth") == "token":
            # The server has a token and this config sends none or a wrong one, so it showed only that it is up.
            report.update(reachable=True, token="missing or wrong: set token in config.json to the server token")
        else:
            report.update(reachable=True, writable=health["writable"], schema=health["schema"],
                          version=health["version"], repos=len(api.get("/api/repos")),
                          backup=_backup_line(health["backup"]) if "backup" in health
                          else "unknown, the server is older")
    except Unreachable:
        report["reachable"] = False
    calls = unsupported_log.summary()
    if as_json:
        console.out(json.dumps({**report, "unsupported_calls": calls}, indent=2) + "\n")
    else:
        report["real_bd"] = config.real_bd or "none"
        console.out("\n".join(f"{key}: {value}" for key, value in report.items()) + "\n" + _calls_text(calls))
    return 0 if report["reachable"] and "token" not in report else 1


def _backup_line(record: dict | None) -> str:
    """One line on the last nightly backup, from the record the server's health check carries."""
    if not record:
        return "none yet"
    if record.get("ok"):
        return f"ok {record.get('day', '')} at {record.get('at', '')}"
    return f"failed {record.get('day', '')} at {record.get('at', '')}: {record.get('error', '')}"


def _calls_text(calls: list[dict]) -> str:
    """The unsupported bd calls from the client's log, one line each, empty when there were none."""
    if not calls:
        return ""
    lines = [f"  bd {entry['command']}: {entry['calls']} calls, last {entry['last']} UTC"
             + (f", in {', '.join(entry['repos'])}" if entry["repos"] else "") for entry in calls]
    return f"unsupported calls (log: {unsupported_log.log_path()}):\n" + "\n".join(lines) + "\n"


def add_rule_parser(sub) -> None:
    rule = sub.add_parser("rule", help="per-repo write rules: a label that needs a metadata key",
                          description="A bead with LABEL needs metadata KEY with one of VALUES. bd create, update and "
                                      "label add refuse a write that adds the label or touches the key and breaks the rule.")
    actions = rule.add_subparsers(dest="rule_action", required=True)
    rule_set = actions.add_parser("set", help="add or replace the rule for one label and key")
    rule_set.add_argument("repo")
    rule_set.add_argument("--label", required=True)
    rule_set.add_argument("--key", required=True)
    rule_set.add_argument("--values", default="", help="comma list of allowed values, empty means any non-empty value")
    rule_set.add_argument("--hint", default="", help="text the refusal prints under its error")
    rule_remove = actions.add_parser("remove", help="remove the rule for one label and key")
    rule_remove.add_argument("repo")
    rule_remove.add_argument("--label", required=True)
    rule_remove.add_argument("--key", required=True)
    actions.add_parser("list", help="print the repo's rules as JSON").add_argument("repo")


def _rule(api: Api, args) -> object:
    if args.rule_action == "list":
        return api.get(f"/api/r/{quote(args.repo, safe='')}/rules")
    body = {"repo": args.repo, "label": args.label, "key": args.key}
    if args.rule_action == "remove":
        return api.post("/api/admin/rule", {**body, "remove": True})
    values = [part.strip() for part in args.values.split(",") if part.strip()]
    return api.post("/api/admin/rule", {**body, "values": values, "hint": args.hint})


def add_switch_parser(sub) -> None:
    command = sub.add_parser("switch", help="move one repo, or all repos, between bd-lite and beads")
    command.add_argument("target", choices=switch.TARGETS)
    which = command.add_mutually_exclusive_group(required=True)
    which.add_argument("--repo", metavar="PATH", help="switch the repo in this folder")
    which.add_argument("--all", action="store_true", help="switch each repo under the roots and the default mode")
    command.add_argument("--roots", help="folders to scan for repos with --all, PATH style "
                                         "(default BD_LITE_ROOTS, else the roots init-config saved)")
    command.add_argument("--dry-run", action="store_true", help="print the counts on both sides and change nothing")
    command.add_argument("--no-sync", action="store_true", help="skip bd dolt pull and push, for a rehearsal on copies")
    command.add_argument("--yes", action="store_true", help="go on after the report without asking")
    command.add_argument("--from-backup", nargs="?", const="", metavar="DIR",
                         help="to beads from a nightly backup folder while the server is down (default: the newest)")


def cmd_switch(args) -> int:
    """Require native bd only when switching to beads or importing existing beads repos."""
    if args.from_backup is not None and args.target != "beads":
        print("bd-lite: --from-backup only works with beads", file=sys.stderr)
        return 2
    config = settings.load_config()
    repo = Path(args.repo) if args.repo else None
    roots = [Path(part) for part in args.roots.split(os.pathsep) if part.strip()] if args.roots \
        else switch.repo_roots()
    if repo is not None and not repo.is_dir():
        print(f"bd-lite: no folder at {repo}", file=sys.stderr)
        return 1
    if repo is None and not roots:
        print("bd-lite: no repo roots. Run `bd-lite init-config --roots <folders>` or set BD_LITE_ROOTS.",
              file=sys.stderr)
        return 1
    folders = [repo] if repo is not None else [child for root in roots if root.is_dir() for child in root.iterdir()]
    # Checked before anything changes: without a beads bd nothing can be read from or written to beads.
    if not (config.real_bd and Path(config.real_bd).is_file()) and (
            args.target == "beads" or any(switch.has_beads_db(folder) for folder in folders)):
        print(f"bd-lite: no beads bd: real_bd is not set or missing in {settings.config_home() / 'config.json'}. "
              "Set it with: bd-lite init-config --real-bd <path to the beads bd>",
              file=sys.stderr)
        return 1
    api = Api(config.server_url, config.token)
    bd = functools.partial(run_bd, config.real_bd)
    if args.dry_run:
        return switch.dry_run(api, bd, roots, repo)
    backup = None
    if args.from_backup is not None:
        backup = Path(args.from_backup) if args.from_backup else switch.newest_backup(switch.backups_root())
        if backup is None:
            print(f"bd-lite: no backup folder at {switch.backups_root()}", file=sys.stderr)
            return 1
    if args.target == "tracker" and not args.yes and not sys.stdin.isatty():
        print("bd-lite: the switch asks to go on after its report. Run it in a terminal, or pass --yes.",
              file=sys.stderr)
        return 1
    go_on = switch.go_on_always if args.yes else _ask_go_on
    code = switch.switch(args.target, api=api, bd=bd, roots=roots, repo=repo, sync=not args.no_sync, backup=backup,
                         go_on=go_on)
    if code == 0 and repo is None:
        _flip_native_readonly(args.target)
    return code


def _ask_go_on() -> bool:
    return input("Go on with the switch? [y/N] ").strip().lower() in ("y", "yes")


def _flip_native_readonly(target: str) -> None:
    """Last step of a good `--all` switch: native bd refuses writes in tracker mode and may write in beads mode.

    A one-repo switch leaves it, since bd-lite hands a beads repo's calls to native bd with `--readonly=false`.
    """
    if target == "tracker":
        native_readonly.set_native_readonly()
    else:
        native_readonly.clear_native_readonly()


def _run_service_command(command: str) -> list[str]:
    """Run one service command and return the lines to print."""
    if command == "install-services":
        return services.install()
    if command == "remove-services":
        return services.remove()
    if command == "stop":
        services.stop_server()
        services.stop_backup()
        return ["Server stopped."]
    services.start_server()
    return [f"Server started: {services.health_url()}"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bd-lite", description="bd-lite admin", epilog=f"Docs: {DOCS_URL}")
    parser.add_argument("--version", action="version", version=f"bd-lite {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="mode, server health and repo count")
    status.add_argument("--json", action="store_true")
    check = commands.add_parser("doctor", help="check setup and repo health without changing files")
    check.add_argument("--json", action="store_true")
    add = commands.add_parser("add-repo", help="register a repo folder name with its bead prefix")
    add.add_argument("name")
    add.add_argument("prefix")
    remove = commands.add_parser(
        "remove-repo",
        help="unregister a repo. It refuses while the repo has issues; --force removes the repo and its issues",
        description="Unregister a repo by name. Refuses while the repo still has issues and says how many. "
                    "--force removes the repo together with its issues, their labels, deps, comments, events and memories.")
    remove.add_argument("name")
    remove.add_argument("--force", action="store_true", help="also remove the repo's issues and their history")
    rename = commands.add_parser("rename-repo", help="rename a registered repo, keeping its prefix and data")
    rename.add_argument("old")
    rename.add_argument("new")
    load_repo.add_parser(commands)
    writable = commands.add_parser("writable", help="turn writes on or off")
    writable.add_argument("state", choices=("on", "off"))
    update_check = commands.add_parser("update-check", help="turn the daily check for a new bd-lite version on or off")
    update_check.add_argument("state", choices=("on", "off"))
    add_rule_parser(commands)
    add_switch_parser(commands)
    install = commands.add_parser("install-services", help="install user server and backup services")
    install.add_argument("--yes", action="store_true", help="install without prompting")
    commands.add_parser("remove-services", help="remove user services, keeping data")
    commands.add_parser("stop", help="stop the server and a running backup, for example before uv tool upgrade")
    commands.add_parser("start", help="start the server and wait for its health check")
    setup.add_parser(commands)
    uninstall.add_parser(commands)
    upgrade.add_parser(commands)
    setup_config.add_parser(commands)
    board_link.add_parser(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "switch":
        return cmd_switch(args)
    if args.command in ("install-services", "remove-services", "stop", "start"):
        try:
            lines = _run_service_command(args.command)
        except (OSError, ValueError, services.ServiceError) as error:
            console.err(f"bd-lite {args.command}: {error}\n")
            return 1
        console.out("\n".join(lines) + "\n")
        return 0
    if args.command == "setup":
        return setup.run(args)
    if args.command == "uninstall":
        return uninstall.run(args)
    if args.command == "upgrade":
        return upgrade.run(args)
    if args.command == "board":
        return board_link.run(args)
    config = settings.load_config()
    api = Api(config.server_url, config.token)
    try:
        if args.command == "init-config":
            return setup_config.run(args)
        if args.command == "doctor":
            return doctor.run(api, args.json)
        if args.command == "status":
            return _status(api, args.json)
        if args.command == "add-repo":
            console.out(json.dumps(api.post("/api/admin/repos", {"name": args.name, "prefix": args.prefix})) + "\n")
            return 0
        if args.command == "remove-repo":
            console.out(json.dumps(api.post("/api/admin/remove-repo", {"name": args.name, "force": args.force})) + "\n")
            return 0
        if args.command == "rename-repo":
            renamed = api.post("/api/admin/rename-repo", {"old": args.old, "new": args.new})
            modes.refresh(api)  # the cache is keyed by name, a beads repo would read as the default mode
            console.out(json.dumps(renamed) + "\n")
            return 0
        if args.command == "load-repo":
            return load_repo.run(args)
        if args.command == "rule":
            console.out(json.dumps(_rule(api, args)) + "\n")
            return 0
        if args.command == "writable":
            console.out(json.dumps(api.post("/api/admin/writable", {"writable": args.state == "on"})) + "\n")
            return 0
        if args.command == "update-check":
            console.out(json.dumps(api.post("/api/admin/update-check", {"on": args.state == "on"})) + "\n")
            return 0
    except Unreachable as error:
        console.err(f"bd-lite server not reachable at {error.url}\n")
        return 1
    except ApiError as error:
        console.err(f"Error: {error.error}\n")
        return error.exit_code
    return 2


if __name__ == "__main__":
    sys.exit(main())
