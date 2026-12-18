"""`bd-lite switch beads|tracker --repo <path>|--all`: move one repo, or all repos, between bd-lite and beads.

It runs on the machine that holds the repos, which is not the server host when the server is on another machine.
The server holds each repo's mode, so one switch holds for every machine. `--all` also sets the default mode and
writes the mode file on this machine, which other tools read to pick the board they frame.
"""

import json
import os
import subprocess
import time
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

from ..client import modes, settings
from ..client.api import Api, ApiError, Unreachable
from ..server.backup import DAY_FOLDER, previous_snapshot
from . import switch_report, switch_safety, switch_state
from .switch_state import Progress

TARGETS = ("tracker", "beads")
TRUNCATED = "events_journal_truncated"
# Other clients ask the server again once their mode cache is this old, so after this wait none writes to beads.
CACHE_WAIT = modes.CACHE_SECONDS + 2

# (args, cwd, input_text=None) -> CompletedProcess. `functools.partial(run_bd, real_bd)` in production.
BdRunner = Callable[..., subprocess.CompletedProcess]


class SwitchError(Exception):
    """A step failed. The message names the repo and what bd or the server said."""


@dataclass(frozen=True)
class RepoDir:
    name: str
    path: Path
    prefix: str
    # Made in bd-lite with `bd init`: it has no beads database yet, so a switch to beads runs `bd init` first.
    born: bool = False


def repo_roots() -> list[Path]:
    """`BD_LITE_ROOTS` (PATH style) wins, else the roots `bd-lite init-config --roots` saved. Empty when neither."""
    raw = os.environ.get("BD_LITE_ROOTS")
    parts = raw.split(os.pathsep) if raw else settings.load_config().roots
    return [Path(part) for part in parts if part.strip()]


def has_beads_db(path: Path) -> bool:
    """`metadata.json` marks a beads database, a rule other tools use too."""
    return (path / ".beads" / "metadata.json").is_file()


def repo_at(path: Path, bd: "BdRunner") -> RepoDir:
    """The repo in one folder, with the prefix its beads database holds. Raises when it has no beads database."""
    path = path.resolve()
    if not has_beads_db(path):
        raise SwitchError(f"{path.name}: no beads database in {path}")
    return RepoDir(path.name, path, _beads_prefix(path, bd))


def _beads_prefix(path: Path, bd: "BdRunner") -> str:
    """The prefix comes from bd itself, since `dolt_database` in `metadata.json` is often another name."""
    done = bd(["config", "get", "issue_prefix"], path)
    prefix = done.stdout.strip()
    if done.returncode != 0 or not prefix:
        raise SwitchError(f"{path.name}: bd config get issue_prefix failed: {_last_line(done)}")
    return prefix


def find_repos(roots: list[Path], bd: BdRunner, *, skip: Collection[str] = (),
               only: Collection[str] | None = None) -> list[RepoDir]:
    """Each folder one level under a root that holds a beads database, with its issue prefix."""
    found: dict[str, RepoDir] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir(), key=lambda path: path.name.lower()):
            if child.name in skip or (only is not None and child.name not in only) or not has_beads_db(child):
                continue
            if child.name in found:
                raise SwitchError(f"{child.name}: found under two roots ({found[child.name].path} and {child})")
            found[child.name] = RepoDir(child.name, child, _beads_prefix(child, bd))
    return list(found.values())


def split_wisps(lines: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Regular lines, wisp lines, and the regular lines that depend on a wisp.

    bd import skips a dep between a wisp and a regular bead inside one batch. So the switch imports the
    regular beads, then the wisps, then the regular beads that point at a wisp once more (an import upserts).
    Memory lines go with the regular batch.
    """
    regular, wisps, wisp_ids = [], [], set()
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("_type", "issue") == "issue" and record.get("ephemeral"):
            wisps.append(line)
            wisp_ids.add(record["id"])
        else:
            regular.append(line)
    again = [line for line in regular
             if any(dep.get("depends_on_id") in wisp_ids for dep in json.loads(line).get("dependencies") or [])]
    return regular, wisps, again


def read_beads_side(repo: RepoDir, bd: BdRunner) -> tuple[list[str], list[str]]:
    """The repo's beads export (wisps and memories included) and its events journal, as JSONL lines."""
    export = bd(["export", "--all"], repo.path)
    if export.returncode != 0:
        raise SwitchError(f"{repo.name}: bd export --all failed: {_last_line(export)}")
    events = bd(["events", "export", "--json"], repo.path)
    floor = _truncated_floor(events)
    if floor is not None:
        # A pruned journal fails the export. Read what is left from its oldest record.
        events = bd(["events", "tail", "--since", str(floor - 1)], repo.path)
    if events.returncode != 0:
        raise SwitchError(f"{repo.name}: bd events export failed: {_last_line(events)}")
    return _lines(export.stdout), _lines(events.stdout)


def _truncated_floor(done: subprocess.CompletedProcess) -> int | None:
    if done.returncode == 0:
        return None
    try:
        error = json.loads(done.stdout)
    except ValueError:
        return None
    if not isinstance(error, dict) or error.get("code") != TRUNCATED:
        return None
    return int(error["floor"])


def _lines(text: str) -> list[str]:
    return [line.removesuffix("\r") for line in text.split("\n") if line.strip()]


def _last_line(done: subprocess.CompletedProcess) -> str:
    text = (done.stderr or done.stdout).strip()
    return text.splitlines()[-1] if text else f"exit {done.returncode}"


# What the switch's own bd writes carry as actor, never the user's git name.
ACTOR = "bd-lite switch"
# What a switch step can raise. Each one ends the switch with a message, never a traceback.
# ValueError and KeyError come from a JSON line or report that is not what bd should print.
FAILURES = (SwitchError, switch_safety.CountMismatch, ApiError, Unreachable, subprocess.TimeoutExpired, OSError,
            ValueError, KeyError)
# What `bd dolt remote list` prints, with exit 0, for a repo with no Dolt remote.
NO_REMOTE_TEXT = "no remotes configured"


def has_remote(repo: RepoDir, bd: BdRunner) -> bool:
    """True when the repo has a Dolt remote. A failed call answers False, so no push is tried."""
    try:
        done = bd(["dolt", "remote", "list"], repo.path)
    except subprocess.TimeoutExpired:
        return False
    text = done.stdout.strip().lower()
    return done.returncode == 0 and bool(text) and NO_REMOTE_TEXT not in text


def to_beads(api: Api, repos: list[RepoDir], bd: BdRunner, progress: Progress, *, sync: bool = True,
             backup: dict[str, list[str]] | None = None, default: bool = True) -> list[str]:
    """Copy each repo from bd-lite into its beads Dolt DB, then set the repos to beads mode on the server.

    Writes go off on the server first, so nothing changes in bd-lite while the copy runs. They go back on at the
    end, since a repo in beads mode refuses writes by its mode and other repos keep working. On a failure they go
    back on and the mode stays tracker. A rerun finishes the job, since a bd import upserts. With `default` (the
    `--all` switch) the default mode and this machine's mode file say beads too. With `backup` the lines come from
    a nightly backup folder and a reachable server stays read-only. Answers one warning per repo whose push
    failed or was skipped.
    """
    warnings: list[str] = []
    current = None
    freeze_id = ""
    try:
        requested_id = progress.state.get("beads_switch") or uuid.uuid4().hex
        progress.state["beads_switch"] = requested_id
        progress.save()
        try:
            api.post("/api/admin/writable", {"writable": False, "beads_switch": requested_id})
            freeze_id = requested_id
        except Unreachable:
            if backup is None:
                raise
        for repo in repos:
            current = repo
            progress.repo(repo.name, "running")
            warning = _copy_into_beads(_tracker_lines(api, repo, backup), repo, bd, sync=sync)
            progress.repo(repo.name, "done", warning)
            if warning:
                warnings.append(f"{repo.name}: {warning}")
        if backup is None:
            _set_server_modes(api, repos, "beads", default=default)
        elif freeze_id:
            api.post("/api/admin/writable", {"writable": False, "beads_switch": freeze_id, "release_beads_switch": True})
            freeze_id = ""
        if default:
            if backup is not None:
                modes.use_beads_after_backup()
            else:
                settings.write_mode("beads")
        if freeze_id:
            api.post("/api/admin/writable", {"writable": True, "beads_switch": freeze_id})
    except FAILURES as error:
        message = _message(error)
        if current is not None:
            progress.repo(current.name, "failed", message)
        if backup is None and freeze_id and not _writes_back_on(api, freeze_id):
            message += " Writes are still off: run `bd-lite writable on`."
        raise SwitchError(message) from error
    return warnings


def _tracker_lines(api: Api, repo: RepoDir, backup: dict[str, list[str]] | None) -> list[str]:
    if backup is not None:
        return backup[repo.name]
    return _lines(api.get_text(f"/api/r/{repo.name}/export", {"all": "1"}))


def _copy_into_beads(lines: list[str], repo: RepoDir, bd: BdRunner, *, sync: bool) -> str | None:
    """Import, make beads match bd-lite, check the counts, then push.

    Answers a warning when only the push failed or was skipped.
    """
    if repo.born:
        _bd_write(bd, repo, ["init", "--prefix", repo.prefix])
    _add_signal_type(repo, bd)
    for batch in split_wisps(lines):
        if not batch:
            continue
        done = bd(["import", "-", "--json"], repo.path, input_text="\n".join(batch) + "\n")
        if done.returncode != 0:
            raise SwitchError(f"{repo.name}: bd import failed: {_last_line(done)}")
        # `tie_kept_local_ids` is fine: every bd-lite write bumps updated_at, so a tie is a bead bd-lite never changed.
        # shortcut: updated_at counts whole seconds, so a beads write and a bd-lite write to one bead in the same second
        # would tie. A switch takes longer than a second between them, upgrade to a strictly newer stamp if that changes.
        stale = json.loads(done.stdout).get("stale_skipped_ids") or []
        if stale:
            raise SwitchError(f"{repo.name}: beads has newer rows than bd-lite, not imported: {', '.join(stale)}")
    _drop_what_bd_lite_removed(lines, repo, bd)
    switch_safety.check_beads_counts(repo.name, lines, _beads_export(repo, bd))
    if not sync:
        return None
    if not has_remote(repo, bd):
        return "no Dolt remote, push skipped"
    try:
        done = bd(["dolt", "push"], repo.path)
    except subprocess.TimeoutExpired:
        # The local Dolt DB holds the data, and the next scheduled push sends it.
        return "push failed: timed out"
    return None if done.returncode == 0 else f"push failed: {_last_line(done)}"


def _drop_what_bd_lite_removed(lines: list[str], repo: RepoDir, bd: BdRunner) -> None:
    """Remove from beads each label, dep and memory bd-lite no longer has, after checking beads has the rest.

    Only beads bd-lite holds are compared, so a bead that lives only in Dolt keeps its labels and deps.
    """
    want = _parts(lines)
    have = _parts(_beads_export(repo, bd))
    for kind in ("labels", "deps", "memories"):
        missing = want[kind] - have[kind]
        if missing:
            shown = ", ".join(" ".join(item) if isinstance(item, tuple) else item for item in sorted(missing))
            raise SwitchError(f"{repo.name}: {kind} missing in beads after the import: {shown}")
    for issue_id, label in sorted(have["labels"] - want["labels"]):
        if issue_id in want["ids"]:
            _bd_write(bd, repo, ["label", "remove", issue_id, label])
    for issue_id, target in sorted(have["deps"] - want["deps"]):
        if issue_id in want["ids"]:
            _bd_write(bd, repo, ["dep", "remove", issue_id, target])
    for key in sorted(have["memories"] - want["memories"]):
        _bd_write(bd, repo, ["forget", key])


def _beads_export(repo: RepoDir, bd: BdRunner) -> list[str]:
    done = bd(["export", "--all"], repo.path)
    if done.returncode != 0:
        raise SwitchError(f"{repo.name}: bd export --all failed: {_last_line(done)}")
    return _lines(done.stdout)


# bd-lite's own type for agent signals. Beads refuses to import a type it does not know.
SIGNAL_TYPE = "signal"


def _add_signal_type(repo: RepoDir, bd: BdRunner) -> None:
    """Merge `signal` into the beads repo's `types.custom` before the import, keeping the types already set."""
    done = bd(["config", "get", "types.custom", "--json"], repo.path)
    if done.returncode != 0:
        raise SwitchError(f"{repo.name}: bd config get types.custom failed: {_last_line(done)}")
    types = config_list(done.stdout)
    if SIGNAL_TYPE not in types:
        _bd_write(bd, repo, ["config", "set", "types.custom", ",".join([*types, SIGNAL_TYPE])])


def config_list(text: str) -> list[str]:
    """The comma-separated values in what `bd config get <key> --json` printed, for types.custom and status.custom.

    shortcut: read both a JSON object with a `value` and a bare value, since no beads bd is on the machine this was
    written on to record its output. A value that says "not set" counts as none. The round trip release step runs
    it against a real beads bd.
    """
    value = text.strip()
    try:
        data = json.loads(value)
    except ValueError:
        data = value
    if isinstance(data, dict):
        data = data.get("value") or ""
    if not isinstance(data, str) or "not set" in data:
        return []
    return [part.strip() for part in data.split(",") if part.strip()]


def _parts(lines: list[str]) -> dict[str, set]:
    """The issue ids, (id, label) and (id, depends-on id) pairs and memory keys in beads JSONL lines."""
    parts: dict[str, set] = {"ids": set(), "labels": set(), "deps": set(), "memories": set()}
    for line in lines:
        record = json.loads(line)
        if record.get("_type", "issue") == "memory":
            parts["memories"].add(record["key"])
            continue
        parts["ids"].add(record["id"])
        parts["labels"].update((record["id"], label) for label in record.get("labels") or [])
        parts["deps"].update((record["id"], dep["depends_on_id"]) for dep in record.get("dependencies") or [])
    return parts


def _bd_write(bd: BdRunner, repo: RepoDir, args: list[str]) -> None:
    done = bd([*args, "--actor", ACTOR], repo.path)
    if done.returncode != 0:
        raise SwitchError(f"{repo.name}: bd {' '.join(args)} failed: {_last_line(done)}")


def _set_server_modes(api: Api, repos: list[RepoDir], mode: str, *, default: bool) -> None:
    """Set the mode on the server of each of these repos it holds in one write, with `default` the default mode too."""
    known = set(api.get("/api/modes")["repos"])
    body: dict = {"repos": {repo.name: mode for repo in repos if repo.name in known}}
    if default:
        body["default"] = mode
    api.post("/api/admin/mode", body)


def _writes_back_on(api: Api, freeze_id: str) -> bool:
    try:
        api.post("/api/admin/writable", {"writable": True, "beads_switch": freeze_id})
    except (ApiError, Unreachable):
        return False
    return True


def _message(error: BaseException) -> str:
    return error.error if isinstance(error, ApiError) else str(error)


def _sync(bd: BdRunner, repo: RepoDir, verb: str) -> None:
    done = bd(["dolt", verb], repo.path)
    if done.returncode != 0:
        raise SwitchError(f"{repo.name}: bd dolt {verb} failed: {_last_line(done)}")


def to_tracker(api: Api, repos: list[RepoDir], bd: BdRunner, progress: Progress, *, sync: bool = True,
               default: bool = True, resume: bool = False) -> None:
    """Copy each repo's beads into bd-lite in one server write, check the counts, then turn writes on.

    Writes go off and each repo is registered and set to tracker mode first. Then the switch waits until no
    client's mode cache can still send a write to beads, so a bd write during the copy gets the 409 retry message
    instead of landing in Dolt after its export and being lost. All repos are pulled, read and kept in
    switch-backups before the one copy call, so a failed pull, export or bad line changes nothing on the server.
    A failure or a count mismatch restores the prior modes, and writes go back on once the server took that.
    A rerun replaces each repo again by id. With `default` (the `--all` switch) the default mode and this
    machine's mode file say tracker too.
    A rerun after a lost finish reply sees the switch as done.
    """
    switch_id = progress.state.get("tracker_switch") or uuid.uuid4().hex
    progress.state["tracker_switch"] = switch_id
    if default and not resume:
        progress.state["prior_mode"] = settings.read_mode()
    progress.save()
    sides: dict[str, tuple[list[str], list[str]]] = {}
    current = None
    copying = False
    started = False
    try:
        begun = api.post("/api/admin/tracker-switch", {"action": "begin", "id": switch_id, "default": default,
                                                      "resume": resume,
                                                      "repos": {repo.name: repo.prefix for repo in repos}})
        started = True
        if default:
            settings.write_mode("tracker")
        if begun.get("finished"):
            for repo in repos:
                progress.repo(repo.name, "done")
            return
        if repos:
            time.sleep(CACHE_WAIT)
        for repo in repos:
            current = repo
            progress.repo(repo.name, "running")
            # A repo with no Dolt remote has nothing to pull, its local DB is the truth.
            if sync and has_remote(repo, bd):
                _sync(bd, repo, "pull")
            sides[repo.name] = read_beads_side(repo, bd)
            switch_safety.keep_beads_export(repo.name, *sides[repo.name])
            progress.repo(repo.name, "waiting")
        events_before = {repo.name: len(api.get(f"/api/r/{repo.name}/events")) for repo in repos}
        for repo in repos:
            progress.repo(repo.name, "running")
        if repos:
            copying = True
            copied = api.post("/api/admin/replace-repos", {"switch_id": switch_id, "repos": [
                {"name": repo.name, "prefix": repo.prefix, "issues_jsonl": "\n".join(sides[repo.name][0]),
                 "events_jsonl": "\n".join(sides[repo.name][1])} for repo in repos]})["repos"]
            for repo in repos:
                switch_safety.check_tracker_counts(
                    repo.name, sides[repo.name][0], _lines(api.get_text(f"/api/r/{repo.name}/export", {"all": "1"})),
                    len(api.get(f"/api/r/{repo.name}/events")) - events_before[repo.name], copied[repo.name]["events"])
        api.post("/api/admin/tracker-switch", {"action": "finish", "id": switch_id})
    except FAILURES as error:
        message = _message(error)
        if started:
            try:
                aborted = api.post("/api/admin/tracker-switch", {"action": "abort", "id": switch_id})
                if aborted.get("finished"):
                    for repo in repos:
                        progress.repo(repo.name, "done")
                    return
                progress.state.pop("tracker_switch", None)
                prior_mode = progress.state.get("prior_mode")
                if default and prior_mode is not None and settings.read_mode() != prior_mode:
                    settings.write_mode(prior_mode)
            except FAILURES as cleanup:
                message += f" Could not roll back the switch: {_message(cleanup)}"
        elif not resume and isinstance(error, ApiError) and 400 <= error.status < 500:
            # The server refused before changing anything. A retry can select a fresh repo set.
            progress.state.pop("tracker_switch", None)
            progress.set_repos([])
        # The copy is one transaction, so a failure in it leaves every repo uncopied.
        failed = repos if copying else [current] if current is not None else []
        for repo in failed:
            progress.repo(repo.name, "failed", message)
        raise SwitchError(message) from error
    for repo in repos:
        progress.repo(repo.name, "done")


RESTORE_HINT = ("Start the bd-lite server, or run `bd-lite switch beads --from-backup` to load the last nightly "
                "JSONL into beads. RESTORE.md in the bd-lite repo has the same steps by hand.")
ROW = "{:<24} {:<8} {:>6} {:>6} {:>6} {:>8} {:>6}  {}"


def backups_root() -> Path:
    """Where the nightly backup writes its dated folders, on the server host."""
    return switch_safety.server_home() / "backups"


def newest_backup(root: Path) -> Path | None:
    """The newest day, including one whose previous copy still holds the snapshot."""
    days = [path for path in root.glob("????-??-??") if path.is_dir()]
    for path in root.glob(".????-??-??.previous"):
        day = path.name.removeprefix(".").removesuffix(".previous")
        if DAY_FOLDER.fullmatch(day) and path.is_dir():
            days.append(root / day)
    return max(days, default=None)


def read_backup(folder: Path) -> dict[str, list[str]]:
    """Pin one complete set of exports before starting any import."""
    candidates = (folder, previous_snapshot(folder)) if DAY_FOLDER.fullmatch(folder.name) else (folder,)
    # The publisher can move the day while we read, so retry rather than mixing two versions.
    for _ in range(3):
        for candidate in candidates:
            try:
                before = candidate.stat()
                exports = {path.stem: _lines(path.read_text(encoding="utf-8"))
                           for path in candidate.iterdir() if path.suffix == ".jsonl"}
                has_db = (candidate / "tracker.db").is_file()
                after = candidate.stat()
            except FileNotFoundError:
                continue
            if os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns:
                if exports or has_db:
                    return exports
                raise SwitchError(f"backup folder at {folder} has no snapshot")
    raise SwitchError(f"no stable backup folder at {folder}")


def go_on_always() -> bool:
    return True


def switch(target: str, *, api: Api, bd: BdRunner, roots: list[Path], repo: Path | None = None, sync: bool = True,
           backup: Path | None = None, out=print, go_on: Callable[[], bool] = go_on_always,
           hook_home: Path | None = None) -> int:
    """Run one switch under the lock, with its progress in switch.json. Answers the exit code.

    With `repo` only that repo folder switches. Without it each repo under `roots` does, and the default mode too.
    A switch to tracker prints the report first and goes on only when `go_on` says yes. `hook_home` is the home
    folder whose user hook files the report scans, the user's home by default.
    """
    lock = switch_state.lock_path()
    try:
        switch_state.acquire_lock(lock)
    except switch_state.SwitchBusy as error:
        out(f"bd-lite: {error}")
        return 1
    try:
        last = _unfinished_switch()
        early = _early_answer(target, api, out, None if repo is None else repo.resolve().name, last,
                              restoring=backup is not None)
        if early is not None:
            return early
        tracker_repos = []
        resume_id = None
        if target == "tracker":
            try:
                resume_id = _tracker_resume_id(last)
                default_mode, skip, pending = _tracker_exclusions(api, last)
                if repo is None:
                    tracker_repos = find_repos(roots, bd, skip=skip, only=pending if resume_id else None)
                    if not tracker_repos and last is None and default_mode == settings.read_mode() == "tracker":
                        out("bd-lite: already in tracker mode")
                        return 0
                else:
                    name = repo.resolve().name
                    if name in skip and not resume_id:
                        out(f"bd-lite: {name} is already in tracker mode")
                        return 0
                    tracker_repos = [repo_at(repo, bd)]
                missing = pending - {found.name for found in tracker_repos}
                if missing:
                    raise SwitchError(f"cannot resume without these repos: {', '.join(sorted(missing))}")
                if not _report_and_ask(bd, tracker_repos, out, go_on, hook_home or Path.home()):
                    return 1
                if tracker_repos and not resume_id:
                    # The server may have switched another repo while we were waiting for confirmation.
                    _, skip, _ = _tracker_exclusions(api, None)
                    tracker_repos = [found for found in tracker_repos if found.name not in skip]
                    if not tracker_repos and repo is not None:
                        out(f"bd-lite: {repo.resolve().name} is already in tracker mode")
                        return 0
            except FAILURES as error:
                out(f"bd-lite switch tracker failed: {_message(error)}")
                return 1
        return _run_switch(target, api, bd, roots, repo, sync, backup, out, tracker_repos=tracker_repos,
                           resume_id=resume_id, last=last)
    finally:
        switch_state.release_lock(lock)


def _report_and_ask(bd: BdRunner, repos: list[RepoDir], out, go_on: Callable[[], bool], hook_home: Path) -> bool:
    """Print the report and ask to go on.

    It reads this disk's Dolt data, with no pull, so the counts may still move before the switch reads them.
    """
    reports = [_repo_report(found, bd) for found in repos]
    user_calls = switch_report.unsupported_calls(switch_report.user_hook_files(hook_home))
    for line in switch_report.render(reports, user_calls):
        out(line)
    if go_on():
        return True
    out("bd-lite: switch stopped, nothing changed")
    return False


def _repo_report(repo: RepoDir, bd: BdRunner) -> switch_report.RepoReport:
    issue_lines, event_lines = read_beads_side(repo, bd)
    return switch_report.build(repo.name, repo.path, issue_lines, event_lines, _custom_list(repo, bd, "types.custom"),
                               _custom_list(repo, bd, "status.custom"))


def _custom_list(repo: RepoDir, bd: BdRunner, key: str) -> list[str]:
    """The custom types or statuses beads has set. A failed read counts as none, the report only shows them."""
    done = bd(["config", "get", key, "--json"], repo.path)
    return config_list(done.stdout) if done.returncode == 0 else []


def _early_answer(target: str, api: Api, out, name: str | None, last: dict | None, *,
                  restoring: bool = False) -> int | None:
    """The exit code when there is nothing to run: an unfinished switch decides, or the modes already say target.

    `name` is the one repo to switch, None for all.
    """
    unfinished = last.get("target") if last else None
    if unfinished is not None and unfinished != target:
        assert last is not None
        if not last.get("tracker_switch") and not restoring and name is None and settings.read_mode() == target:
            return _give_up(target, api, out, last)
        out(f"bd-lite: the last switch to {unfinished} did not finish, run it again")
        return 1
    if unfinished is not None or restoring:
        return None
    if target == "tracker":
        # Tracker mode is provisional during a copy. _tracker_exclusions checks the freeze too.
        return None
    server = _server_modes(api)
    if name is not None:
        if server is not None and server["repos"].get(name) == target:
            out(f"bd-lite: {name} is already in {target} mode")
            return 0
        return None
    # A repo switched on its own may still differ from the mode file.
    if settings.read_mode() == target and (server is None or set(server["repos"].values()) <= {target}):
        out(f"bd-lite: already in {target} mode")
        return 0
    return None


def _server_modes(api: Api) -> dict | None:
    """The server's modes, or None when it is down (a switch to beads from a backup still runs then)."""
    try:
        return api.get("/api/modes")
    except FAILURES:
        return None


def _give_up(target: str, api: Api, out, last: dict) -> int:
    """Drop an unfinished switch to the other target, since the mode already is the one asked for."""
    try:
        if target == "tracker":
            # An unfinished switch to beads left writes off.
            payload = {"writable": True, "keep_tracker_switch": True}
            if freeze_id := last.get("beads_switch"):
                payload["beads_switch"] = freeze_id
            api.post("/api/admin/writable", payload)
    except FAILURES as error:
        out(f"bd-lite switch {target} failed: {_message(error)}")
        return 1
    text = f"given up, staying in {target}"
    switch_state.Progress(switch_state.progress_path(), target).finish(True, text)
    out(f"bd-lite: {text}")
    return 0


def _run_switch(target: str, api: Api, bd: BdRunner, roots: list[Path], repo: Path | None, sync: bool,
                backup: Path | None, out, *, tracker_repos: list[RepoDir], resume_id: str | None,
                last: dict | None) -> int:
    tracker = target == "tracker"
    saved = last or {}
    progress = switch_state.Progress(switch_state.progress_path(), target,
                                     repos=[found.name for found in tracker_repos] if tracker else None,
                                     tracker_switch=resume_id, prior_mode=saved.get("prior_mode") if resume_id else None,
                                     beads_switch=saved.get("beads_switch") if not tracker else None)
    warnings: list[str] = []
    default = repo is None
    try:
        if target == "beads":
            exports = read_backup(backup) if backup is not None else None
            repos = _repos_for_beads(api, roots, repo, bd, exports)
            progress.set_repos([found.name for found in repos])
            warnings = to_beads(api, repos, bd, progress, sync=sync, backup=exports, default=default)
        else:
            repos = tracker_repos
            to_tracker(api, repos, bd, progress, sync=sync, default=default, resume=resume_id is not None)
    except FAILURES as error:
        message = _message(error)
        if target == "beads" and (isinstance(error, Unreachable) or isinstance(error.__cause__, Unreachable)):
            message += " " + RESTORE_HINT
        progress.finish(False, message)
        out(f"bd-lite switch {target} failed: {message}")
        return 1
    progress.finish(True)
    for warning in warnings:
        out(f"bd-lite: warning: {warning}. The local Dolt DB has the data, and the next push sends it.")
    out(f"bd-lite: switched {len(repos)} {'repo' if len(repos) == 1 else 'repos'} to {target}")
    return 0


def _tracker_resume_id(last: dict | None) -> str | None:
    if not last or last.get("target") != "tracker" or not last.get("tracker_switch"):
        return None
    entries = last.get("repos", [])
    # Repo entries are only marked done after the server finishes. A default-only switch has none.
    if entries and all(entry["state"] == "done" for entry in entries):
        return None
    return last["tracker_switch"]


def _tracker_exclusions(api: Api, last: dict | None) -> tuple[str, set[str], set[str]]:
    resuming = _tracker_resume_id(last) is not None
    server = api.get("/api/modes", {"settled": not resuming})
    if (not isinstance(server, dict) or not isinstance(server.get("repos"), dict)
            or server.get("default") not in TARGETS or any(mode not in TARGETS for mode in server["repos"].values())):
        raise SwitchError("the server did not send repo modes")
    skip = {name for name, mode in server["repos"].items() if mode == "tracker"}
    if last and last.get("target") == "tracker":
        entries = last.get("repos", [])
        pending = {entry["name"] for entry in entries if entry["state"] != "done"}
        if resuming:
            # The server must confirm that this entire set still holds the original freeze.
            original = {entry["name"] for entry in entries}
            return server["default"], skip - original, original
        if pending & skip:
            raise SwitchError("cannot safely resume the old switch: keep both copies and reconcile them, "
                              "see RESTORE.md")
    return server["default"], skip, set()


def _repos_for_beads(api: Api, roots: list[Path], repo: Path | None, bd: BdRunner,
                     backup: Collection[str] | None) -> list[RepoDir]:
    """The repos bd-lite (or the backup folder) holds, one folder each. Raises when one has no folder.

    A folder with no beads database is a repo born in bd-lite. Its prefix comes from the server, so a switch from
    a backup cannot take it.
    """
    prefixes = (dict.fromkeys(backup) if backup is not None
                else {entry["name"]: entry["prefix"] for entry in api.get("/api/repos")})
    if repo is not None:
        folders = {repo.resolve().name: repo.resolve()}
    else:
        folders = {}
        for root in roots:
            for child in sorted(root.iterdir()) if root.is_dir() else []:
                if child.name not in prefixes or not child.is_dir():
                    continue
                if child.name in folders:
                    raise SwitchError(f"{child.name}: found under two roots ({folders[child.name]} and {child})")
                folders[child.name] = child
    where = "the backup" if backup is not None else "bd-lite"
    if repo is not None and repo.resolve().name not in prefixes:
        raise SwitchError(f"{repo.resolve().name}: not in {where}, nothing to switch to beads")
    # A repo left out would lose its beads, since bd-lite refuses its writes in beads mode.
    missing = sorted(set(prefixes) - set(folders)) if repo is None else []
    if missing:
        raise SwitchError(f"in {where} but not under the roots: {', '.join(missing)}")
    found = []
    for name, path in sorted(folders.items(), key=lambda item: item[0].lower()):
        prefix = prefixes[name]
        if has_beads_db(path):
            found.append(RepoDir(name, path, _beads_prefix(path, bd)))
        elif prefix is None:
            raise SwitchError(f"{name}: no beads database in {path}, and a backup holds no prefix to make one")
        else:
            found.append(RepoDir(name, path, prefix, born=True))
    return found


def _unfinished_switch() -> dict | None:
    """The last switch when it did not end with ok, which only a rerun of it may follow."""
    try:
        last = json.loads(switch_state.progress_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(last, dict) or last.get("ok") is True:
        return None
    return last


def dry_run(api: Api, bd: BdRunner, roots: list[Path], repo: Path | None = None, out=print) -> int:
    """Print per repo the counts on both sides, and change nothing.

    It runs no pull, so the beads side is this disk's Dolt data.
    """
    try:
        repos = [repo_at(repo, bd)] if repo is not None else find_repos(roots, bd)
        known = {entry["name"] for entry in api.get("/api/repos")}
        out(ROW.format("repo", "side", "issues", "labels", "deps", "comments", "events", ""))
        for found in repos:
            issue_lines, event_lines = read_beads_side(found, bd)
            beads = switch_safety.count_lines(issue_lines, len(event_lines))
            out(_row(found.name, "beads", beads))
            if found.name not in known:
                out(_row(found.name, "tracker", None, "not in bd-lite"))
                continue
            tracker = switch_safety.count_lines(_lines(api.get_text(f"/api/r/{found.name}/export", {"all": "1"})),
                                                len(api.get(f"/api/r/{found.name}/events")))
            differs = any(tracker[key] != beads[key] for key in switch_safety.COMPARED)
            out(_row(found.name, "tracker", tracker, "differs" if differs else ""))
    except FAILURES as error:
        out(f"bd-lite switch --dry-run failed: {_message(error)}")
        return 1
    return 0


def _row(name: str, side: str, counts: dict | None, note: str = "") -> str:
    if counts is None:
        return ROW.format(name, side, "-", "-", "-", "-", "-", note)
    return ROW.format(name, side, counts["issues"], counts["labels"], counts["deps"], counts["comments"],
                      counts["events"], note)
