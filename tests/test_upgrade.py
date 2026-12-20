"""Upgrade on fake installs without starting services or running git or uv."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from bd_lite import proc
from bd_lite.admin import cli, upgrade
from bd_lite.client import settings
from bd_lite.client.api import Unreachable


class FakeRun:
    def __init__(self, tool_dir, checkout, entries):
        self.tool_dir = tool_dir
        self.checkout = checkout
        self.entries = entries
        self.calls = []
        self.failures = {}
        self.dirty = ""
        self.inside_git = "true\n"
        self.commit = "old-commit"
        self.refs = {"refs/tags/v0.1.23": "new-commit", "refs/remotes/origin/develop": "new-commit"}
        self.reported = "0.1.23"
        self.setup_out = "setup complete\nwarning: keep this warning\n"
        self.setup_err = "warning: another warning\n"
        self.dry_run = "Would install 1 package\n - bd-lite==0.1.22\n + bd-lite==0.1.23\n"

    def __call__(self, args, cwd=None):
        self.calls.append((args, cwd))
        if tuple(args) in self.failures:
            code, err = self.failures[tuple(args)]
            return subprocess.CompletedProcess(args, code, "", err)
        out = ""
        if args == ["uv", "tool", "dir"]:
            out = str(self.tool_dir) + "\n"
        elif args[:3] == ["git", "-C", str(self.checkout)]:
            command = args[3:]
            if command == ["rev-parse", "--is-inside-work-tree"]:
                out = self.inside_git
            elif command == ["status", "--porcelain"]:
                out = self.dirty
            elif command == ["rev-parse", "HEAD"]:
                out = self.commit + "\n"
            elif command[:3] == ["rev-parse", "--verify", "--quiet"]:
                ref = command[3].removesuffix("^{commit}")
                if ref not in self.refs:
                    return subprocess.CompletedProcess(args, 1, "", "")
                out = self.refs[ref] + "\n"
                self.reported = "0.1.23+gabc1234" if ref == "refs/remotes/origin/develop" else "0.1.23"
            elif command[:2] == ["checkout", "--quiet"]:
                self.commit = command[2]
            elif command[:2] == ["fetch", "origin"]:
                pass
            elif command != ["fetch", "--tags", "origin"]:
                raise AssertionError(args)
        elif args[:4] == ["uv", "pip", "install", "--dry-run"]:
            return subprocess.CompletedProcess(args, 0, "", self.dry_run)
        elif args == ["uv", "tool", "upgrade", "bd-lite"]:
            pass
        elif args[:4] == ["uv", "tool", "install", "--force"]:
            assert args[4] == "--editable"
        elif args == [self.entries["bd-lite"], "setup", "--yes"]:
            return subprocess.CompletedProcess(args, 0, self.setup_out, self.setup_err)
        elif args == [self.entries["bd"], "version"]:
            out = f"bd-lite {self.reported}\n"
        elif args == [self.entries["bd-lite"], "stop"]:
            pass
        elif args[0] == self.entries["bd-lite-server"]:
            assert args[1] == "restore-backup" and args[-1] == "--yes"
        elif args[1:2] == ["-c"]:
            assert Path(args[0]).parent.parent == self.tool_dir / "bd-lite"
            if args[2] == "from bd_lite import VERSION; print(VERSION)":
                out = self.reported + "\n"
            else:
                assert args[2].startswith("import ")
        else:
            raise AssertionError(args)
        return subprocess.CompletedProcess(args, 0, out, "")


@pytest.fixture
def install(tmp_path):
    checkout = tmp_path / "source checkout"
    checkout.mkdir()
    tool_dir = tmp_path / "tools"
    receipt = tool_dir / "bd-lite" / "uv-receipt.toml"
    receipt.parent.mkdir(parents=True)
    entries = {name: str(tmp_path / "bin" / name) for name in ("bd", "bd-lite", "bd-lite-server")}

    def write_receipt(editable=True, extras=("azure",)):
        requirement = 'name = "bd-lite"'
        if editable:
            requirement += f", editable = {json.dumps(str(checkout))}"
        if extras is not None:
            requirement += f", extras = {json.dumps(list(extras))}"
        entrypoints = ",\n".join(
            f'{{ name = "{name}", install-path = {json.dumps(path)}, from = "bd-lite" }}'
            for name, path in entries.items()
        )
        receipt.write_text(f"[tool]\nrequirements = [{{ {requirement} }}]\nentrypoints = [{entrypoints}]\n",
                           encoding="utf-8")

    write_receipt()
    runner = FakeRun(tool_dir, checkout, entries)
    old = {"version": "0.1.22", "schema": 4, "board": "myhost"}
    new = {**old, "version": "0.1.23"}
    health = mock.Mock(side_effect=lambda: dict(old if runner.commit == "old-commit"
                                              else {**new, "version": runner.reported}))
    backup = mock.Mock(return_value=tmp_path / "backup")
    home = tmp_path / "home"
    home.mkdir()
    return SimpleNamespace(checkout=checkout, tool_dir=tool_dir, receipt=receipt, entries=entries,
                           write_receipt=write_receipt, runner=runner, old=old, new=new, health=health,
                           backup=backup, home=home, sleep=mock.Mock(), tmp=tmp_path)


def perform(install, ref="v0.1.23"):
    return upgrade.upgrade(ref, run=install.runner, health=install.health, backup=install.backup,
                           sleep=install.sleep, home=install.home)


def commands(install):
    return [args for args, cwd in install.runner.calls]


def git(install, *args):
    return ["git", "-C", str(install.checkout), *args]


def stop(install):
    return [install.entries["bd-lite"], "stop"]


def reinstalls(install):
    return [args for args in commands(install) if args[:3] == ["uv", "tool", "install"]]


@pytest.mark.parametrize("reason", ["missing receipt", "not git"])
def test_refuse_unsupported_install(install, capsys, reason):
    if reason == "missing receipt":
        install.receipt.unlink()
    else:
        install.runner.inside_git = "false\n"
    assert perform(install) == 1
    output = capsys.readouterr()
    assert "bd-lite upgrade:" in output.err
    if reason == "missing receipt":
        assert "uv tool install" in output.err
    assert output.out == ""
    assert stop(install) not in commands(install)
    assert not reinstalls(install)
    assert git(install, "fetch", "--tags", "origin") not in commands(install)
    install.backup.assert_not_called()


@pytest.mark.parametrize("ref", ["v0.1.23", "develop"])
def test_normal_install_refuses_a_ref(install, capsys, ref):
    install.write_receipt(editable=False)
    assert perform(install, ref) == 2
    assert capsys.readouterr().err == (
        "bd-lite upgrade: a tag or branch works only on an editable install. "
        "Run bd-lite upgrade without one for the newest release\n")
    assert commands(install) == [["uv", "tool", "dir"]]


def normal(install):
    install.write_receipt(editable=False)
    with mock.patch.object(upgrade, "VERSION", "0.1.22"), mock.patch.object(sys, "platform", "linux"):
        return perform(install, None)


def test_normal_install_without_newer_version_keeps_server(install, capsys):
    install.runner.dry_run = "Checked 1 package\nWould make no changes\n"
    assert normal(install) == 0
    assert "bd-lite 0.1.22 is the newest version, nothing to do" in capsys.readouterr().out
    assert commands(install)[1][:6] == ["uv", "pip", "install", "--dry-run", "--python",
                                        str(install.tool_dir / "bd-lite" / "bin" / "python")]
    assert commands(install)[1][-1] == "bd-lite[azure]"
    assert len(commands(install)) == 2
    install.backup.assert_not_called()


def test_normal_install_upgrades_in_order_and_reports(install, capsys):
    assert normal(install) == 0
    out = capsys.readouterr().out
    admin = install.entries["bd-lite"]
    assert commands(install)[2:] == [[admin, "stop"], ["uv", "tool", "upgrade", "bd-lite"],
                                     [admin, "setup", "--yes"], [install.entries["bd"], "version"]]
    assert {cwd for args, cwd in install.runner.calls[2:]} == {install.home}
    assert f"Backup: {install.tmp / 'backup'}" in out
    assert "Upgraded bd-lite 0.1.22 to 0.1.23" in out


def test_normal_install_upgrades_a_local_build_shown_without_version(install, capsys):
    install.runner.dry_run = " - bd-lite==0.1.22 (from file:///src)\n + bd-lite @ file:///src\n"
    assert normal(install) == 0
    assert ["uv", "tool", "upgrade", "bd-lite"] in commands(install)
    assert "Upgraded bd-lite 0.1.22 to bd-lite 0.1.23" in capsys.readouterr().out


def test_normal_install_without_server_skips_backup(install, capsys):
    install.health.side_effect = lambda: None
    assert normal(install) == 0
    assert "no backup was made" in capsys.readouterr().out
    install.backup.assert_not_called()


@pytest.mark.parametrize("failing", ["check", "backup"])
def test_normal_install_failure_before_stop_changes_nothing(install, capsys, failing):
    if failing == "check":
        install.runner.failures[("uv", "pip", "install", "--dry-run", "--python",
                                 str(install.tool_dir / "bd-lite" / "bin" / "python"), "--upgrade-package",
                                 "bd-lite", "bd-lite[azure]")] = (2, "no network")
    else:
        install.backup.side_effect = RuntimeError("backup refused")
    assert normal(install) == 1
    assert ("no network" if failing == "check" else "backup refused") in capsys.readouterr().err
    assert stop(install) not in commands(install)


@pytest.mark.parametrize("base", ["python.exe", "pythonw.exe"])
@pytest.mark.parametrize("env_log", [None, "board upgrade.log"])
def test_windows_hands_off_to_base_python_outside_tool_folder(install, capsys, env_log, base):
    popen = mock.Mock()
    install.write_receipt(editable=False)
    tool, requirement = upgrade.read_receipt(install.runner)[1], {"name": "bd-lite", "extras": ["azure"]}
    with mock.patch.object(upgrade, "VERSION", "0.1.22"), \
            mock.patch.object(sys, "_base_executable", f"C:/uv/python/{base}", create=True), \
            mock.patch.dict(os.environ, {"BD_LITE_HOME": str(install.tmp / "server"),
                                         "BD_LITE_CONFIG_HOME": str(install.tmp / "client")}):
        os.environ.pop("BD_LITE_UPGRADE_LOG", None)
        if env_log:
            os.environ["BD_LITE_UPGRADE_LOG"] = str(install.tmp / env_log)
        assert upgrade.upgrade_normal(install.tool_dir, tool, requirement, run=install.runner,
                                      health=install.health, backup=install.backup, home=install.home,
                                      platform="win32", popen=popen) == 0
    args = popen.call_args.args[0]
    assert args[:2] == [str(Path("C:/uv/python/python.exe")), "-I"]
    assert popen.call_args.kwargs["cwd"] == install.home
    script, plan_file = Path(args[2]), Path(args[3])
    assert script.read_text(encoding="utf-8") == Path(upgrade.upgrade_steps.__file__).read_text(encoding="utf-8")
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    expected = {"entries": install.entries, "requirement": "bd-lite[azure]", "version": "0.1.23",
                "old": "0.1.22", "tool_folder": str(install.tool_dir / "bd-lite")}
    if env_log:
        expected["log"] = str(install.tmp / env_log)
    assert plan == expected
    assert stop(install) not in commands(install)
    output = capsys.readouterr().out
    assert "new window" in output
    assert f"Log: {expected.get('log') or script.parent / 'upgrade.log'}" in output
    shutil.rmtree(script.parent)


@pytest.mark.parametrize("folder_version, newest", [("0.1.22", None), ("0.1.23", "0.1.23")])
def test_folder_source_compares_its_own_version_without_uv(tmp_path, folder_version, newest):
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion = "{folder_version}"\n', encoding="utf-8")
    run = mock.Mock(side_effect=AssertionError("uv must not run"))
    with mock.patch.object(upgrade, "VERSION", "0.1.22"):
        assert upgrade.newer_version(run, "python", {"name": "bd-lite", "directory": str(tmp_path)}) == newest


@pytest.mark.parametrize("requirement, text", [
    ({"name": "bd-lite"}, "bd-lite"),
    ({"name": "bd-lite", "extras": ["azure", "s3"], "specifier": ">=0.7"}, "bd-lite[azure,s3]>=0.7"),
    ({"name": "bd-lite", "git": "https://example.test/bd-lite?rev=main"},
     "bd-lite @ git+https://example.test/bd-lite?rev=main"),
    ({"name": "bd-lite", "url": "https://example.test/bd_lite.whl"}, "bd-lite @ https://example.test/bd_lite.whl"),
])
def test_requirement_text_keeps_extras_and_source(requirement, text):
    assert upgrade.requirement_text(requirement) == text


def test_requirement_text_turns_a_path_into_a_file_url(tmp_path):
    assert upgrade.requirement_text({"name": "bd-lite", "directory": str(tmp_path)}) == \
        f"bd-lite @ {tmp_path.as_uri()}"


def test_editable_install_requires_ref(install, capsys):
    assert perform(install, None) == 2
    assert capsys.readouterr().err == (
        "bd-lite upgrade: a release tag or branch is required on an editable install, "
        "for example bd-lite upgrade v1.2.3 or bd-lite upgrade develop\n")
    assert commands(install) == [["uv", "tool", "dir"]]
    install.backup.assert_not_called()
    install.health.assert_not_called()


@pytest.mark.parametrize("ref", ["v9.9.9", "unknown-branch"])
def test_missing_ref_stops_before_backup_and_stop(install, capsys, ref):
    assert perform(install, ref) == 1
    assert capsys.readouterr().err == f"bd-lite upgrade: no tag or branch {ref!r} on origin\n"
    assert git(install, "rev-parse", "--verify", "--quiet", f"refs/tags/{ref}^{{commit}}") in commands(install)
    assert git(install, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{ref}^{{commit}}") in commands(install)
    assert stop(install) not in commands(install)
    assert not reinstalls(install)
    assert not any(args[3:5] == ["checkout", "--quiet"] for args in commands(install))
    install.backup.assert_not_called()


@pytest.mark.parametrize("dirty", [" M tracked.py\n", "?? AGENTS.md\n?? other\n", "?? nested/AGENTS.md\n"])
def test_dirty_checkout_stops_with_lines(install, capsys, dirty):
    install.runner.dirty = dirty
    assert perform(install) == 1
    assert dirty in capsys.readouterr().err
    assert stop(install) not in commands(install)


def test_only_agents_file_is_allowed(install):
    install.runner.dirty = "?? AGENTS.md\n"
    assert perform(install) == 0
    assert stop(install) in commands(install)


@pytest.mark.parametrize("ref", ["v0.1.23", "develop"])
def test_same_commit_does_not_backup(install, capsys, ref):
    known_ref = "refs/tags/v0.1.23" if ref == "v0.1.23" else "refs/remotes/origin/develop"
    install.runner.refs[known_ref] = "old-commit"
    assert perform(install, ref) == 0
    assert f"bd-lite is already at {ref} (0.1.22), nothing to do" in capsys.readouterr().out
    assert stop(install) not in commands(install)
    install.backup.assert_not_called()


def test_same_release_version_with_a_new_commit_upgrades(install):
    install.old["version"] = "0.1.23"
    assert perform(install) == 0
    assert git(install, "checkout", "--quiet", "new-commit") in commands(install)
    install.backup.assert_called_once_with()


def test_initial_health_failure_stops(install, capsys):
    install.health.side_effect = None
    install.health.return_value = None
    assert perform(install) == 1
    assert "health" in capsys.readouterr().err
    assert stop(install) not in commands(install)
    install.backup.assert_not_called()


def test_failed_backup_stops_before_stop(install, capsys):
    install.backup.side_effect = RuntimeError("backup disk full")
    assert perform(install) == 1
    assert "backup disk full" in capsys.readouterr().err
    assert stop(install) not in commands(install)


def test_failed_health_rolls_back_with_extras_and_restore(install, capsys):
    install.health.side_effect = lambda: dict(install.old) if install.runner.commit == "old-commit" else None
    assert perform(install) == 1
    assert git(install, "checkout", "--quiet", "old-commit") in commands(install)
    expected = ["uv", "tool", "install", "--force", "--editable", f"{install.checkout}[azure]"]
    assert reinstalls(install) == [expected, expected]
    assert [install.entries["bd-lite-server"], "restore-backup", str(install.backup.return_value), "--yes"] in commands(install)
    assert commands(install).count(stop(install)) == 2
    assert install.sleep.call_count == 20
    assert "rollback" in capsys.readouterr().err.lower()


def test_schema_change_restores_backup_on_rollback(install, capsys):
    install.new["schema"] = 5
    install.runner.failures[(install.entries["bd"], "version")] = (7, "version command broke")
    assert perform(install) == 1
    calls = commands(install)
    restore = [install.entries["bd-lite-server"], "restore-backup", str(install.backup.return_value), "--yes"]
    assert restore in calls
    assert calls.index(restore) > calls.index(git(install, "checkout", "--quiet", "old-commit"))
    assert calls.index(restore) < len(calls) - 1
    err = capsys.readouterr().err
    assert "exit code 7" in err and "version command broke" in err
    assert "0.1.22" in err


def test_happy_path_keeps_extras_and_reports(install, capsys):
    install.new["schema"] = 5
    assert perform(install) == 0
    assert git(install, "checkout", "--quiet", "new-commit") in commands(install)
    assert git(install, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/v0.1.23^{commit}") not in commands(install)
    assert reinstalls(install) == [["uv", "tool", "install", "--force", "--editable", f"{install.checkout}[azure]"]]
    assert ([install.entries["bd-lite"], "setup", "--yes"], install.home) in install.runner.calls
    python = install.tool_dir / "bd-lite" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    assert [str(python), "-c", "import azure.storage.blob"] in commands(install)
    report = capsys.readouterr().out
    for text in ("0.1.22", "0.1.23", "4", "5", str(install.backup.return_value),
                 "warning: keep this warning", "warning: another warning"):
        assert text in report
    assert "setup complete" not in report
    install.backup.assert_called_once_with()


def test_branch_upgrade_installs_commit_and_checks_reported_version(install, capsys):
    assert perform(install, "develop") == 0
    calls = commands(install)
    assert git(install, "fetch", "--tags", "origin") in calls
    assert git(install, "fetch", "origin", "+refs/heads/develop:refs/remotes/origin/develop") in calls
    assert git(install, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/develop^{commit}") in calls
    assert git(install, "checkout", "--quiet", "new-commit") in calls
    assert git(install, "checkout", "--quiet", "develop") not in calls
    python = upgrade._tool_python(install.tool_dir)
    version_command = [python, "-c", "from bd_lite import VERSION; print(VERSION)"]
    assert calls.index(version_command) == calls.index(reinstalls(install)[0]) + 1
    assert install.runner.reported == "0.1.23+gabc1234"
    assert install.health.call_count == 2
    install.sleep.assert_not_called()
    install.backup.assert_called_once_with()
    assert "Upgraded bd-lite 0.1.22 to 0.1.23+gabc1234" in capsys.readouterr().out


def test_tag_upgrade_does_not_fetch_a_branch(install):
    assert perform(install, "v0.1.23") == 0
    assert not [c for c in commands(install) if "fetch" in c and c[-1].startswith("+refs/heads/")]


def test_branch_upgrade_failed_health_rolls_back(install, capsys):
    install.health.side_effect = lambda: dict(install.old) if install.runner.commit == "old-commit" else None
    assert perform(install, "develop") == 1
    assert git(install, "checkout", "--quiet", "new-commit") in commands(install)
    assert git(install, "checkout", "--quiet", "old-commit") in commands(install)
    assert len(reinstalls(install)) == 2
    assert reinstalls(install)[0] == reinstalls(install)[1]
    assert reinstalls(install)[0][-1] == f"{install.checkout}[azure]"
    assert [install.entries["bd-lite-server"], "restore-backup", str(install.backup.return_value), "--yes"] in commands(install)
    assert "Rollback succeeded, bd-lite is back at 0.1.22" in capsys.readouterr().err


def test_extras_import_failure_rolls_back_without_restore_for_same_schema(install, capsys):
    python = install.tool_dir / "bd-lite" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    install.runner.failures[(str(python), "-c", "import azure.storage.blob")] = (1, "No module named azure")
    assert perform(install) == 1
    assert git(install, "checkout", "--quiet", "old-commit") in commands(install)
    assert len(reinstalls(install)) == 2
    assert not any("restore-backup" in args for args in commands(install))
    assert "No module named azure" in capsys.readouterr().err


@pytest.mark.parametrize("extras, suffix, imports", [(None, "", []), (("s3", "future"), "[s3,future]", ["import boto3"])])
def test_missing_and_unknown_extras(install, extras, suffix, imports):
    install.write_receipt(extras=extras)
    assert perform(install) == 0
    assert reinstalls(install)[0][-1] == str(install.checkout) + suffix
    assert [args[2] for args in commands(install) if args[1:2] == ["-c"]] == [
        "from bd_lite import VERSION; print(VERSION)", *imports]


def test_health_retries_until_new_version(install):
    install.health.side_effect = [dict(install.old), None, dict(install.old), dict(install.new)]
    assert perform(install) == 0
    assert install.sleep.call_count == 2


def test_changed_board_rolls_back(install, capsys):
    install.new["board"] = "other"
    assert perform(install) == 1
    assert git(install, "checkout", "--quiet", "old-commit") in commands(install)
    assert "board" in capsys.readouterr().err


@pytest.mark.parametrize("step", ["stop", "checkout", "install", "setup"])
def test_command_failures_after_stop_roll_back(install, capsys, step):
    failures = {
        "stop": stop(install),
        "checkout": git(install, "checkout", "--quiet", "new-commit"),
        "install": ["uv", "tool", "install", "--force", "--editable", f"{install.checkout}[azure]"],
        "setup": [install.entries["bd-lite"], "setup", "--yes"],
    }
    install.runner.failures[tuple(failures[step])] = (9, f"failed {step}")
    assert perform(install) == 1
    assert commands(install).count(stop(install)) == 2
    err = capsys.readouterr().err
    assert "exit code 9" in err and f"failed {step}" in err
    if step in ("stop", "install", "setup"):
        assert "bd-lite status" in err


def test_failed_rollback_health_warns_tracker_may_be_down(install, capsys):
    install.health.side_effect = [dict(install.old)] + [None] * 42
    assert perform(install) == 1
    err = capsys.readouterr().err
    assert "tracker may be down" in err and "bd-lite status" in err


@pytest.mark.parametrize("ref", ["v0.1.23", "develop", None])
def test_cli_dispatches_before_config_load(ref):
    with mock.patch.object(upgrade, "run", return_value=17) as run, \
            mock.patch.object(settings, "load_config", side_effect=AssertionError("config loaded too early")):
        assert cli.main(["upgrade", ref] if ref is not None else ["upgrade"]) == 17
    assert run.call_args.args[0].ref == ref


def test_upgrade_help(capsys):
    with pytest.raises(SystemExit) as error:
        cli.build_parser().parse_args(["upgrade", "--help"])
    assert error.value.code == 0
    text = " ".join(capsys.readouterr().out.lower().split())
    for phase in ("check", "backup", "install", "rollback", "bd-lite stop",
                  "uv tool upgrade bd-lite", "bd-lite setup --yes", "v1.2.3", "branch on origin", "develop", "[ref]"):
        assert phase in text


def test_real_runner_uses_process_flags():
    with mock.patch.object(subprocess, "run") as run:
        upgrade._run(["uv", "tool", "dir"], cwd=Path("home"))
    run.assert_called_once_with(["uv", "tool", "dir"], cwd=Path("home"),
                                creationflags=proc.NO_WINDOW, capture_output=True, text=True)


def test_real_health_uses_local_port_and_config_token():
    with mock.patch.object(settings, "load_config", return_value=settings.Config(token="secret")), \
            mock.patch.object(settings, "server_port", return_value=8899), mock.patch.object(upgrade, "Api") as api:
        api.return_value.get.return_value = {"version": "0.1.22"}
        assert upgrade._health() == {"version": "0.1.22"}
        api.assert_called_once_with("http://127.0.0.1:8899", "secret")
        api.return_value.get.assert_called_once_with("/api/health")
        api.return_value.get.side_effect = Unreachable("local")
        assert upgrade._health() is None


def test_run_uses_snapshot_and_injected_dependencies(install):
    with mock.patch.object(upgrade, "upgrade", return_value=0) as work, \
            mock.patch.object(Path, "home", return_value=install.home), \
            mock.patch.object(upgrade, "snapshot_from_server", return_value=install.backup.return_value) as snapshot:
        assert upgrade.run(argparse.Namespace(ref="v0.1.23")) == 0
        args, kwargs = work.call_args
        assert args == ("v0.1.23",)
        assert kwargs["home"] == install.home
        assert kwargs["backup"]() == install.backup.return_value
        snapshot.assert_called_once_with(upgrade.date.today().isoformat())


@pytest.mark.parametrize(("stderr", "stdout", "reason"), [
    (" denied \n", "ignored", "denied"),
    ("", " stdout reason \n", "stdout reason"),
    (None, None, "git exited with code 7"),
])
def test_checked_preserves_command_failure_reason(stderr, stdout, reason):
    runner = mock.Mock(return_value=subprocess.CompletedProcess([], 7, stdout, stderr))
    with pytest.raises(RuntimeError) as caught:
        upgrade._checked(runner, ["git", "fetch"])
    assert str(caught.value) == f"git fetch failed with exit code 7\n{reason}"


def test_restart_uses_startup_instead_of_current_board(install):
    install.old.update(board=False, board_startup=True)
    install.new.update(board=True, board_startup=True)
    assert perform(install) == 0


def test_rollback_uses_startup_instead_of_current_board(install, capsys):
    install.old.update(board=False, board_startup=True)
    restored = {**install.old, "board": True}
    install.health.side_effect = [dict(install.old)] + [None] * 22 + [restored]
    assert perform(install) == 1
    assert "Rollback succeeded" in capsys.readouterr().err


def test_upgrade_really_runs_setup_yes_and_preserves_choices(install, tmp_path, monkeypatch):
    import os

    from bd_lite import services
    from bd_lite.admin import agent_hooks, bd_path, setup, setup_config, setup_path, setup_server
    from bd_lite.client.api import Api

    config_home = tmp_path / "config"
    monkeypatch.setenv("BD_LITE_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("BD_LITE_HOME", str(tmp_path / "server"))
    monkeypatch.setenv("CODEX_HOME", str(install.home / ".codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(install.home / ".claude"))
    monkeypatch.setenv("COPILOT_HOME", str(install.home / ".copilot"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(Path, "home", lambda: install.home)
    monkeypatch.setattr(setup_path, "login_shell", lambda: "/bin/bash")
    monkeypatch.setattr(setup_config, "_port_free", lambda port: True)
    monkeypatch.setattr(services, "own_server_answers", mock.Mock(side_effect=AssertionError("early settings")))
    monkeypatch.setattr(bd_path, "is_bd_lite", lambda bd: True)
    monkeypatch.setattr(services, "port_taken", lambda: False)
    monkeypatch.setattr(services, "server_answers", lambda: True)
    real_bd = tmp_path / "native-bd"
    real_bd.touch()
    setup_config.init_config(str(real_bd), roots=str(install.home), token="saved-token")
    codex = agent_hooks.tools()[0]
    agent_hooks.install(codex)
    agent_hooks.remove(codex)
    assert codex.folder.is_dir()
    hosts, frames = "saved.tail.ts.net", "https://frame.example"
    monkeypatch.setenv("BD_LITE_ALLOWED_HOSTS", hosts)
    monkeypatch.setenv("BD_LITE_FRAME_ANCESTORS", frames)
    setup_server.write_server_env()
    monkeypatch.delenv("BD_LITE_ALLOWED_HOSTS")
    monkeypatch.delenv("BD_LITE_FRAME_ANCESTORS")
    monkeypatch.delenv("BD_LITE_TOKEN", raising=False)
    before = (config_home / "config.json").read_bytes()
    before_env = setup_server.server_env_path().read_bytes()
    source = tmp_path / "scripts"
    source.mkdir()
    for name in setup_path.COMMANDS:
        (source / name).write_bytes(b"launcher")
    monkeypatch.setattr(setup_path, "scripts_dir", lambda: source)
    install.old.update(board=False, board_startup=False)
    install.new.update(board=False, board_startup=False)
    started = False
    posts = []

    def service_runner(command, **kwargs):
        nonlocal started
        assert command[0] not in ("tailscale", "sudo")
        if command[:4] == ["systemctl", "--user", "enable", "--now"]:
            started = True
        return subprocess.CompletedProcess(command, 0, "", "")

    def get(path):
        assert path == "/api/settings" and started
        return {"board": False, "board_startup": False}

    monkeypatch.setattr(Api, "get", lambda self, path: get(path))
    monkeypatch.setattr(Api, "post", lambda self, path, body: posts.append((path, body)))
    setup_calls = []

    def run(command, cwd=None):
        nonlocal started
        assert command[0] not in ("tailscale", "sudo")
        if command == stop(install):
            started = False
        if command == [install.entries["bd-lite"], "setup", "--yes"]:
            setup_calls.append(command)
            code = setup.run(argparse.Namespace(yes=True, server_url=None, roots=None, real_bd=None, details=False),
                             platform="linux", runner=service_runner, cwd=install.home, terminal=lambda: False)
            return subprocess.CompletedProcess(command, code, "", "")
        return install.runner(command, cwd=cwd)

    assert upgrade.upgrade("v0.1.23", run=run, health=install.health, backup=install.backup,
                           sleep=install.sleep, home=install.home) == 0
    assert len(setup_calls) == 1
    assert (config_home / "config.json").read_bytes() == before
    assert setup_server.server_env_path().read_bytes() == before_env
    assert settings.read_mode() == "beads"
    assert not agent_hooks.has_entry(codex)
    assert posts == []
    assert "BD_LITE_ALLOWED_HOSTS" not in os.environ


def test_branch_refspec_reaches_a_single_branch_clone(tmp_path):
    def sh(*args, cwd):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd,
                              capture_output=True, text=True)
    origin, clone = tmp_path / "origin", tmp_path / "clone"
    sh("init", "-q", "-b", "main", str(origin), cwd=tmp_path)
    sh("commit", "-q", "--allow-empty", "-m", "one", cwd=origin)
    sh("branch", "develop", cwd=origin)
    sh("clone", "-q", "--single-branch", "--branch", "main", str(origin), str(clone), cwd=tmp_path)
    lookup = ["rev-parse", "--verify", "--quiet", "refs/remotes/origin/develop^{commit}"]
    assert sh(*lookup, cwd=clone).returncode == 1
    assert sh("fetch", "origin", "+refs/heads/develop:refs/remotes/origin/develop", cwd=clone).returncode == 0
    assert sh(*lookup, cwd=clone).returncode == 0
    assert sh("fetch", "origin", "+refs/heads/nope:refs/remotes/origin/nope", cwd=clone).returncode != 0
