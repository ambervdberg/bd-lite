import json
import os
import http.server
import socket
import subprocess
import sys
import threading
from pathlib import Path
from unittest import mock

from helpers import ServerCase, TempHomeCase

from bd_lite.client import api, passthrough, repo, settings
from bd_lite.proc import NO_WINDOW


class SettingsTest(TempHomeCase):
    def test_defaults_when_nothing_is_written(self):
        self.assertEqual(settings.load_config(), settings.Config("http://127.0.0.1:8790", ""))
        self.assertEqual(settings.read_mode(), "tracker")

    def test_config_and_mode_round_trip(self):
        home = settings.config_home()
        home.mkdir(parents=True)
        (home / "config.json").write_text(json.dumps({"server_url": "http://h:1", "real_bd": "/x/bd"}), encoding="utf-8")
        settings.write_mode("beads")
        self.assertEqual(settings.load_config(), settings.Config("http://h:1", "/x/bd"))
        self.assertEqual(settings.read_mode(), "beads")

    def test_unknown_mode_text_reads_as_tracker_and_bad_mode_is_refused(self):
        settings.config_home().mkdir(parents=True)
        (settings.config_home() / "mode").write_text("banana\n", encoding="utf-8")
        self.assertEqual(settings.read_mode(), "tracker")
        with self.assertRaises(ValueError):
            settings.write_mode("banana")

    def test_broken_config_json_gives_defaults(self):
        settings.config_home().mkdir(parents=True)
        (settings.config_home() / "config.json").write_text("{oops", encoding="utf-8")
        self.assertEqual(settings.load_config(), settings.Config())

    def test_write_mode_retries_while_the_file_is_held(self):
        real = os.replace
        calls = []

        def held_twice(src, dst):
            calls.append(dst)
            if len(calls) < 3:
                raise PermissionError(5, "Access is denied")
            real(src, dst)

        with mock.patch("bd_lite.client.settings.os.replace", held_twice), mock.patch("bd_lite.client.settings.time.sleep"):
            settings.write_mode("beads")
        self.assertEqual((settings.read_mode(), len(calls)), ("beads", 3))
        self.assertEqual(list(settings.config_home().glob("mode.*.tmp")), [])

    def test_write_mode_gives_up_after_its_tries(self):
        with mock.patch("bd_lite.client.settings.os.replace", side_effect=PermissionError(5, "Access is denied")), \
                mock.patch("bd_lite.client.settings.time.sleep"):
            with self.assertRaises(PermissionError):
                settings.write_mode("beads")
        self.assertEqual(list(settings.config_home().glob("mode.*.tmp")), [])


class RepoTest(TempHomeCase):
    def test_root_and_name_from_a_subfolder(self):
        main = self.tmp / "my-app"
        (main / ".git").mkdir(parents=True)
        (main / "src" / "deep").mkdir(parents=True)
        self.assertEqual(repo.find_root(main / "src" / "deep"), main)
        self.assertEqual(repo.repo_name(main / "src" / "deep"), "my-app")

    def test_worktree_maps_to_the_main_repo(self):
        main = self.tmp / "app"
        (main / ".git" / "worktrees" / "fix-x").mkdir(parents=True)
        tree = main / ".claude" / "worktrees" / "fix-x"
        tree.mkdir(parents=True)
        (tree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'fix-x'}\n", encoding="utf-8")
        self.assertEqual(repo.repo_name(tree), "app")

    def test_outside_any_repo_is_none(self):
        self.assertIsNone(repo.find_root(Path(self.tmp.anchor)))

    def test_git_config_reads_the_repo_value(self):
        folder = self.tmp / "r"
        folder.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True, creationflags=NO_WINDOW)
        subprocess.run(["git", "config", "user.email", "g@example.com"], cwd=folder, check=True, creationflags=NO_WINDOW)
        self.assertEqual(repo.git_config(folder, "user.email"), "g@example.com")
        self.assertEqual(repo.git_config(folder, "no.such-key"), "")


class PassthroughTest(TempHomeCase):
    def test_runs_the_real_bd_with_writes_allowed_and_returns_its_exit(self):
        # Native readonly guards tracker repos. A handed-on call is for a beads repo, which must take writes.
        done = subprocess.CompletedProcess([], 7)
        with mock.patch.object(passthrough.subprocess, "run", return_value=done) as run:
            self.assertEqual(passthrough.run_real_bd(["list"], sys.executable), 7)
        self.assertEqual([sys.executable, "--readonly=false", "list"], run.call_args[0][0])

    def test_passes_the_depth_on(self):
        with mock.patch.object(passthrough.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            passthrough.run_real_bd(["list"], sys.executable)
        self.assertEqual("1", run.call_args[1]["env"]["BD_LITE_DEPTH"])

    def test_missing_real_bd_fails_fast(self):
        with mock.patch("bd_lite.client.console.err") as err:
            self.assertEqual(passthrough.run_real_bd(["list"], ""), 1)
        self.assertIn("real_bd is not set or missing", err.call_args[0][0])
        self.assertTrue(err.call_args[0][0].endswith("Set it with: bd-lite init-config --real-bd <path to the beads bd>\n"))

    def test_a_cmd_or_bat_real_bd_is_refused_because_cmd_exe_mangles_arguments(self):
        for name in ("bd.cmd", "bd.BAT"):
            path = self.tmp / name
            path.write_text("@echo off", encoding="utf-8")
            with self.subTest(name), mock.patch("bd_lite.client.console.err") as err:
                self.assertEqual(passthrough.run_real_bd(["list"], str(path)), 1)
                self.assertIn("point real_bd at bd.exe", err.call_args[0][0])

    def test_pass_through_refuses_a_loop(self):
        with mock.patch.dict(os.environ, {"BD_LITE_DEPTH": "5"}), mock.patch("bd_lite.client.console.err") as err:
            self.assertEqual(passthrough.run_real_bd(["-c", "pass"], sys.executable), 1)
        self.assertIn("points back at bd-lite", err.call_args[0][0])


class ApiClientTest(ServerCase):
    def test_get_post_and_text(self):
        client = api.Api(self.url)
        made = client.post("/api/r/repo/create", {"actor": "Claude", "issues": [{"title": "Hi"}]})
        self.assertEqual(client.get("/api/r/repo/list", {"limit": "0", "label": [], "type": ""})[0]["id"], made[0]["id"])
        self.assertIn('"_type":"issue"', client.get_text("/api/r/repo/export", {"all": True}))

    def test_error_carries_exit_and_stderr(self):
        with self.assertRaises(api.ApiError) as caught:
            api.Api(self.url).get("/api/r/repo/show", {"id": ["gx-zzz"]})
        self.assertEqual((caught.exception.status, caught.exception.exit_code), (404, 1))
        self.assertEqual(caught.exception.stderr, ["Issue gx-zzz not found", "Hint: this ID may have never existed, or may reference a deleted/purged record with no trace left in the live database — try 'bd history gx-zzz'"])

    def test_a_server_that_never_answers_is_a_timeout_not_unreachable(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.addCleanup(listener.close)
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        with mock.patch.object(api, "TIMEOUT_SECONDS", 0.5), self.assertRaises(api.ApiError) as caught:
            api.Api(url).post("/api/r/repo/create", {"actor": "x", "issues": []})
        self.assertEqual(caught.exception.exit_code, 1)
        self.assertIn("did not answer in 0.5 s, the write may be saved", caught.exception.error)

    def test_a_read_that_never_answers_does_not_claim_a_write(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.addCleanup(listener.close)
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        with mock.patch.object(api, "TIMEOUT_SECONDS", 0.5), self.assertRaises(api.ApiError) as caught:
            api.Api(url).get("/api/health")
        self.assertEqual((caught.exception.status, caught.exception.exit_code), (0, 1))
        self.assertEqual(caught.exception.error, "bd-lite server did not answer in 0.5 s")
        self.assertNotIn("write may be saved", caught.exception.error)

    def _serve(self, status, body):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def test_a_plain_text_body_is_an_api_error(self):
        with self.assertRaises(api.ApiError) as caught:
            api.Api(self._serve(200, b"hello")).get("/x")
        self.assertEqual((caught.exception.status, caught.exception.error, caught.exception.exit_code),
                         (200, "bd-lite server sent a body that is not JSON", 1))

    def test_an_error_status_with_a_json_list_is_an_api_error(self):
        with self.assertRaises(api.ApiError) as caught:
            api.Api(self._serve(500, b"[1]")).get("/x")
        self.assertEqual((caught.exception.status, caught.exception.error),
                         (500, "bd-lite server sent a body that is not JSON"))

    def test_closed_port_is_unreachable(self):
        with self.assertRaises(api.Unreachable) as caught:
            api.Api("http://127.0.0.1:9").get("/api/health")
        self.assertEqual(caught.exception.url, "http://127.0.0.1:9")

    def test_proxy_env_is_ignored(self):
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}):
            self.assertTrue(api.Api(self.url).get("/api/health")["ok"])


class ApiSchemeTest(TempHomeCase):
    def test_https_url_uses_https_connection_on_port_443(self):
        with mock.patch("http.client.HTTPSConnection") as https:
            https.return_value.getresponse.return_value.status = 200
            https.return_value.getresponse.return_value.read.return_value = b"{}"
            api.Api("https://tracker.example.ts.net").get("/api/health")
        self.assertEqual(https.call_args.args[:2], ("tracker.example.ts.net", 443))

    def test_bad_scheme_or_missing_host_is_refused_with_the_url(self):
        for url in ("ftp://127.0.0.1:8790", "127.0.0.1:8790", "http://"):
            with self.assertRaises(api.ApiError) as caught:
                api.Api(url).get("/api/health")
            self.assertIn("needs http:// or https://", caught.exception.error)
            self.assertIn(url, caught.exception.error)

    def test_connect_timeout_is_unreachable(self):
        with mock.patch("http.client.HTTPConnection.connect", side_effect=TimeoutError):
            with self.assertRaises(api.Unreachable):
                api.Api("http://127.0.0.1:8790").post("/api/x", {})

    def test_timeout_after_the_request_is_an_api_error_with_the_write_warning(self):
        with mock.patch("http.client.HTTPConnection.connect"), \
                mock.patch("http.client.HTTPConnection.request", side_effect=TimeoutError):
            with self.assertRaises(api.ApiError) as caught:
                api.Api("http://127.0.0.1:8790").post("/api/x", {})
        self.assertIn("the write may be saved", caught.exception.error)
