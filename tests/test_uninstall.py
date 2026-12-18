"""`bd-lite uninstall` on temp homes: fake service remover, fake registry, fake modes answer, no network."""

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase, WindowsLocks, agent_homes
from test_services import RunningWindowsServices
from test_setup_path import FakeRegistry

from bd_lite import proc, services
from bd_lite.admin import cli, locked_commands, setup_agents, setup_path, uninstall
from bd_lite.client import console, modes, settings
from bd_lite.client.api import Unreachable


class UninstallCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.venv = self.tmp / "venv" / "bin"
        self.venv.mkdir(parents=True)
        for name in setup_path.COMMANDS:
            (self.venv / name).write_bytes(b"launcher")
        self.out, self.err, self.removed = [], [], []
        self.modes = {"default": "tracker", "repos": {}}
        self.real_remove = services.remove
        patches = [
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(services, "remove", side_effect=self.fake_remove),
            mock.patch.object(modes, "fetch", side_effect=lambda api: self.modes),
            mock.patch.dict(os.environ, {"PATH": str(self.tmp / "nothing"), **agent_homes(self.home)}),
            mock.patch.object(console, "out", side_effect=self.out.append),
            mock.patch.object(console, "err", side_effect=self.err.append),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        popen = mock.patch.object(locked_commands.subprocess, "Popen")
        self.popen = popen.start()
        self.addCleanup(popen.stop)
        self.runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        self.save_config({"server_url": "http://127.0.0.1:8791"})

    def save_config(self, data):
        settings.config_home().mkdir(parents=True, exist_ok=True)
        (settings.config_home() / "config.json").write_text(json.dumps(data), encoding="utf-8")

    def fake_remove(self, platform, runner):
        self.removed.append(platform)
        return ["Services removed."]

    def install_linux(self):
        setup_path.link_commands("linux", self.venv)
        setup_path.add_to_profiles("linux")

    def run_uninstall(self, force=False, platform="linux", registry=None):
        return uninstall.run(argparse.Namespace(force=force), platform=platform, registry=registry, runner=self.runner)

    def printed(self):
        return "".join(self.out)


class UninstallTest(UninstallCase):
    def test_windows_ends_server_and_backup_before_tool_uninstall(self):
        self.runner = RunningWindowsServices()
        with mock.patch.object(services, "remove", self.real_remove), \
                mock.patch.object(services, "_answered_home", return_value=str(services.paths.server_home())), \
                mock.patch.object(services, "port_taken", side_effect=lambda: self.runner.server_running):
            self.assertEqual(0, self.run_uninstall(platform="win32", registry=FakeRegistry()), self.err)
        self.assertFalse(self.runner.server_running)
        self.assertFalse(self.runner.backup_running)
        self.assertTrue(self.printed().rstrip().endswith("uv tool uninstall bd-lite"))

    def test_service_error_is_reported_with_exit_1(self):
        services.remove.side_effect = services.ServiceError("ERROR: Access is denied.")
        self.assertEqual(1, self.run_uninstall())
        self.assertIn("ERROR: Access is denied.", "".join(self.err))

    def test_linux_removes_services_profile_line_and_links_and_keeps_data(self):
        self.install_linux()
        data = settings.config_home() / "mode"
        data.write_text("beads", encoding="utf-8")
        self.assertEqual(0, self.run_uninstall(), self.err)
        self.assertEqual(["linux"], self.removed)
        self.assertNotIn(".bd-lite", (self.home / ".profile").read_text(encoding="utf-8"))
        self.assertFalse(settings.bin_dir().exists())
        self.assertTrue(data.exists())
        self.assertTrue((settings.config_home() / "config.json").exists())
        self.assertIn("sudo tailscale serve --https=2443 off", self.printed())
        self.assertTrue(self.printed().rstrip().endswith("uv tool uninstall bd-lite"))

    def test_windows_takes_our_folder_off_the_user_path(self):
        registry = FakeRegistry(user=f"{settings.bin_dir()};C:\\tools")
        self.assertEqual(0, self.run_uninstall(platform="win32", registry=registry), self.err)
        self.assertEqual("C:\\tools", registry.user)
        self.assertEqual(["win32"], self.removed)
        self.assertIn("tailscale serve --https=2443 off", self.printed())
        self.assertNotIn("sudo", self.printed())

    def test_macos_cleans_zprofile(self):
        setup_path.add_to_profiles("darwin")
        self.assertEqual(0, self.run_uninstall(platform="darwin"), self.err)
        self.assertNotIn(".bd-lite", (self.home / ".zprofile").read_text(encoding="utf-8"))
        self.assertEqual(["darwin"], self.removed)

    def test_a_remote_server_keeps_its_services_alone(self):
        self.save_config({"server_url": "https://mini.tailnet.ts.net:2443"})
        self.install_linux()
        self.assertEqual(0, self.run_uninstall(), self.err)
        self.assertEqual([], self.removed)
        self.assertNotIn("tailscale", self.printed())
        self.assertFalse(settings.bin_dir().exists())

    def test_loopback_tunnel_keeps_services_and_marks_setup_unfinished(self):
        self.save_config({"server_url": "http://127.0.0.1:9000", "server_elsewhere": True, "token": "saved"})
        self.assertEqual(self.run_uninstall(force=True), 0)
        self.assertEqual(self.removed, [])
        data = json.loads((settings.config_home() / "config.json").read_text())
        self.assertTrue(data["setup_unfinished"])
        self.assertEqual(data["token"], "saved")
        self.assertNotIn("tailscale", self.printed())

    def test_no_config_stays_absent_after_uninstall(self):
        path = settings.config_home() / "config.json"
        path.unlink()
        self.assertEqual(self.run_uninstall(force=True), 0)
        self.assertFalse(path.exists())

    def test_rerun_after_uninstall_is_safe(self):
        self.install_linux()
        self.assertEqual(0, self.run_uninstall())
        self.assertEqual(0, self.run_uninstall(), self.err)

    def test_unknown_platform_is_refused(self):
        self.assertEqual(1, self.run_uninstall(platform="sunos5"))
        self.assertEqual([], self.removed)


class WindowsLocksTest(UninstallCase):
    def setUp(self):
        super().setUp()
        for name in setup_path.command_names("win32"):
            (self.venv / name).write_bytes(b"launcher")
        setup_path.link_commands("win32", self.venv)
        self.registry = FakeRegistry(user=f"{settings.bin_dir()};C:\\tools")
        self.locks = WindowsLocks()
        self.locks.patch(self)
        hooks = mock.patch.object(setup_agents, "remove_all", return_value=[])
        self.hooks = hooks.start()
        self.addCleanup(hooks.stop)

    def assert_cleanup(self):
        self.assertEqual(self.removed, ["win32"])
        self.assertEqual(self.registry.user, "C:\\tools")
        self.hooks.assert_called_once()
        data = json.loads((settings.config_home() / "config.json").read_text())
        self.assertTrue(data["setup_unfinished"])
        self.assertTrue(self.printed().rstrip().endswith("Last step: uv tool uninstall bd-lite"))

    def run_windows(self):
        return self.run_uninstall(platform="win32", registry=self.registry)

    def test_own_locked_command_finishes_every_step_and_schedules_its_move(self):
        own = settings.bin_dir() / "bd-lite.exe"
        self.locks.lock(own)

        def start_after_cleanup(*args, **kwargs):
            self.hooks.assert_called_once()
            self.assertTrue(json.loads((settings.config_home() / "config.json").read_text())["setup_unfinished"])
            return mock.DEFAULT

        self.popen.side_effect = start_after_cleanup
        with mock.patch.object(sys, "orig_argv", ["python", str(own)]):
            self.assertEqual(self.run_windows(), 0)
        self.assert_cleanup()
        self.assertFalse(settings.bin_dir().exists())
        moved = locked_commands.moved_files()
        self.assertEqual(len(moved), 1)
        self.assertEqual(self.popen.call_args.kwargs["env"][locked_commands.FILES_ENV], str(moved[0]))
        kwargs = self.popen.call_args.kwargs
        self.assertEqual(kwargs["creationflags"], proc.NO_WINDOW)
        self.assertEqual(kwargs["cwd"], tempfile.gettempdir())
        self.assertTrue(kwargs["close_fds"])
        for stream in ("stdin", "stdout", "stderr"):
            self.assertEqual(kwargs[stream], subprocess.DEVNULL)
        self.assertNotIn("Still in use:", self.printed())
        self.assertIn(f"removed the commands from {settings.bin_dir()}", self.printed())

    def test_own_command_without_delete_sharing_is_deleted_late(self):
        own = settings.bin_dir() / "bd-lite.exe"
        self.locks.lock(own, delete_sharing=False)
        with mock.patch.object(sys, "orig_argv", ["python", str(own)]):
            self.assertEqual(self.run_windows(), 0)
        self.assert_cleanup()
        self.assertTrue(own.exists())
        self.assertEqual(locked_commands.moved_files(), [])
        self.assertNotIn("Still in use:", self.printed())
        self.assertIn(f"removed the commands from {settings.bin_dir()}", self.printed())
        kwargs = self.popen.call_args.kwargs
        self.assertEqual(kwargs["env"][locked_commands.FILES_ENV], str(own))
        self.assertEqual(kwargs["env"][locked_commands.FOLDER_ENV], str(settings.bin_dir()))
        self.assertEqual(kwargs["creationflags"], proc.NO_WINDOW)

    def test_own_command_and_another_program_without_delete_sharing(self):
        own = settings.bin_dir() / "bd-lite.exe"
        other = settings.bin_dir() / "bd.exe"
        for path in (own, other):
            self.locks.lock(path, delete_sharing=False)
        with mock.patch.object(sys, "orig_argv", ["python", str(own)]):
            self.assertEqual(self.run_windows(), 1)
        self.assert_cleanup()
        self.assertIn(f"Still in use: {other}.", self.printed())
        self.assertNotIn(f"Still in use: {own}.", self.printed())
        self.assertEqual(self.popen.call_args.kwargs["env"][locked_commands.FILES_ENV], str(own))

    def test_late_delete_failure_reports_own_bin_file_once(self):
        own = settings.bin_dir() / "bd-lite.exe"
        self.locks.lock(own, delete_sharing=False)
        self.popen.side_effect = OSError("cannot start")
        with mock.patch.object(sys, "orig_argv", ["python", str(own)]):
            self.assertEqual(self.run_windows(), 1)
        self.assert_cleanup()
        self.assertEqual(self.printed().count(f"Still in use: {own}."), 1)

    def test_another_program_holding_command_reports_move_and_finishes(self):
        self.locks.lock(settings.bin_dir() / "bd.exe")
        self.assertEqual(self.run_windows(), 1)
        self.assert_cleanup()
        moved, = locked_commands.moved_files()
        self.assertFalse(settings.bin_dir().exists())
        self.assertIn(f"Still in use: {moved}. Close the program that uses it, then delete it.", self.printed())
        self.assertLess(self.printed().index("Still in use:"), self.printed().index("Last step:"))

    def test_lock_without_delete_sharing_reports_original_and_finishes(self):
        path = settings.bin_dir() / "bd.exe"
        self.locks.lock(path, delete_sharing=False)
        self.assertEqual(self.run_windows(), 1)
        self.assert_cleanup()
        self.assertTrue(path.exists())
        self.assertIn(f"Still in use: {path}.", self.printed())
        self.assertNotIn("removed the commands from", self.printed())
        self.popen.assert_not_called()

    def test_second_uninstall_removes_leftovers_after_services_and_path_are_gone(self):
        (settings.bin_dir() / "bd.exe").unlink()
        moved = settings.config_home() / f'bd.exe.{"a" * 32}.old'
        moved.write_bytes(b"old")
        self.registry.user = "C:\\tools"
        self.assertEqual(self.run_windows(), 0)
        self.assert_cleanup()
        self.assertFalse(settings.bin_dir().exists())
        self.assertFalse(moved.exists())
        self.popen.assert_not_called()

    def test_late_delete_failure_reports_own_move_once(self):
        own = settings.bin_dir() / "bd-lite.exe"
        self.locks.lock(own)
        self.popen.side_effect = OSError("cannot start")
        with mock.patch.object(sys, "orig_argv", ["python", str(own)]):
            self.assertEqual(self.run_windows(), 1)
        self.assert_cleanup()
        moved, = locked_commands.moved_files()
        self.assertEqual(self.printed().count(f"Still in use: {moved}."), 1)

    def test_setup_after_partial_uninstall_keeps_locked_moves_outside_bin(self):
        (settings.bin_dir() / "bd.exe").unlink()
        moved = settings.config_home() / f'bd.exe.{"a" * 32}.old'
        moved.write_bytes(b"old")
        self.locks.lock(moved)
        self.assertEqual(setup_path.link_commands("win32", self.venv), ["bd.exe"])
        locked_commands.start_late_delete()
        paths = self.popen.call_args.kwargs["env"][locked_commands.FILES_ENV].split("|")
        self.assertEqual(paths, [str(moved)])
        self.assertTrue(all(settings.bin_dir() not in Path(path).parents for path in paths))


class RefusalTest(UninstallCase):
    def test_tracker_repo_refuses_and_offers_an_export_without_beads(self):
        self.install_linux()
        self.modes = {"default": "beads", "repos": {"app": "tracker", "old": "beads"}}
        self.assertEqual(1, self.run_uninstall())
        message = "".join(self.err)
        self.assertIn("app", message)
        self.assertNotIn("old", message)
        self.assertIn("bd export --all -o issues.jsonl", message)
        self.assertEqual([], self.removed)
        self.assertTrue(settings.bin_dir().exists())

    def test_tracker_repo_with_a_beads_bd_offers_the_switch(self):
        real = self.tmp / "beads" / "bd"
        real.parent.mkdir()
        real.write_text("", encoding="utf-8")
        self.save_config({"server_url": "http://127.0.0.1:8791", "real_bd": str(real)})
        self.modes = {"default": "tracker", "repos": {"app": "tracker"}}
        with mock.patch.object(uninstall.setup_find, "find_beads_bd", return_value=str(real)):
            self.assertEqual(1, self.run_uninstall())
        self.assertIn("bd-lite switch beads --all", "".join(self.err))

    def test_unreachable_server_refuses(self):
        with mock.patch.object(modes, "fetch", side_effect=Unreachable("refused")):
            self.assertEqual(1, self.run_uninstall())
        self.assertIn("--force", "".join(self.err))
        self.assertEqual([], self.removed)

    def test_force_skips_the_check(self):
        self.modes = {"default": "tracker", "repos": {"app": "tracker"}}
        with mock.patch.object(modes, "fetch", side_effect=AssertionError("not asked")):
            self.assertEqual(0, self.run_uninstall(force=True), self.err)
        self.assertEqual(["linux"], self.removed)

    def test_beads_only_repos_pass(self):
        self.modes = {"default": "tracker", "repos": {"old": "beads"}}
        self.assertEqual(0, self.run_uninstall(), self.err)


class CliTest(UninstallCase):
    def test_cli_runs_uninstall_with_force(self):
        with mock.patch.object(uninstall, "run", return_value=0) as run:
            self.assertEqual(0, cli.main(["uninstall", "--force"]))
        self.assertTrue(run.call_args.args[0].force)

    def test_cli_short_force_reaches_real_parser(self):
        with mock.patch.object(uninstall, "run", return_value=0) as run:
            self.assertEqual(cli.main(["uninstall", "-f"]), 0)
        self.assertTrue(run.call_args.args[0].force)

    def test_uninstall_help_lists_both_force_flags(self):
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit) as caught:
            cli.main(["uninstall", "--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("-f, --force", out.getvalue())
