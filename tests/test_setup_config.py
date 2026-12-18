import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from bd_lite import services
from bd_lite.admin import cli, setup_config
from bd_lite.client import console, settings
from bd_lite.server import paths


class InitConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "cfg"
        self.env = mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(self.home),
                                                 "BD_LITE_HOME": str(self.tmp / "server")})
        self.env.start()
        # Tests never see the real ports of the PC they run on, so every port counts as free.
        free = mock.patch.object(setup_config, "_port_free", return_value=True)
        free.start()
        self.addCleanup(free.stop)
        self.real = self.tmp / "volta" / "bd.exe"
        self.real.parent.mkdir(parents=True)
        self.real.write_text("")

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self):
        return json.loads((self.home / "config.json").read_text(encoding="utf-8"))

    def _health_server(self, body: dict) -> str:
        """Use a local stub so ownership checks need no installed server."""
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                """Limit the stub to the health route used for ownership checks."""
                if self.path != "/api/health":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode("utf-8"))

            def log_message(self, *args):
                """Keep stub requests out of test output."""

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_a_program_that_does_not_speak_http_is_not_our_server(self):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            def answer():
                connection, _ = listener.accept()
                with connection:
                    connection.recv(4096)
                    connection.sendall(b"220 mail ready\r\n")

            thread = threading.Thread(target=answer, daemon=True)
            thread.start()
            self.assertFalse(services.own_server_answers(f"http://127.0.0.1:{listener.getsockname()[1]}"))
            thread.join(5)

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_new_token_config_is_private(self):
        setup_config.init_config(None, token="secret")
        self.assertEqual(stat.S_IMODE((self.home / "config.json").stat().st_mode), 0o600)

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_token_config_is_private_even_with_an_existing_temp_file(self):
        self.home.mkdir()
        temp = self.home / "config.tmp"
        temp.write_text("old")
        temp.chmod(0o644)
        setup_config.init_config(None, token="secret")
        config = self.home / "config.json"
        self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o600)
        self.assertEqual(self.config()["token"], "secret")
        setup_config.init_config(None, token="")
        self.assertEqual(self.config()["token"], "")

    def test_first_run_writes_config_and_beads_mode(self):
        setup_config.init_config(str(self.real))
        self.assertEqual(self.config(), {"real_bd": str(self.real), "server_url": "http://127.0.0.1:8790"})
        self.assertEqual((self.home / "mode").read_text(encoding="utf-8").strip(), "beads")

    def test_with_real_bd_there_is_no_note(self):
        lines = setup_config.init_config(str(self.real))
        self.assertNotIn(setup_config.NO_REAL_BD_NOTE, lines)

    def test_rerun_keeps_mode_and_server_url(self):
        setup_config.init_config(str(self.real), server_url="http://mini:8790")
        settings.write_mode("tracker")
        setup_config.init_config(str(self.real))
        self.assertEqual(self.config()["server_url"], "http://mini:8790")
        self.assertEqual(settings.read_mode(), "tracker")

    def test_refuses_bd_lite_own_bd(self):
        own = self.home / "bin" / "bd.exe"
        own.parent.mkdir(parents=True)
        own.write_text("")
        with self.assertRaises(setup_config.SetupError) as caught:
            setup_config.init_config(str(own))
        self.assertIn("bd-lite's own bd", str(caught.exception))
        self.assertFalse((self.home / "config.json").exists())

    def test_omitted_real_bd_keeps_the_earlier_one(self):
        setup_config.init_config(str(self.real))
        setup_config.init_config(None)
        self.assertEqual(self.config()["real_bd"], str(self.real))

    def test_no_real_bd_anywhere_notes_it_quietly_and_picks_tracker(self):
        # A user who never installed beads gets bd-lite on its own, with no warning.
        lines = setup_config.init_config(None)
        self.assertEqual(self.config(), {"server_url": "http://127.0.0.1:8790"})
        self.assertIn("no beads bd found, bd-lite runs on its own", lines)
        self.assertFalse(any("warning" in line for line in lines))
        self.assertIn("mode: tracker (new)", lines)
        self.assertEqual(settings.read_mode(), "tracker")
        with mock.patch.object(console, "out"):
            self.assertEqual(cli.main(["init-config"]), 0)

    def test_a_path_that_does_not_exist_fails(self):
        with self.assertRaises(setup_config.SetupError):
            setup_config.init_config(str(self.tmp / "nope" / "bd.exe"))

    def test_broken_config_json_fails_and_is_left_alone(self):
        self.home.mkdir()
        (self.home / "config.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(setup_config.SetupError):
            setup_config.init_config(str(self.real))
        self.assertEqual((self.home / "config.json").read_text(encoding="utf-8"), "{broken")

    def test_roots_are_saved_absolute_and_kept_on_a_rerun(self):
        lines = setup_config.init_config(str(self.real), roots=f"{self.tmp / 'a'}{os.pathsep}{self.tmp / 'b'}")
        saved = [str((self.tmp / "a").resolve()), str((self.tmp / "b").resolve())]
        self.assertEqual(saved, self.config()["roots"])
        self.assertIn("roots " + os.pathsep.join(saved), lines[0])
        setup_config.init_config(str(self.real))
        self.assertEqual(saved, self.config()["roots"])
        self.assertEqual(tuple(saved), settings.load_config().roots)

    def test_cli_saves_roots(self):
        with mock.patch.object(console, "out"), mock.patch.object(console, "err"):
            self.assertEqual(cli.main(["init-config", "--real-bd", str(self.real), "--roots", str(self.tmp)]), 0)
        self.assertEqual([str(self.tmp.resolve())], self.config()["roots"])

    def test_cli_runs_init_config(self):
        with mock.patch.object(console, "out"), mock.patch.object(console, "err"):
            self.assertEqual(cli.main(["init-config", "--real-bd", str(self.real)]), 0)
            self.assertEqual(self.config()["real_bd"], str(self.real))
            self.assertEqual(cli.main(["init-config", "--real-bd", str(self.tmp / "nope")]), 1)

    def test_config_that_is_not_an_object_fails_and_is_left_alone(self):
        self.home.mkdir()
        for text in ("[]", "3"):
            with self.subTest(text=text):
                (self.home / "config.json").write_text(text, encoding="utf-8")
                with self.assertRaises(setup_config.SetupError) as caught:
                    setup_config.init_config(str(self.real))
                self.assertIn("not a JSON object", str(caught.exception))
                with mock.patch.object(console, "err"):
                    self.assertEqual(cli.main(["init-config"]), 1)
                self.assertEqual((self.home / "config.json").read_text(encoding="utf-8"), text)

    def test_real_bd_is_stored_absolute(self):
        previous = Path.cwd()
        os.chdir(self.real.parent)
        self.addCleanup(os.chdir, previous)
        setup_config.init_config("bd.exe")
        self.assertEqual(self.config()["real_bd"], str(self.real.resolve()))

    def test_beads_mode_without_real_bd_switches_to_tracker(self):
        settings.write_mode("beads")
        lines = setup_config.init_config(None)
        self.assertEqual("tracker", settings.read_mode())
        self.assertEqual(1, sum("switched" in line for line in lines))

    def test_beads_mode_with_real_bd_stays(self):
        setup_config.init_config(str(self.real))
        lines = setup_config.init_config(None)
        self.assertEqual("beads", settings.read_mode())
        self.assertTrue(any("beads (kept)" in line for line in lines))

    def test_wanted_mode_is_used_for_a_new_mode_file(self):
        setup_config.init_config(str(self.real), mode="tracker")
        self.assertEqual("tracker", settings.read_mode())

    def test_wanted_beads_without_real_bd_becomes_tracker(self):
        setup_config.init_config(None, mode="beads")
        self.assertEqual("tracker", settings.read_mode())

    def test_wanted_mode_does_not_change_a_saved_mode(self):
        settings.write_mode("beads")
        setup_config.init_config(str(self.real), mode="tracker")
        self.assertEqual("beads", settings.read_mode())

    def test_token_is_saved_and_kept_when_omitted(self):
        setup_config.init_config(None, server_url="http://mini:8790", token="secret")
        setup_config.init_config(None)
        self.assertEqual("secret", self.config()["token"])

    def test_tracker_mode_is_kept_without_real_bd(self):
        settings.write_mode("tracker")
        setup_config.init_config(None)
        self.assertEqual("tracker", settings.read_mode())

    def test_first_install_takes_the_next_port_when_8790_is_held(self):
        # Another user's server holds 8790, so this user's server gets the next free port.
        taken = {8790}
        with mock.patch.object(setup_config, "_port_free", side_effect=lambda port: port not in taken):
            setup_config.init_config(str(self.real))
        self.assertEqual("http://127.0.0.1:8791", self.config()["server_url"])

    def test_saved_loopback_url_is_kept_without_network_when_port_is_free(self):
        setup_config.init_config(str(self.real), server_url="http://127.0.0.1:8793")
        with mock.patch("urllib.request.urlopen") as request:
            setup_config.init_config(str(self.real))
        request.assert_not_called()
        self.assertEqual("http://127.0.0.1:8793", self.config()["server_url"])

    def test_saved_port_is_kept_even_when_it_is_taken_by_this_users_server(self):
        url = self._health_server({"home": str(paths.server_home().resolve())})
        setup_config.init_config(str(self.real), server_url=url)
        with mock.patch.object(setup_config, "_port_free", return_value=False):
            setup_config.init_config(str(self.real))
        self.assertEqual(url, self.config()["server_url"])

    def test_saved_loopback_url_moves_when_another_users_server_holds_port(self):
        url = self._health_server({"home": str(self.tmp / "other-user")})
        setup_config.init_config(str(self.real), server_url=url)
        with mock.patch.object(setup_config, "_port_free", side_effect=lambda port: port == 8791):
            setup_config.init_config(str(self.real))
        self.assertEqual("http://127.0.0.1:8791", self.config()["server_url"])

    def test_saved_loopback_url_moves_when_nothing_answers(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved:
            reserved.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{reserved.getsockname()[1]}"
            setup_config.init_config(str(self.real), server_url=url)
            with mock.patch.object(setup_config, "_port_free", side_effect=lambda port: port == 8791):
                setup_config.init_config(str(self.real))
        self.assertEqual("http://127.0.0.1:8791", self.config()["server_url"])

    def test_saved_loopback_url_moves_when_health_has_no_home(self):
        url = self._health_server({"ok": True})
        setup_config.init_config(str(self.real), server_url=url)
        with mock.patch.object(setup_config, "_port_free", side_effect=lambda port: port == 8791):
            setup_config.init_config(str(self.real))
        self.assertEqual("http://127.0.0.1:8791", self.config()["server_url"])

    def test_saved_remote_url_is_kept_when_port_is_taken(self):
        setup_config.init_config(str(self.real), server_url="http://mini:8790")
        with mock.patch.object(setup_config, "_port_free", return_value=False) as free:
            setup_config.init_config(str(self.real))
        free.assert_not_called()
        self.assertEqual("http://mini:8790", self.config()["server_url"])

    def test_explicit_server_url_wins_over_a_fresh_port(self):
        with mock.patch.object(setup_config, "_port_free", return_value=False):
            setup_config.init_config(str(self.real), server_url="http://mini:8790")
        self.assertEqual("http://mini:8790", self.config()["server_url"])

    def test_no_free_port_in_range_fails_and_writes_nothing(self):
        with mock.patch.object(setup_config, "_port_free", return_value=False):
            with self.assertRaises(setup_config.SetupError) as caught:
                setup_config.init_config(str(self.real))
        self.assertIn("no free port from 8790 to 8889", str(caught.exception))
        self.assertFalse((self.home / "config.json").exists())

    def test_first_setup_marker_is_written_with_config_and_removed_at_finish(self):
        self.assertTrue(setup_config.first_setup({}))
        setup_config.init_config(None, setup_unfinished=True)
        self.assertTrue(self.config()["setup_unfinished"])
        self.assertTrue(setup_config.first_setup(self.config()))
        setup_config.mark_setup_unfinished(False)
        self.assertNotIn("setup_unfinished", self.config())
        self.assertFalse(setup_config.first_setup(self.config()))

    def test_rerun_does_not_set_first_setup_marker(self):
        setup_config.init_config(None)
        self.assertFalse(setup_config.first_setup(self.config()))
        setup_config.init_config(None)
        self.assertNotIn("setup_unfinished", self.config())

    def test_loopback_tunnel_keeps_its_url_without_a_port_or_ownership_check(self):
        url = "http://127.0.0.1:8899"
        setup_config.init_config(None, server_url=url, server_elsewhere=True)
        with mock.patch.object(setup_config, "_port_free", side_effect=AssertionError("port checked")), \
                mock.patch.object(services, "own_server_answers", side_effect=AssertionError("server checked")):
            setup_config.init_config(None)
        self.assertEqual(self.config()["server_url"], url)
        self.assertFalse(setup_config.runs_server_here(self.config()))

    def test_server_location_rule(self):
        for url, elsewhere, here in (("http://127.0.0.1:8790", False, True),
                                     ("http://localhost:8790", False, True),
                                     ("http://[::1]:8790", False, True),
                                     ("http://127.0.0.1:9000", True, False),
                                     ("https://remote.example", False, False)):
            with self.subTest(url=url, elsewhere=elsewhere):
                self.assertEqual(setup_config.runs_server_here({"server_url": url, "server_elsewhere": elsewhere}), here)


class PortFreeTest(unittest.TestCase):
    def _time_wait_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            with socket.create_connection(("127.0.0.1", port)) as client:
                accepted, _ = listener.accept()
                # Closing the server side first leaves TIME_WAIT on the listener port.
                accepted.close()
                self.assertEqual(client.recv(1), b"")
        return port

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "TIME_WAIT reuse is Unix-only")
    def test_port_free_sees_time_wait_as_free(self):
        self.assertTrue(setup_config._port_free(self._time_wait_port()))

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "TIME_WAIT reuse is Unix-only")
    def test_init_config_keeps_saved_time_wait_port(self):
        port = self._time_wait_port()
        url = f"http://127.0.0.1:{port}"
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "cfg"
            with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(home),
                                              "BD_LITE_HOME": str(Path(tmp) / "server")}):
                setup_config.init_config(None, server_url=url)
                with mock.patch.object(services, "own_server_answers", return_value=False), \
                        mock.patch.object(setup_config, "pick_port", side_effect=AssertionError("saved port moved")):
                    setup_config.init_config(None)
                self.assertEqual(settings.load_config().server_url, url)

    def test_port_free_sees_a_live_listener(self):
        # The real check, not the patched one from InitConfigTest: an ephemeral port this test owns.
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        self.assertFalse(setup_config._port_free(port))
        listener.close()
        self.assertTrue(setup_config._port_free(port))
