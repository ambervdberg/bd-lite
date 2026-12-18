"""Setup uses temp homes, fake keys, fake services and fake HTTP calls."""

import argparse
import importlib.util
import json
import os
import subprocess
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from helpers import DbCase, TempHomeCase, agent_homes
from test_setup_path import FakeRegistry

from bd_lite import agents_md, services
from bd_lite.admin import agent_hooks, bd_path, claude_plugin, cli, key_input, setup, setup_config, setup_path, setup_server
from bd_lite.client import commands, console, settings
from bd_lite.client.argv import Call
from bd_lite.server import writes
from bd_lite.server.errors import BdError
from bd_lite.client.api import Api, ApiError, Unreachable
from bd_lite.server import paths


def args(**given):
    return argparse.Namespace(**{"yes": False, "server_url": None, "real_bd": None, "roots": None,
                                 "details": False, **given})


class SetupCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        (self.home / "repos" / "app" / ".git").mkdir(parents=True)
        self.venv = self.tmp / "venv"
        self.venv.mkdir()
        for name in setup_path.COMMANDS:
            (self.venv / name).write_bytes(b"launcher")
            (self.venv / (name + ".exe")).write_bytes(b"launcher")
        self.out, self.err, self.posts, self.gets, self.commands = [], [], [], [], []
        self.board = {"board": True, "board_startup": True}
        self.started = False
        self.keys = ["enter"]
        self.answers = [""]
        self.questions = []
        self.install_calls = []
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.dict(os.environ, {"PATH": str(self.tmp / "empty"), "TERM": "dumb", "BD_LITE_TOKEN": "",
                                         "BD_LITE_FRAME_ANCESTORS": "", "BD_LITE_ALLOWED_HOSTS": "",
                                         **agent_homes(self.home)}),
            mock.patch.object(setup_path, "scripts_dir", return_value=self.venv),
            mock.patch.object(setup_path, "login_shell", return_value="/bin/bash"),
            mock.patch.object(services, "install", side_effect=self.install),
            mock.patch.object(setup_config, "_port_free", return_value=True),
            mock.patch.object(services, "own_server_answers", return_value=True),
            mock.patch.object(bd_path, "is_bd_lite", return_value=True),
            mock.patch.object(Api, "get", side_effect=self.get),
            mock.patch.object(Api, "post", side_effect=self.post),
            mock.patch.object(key_input, "key_reader", side_effect=lambda platform: nullcontext(self.key)),
            mock.patch.object(console, "out", side_effect=self.out.append),
            mock.patch.object(console, "err", side_effect=self.err.append),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def runner(self, command, **kwargs):
        self.assertNotIn(command[0], ("tailscale", "sudo"))
        self.commands.append(command)
        if command[0] == "claude":
            path = claude_plugin.claude_home() / "settings.json"
            data = json.loads(path.read_text()) if path.exists() else {}
            plugins = data.setdefault("enabledPlugins", {})
            action = command[2]
            if action in ("install", "enable"):
                plugins[claude_plugin.PLUGIN_ID] = True
            elif action == "disable":
                plugins[command[3]] = False
            elif action == "uninstall":
                plugins.pop(command[3], None)
            path.write_text(json.dumps(data))
        return subprocess.CompletedProcess(command, 0, "Test User\n" if command[0] == "git" else "", "")

    def install(self, platform, runner):
        self.install_calls.append(platform)
        self.started = True
        self.board["board"] = self.board.get("board_startup", self.board["board"])
        return ["Services installed."]

    def post(self, path, body):
        self.posts.append((path, body))
        if path == "/api/admin/board-startup":
            self.board["board_startup"] = body["startup"]
        if path == "/api/admin/board":
            self.board["board"] = body["board"]
        return {}

    def get(self, path):
        self.gets.append((path, self.started))
        return dict(self.board)

    def key(self):
        value = self.keys.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value

    def read(self, question):
        self.questions.append(question)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        console.out(question + answer + "\n")
        return answer

    def run_setup(self, **given):
        terminal = given.pop("terminal", lambda: True)
        platform = given.pop("platform", "linux")
        asker = setup.Asker(given.get("yes", False), read=self.read, read_secret=self.read)
        return setup.run(args(**given), asker=asker, runner=self.runner, terminal=terminal,
                         platform=platform, registry=FakeRegistry(), cwd=self.home)

    def config(self):
        return json.loads((settings.config_home() / "config.json").read_text())

    def save(self, data, mode="tracker"):
        settings.config_home().mkdir(parents=True, exist_ok=True)
        (settings.config_home() / "config.json").write_text(json.dumps(data))
        settings.write_mode(mode)

    def found_tools(self):
        claude_plugin.claude_home().mkdir(parents=True)
        (self.home / ".codex").mkdir()
        patch = mock.patch.object(claude_plugin, "claude_cli", return_value="claude")
        patch.start()
        self.addCleanup(patch.stop)

    def printed(self):
        return "".join(self.out)

    def reset_output(self):
        self.out.clear()
        self.err.clear()
        self.posts.clear()
        self.questions.clear()
        self.gets.clear()
        self.commands.clear()


END_ON = ("Done. bd-lite is running.\n\nBoard: http://127.0.0.1:8790/board\n"
          "Stop the board: bd-lite board stop\n\nStart in a repo: bd init\n")
END_OFF = ("Done. bd-lite is running.\n\nBoard: off\n  Start it:          bd-lite board start\n"
           "  Start and open it: bd-lite board start --open\n\nStart in a repo: bd init\n")
LIST = ("Which AI tools do you want to use with bd-lite?\n> [x] Claude Code\n  [x] Codex\n"
        "Space to switch on or off, Enter to continue\n\n")


class SetupTest(SetupCase):
    def test_first_setup_exact_output_board_yes(self):
        self.found_tools()
        self.assertEqual(self.run_setup(), 0, self.err)
        self.assertEqual(self.printed(), LIST + "Serve the board when your computer starts? [Y/n] \n\n" + END_ON)
        self.assertNotIn("setup_unfinished", self.config())
        self.assertEqual(self.config()["roots"], [str(self.home / "repos")])
        self.assertTrue(agent_hooks.has_entry(agent_hooks.tools()[0]))
        self.assertEqual(self.posts, [("/api/admin/writable", {"writable": True}),
                                     ("/api/admin/settings", {"key": "board_actor", "value": "Test User"}),
                                     ("/api/admin/board-startup", {"startup": True}),
                                     ("/api/admin/board", {"board": True})])

    def test_first_setup_exact_output_board_no(self):
        self.found_tools()
        self.answers = ["n"]
        self.assertEqual(self.run_setup(), 0, self.err)
        self.assertEqual(self.printed(), LIST + "Serve the board when your computer starts? [Y/n] n\n\n" + END_OFF)
        self.assertFalse(self.board["board_startup"])

    def test_first_setup_no_tools(self):
        self.assertEqual(self.run_setup(), 0)
        self.assertEqual(self.printed(), "Serve the board when your computer starts? [Y/n] \n\n" + END_ON)

    def test_yes_starts_with_done_and_first_setup_defaults(self):
        self.found_tools()
        self.assertEqual(self.run_setup(yes=True, terminal=lambda: False), 0)
        self.assertEqual(self.printed(), END_ON)
        self.assertEqual(self.questions, [])
        self.assertTrue(agent_hooks.has_entry(agent_hooks.tools()[0]))

    def test_rerun_keeps_mode_roots_token_and_tool_choices(self):
        self.found_tools()
        self.assertEqual(self.run_setup(yes=True), 0)
        data = {**self.config(), "roots": [str(self.tmp / "saved")], "token": "secret"}
        self.save(data)
        self.board.update(board=False, board_startup=False)
        self.reset_output()
        self.answers = [""]
        self.keys = ["enter"]
        self.assertEqual(self.run_setup(), 0)
        self.assertEqual(self.config(), data)
        self.assertIn("Serve the board when your computer starts? [y/N]", self.printed())
        self.assertFalse(self.board["board"])
        self.assertTrue(self.printed().endswith(END_OFF))

    def test_rerun_board_on_exact_output(self):
        self.assertEqual(self.run_setup(yes=True), 0)
        self.reset_output()
        self.answers = [""]
        self.assertEqual(self.run_setup(), 0)
        self.assertEqual(self.printed(), "Serve the board when your computer starts? [Y/n] \n\n" + END_ON)

    def test_failed_first_setup_retries_all_tools(self):
        self.found_tools()
        with mock.patch.object(services, "install", side_effect=services.ServiceError("service refused")):
            self.assertEqual(self.run_setup(yes=True), 1)
        self.assertTrue(self.config()["setup_unfinished"])
        self.assertFalse(agent_hooks.has_entry(agent_hooks.tools()[0]))
        self.reset_output()
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertTrue(agent_hooks.has_entry(agent_hooks.tools()[0]))
        self.assertNotIn("setup_unfinished", self.config())

    def test_old_config_is_a_rerun_and_does_not_connect_new_tools(self):
        self.found_tools()
        self.save({"server_url": "http://127.0.0.1:8790"})
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertFalse(agent_hooks.has_entry(agent_hooks.tools()[0]))
        self.assertFalse(claude_plugin.installed())
        self.assertNotIn("setup_unfinished", self.config())
        self.assertFalse(any(path.startswith("/api/admin/board") for path, _ in self.posts))

    def test_switch_tools_off_then_yes_preserves_other_hooks_and_plugins(self):
        self.found_tools()
        self.assertEqual(self.run_setup(yes=True), 0)
        codex = agent_hooks.tools()[0]
        data = json.loads(codex.file.read_text())
        other = {"hooks": [{"command": "echo other"}]}
        data["hooks"]["SessionStart"].append(other)
        codex.file.write_text(json.dumps(data))
        path = claude_plugin.claude_home() / "settings.json"
        plugins = json.loads(path.read_text())
        plugins["enabledPlugins"]["other@market"] = True
        path.write_text(json.dumps(plugins))
        self.keys = ["space", "down", "space", "enter"]
        self.answers = [""]
        self.assertEqual(self.run_setup(), 0)
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertFalse(claude_plugin.installed())
        self.assertIn("other@market", claude_plugin.enabled_plugins())
        self.assertEqual(json.loads(codex.file.read_text())["hooks"]["SessionStart"], [other])

    def test_tool_installed_after_first_setup_starts_off(self):
        self.assertEqual(self.run_setup(yes=True), 0)
        (self.home / ".codex").mkdir()
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertFalse(agent_hooks.has_entry(agent_hooks.tools()[0]))
        self.reset_output()
        self.keys = ["space", "enter"]
        self.answers = [""]
        self.assertEqual(self.run_setup(), 0)
        self.assertIn("> [ ] Codex", self.printed())
        self.assertTrue(agent_hooks.has_entry(agent_hooks.tools()[0]))

    def test_broken_config_or_hooks_stop_before_questions_and_changes(self):
        for filename, content in (("config", "[]"), ("hooks", "{broken")):
            with self.subTest(filename=filename):
                if filename == "config":
                    path = settings.config_home() / "config.json"
                else:
                    (settings.config_home() / "config.json").unlink()
                    path = self.home / ".codex/hooks.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
                before = {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()}
                self.assertEqual(self.run_setup(), 1)
                self.assertIn(str(path), "".join(self.err))
                self.assertEqual(before, {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()})
                self.assertEqual(self.questions, [])

    def test_terminal_check_precedes_config_check(self):
        self.save({})
        path = settings.config_home() / "config.json"
        path.write_text("{broken")
        self.assertEqual(self.run_setup(terminal=lambda: False), 1)
        self.assertEqual("".join(self.err), "bd-lite setup asks questions, so it needs a terminal. "
                         "Run bd-lite setup --yes to take the defaults.\n")
        self.assertEqual(path.read_text(), "{broken")
        self.assertEqual(self.install_calls, [])

    def test_default_terminal_check_requires_both_stdin_and_stdout(self):
        from types import SimpleNamespace

        for stdin, stdout in ((False, True), (True, False), (False, False)):
            with self.subTest(stdin=stdin, stdout=stdout), \
                    mock.patch.object(setup.sys, "stdin", SimpleNamespace(isatty=lambda: stdin)), \
                    mock.patch.object(setup.sys, "stdout", SimpleNamespace(isatty=lambda: stdout)):
                self.assertEqual(setup.run(args(), runner=self.runner, cwd=self.home), 1)
        self.assertFalse(settings.config_home().exists())
        self.assertEqual(self.commands, [])

    def test_platform_check_runs_before_terminal_check(self):
        self.assertEqual(self.run_setup(platform="unsupported", terminal=mock.Mock(side_effect=AssertionError)), 1)
        self.assertFalse(settings.config_home().exists())

    def test_writes_check_mode_after_config_moves_beads_to_tracker(self):
        self.save({"server_url": "http://127.0.0.1:8790"}, mode="beads")
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertEqual(settings.read_mode(), "tracker")
        self.assertIn(("/api/admin/writable", {"writable": True}), self.posts)

    def test_question_interrupts_write_nothing(self):
        self.found_tools()
        real = self.tmp / "bd"
        real.touch()
        for where in ("beads", "tools", "board", "token"):
            for error in (KeyboardInterrupt(), EOFError()):
                with self.subTest(where=where, error=type(error).__name__):
                    self.reset_output()
                    self.answers = [error] if where in ("beads", "token") else ["y", error]
                    self.keys = [error] if where == "tools" else ["enter"]
                    before = {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()}
                    given = {"server_url": "http://remote:8790"} if where == "token" else {"real_bd": str(real)}
                    if where == "tools":
                        self.answers = ["y"]
                    self.assertEqual(self.run_setup(**given), 1)
                    self.assertEqual("".join(self.err), "\nStopped. Nothing changed.\n")
                    self.assertEqual(before, {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()})
                    self.assertEqual(self.install_calls, [])

    def test_step_failure_and_interrupt(self):
        for error, message in ((subprocess.SubprocessError("failed service"),
                                "bd-lite setup could not start the server:\nfailed service\n"
                                "Fix that, then run bd-lite setup again.\n"),
                               (KeyboardInterrupt(), "bd-lite setup stopped before it could start the server. "
                                "Run bd-lite setup again.\n")):
            self.err.clear()
            with mock.patch.object(services, "install", side_effect=error):
                self.assertEqual(self.run_setup(yes=True), 1)
            self.assertEqual("".join(self.err), message)
            self.assertEqual(self.posts, [])

    def test_details_prints_paths_and_results_only_after_questions(self):
        self.assertEqual(self.run_setup(details=True), 0)
        text = self.printed()
        self.assertIn(f"Write config.json and the mode file in {settings.config_home()}", text)
        self.assertIn("  Services installed.\n", text)
        self.assertIn("\n\nDone. bd-lite is running.\n", text)
        self.assertLess(text.index("Serve the board"), text.index("Write config"))
        self.assertLess(text.index("Services installed."), text.index("Done."))

    def test_board_default_when_own_server_stopped_is_none(self):
        self.assertEqual(self.run_setup(yes=True), 0)
        self.started = False
        self.reset_output()
        self.answers = [""]
        with mock.patch.object(services, "own_server_answers", return_value=False):
            self.assertEqual(self.run_setup(), 0)
        self.assertIn("[y/n, Enter keeps it as it is]", self.printed())
        self.assertFalse(any(path.startswith("/api/admin/board") for path, _ in self.posts))
        self.assertTrue(all(started for _, started in self.gets))

    def test_yes_rerun_reads_no_settings_before_start_and_keeps_board(self):
        self.save({"server_url": "http://127.0.0.1:8797", "token": "secret"})
        self.board.update(board=False, board_startup=False)
        with mock.patch.object(services, "own_server_answers", side_effect=AssertionError("early health")):
            self.assertEqual(self.run_setup(yes=True, terminal=lambda: False), 0)
        self.assertTrue(all(started for _, started in self.gets))
        self.assertFalse(self.board["board"])

    def test_older_server_board_default_and_login_link(self):
        self.save({"server_url": "http://127.0.0.1:8797", "token": "t k"})
        self.board = {"board": True}
        self.assertEqual(self.run_setup(), 0)
        self.assertIn("[Y/n]", self.printed())
        self.assertIn("Board: http://127.0.0.1:8797/board/login?token=t+k", self.printed())

    def test_final_local_settings_failure_is_a_failed_step(self):
        with mock.patch.object(Api, "get", side_effect=Unreachable("local")):
            self.assertEqual(self.run_setup(yes=True), 1)
        self.assertIn("could not read the board state:", "".join(self.err))
        self.assertNotIn("Done.", self.printed())

    def test_final_settings_interrupt_is_reported(self):
        with mock.patch.object(Api, "get", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_setup(yes=True), 1)
        self.assertEqual("".join(self.err), "bd-lite setup stopped before it could read the board state. "
                         "Run bd-lite setup again.\n")

    def test_board_api_failure_is_a_failed_step(self):
        def fail(path, body):
            if path == "/api/admin/board":
                raise ApiError(403, "board refused", 1, [], None)
            return {}
        with mock.patch.object(Api, "post", side_effect=fail):
            self.assertEqual(self.run_setup(yes=True), 1)
        self.assertIn("could not set the board choice:\nboard refused", "".join(self.err))
        self.assertTrue(self.config()["setup_unfinished"])

    def test_roots_flag_wins(self):
        self.assertEqual(self.run_setup(yes=True, roots=str(self.tmp / "other")), 0)
        self.assertEqual(self.config()["roots"], [str(self.tmp / "other")])

    def test_server_environment_keeps_saved_hosts_and_frames(self):
        with mock.patch.dict(os.environ, {"BD_LITE_ALLOWED_HOSTS": "host.tail.ts.net",
                                         "BD_LITE_FRAME_ANCESTORS": "https://frame.example"}):
            self.assertEqual(self.run_setup(yes=True), 0)
        before = setup_server.server_env_path().read_bytes()
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertEqual(setup_server.server_env_path().read_bytes(), before)
        with mock.patch.dict(os.environ, {"BD_LITE_ALLOWED_HOSTS": "new.example",
                                         "BD_LITE_FRAME_ANCESTORS": "https://other.example"}):
            self.assertEqual(self.run_setup(yes=True), 0)
        text = setup_server.server_env_path().read_text()
        self.assertIn("BD_LITE_ALLOWED_HOSTS=new.example", text)
        self.assertIn("BD_LITE_FRAME_ANCESTORS=https://frame.example", text)

    def test_warnings_follow_end_text(self):
        paths.env_file().parent.mkdir(parents=True)
        paths.env_file().write_text("S3_BUCKET=test\n")
        with mock.patch.object(importlib.util, "find_spec", return_value=None), \
                mock.patch.object(services, "install", return_value=["service detail", "warning: linger"]), \
                mock.patch.object(bd_path, "is_bd_lite", return_value=False):
            self.assertEqual(self.run_setup(yes=True), 0)
        text = self.printed()
        self.assertTrue(text.startswith(END_ON))
        self.assertIn("warning: linger\n", text)
        self.assertIn("warning: backup.env sets the s3 target", text)
        self.assertTrue(text.endswith(bd_path.RESTART_HINT + "\n"))
        self.assertNotIn("service detail", text)

    def test_windows_and_mac_use_platform_links_and_path(self):
        for platform in ("win32", "darwin"):
            self.assertEqual(self.run_setup(yes=True, platform=platform), 0)
        self.assertTrue((settings.bin_dir() / "bd.exe").exists())
        self.assertTrue((self.home / ".zprofile").exists())
        self.assertEqual(self.install_calls, ["win32", "darwin"])

    def test_setup_never_adds_repo_agents_section(self):
        self.home = self.home / "repos/app"
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertFalse((self.home / "AGENTS.md").exists())

    def test_uninstall_then_setup_connects_tools_again(self):
        from bd_lite.admin import uninstall

        self.found_tools()
        self.assertEqual(self.run_setup(yes=True), 0)
        with mock.patch.object(services, "remove", return_value=[]):
            self.assertEqual(uninstall.run(argparse.Namespace(force=True), platform="linux", runner=self.runner,
                                           cwd=self.home), 0)
        self.assertTrue(self.config()["setup_unfinished"])
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertTrue(agent_hooks.has_entry(agent_hooks.tools()[0]))
        self.assertIn(claude_plugin.PLUGIN_ID, claude_plugin.enabled_plugins())

    def test_cli_flags(self):
        with mock.patch.object(setup, "run", return_value=0) as run:
            self.assertEqual(cli.main(["setup", "--yes", "--details", "--roots", "a"]), 0)
        self.assertTrue(run.call_args.args[0].details)
        self.assertEqual(run.call_args.args[0].roots, "a")


class BeadsTest(SetupCase):
    def setUp(self):
        super().setUp()
        self.real = self.tmp / "beads-bd"
        self.real.touch()
        self.found_tools()
        self.plugin_path = claude_plugin.claude_home() / "settings.json"
        self.plugin_path.write_text(json.dumps({"enabledPlugins": {"beads@market": True}}))

    def test_yes_switch_disables_beads_before_config(self):
        self.answers = ["yes", ""]
        original = self.runner

        def run(command, **kwargs):
            if "disable" in command:
                self.assertFalse((settings.config_home() / "config.json").exists())
            return original(command, **kwargs)

        self.runner = run
        self.assertEqual(self.run_setup(real_bd=str(self.real)), 0)
        self.assertEqual(settings.read_mode(), "tracker")
        self.assertTrue(self.printed().startswith("You use beads now. Switch to bd-lite? [y/N] yes\n\n"))
        self.assertNotIn("stays on", self.printed())
        self.assertNotIn("beads@market", claude_plugin.enabled_plugins())

    def test_no_keeps_beads_and_warns_after_end(self):
        self.answers = ["no", ""]
        self.assertEqual(self.run_setup(real_bd=str(self.real)), 0)
        self.assertEqual(settings.read_mode(), "beads")
        self.assertFalse(any("disable" in command for command in self.commands))
        self.assertIn("warning: beads plugin beads@market stays on", self.printed().split("Start in a repo:")[1])
        self.assertFalse(any(path == "/api/admin/writable" for path, _ in self.posts))

    def test_yes_flag_keeps_beads_without_questions(self):
        with mock.patch.object(setup.setup_find, "find_beads_bd", return_value=str(self.real)):
            self.assertEqual(self.run_setup(yes=True), 0)
        self.assertEqual(settings.read_mode(), "beads")
        self.assertTrue(self.printed().startswith("Done."))
        self.assertFalse(any("disable" in command for command in self.commands))
        self.assertEqual(self.questions, [])

    def test_beads_mode_rerun_never_asks_switch(self):
        self.save({"real_bd": str(self.real)}, "beads")
        self.assertEqual(self.run_setup(), 0)
        self.assertEqual(len(self.questions), 1)
        self.assertEqual(settings.read_mode(), "beads")

    def test_failed_disable_warns_and_continues(self):
        self.answers = ["y", ""]
        original = self.runner

        def run(command, **kwargs):
            if "disable" in command:
                return subprocess.CompletedProcess(command, 1, "", "refused")
            return original(command, **kwargs)
        self.runner = run
        self.assertEqual(self.run_setup(real_bd=str(self.real)), 0)
        self.assertIn("warning: beads plugin beads@market stays on", self.printed())
        self.assertEqual(settings.read_mode(), "tracker")

    def test_no_warning_when_claude_is_unwanted(self):
        self.keys = ["space", "enter"]
        self.answers = ["n", ""]
        self.assertEqual(self.run_setup(real_bd=str(self.real)), 0)
        self.assertNotIn("stays on", self.printed())

    def test_scoped_plugins_disable_in_repo(self):
        root = self.home / "repos/app"
        for name in ("settings.json", "settings.local.json"):
            path = root / ".claude" / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps({"enabledPlugins": {"beads@market": True}}))
        self.answers = ["y", ""]
        with mock.patch.object(setup.repo, "find_root", return_value=root):
            self.assertEqual(self.run_setup(real_bd=str(self.real)), 0)
        self.assertEqual([cmd[-1] for cmd in self.commands if "disable" in cmd], ["user", "project", "local"])


class RemoteTest(SetupCase):
    def test_saved_remote_and_loopback_tunnel_keep_token_without_questions(self):
        for url in ("https://remote.example", "http://127.0.0.1:8999"):
            self.save({"server_url": url, "token": "saved", "server_elsewhere": True})
            self.reset_output()
            with mock.patch.dict(os.environ, {"BD_LITE_TOKEN": "different"}):
                self.assertEqual(self.run_setup(), 0)
            self.assertEqual(self.questions, [])
            self.assertEqual(self.config()["token"], "saved")
            self.assertEqual(self.posts, [])
            self.assertEqual(self.install_calls, [])
            self.assertEqual(self.printed(), f"Done. bd-lite uses the server at {url}.\n\n"
                             f"Board: {url}/board/login?token=saved\n\nStart in a repo: bd init\n")

    def test_old_remote_config_is_remote(self):
        self.save({"server_url": "http://remote:8790", "token": "saved"})
        self.assertEqual(self.run_setup(yes=True), 0)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.install_calls, [])

    def test_server_url_asks_token_and_saves_elsewhere_even_for_loopback(self):
        self.answers = ["new-token"]
        self.assertEqual(self.run_setup(server_url="http://localhost:9000"), 0)
        self.assertTrue(self.config()["server_elsewhere"])
        self.assertEqual(self.config()["token"], "new-token")
        self.assertEqual(self.posts, [])
        self.assertEqual(self.install_calls, [])
        self.assertEqual(self.questions, ["Server token [none] "])
        self.assertEqual(self.printed(), "Server token [none] new-token\n\n"
                         "Done. bd-lite uses the server at http://localhost:9000.\n\n"
                         "Board: http://localhost:9000/board/login?token=new-token\n\n"
                         "Start in a repo: bd init\n")

    def test_server_url_yes_uses_environment_else_saved_token(self):
        self.save({"token": "saved"})
        self.assertEqual(self.run_setup(yes=True, server_url="https://remote.example"), 0)
        self.assertEqual(self.config()["token"], "saved")
        with mock.patch.dict(os.environ, {"BD_LITE_TOKEN": "env-token"}):
            self.assertEqual(self.run_setup(yes=True, server_url="http://127.0.0.1:9000"), 0)
        self.assertEqual(self.config()["token"], "env-token")
        self.assertEqual(self.posts, [])

    def test_unreachable_remote_warns_after_end_and_shows_no_board(self):
        with mock.patch.object(Api, "get", side_effect=Unreachable("remote")):
            self.assertEqual(self.run_setup(yes=True, server_url="http://remote:8790"), 0)
        self.assertEqual(self.printed(), "Done. bd-lite uses the server at http://remote:8790.\n\n"
                         "Start in a repo: bd init\nwarning: the server at http://remote:8790 does not answer yet\n")

    def test_remote_board_off_prints_no_board_line(self):
        self.board["board"] = False
        self.assertEqual(self.run_setup(yes=True, server_url="https://remote.example"), 0)
        self.assertEqual(self.printed(), "Done. bd-lite uses the server at https://remote.example.\n\n"
                         "Start in a repo: bd init\n")

    def test_bad_url_fails_without_writes(self):
        for url in ("", "remote:8790", "http://"):
            with self.subTest(url=url):
                self.assertEqual(self.run_setup(yes=True, server_url=url), 1)
                self.assertFalse(settings.config_home().exists())


class QuestionTest(TempHomeCase):
    def test_yes_no_retries_and_handles_all_defaults(self):
        for default, hint in ((True, "Y/n"), (False, "y/N"), (None, "y/n, Enter keeps it as it is")):
            read = mock.Mock(side_effect=["wrong", "YeS", "NO", ""])
            asker = setup.Asker(False, read=read)
            with mock.patch.object(console, "out") as out:
                self.assertTrue(asker.yes_no("Question?", default))
                self.assertFalse(asker.yes_no("Question?", default))
                self.assertIs(asker.yes_no("Question?", default), default)
            self.assertEqual(out.call_args_list, [mock.call("\n")] * 3)
            read.assert_called_with(f"Question? [{hint}] ")


class RegisteredRepoTest(DbCase):
    def test_second_init_does_not_add_agents_section(self):
        root = self.tmp / "repo"
        (root / ".git").mkdir(parents=True)
        api = mock.Mock()
        api.post.side_effect = lambda path, body: self.db.write(
            lambda conn: writes.init_repo(conn, body["name"], body["prefix"]))
        ctx = commands.Context(api, "repo", root, root)
        with self.assertRaisesRegex(BdError, "already registered"):
            commands.cmd_init(Call("init", [], {}), ctx)
        self.assertFalse(agents_md.has_section(root))
        self.assertFalse((root / "AGENTS.md").exists())
