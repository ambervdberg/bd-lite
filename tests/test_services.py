"""Service installation uses temporary homes and never invokes host service managers."""

import os
import plistlib
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from helpers import DbCase, TempHomeCase

from bd_lite import proc, services
from bd_lite.admin import cli
from bd_lite.client import console, settings
from bd_lite.server import paths, serve


class AnsweredHomeTest(DbCase):
    def test_answer_without_home(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok": true, "auth": "token"}')

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.assertEqual("", services._answered_home(f"http://127.0.0.1:{server.server_port}"))

    def test_listener_that_never_answers(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            release = threading.Event()
            accepted = threading.Event()

            def hang():
                with listener.accept()[0]:
                    accepted.set()
                    release.wait()

            thread = threading.Thread(target=hang, daemon=True)
            thread.start()
            try:
                self.assertEqual("", services._answered_home(f"http://127.0.0.1:{listener.getsockname()[1]}"))
                self.assertTrue(accepted.is_set())
            finally:
                release.set()
                thread.join(timeout=3)

    def test_server_keeps_original_token_after_file_changes(self):
        paths.token_file().parent.mkdir(parents=True, exist_ok=True)
        paths.token_file().write_text("original", encoding="utf-8")
        server = serve.make_server(self.db, "127.0.0.1", 0, "original")
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"
        self.assertEqual(str(paths.server_home().resolve()), services._answered_home(url))
        for token in ("changed", None):
            with self.subTest(token=token):
                if token is None:
                    paths.token_file().unlink()
                else:
                    paths.token_file().write_text(token, encoding="utf-8")
                self.assertEqual("", services._answered_home(url))
                self.assertFalse(services.own_server_answers(url))


class ServicesCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        home = mock.patch.object(Path, "home", return_value=self.tmp)
        home.start()
        self.addCleanup(home.stop)
        self.runner = self.answering({})
        self.units = self.tmp / ".config" / "systemd" / "user"
        # A desktop session, so the Linux install skips the linger hint unless a test asks for it.
        display = mock.patch.dict(os.environ, {"DISPLAY": ":0"})
        display.start()
        self.addCleanup(display.stop)
        # Tests never touch the real port or health URL of the PC they run on.
        for name, value in (("port_taken", False), ("server_answers", True), ("_answered_home", str(paths.server_home()))):
            patch = mock.patch.object(services, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def backup_env(self):
        paths.env_file().parent.mkdir(parents=True, exist_ok=True)
        paths.env_file().write_text("AZURE_STORAGE_CONNECTION_STRING=test", encoding="utf-8")

    def commands(self):
        return [call.args[0] for call in self.runner.call_args_list]

    def answering(self, stdout_by_tool):
        """A runner whose commands answer with the given stdout, keyed by the program name."""
        def run(command, **kwargs):
            if command[:2] == ["schtasks", "/Query"]:
                return subprocess.CompletedProcess(command, 1, b"", b"missing")
            return subprocess.CompletedProcess(command, 0, stdout_by_tool.get(command[0], ""), "")
        return mock.Mock(side_effect=run)


class ServicesTest(ServicesCase):
    def test_windows_remove_ends_backup_and_server_before_deleting(self):
        runner = RunningWindowsServices()
        with mock.patch.object(services, "port_taken", side_effect=lambda: runner.server_running):
            self.assertEqual(services.remove(platform="win32", runner=runner, port_wait=0), ["Services removed."])
            self.assertFalse(services.port_taken())
        self.assertFalse(runner.backup_running)
        backup = runner.commands.index(["taskkill", "/PID", "55", "/T", "/F"])
        server = runner.commands.index(["taskkill", "/PID", "77", "/F"])
        delete = next(i for i, cmd in enumerate(runner.commands) if "/Delete" in cmd)
        self.assertLess(backup, server)
        self.assertLess(server, delete)
        self.assertLess(backup, next(i for i, cmd in enumerate(runner.commands) if "/End" in cmd))

    def test_windows_leaves_foreign_port_holders_alone(self):
        for own, image in ((False, "pythonw.exe"), (True, "node.exe")):
            with self.subTest(own=own, image=image):
                runner = self.answering({"netstat": "TCP 127.0.0.1:8790 0.0.0.0:0 LISTENING 77",
                                         "tasklist": f'"{image}","77","Console","1","12 K"'})
                home = str(paths.server_home() if own else self.tmp / "other")
                with mock.patch.object(services, "_answered_home", return_value=home) as health, \
                        mock.patch.object(services, "port_taken", return_value=True):
                    lines = services.remove(platform="win32", runner=runner, port_wait=0)
                    for action in (services.stop_server, services.install):
                        with self.assertRaises(services.ServiceError):
                            action(platform="win32", runner=runner, port_wait=0)
                health.assert_called_with("http://127.0.0.1:8790")
                self.assertEqual(lines, ["Services removed.",
                    f"warning: port 8790 is still in use by pid 77 ({image}). If that is your own bd-lite server, "
                    'end it before you remove bd-lite, or uv fails with "Access is denied". '
                    "Leave another program or another user's server alone."])
                commands = [c.args[0] for c in runner.call_args_list]
                self.assertFalse(any(cmd[0] == "taskkill" for cmd in commands))
                for name in services.task_names():
                    self.assertIn(["schtasks", "/Delete", "/TN", name, "/F"], commands)

    def test_windows_checks_process_owner_when_no_home_is_named(self):
        for action in (services.remove, services.stop_server, services.install):
            for answer, code in ((" own \n", 0), ("", 0), ("own", 1), (FileNotFoundError(), 0)):
                with self.subTest(action=action.__name__, answer=answer, code=code):
                    normal = self.answering({
                        "netstat": "TCP 127.0.0.1:8790 0.0.0.0:0 LISTENING 77",
                        "tasklist": '"pythonw.exe","77","Console","1","12 K"',
                    })

                    def run(command, **kwargs):
                        if command[0] == "powershell" and "GetOwnerSid" in command[-1]:
                            if isinstance(answer, OSError):
                                raise answer
                            return subprocess.CompletedProcess(command, code, answer, "")
                        return normal(command, **kwargs)

                    runner = mock.Mock(side_effect=run)
                    with mock.patch.object(services, "_answered_home", return_value="") as health:
                        action(platform="win32", runner=runner, port_wait=0)
                    health.assert_called_once_with("http://127.0.0.1:8790")
                    commands = [call.args[0] for call in runner.call_args_list]
                    self.assertEqual(answer == " own \n" and code == 0,
                                     ["taskkill", "/PID", "77", "/F"] in commands)
                    self.assertEqual(1, sum(cmd[0] == "powershell" and "GetOwnerSid" in cmd[-1]
                                            for cmd in commands))

    def test_windows_named_foreign_home_skips_owner_query(self):
        for action in (services.remove, services.stop_server, services.install):
            with self.subTest(action=action.__name__):
                runner = self.answering({
                    "netstat": "TCP 127.0.0.1:8790 0.0.0.0:0 LISTENING 77",
                    "tasklist": '"pythonw.exe","77","Console","1","12 K"',
                    "powershell": "own",
                })
                with mock.patch.object(services, "_answered_home", return_value=str(self.tmp / "other")):
                    action(platform="win32", runner=runner, port_wait=0)
                commands = [call.args[0] for call in runner.call_args_list]
                self.assertFalse(any(cmd[0] == "taskkill" for cmd in commands))
                self.assertFalse(any(cmd[0] == "powershell" and "GetOwnerSid" in cmd[-1] for cmd in commands))

    def test_windows_server_owner_script(self):
        runner = self.answering({"powershell": "own"})
        self.assertTrue(services._runs_own_server(runner, "77"))
        self.assertEqual(runner.call_args.args[0], ["powershell", "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference = 'Stop'; $process = Get-CimInstance Win32_Process -Filter 'ProcessId=77'; if ($process.CommandLine -match 'bd_lite\\.server\\.serve|bd-lite-server' -and (Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid).Sid -eq [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value) { 'own' }"])

    def test_windows_remove_when_already_stopped(self):
        self.assertEqual(services.remove(platform="win32", runner=self.runner, port_wait=0), ["Services removed."])
        self.assertFalse(any(cmd[0] == "taskkill" for cmd in self.commands()))

    def test_windows_listener_ignores_localized_state_and_prefers_loopback(self):
        for rows, expected in (
            (["TCP 127.0.0.1:8790 0.0.0.0:0 ABHÖREN 77"], "77"),
            (["TCP 127.0.0.1:8790 0.0.0.0:0 TWO WORDS 77"], "77"),
            (["TCP 127.0.0.1:8790 127.0.0.1:3456 ESTABLISHED 88"], ""),
            (["TCP 100.64.0.1:8790 0.0.0.0:0 LISTENING 88"], ""),
            (["TCP 0.0.0.0:8790 0.0.0.0:0 LISTENING 88"], "88"),
            (["TCP 0.0.0.0:8790 0.0.0.0:0 LISTENING 88",
              "TCP 127.0.0.1:8790 0.0.0.0:0 LISTENING 77"], "77"),
            (["TCP 127.0.0.1:8790 0.0.0.0:0 LISTENING invalid"], ""),
        ):
            with self.subTest(rows=rows):
                self.assertEqual(services._listener_pid(self.answering({"netstat": "\n".join(rows)})), expected)

    def test_windows_backup_query_failure_still_ends_tasks_and_remove_warns(self):
        for failure in (subprocess.CompletedProcess([], 1, "", "query denied"), FileNotFoundError("no powershell")):
            with self.subTest(failure=failure):
                normal = self.answering({})

                def run(command, **kwargs):
                    if command[0] == "powershell":
                        if isinstance(failure, OSError):
                            raise failure
                        return failure
                    return normal(command, **kwargs)

                runner = mock.Mock(side_effect=run)
                with self.assertRaisesRegex(services.ServiceError, "cannot check for a running backup:") as caught:
                    services.stop_backup(platform="win32", runner=runner)
                self.assertIn(["schtasks", "/End", "/TN", services.task_names()[1]],
                              [c.args[0] for c in runner.call_args_list])
                self.assertEqual(services.remove(platform="win32", runner=runner, port_wait=0),
                                 ["Services removed.", f"warning: {caught.exception}"])
                self.assertTrue(any("/Delete" in c.args[0] for c in runner.call_args_list))

    def test_windows_powershell_calls_drop_powershell_7_module_path(self):
        with mock.patch.dict(os.environ, {"PSModulePath": "C:/pwsh7/Modules", "KEEP": "1"}):
            for call in (lambda runner: services._runs_own_server(runner, "77"), services._backup_launcher_pids):
                runner = self.answering({"powershell": "own"})
                call(runner)
                env = runner.call_args.kwargs["env"]
                self.assertNotIn("PSModulePath", env)
                self.assertEqual(env["KEEP"], "1")

    def test_windows_backup_query_quotes_path_and_returns_only_pids(self):
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(self.tmp / "O'Neil’s‘‚‛")}):
            runner = self.answering({"powershell": " 55 \nnot a pid\n\n77\n"})
            self.assertEqual(services._backup_launcher_pids(runner), ["55", "77"])
            command = runner.call_args.args[0]
            launcher = str(services._launcher_path(services.TASK_FILES[1]))
            for quote in "'‘’‚‛":
                launcher = launcher.replace(quote, quote * 2)
            self.assertEqual(command, ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                "$ErrorActionPreference = 'Stop'; $launcher = '" + launcher + "'.ToLower(); "
                "Get-CimInstance Win32_Process -Filter 'Name=''wscript.exe''' | "
                "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($launcher) } | "
                "ForEach-Object { $_.ProcessId }"])
            self.assertNotIn('"', command[-1])

    def test_saved_frame_origins_read_errors_are_not_hidden(self):
        for read, method in ((services._launcher_variable, "read_text"),
                             (services._agent_variable, "read_bytes")):
            with self.subTest(read=read.__name__), mock.patch.object(Path, method, side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    read(self.tmp / "unreadable", "BD_LITE_FRAME_ANCESTORS")

    def test_frame_origins_default_and_rerun_on_windows_and_macos(self):
        origins = 'https://dashboard.example https://a.example/?x="a"&y=<b>'
        with mock.patch.object(services.os, "getuid", return_value=501, create=True):
            for platform in ("win32", "darwin"):
                with self.subTest(platform=platform), mock.patch.dict(os.environ):
                    os.environ.pop("BD_LITE_FRAME_ANCESTORS", None)
                    services.install(platform=platform, runner=self.runner)
                    if platform == "win32":
                        path = settings.config_home() / "autostart" / "BD_Lite_Server.vbs"
                        self.assertIn('("BD_LITE_FRAME_ANCESTORS") = ""', path.read_text(encoding="utf-16"))
                    else:
                        path = services._agent_dir() / "bd-lite.server.plist"
                        self.assertEqual(plistlib.loads(path.read_bytes())["EnvironmentVariables"]["BD_LITE_FRAME_ANCESTORS"], "")
                    with mock.patch.dict(os.environ, {"BD_LITE_FRAME_ANCESTORS": origins}):
                        services.install(platform=platform, runner=self.runner)
                    configured = path.read_bytes()
                    if platform == "win32":
                        self.assertIn(origins.replace('"', '""'), configured.decode("utf-16"))
                    else:
                        self.assertEqual(plistlib.loads(configured)["EnvironmentVariables"]["BD_LITE_FRAME_ANCESTORS"], origins)
                    services.install(platform=platform, runner=self.runner)
                    self.assertEqual(path.read_bytes(), configured)
                    with mock.patch.dict(os.environ, {"BD_LITE_FRAME_ANCESTORS": ""}):
                        services.install(platform=platform, runner=self.runner)
                    self.assertNotEqual(path.read_bytes(), configured)

    def test_allowed_hosts_are_kept_without_a_nonempty_environment_value(self):
        for platform in ("win32", "darwin"):
            with self.subTest(platform=platform), mock.patch.object(services.os, "getuid", return_value=501, create=True):
                with mock.patch.dict(os.environ, {"BD_LITE_ALLOWED_HOSTS": "saved.tail.ts.net"}):
                    services.install(platform=platform, runner=self.runner)
                path = (services._launcher_path(services.TASK_FILES[0]) if platform == "win32"
                        else services._agent_dir() / "bd-lite.server.plist")
                before = path.read_bytes()
                for value in (None, ""):
                    with mock.patch.dict(os.environ):
                        os.environ.pop("BD_LITE_ALLOWED_HOSTS", None)
                        if value is not None:
                            os.environ["BD_LITE_ALLOWED_HOSTS"] = value
                        services.install(platform=platform, runner=self.runner)
                    self.assertEqual(path.read_bytes(), before)
                with mock.patch.dict(os.environ, {"BD_LITE_ALLOWED_HOSTS": "new.example"}):
                    services.install(platform=platform, runner=self.runner)
                self.assertNotEqual(path.read_bytes(), before)

    def test_linux_writes_units(self):
        self.backup_env()
        services.install(platform="linux", runner=self.runner)
        self.assertEqual({p.name for p in self.units.iterdir()}, {
            "bd-lite-server.service", "bd-lite-backup.service", "bd-lite-backup.timer"})
        server = (self.units / "bd-lite-server.service").read_text()
        self.assertIn("RestartSec=2", server)
        self.assertIn(services._systemd(str(paths.server_home())), server)
        self.assertIn(services._systemd(str(settings.config_home())), server)
        self.assertIn("03:30:00", (self.units / "bd-lite-backup.timer").read_text())
        self.assertIn(["systemctl", "--user", "daemon-reload"], self.commands())
        self.assertIn(["systemctl", "--user", "enable", "--now", "bd-lite-server.service", "bd-lite-backup.timer"], self.commands())
        self.assertFalse(any(cmd[:2] == ["loginctl", "enable-linger"] for cmd in self.commands()))
        for call in self.runner.call_args_list:
            self.assertEqual(proc.NO_WINDOW, call.kwargs["creationflags"])

    def test_linux_environment_file_path_with_space_and_percent(self):
        """Keep EnvironmentFile paths absolute with literal spaces and escaped specifiers."""
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(self.tmp / "my client%")}):
            self.backup_env()
            services.install(platform="linux", runner=self.runner)

            expected = str(settings.config_home()).replace("%", "%%") + "/server.env"
            for name in ("bd-lite-server.service", "bd-lite-backup.service"):
                with self.subTest(unit=name):
                    lines = (self.units / name).read_text().splitlines()
                    line = next(line for line in lines if line.startswith("EnvironmentFile="))
                    self.assertTrue(line.startswith("EnvironmentFile=-"))
                    self.assertNotIn('"', line)
                    value = line.removeprefix("EnvironmentFile=-")
                    self.assertTrue(os.path.isabs(value))
                    self.assertEqual(expected, value)

    def test_linux_environment_file_path_is_absolute_for_a_relative_config_home(self):
        """systemd ignores a relative EnvironmentFile path, so the unit gets the absolute one."""
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": "rel-config"}):
            services.install(platform="linux", runner=self.runner)
            line = next(line for line in (self.units / "bd-lite-server.service").read_text().splitlines()
                        if line.startswith("EnvironmentFile="))
        value = line.removeprefix("EnvironmentFile=-")
        self.assertTrue(os.path.isabs(value), value)
        self.assertEqual(str(Path("rel-config").absolute()) + "/server.env", value)

    def test_windows_registers_both_tasks(self):
        self.backup_env()
        services.install(platform="win32", runner=self.runner)
        registrations = [cmd for cmd in self.commands() if cmd[:2] == ["schtasks", "/Create"]]
        self.assertEqual({cmd[cmd.index("/TN") + 1] for cmd in registrations}, set(services.task_names()))
        launcher = settings.config_home() / "autostart" / "BD_Lite_Server.vbs"
        self.assertIn("-m bd_lite.server.serve serve", launcher.read_text(encoding="utf-16"))
        for cmd in registrations:
            xml = Path(cmd[cmd.index("/XML") + 1]).read_text(encoding="utf-16")
            ElementTree.fromstring(xml)
            self.assertIn("<Hidden>true</Hidden>", xml)
        self.assertIn("03:30:00", (launcher.parent / "BD_Lite_Backup.xml").read_text(encoding="utf-16"))
        self.assertIn(["schtasks", "/Run", "/TN", services.task_names()[0]], self.commands())

    def test_backup_installed_without_backup_env(self):
        # The local copy needs no account, so the nightly backup runs on every install.
        self.assertFalse(paths.env_file().exists())
        for platform in ("linux", "win32"):
            with self.subTest(platform=platform):
                self.runner.reset_mock()
                self.assertEqual(services.install(platform=platform, runner=self.runner), ["Services installed."])
                self.assertTrue(any("bd-lite-backup.timer" in cmd or services.task_names()[1] in cmd for cmd in self.commands()))
        self.assertTrue((self.units / "bd-lite-backup.service").exists())
        self.assertTrue((self.units / "bd-lite-backup.timer").exists())

    def test_stop_server_stops_the_service_and_waits_for_the_port(self):
        services.stop_server(platform="linux", runner=self.runner)
        self.assertEqual(self.commands(), [["systemctl", "--user", "stop", "bd-lite-server.service"]])
        self.runner.reset_mock()
        services.stop_server(platform="win32", runner=self.runner)
        self.assertEqual(self.commands()[1], ["schtasks", "/End", "/TN", services.task_names()[0]])
        for call in self.runner.call_args_list:
            self.assertEqual(proc.NO_WINDOW, call.kwargs["creationflags"])

    def test_stop_server_fails_while_the_port_stays_taken(self):
        with mock.patch.object(services, "port_taken", return_value=True), \
                self.assertRaisesRegex(services.ServiceError, "still in use"):
            services.stop_server(platform="linux", runner=self.runner, port_wait=0)

    def test_start_server_starts_the_service_and_waits_for_health(self):
        services.start_server(platform="linux", runner=self.runner)
        self.assertEqual(self.commands(), [["systemctl", "--user", "start", "bd-lite-server.service"]])
        self.runner.reset_mock()
        services.start_server(platform="win32", runner=self.runner)
        self.assertEqual(self.commands(), [["schtasks", "/Run", "/TN", services.task_names()[0]]])

    def test_start_server_fails_when_health_never_answers(self):
        with mock.patch.object(services, "server_answers", return_value=False), \
                self.assertRaisesRegex(services.ServiceError, "does not answer"):
            services.start_server(platform="linux", runner=self.runner, server_wait=0)

    def test_install_twice_changes_nothing(self):
        self.backup_env()
        for platform in ("linux", "win32"):
            services.install(platform=platform, runner=self.runner)
            before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.tmp.rglob("*") if p.is_file()}
            services.install(platform=platform, runner=self.runner)
            self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.tmp.rglob("*") if p.is_file()})

    def test_remove_services(self):
        self.backup_env()
        for platform in ("linux", "win32"):
            services.install(platform=platform, runner=self.runner)
            self.runner.reset_mock()
            services.remove(platform=platform, runner=self.runner)
            if platform == "linux":
                self.assertFalse(any(self.units.iterdir()))
                self.assertIn(["systemctl", "--user", "disable", "--now", "bd-lite-server.service", "bd-lite-backup.timer"], self.commands())
            else:
                self.assertFalse((settings.config_home() / "autostart" / "BD_Lite_Server.vbs").exists())
                for task in services.task_names():
                    self.assertIn(["schtasks", "/Delete", "/TN", task, "/F"], self.commands())
        self.assertTrue(paths.env_file().exists())

    def test_cli_installs_and_removes_services(self):
        with mock.patch.object(services, "install", return_value=[]) as install, mock.patch.object(console, "out"):
            self.assertEqual(0, cli.main(["install-services", "--yes"]))
            install.assert_called_once()
        with mock.patch.object(services, "remove", return_value=[]) as remove, mock.patch.object(console, "out"):
            self.assertEqual(0, cli.main(["remove-services"]))
            remove.assert_called_once()

    def test_old_server_stopped_and_port_free_before_start(self):
        self.backup_env()
        services.install(platform="linux", runner=self.runner)
        commands = self.commands()
        stop = commands.index(["systemctl", "--user", "stop", "bd-lite-server.service"])
        enable = commands.index(["systemctl", "--user", "enable", "--now", "bd-lite-server.service", "bd-lite-backup.timer"])
        self.assertLess(stop, enable)

    def test_failed_unit_is_reset_before_start(self):
        services.install(platform="linux", runner=self.runner)
        commands = self.commands()
        reset = commands.index(["systemctl", "--user", "reset-failed", "bd-lite-server.service"])
        self.assertLess(reset, commands.index(["systemctl", "--user", "enable", "--now", "bd-lite-server.service", "bd-lite-backup.timer"]))

    def test_port_free_after_a_wait(self):
        with mock.patch.object(services, "port_taken", side_effect=[True, True, False]), \
                mock.patch.object(services.time, "sleep"):
            services.install(platform="linux", runner=self.runner, port_wait=15)
        self.assertIn(["systemctl", "--user", "enable", "--now", "bd-lite-server.service", "bd-lite-backup.timer"], self.commands())

    def test_port_never_free_fails_and_names_the_holder(self):
        runner = self.answering({"ss": 'LISTEN 0 128 127.0.0.1:8790 0.0.0.0:* users:(("python",pid=77,fd=3))'})
        with mock.patch.object(services, "port_taken", return_value=True):
            with self.assertRaises(services.ServiceError) as caught:
                services.install(platform="linux", runner=runner, port_wait=0)
        self.assertIn("port 8790", str(caught.exception))
        self.assertIn("pid=77", str(caught.exception))
        self.assertNotIn(["systemctl", "--user", "enable", "--now", "bd-lite-server.service", "bd-lite-backup.timer"], [c.args[0] for c in runner.call_args_list])

    def test_port_never_free_without_a_holder_still_fails(self):
        with mock.patch.object(services, "port_taken", return_value=True):
            with self.assertRaises(services.ServiceError) as caught:
                services.install(platform="linux", runner=self.runner, port_wait=0)
        self.assertIn("cannot be named", str(caught.exception))

    def test_server_that_never_answers_fails(self):
        with mock.patch.object(services, "server_answers", return_value=False):
            with self.assertRaises(services.ServiceError) as caught:
                services.install(platform="linux", runner=self.runner, server_wait=0)
        self.assertIn("8790/api/health", str(caught.exception))

    def test_windows_ends_python_holder_before_start(self):
        runner = self.answering({
            "netstat": "  TCP    127.0.0.1:8790         0.0.0.0:0              LISTENING       77",
            "tasklist": '"pythonw.exe","77","Console","1","12,000 K"',
        })
        with mock.patch.object(services, "port_taken", side_effect=[True, False]):
            services.install(platform="win32", runner=runner)
        commands = [c.args[0] for c in runner.call_args_list]
        self.assertIn(["taskkill", "/PID", "77", "/F"], commands)
        self.assertLess(commands.index(["taskkill", "/PID", "77", "/F"]), commands.index(["schtasks", "/Run", "/TN", services.task_names()[0]]))

    def test_windows_leaves_other_programs_alone(self):
        runner = self.answering({
            "netstat": "  TCP    127.0.0.1:8790         0.0.0.0:0              LISTENING       77",
            "tasklist": '"node.exe","77","Console","1","40,000 K"',
        })
        with mock.patch.object(services, "port_taken", return_value=False):
            services.install(platform="win32", runner=runner)
        self.assertFalse(any(c.args[0][:1] == ["taskkill"] for c in runner.call_args_list))

    def test_cli_reports_a_service_error_with_exit_1(self):
        with mock.patch.object(services, "install", side_effect=services.ServiceError("port 8790 is still in use")), \
                mock.patch.object(console, "err") as err:
            self.assertEqual(1, cli.main(["install-services", "--yes"]))
        self.assertIn("port 8790", err.call_args[0][0])


class ServerServiceMissingTest(ServicesCase):
    def test_missing_and_present_server_service_per_platform(self):
        files = {"linux": self.units / services.UNITS[0],
                 "darwin": self.tmp / "Library" / "LaunchAgents" / (services.AGENTS[0] + ".plist"),
                 "win32": settings.config_home() / "autostart" / (services.TASK_FILES[0] + ".vbs")}
        for platform, path in files.items():
            with self.subTest(platform=platform):
                self.assertTrue(services.server_service_missing(platform))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                self.assertEqual(services.server_service_missing(platform), "")

    def test_default_platform(self):
        with mock.patch.object(services.sys, "platform", "linux"):
            self.assertTrue(services.server_service_missing())
            self.units.mkdir(parents=True)
            (self.units / services.UNITS[0]).touch()
            self.assertEqual(services.server_service_missing(), "")

    def test_unknown_platform_is_refused(self):
        with self.assertRaises(ValueError):
            services.server_service_missing("sunos")


class LingerHintTest(ServicesCase):
    """Setup tells a headless user how to keep the services after logout, and runs nothing with privileges."""

    def linger(self, value):
        def run(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, value + "\n" if command[0] == "loginctl" else "", "")
        return mock.Mock(side_effect=run)

    def test_headless_without_linger_gets_the_hint(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            lines = services.install(platform="linux", runner=self.linger("no"))
        self.assertEqual(lines[0], "Services installed.")
        self.assertTrue(lines[1].startswith("warning: run `loginctl enable-linger"))

    def test_headless_with_linger_gets_no_hint(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            self.assertEqual(services.install(platform="linux", runner=self.linger("yes")), ["Services installed."])

    def test_desktop_gets_no_hint(self):
        runner = self.linger("no")
        with mock.patch.dict(os.environ, {"DISPLAY": ":0"}):
            self.assertEqual(services.install(platform="linux", runner=runner), ["Services installed."])
        self.assertFalse(any(c.args[0][0] == "loginctl" for c in runner.call_args_list))

    def test_loginctl_missing_still_gives_the_hint(self):
        def run(command, **kwargs):
            if command[0] == "loginctl":
                raise FileNotFoundError("loginctl")
            return subprocess.CompletedProcess(command, 0, "", "")
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            lines = services.install(platform="linux", runner=mock.Mock(side_effect=run))
        self.assertIn("loginctl enable-linger", lines[-1])


class DarwinServicesTest(ServicesCase):
    """macOS gets launchd agents. Untested on a real Mac, so these tests pin the commands and files."""

    def setUp(self):
        super().setUp()
        self.agents = self.tmp / "Library" / "LaunchAgents"
        uid = mock.patch.object(services.os, "getuid", return_value=501, create=True)
        uid.start()
        self.addCleanup(uid.stop)

    def test_install_writes_both_agents_and_loads_them(self):
        self.assertEqual(services.install(platform="darwin", runner=self.runner), ["Services installed."])
        server = self.agents / "bd-lite.server.plist"
        backup = self.agents / "bd-lite.backup.plist"
        for plist in (server, backup):
            ElementTree.fromstring(plist.read_bytes())
            self.assertIn(["launchctl", "bootstrap", "gui/501", str(plist)], self.commands())
        self.assertIn("<string>serve</string>", server.read_text())
        self.assertIn(str(paths.server_home()), server.read_text())
        self.assertIn("<key>Hour</key><integer>3</integer>", backup.read_text())
        self.assertIn("<key>Minute</key><integer>30</integer>", backup.read_text())
        rendered = plistlib.loads(backup.read_bytes())
        log = paths.server_home() / "logs" / "backup-launchd.log"
        self.assertTrue(log.parent.is_dir())
        self.assertEqual(rendered["StandardOutPath"], str(log))
        self.assertEqual(rendered["StandardErrorPath"], str(log))

    def test_install_unloads_old_agents_before_loading(self):
        services.install(platform="darwin", runner=self.runner)
        commands = self.commands()
        unload = commands.index(["launchctl", "bootout", "gui/501/bd-lite.server"])
        load = commands.index(["launchctl", "bootstrap", "gui/501", str(self.agents / "bd-lite.server.plist")])
        self.assertLess(unload, load)

    def test_values_with_xml_characters_are_escaped(self):
        with mock.patch.dict(os.environ, {"BD_LITE_HOME": str(self.tmp / "a&b<c")}):
            services.install(platform="darwin", runner=self.runner)
            tree = ElementTree.fromstring((self.agents / "bd-lite.server.plist").read_bytes())
        self.assertIn(str(self.tmp / "a&b<c"), [node.text for node in tree.iter("string")])

    def test_stop_unloads_and_start_loads_then_kickstarts(self):
        services.stop_server(platform="darwin", runner=self.runner)
        self.assertEqual(self.commands(), [["launchctl", "bootout", "gui/501/bd-lite.server"]])
        self.runner.reset_mock()
        services.start_server(platform="darwin", runner=self.runner)
        self.assertEqual(self.commands(), [["launchctl", "bootstrap", "gui/501", str(self.agents / "bd-lite.server.plist")],
                                           ["launchctl", "kickstart", "gui/501/bd-lite.server"]])

    def test_remove_unloads_and_deletes_both_agents(self):
        services.install(platform="darwin", runner=self.runner)
        self.runner.reset_mock()
        services.remove(platform="darwin", runner=self.runner)
        self.assertFalse(any(self.agents.iterdir()))
        self.assertIn(["launchctl", "bootout", "gui/501/bd-lite.backup"], self.commands())

    def test_port_holder_named_with_lsof(self):
        runner = self.answering({"lsof": "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n"
                                         "Python 77 user 3u IPv4 0x1 0t0 TCP 127.0.0.1:8790 (LISTEN)"})
        with mock.patch.object(services, "port_taken", return_value=True), \
                self.assertRaisesRegex(services.ServiceError, "Python 77"):
            services.install(platform="darwin", runner=runner, port_wait=0)

    def test_unknown_platform_is_refused(self):
        for call in (services.install, services.remove, services.stop_server, services.start_server, services.stop_backup):
            with self.subTest(call=call.__name__), self.assertRaises(ValueError):
                call(platform="sunos", runner=self.runner)


class StopStartCommandTest(ServicesCase):
    def test_stop_ends_the_running_backup_per_platform(self):
        expected = {"linux": ["systemctl", "--user", "stop", "bd-lite-backup.service"],
                    "win32": ["schtasks", "/End", "/TN", services.task_names()[1]]}
        for platform, command in expected.items():
            with self.subTest(platform=platform):
                self.runner.reset_mock()
                services.stop_backup(platform=platform, runner=self.runner)
                self.assertEqual([cmd for cmd in self.commands() if "/Query" not in cmd and cmd[0] != "powershell"],
                                 [command])

    def test_cli_stop_stops_server_then_backup(self):
        calls = []
        with mock.patch.object(services, "stop_server", side_effect=lambda: calls.append("server")), \
                mock.patch.object(services, "stop_backup", side_effect=lambda: calls.append("backup")), \
                mock.patch.object(console, "out") as out:
            self.assertEqual(0, cli.main(["stop"]))
        self.assertEqual(calls, ["server", "backup"])
        self.assertIn("Server stopped.", out.call_args[0][0])

    def test_cli_start_prints_the_health_url(self):
        with mock.patch.object(services, "start_server") as start, mock.patch.object(console, "out") as out:
            self.assertEqual(0, cli.main(["start"]))
        start.assert_called_once()
        self.assertIn("/api/health", out.call_args[0][0])

    def test_cli_stop_reports_a_port_still_taken_with_exit_1(self):
        with mock.patch.object(services, "stop_server", side_effect=services.ServiceError("port 8790 is still in use")), \
                mock.patch.object(services, "stop_backup") as backup, mock.patch.object(console, "err") as err:
            self.assertEqual(1, cli.main(["stop"]))
        backup.assert_not_called()
        self.assertIn("bd-lite stop: port 8790", err.call_args[0][0])


class RunningWindowsServices:
    """Keep the port taken until the server process is ended, as /End only stops its launcher."""

    def __init__(self):
        self.commands = []
        self.server_running = True
        self.backup_running = True

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if command[:2] == ["schtasks", "/Query"]:
            return subprocess.CompletedProcess(command, 1, b"", b"missing")
        if command == ["taskkill", "/PID", "77", "/F"]:
            self.server_running = False
        if command == ["taskkill", "/PID", "55", "/T", "/F"]:
            self.backup_running = False
        stdout = {"powershell": "55\n" if self.backup_running else "",
                  "netstat": f"TCP 127.0.0.1:{settings.server_port()} 0.0.0.0:0 LISTENING 77" if self.server_running else "",
                  "tasklist": '"pythonw.exe","77","Console","1","12 K"'}.get(command[0], "")
        return subprocess.CompletedProcess(command, 0, stdout, "")


class TaskScheduler:
    """Keep foreign tasks in place so an accidental mutation is visible."""

    def __init__(self, tasks=None, encoding="utf-16"):
        self.tasks = dict(tasks or {})
        self.encoding = encoding
        self.commands = []
        self.refuse_delete = set()

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if command[0] != "schtasks":
            return subprocess.CompletedProcess(command, 0, "", "")
        name = command[command.index("/TN") + 1]
        action = command[1]
        xml, readable = self.tasks.get(name, ("", True))
        error = ""
        if name in self.tasks and (not readable or action == "/Delete" and name in self.refuse_delete):
            error = "ERROR: Access is denied."
        elif action != "/Create" and name not in self.tasks:
            error = "ERROR: The system cannot find the file specified."
        if action == "/Query":
            assert kwargs == {"check": False, "capture_output": True, "creationflags": proc.NO_WINDOW}
            return subprocess.CompletedProcess(command, int(bool(error)), xml.encode(self.encoding), error.encode())
        assert kwargs["check"] is False
        assert kwargs["errors"] == "replace"
        if not error:
            if action == "/Create":
                self.tasks[name] = (Path(command[command.index("/XML") + 1]).read_text(encoding="utf-16"), True)
            elif action == "/Delete":
                del self.tasks[name]
        return subprocess.CompletedProcess(command, int(bool(error)), "", error)


class WindowsTaskTest(ServicesCase):
    def old_tasks(self, home=None, readable=True):
        home = home or settings.config_home()
        return {task: (services._render(task + ".xml", {
            "USER": "test", "WSCRIPT": "wscript",
            "LAUNCHER": services.escape(str(home / "autostart" / (task + ".vbs"))),
        }), readable) for task in services.TASK_FILES}

    def test_foreign_tasks_survive_all_operations(self):
        for readable in (True, False):
            with self.subTest(readable=readable):
                foreign = self.old_tasks(self.tmp / "another user", readable)
                runner = TaskScheduler(foreign)
                services.install(platform="win32", runner=runner)
                services.start_server(platform="win32", runner=runner)
                services.stop_server(platform="win32", runner=runner)
                services.stop_backup(platform="win32", runner=runner)
                services.remove(platform="win32", runner=runner)
                self.assertEqual(foreign, runner.tasks)
                self.assertFalse(any(cmd[0] == "schtasks" and cmd[1] != "/Query"
                                     and cmd[cmd.index("/TN") + 1] in services.TASK_FILES
                                     for cmd in runner.commands))

    def test_own_old_tasks_migrate_and_keep_frame_list(self):
        for new_present in (False, True):
            with self.subTest(new_present=new_present):
                runner = TaskScheduler(self.old_tasks())
                if new_present:
                    runner.tasks.update(dict(zip(services.task_names(), self.old_tasks().values())))
                launcher = services._launcher_path(services.TASK_FILES[0])
                services._write(launcher, 'shell.Environment("Process")("BD_LITE_FRAME_ANCESTORS") = "https://frame.example"\n',
                                "utf-16")
                with mock.patch.dict(os.environ):
                    os.environ.pop("BD_LITE_FRAME_ANCESTORS", None)
                    services.install(platform="win32", runner=runner)
                self.assertEqual(set(services.task_names()), set(runner.tasks))
                self.assertIn("https://frame.example", launcher.read_text(encoding="utf-16"))
                creates = [i for i, cmd in enumerate(runner.commands) if "/Create" in cmd]
                deletes = [i for i, cmd in enumerate(runner.commands) if "/Delete" in cmd]
                self.assertLess(max(creates), min(deletes))

    def test_start_prefers_new_and_falls_back_to_owned_old(self):
        for new_present in (False, True):
            with self.subTest(new_present=new_present):
                runner = TaskScheduler(self.old_tasks())
                if new_present:
                    runner.tasks[services.task_names()[0]] = ("", True)
                services.start_server(platform="win32", runner=runner)
                runs = [cmd[-1] for cmd in runner.commands if "/Run" in cmd]
                expected = [services.task_names()[0]]
                if not new_present:
                    expected.append(services.TASK_FILES[0])
                self.assertEqual(expected, runs)

    def test_stop_and_remove_handle_owned_old_and_new(self):
        for new_present in (False, True):
            with self.subTest(new_present=new_present):
                runner = TaskScheduler(self.old_tasks())
                if new_present:
                    runner.tasks.update(dict.fromkeys(services.task_names(), ("", True)))
                services.stop_server(platform="win32", runner=runner)
                services.stop_backup(platform="win32", runner=runner)
                for name in (*services.task_names(), *services.TASK_FILES):
                    self.assertIn(["schtasks", "/End", "/TN", name], runner.commands)
                services.remove(platform="win32", runner=runner)
                self.assertEqual({}, runner.tasks)

    def test_start_without_our_task_preserves_first_failure(self):
        for old in ({}, self.old_tasks(self.tmp / "other"), self.old_tasks(readable=False)):
            with self.subTest(old=old):
                runner = TaskScheduler(old)
                with self.assertRaisesRegex(services.ServiceError, "ERROR: The system cannot find"):
                    services.start_server(platform="win32", runner=runner)
                self.assertEqual([services.task_names()[0]],
                                 [cmd[-1] for cmd in runner.commands if "/Run" in cmd])

    def test_refused_old_delete_aborts_before_end(self):
        runner = TaskScheduler(self.old_tasks())
        runner.refuse_delete.add(services.TASK_FILES[0])
        with self.assertRaisesRegex(services.ServiceError, "ERROR: Access is denied."):
            services.install(platform="win32", runner=runner)
        self.assertFalse(any("/End" in cmd for cmd in runner.commands))
        self.assertIn(services.TASK_FILES[0], runner.tasks)
        self.assertTrue(set(services.task_names()).issubset(runner.tasks))

    def test_query_decodes_non_ascii_and_rejects_broken_or_ambiguous_xml(self):
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(self.tmp / "José")}):
            for encoding in ("utf-16", "utf-8"):
                with self.subTest(encoding=encoding):
                    runner = TaskScheduler(self.old_tasks(), encoding=encoding)
                    self.assertTrue(services._owns_old_task(runner, services.TASK_FILES[0]))
            # A blank line before the XML declaration is a parse error unless it is stripped.
            padded = {name: ("\r\n" + xml, True) for name, (xml, _) in self.old_tasks().items()}
            self.assertTrue(services._owns_old_task(TaskScheduler(padded, "utf-8"), services.TASK_FILES[0]))
            xml = self.old_tasks()[services.TASK_FILES[0]][0]
            for broken in ("", "not xml", xml.replace("</Exec>", "</Exec><Exec/>"),
                           xml.replace("<Arguments>", "<Arguments>wrong")):
                runner = TaskScheduler({services.TASK_FILES[0]: (broken, True)})
                self.assertFalse(services._owns_old_task(runner, services.TASK_FILES[0]))

    def test_task_names_clean_users_and_distinguish_homes(self):
        with mock.patch.object(services.getpass, "getuser", return_value="First Last"):
            first = services.task_names()
            self.assertEqual(first, services.task_names())
            self.assertTrue(first[0].startswith("BD_Lite_Server_First Last_"))
            self.assertEqual(8, len(first[0].rsplit("_", 1)[1]))
            int(first[0].rsplit("_", 1)[1], 16)
        with mock.patch.object(services.getpass, "getuser", return_value='a\\/:*?"<>|\x00\x1f\x7f'):
            self.assertTrue(services.task_names()[0].startswith("BD_Lite_Server_a" + "_" * 12 + "_"))
        with mock.patch.object(services.getpass, "getuser", return_value="a/b"):
            first = services.task_names()
        with mock.patch.object(services.getpass, "getuser", return_value="a:b"), \
                mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(self.tmp / "domain")}):
            self.assertNotEqual(first, services.task_names())

    def test_failure_text_and_cli_start(self):
        for stderr, stdout, expected in ((" denied \n", "ignored", "denied"),
                                         ("", " stdout reason \n", "stdout reason"),
                                         (None, None, "systemctl exited with code 7")):
            with self.subTest(expected=expected):
                runner = mock.Mock(return_value=subprocess.CompletedProcess([], 7, stdout, stderr))
                start = services.start_server
                with mock.patch.object(services, "start_server",
                                       side_effect=lambda: start(platform="linux", runner=runner)), \
                        mock.patch.object(console, "err") as err:
                    self.assertEqual(1, cli.main(["start"]))
                self.assertIn(expected, err.call_args.args[0])
                self.assertEqual("replace", runner.call_args.kwargs["errors"])
                self.assertFalse(runner.call_args.kwargs["check"])
