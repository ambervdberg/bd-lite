"""The optional server token: bind refusal, 401 without it, the client and server tools sending it."""

import contextlib
import io
import json
import threading
import urllib.error
import urllib.request
from unittest import mock

from helpers import ClientCase, DbCase, TempHomeCase

from bd_lite import services
from bd_lite.client import settings
from bd_lite.client.api import Api, ApiError
from bd_lite.server import auth, backup, paths, restore, serve

TOKEN = "s3cret-token"


def write_server_token(text: str) -> None:
    paths.token_file().parent.mkdir(parents=True, exist_ok=True)
    paths.token_file().write_text(text, encoding="utf-8")


class LoopbackTest(TempHomeCase):
    def test_loopback_names_and_addresses(self):
        for host in ("127.0.0.1", "127.8.9.10", "::1", "localhost"):
            self.assertTrue(auth.is_loopback(host), host)

    def test_every_other_host_is_the_network(self):
        for host in ("0.0.0.0", "::", "192.168.1.20", "100.64.0.1", "box.local", "localhost.evil.example", ""):
            self.assertFalse(auth.is_loopback(host), host)

    def test_network_bind_needs_a_token(self):
        with self.assertRaises(auth.BindRefused) as caught:
            auth.check_bind("0.0.0.0", "")
        self.assertIn(str(paths.token_file()), str(caught.exception))
        auth.check_bind("0.0.0.0", TOKEN)
        auth.check_bind("127.0.0.1", "")

    def test_read_token_strips_the_line_and_is_empty_without_a_file(self):
        self.assertEqual(auth.read_token(), "")
        write_server_token(f"  {TOKEN}\n")
        self.assertEqual(auth.read_token(), TOKEN)

    def test_presented_token_takes_only_a_bearer(self):
        self.assertEqual(auth.presented_token({"Authorization": f"bearer {TOKEN}"}), TOKEN)
        self.assertEqual(auth.presented_token({"Authorization": f"Basic {TOKEN}"}), "")
        self.assertEqual(auth.presented_token({}), "")

    def test_token_ok(self):
        self.assertTrue(auth.token_ok("", {}))
        self.assertTrue(auth.token_ok(TOKEN, {"Authorization": f"Bearer {TOKEN}"}))
        self.assertFalse(auth.token_ok(TOKEN, {"Authorization": "Bearer wrong"}))
        self.assertFalse(auth.token_ok(TOKEN, {"Authorization": "Bearer "}))
        self.assertFalse(auth.token_ok(TOKEN, {}))


class BindRefusalTest(DbCase):
    def test_make_server_refuses_a_network_host_before_it_binds(self):
        with mock.patch.object(serve.Server, "__init__", side_effect=AssertionError("must not bind")):
            with self.assertRaises(auth.BindRefused):
                serve.make_server(self.db, "0.0.0.0", 0)

    def test_serve_command_exits_2_on_a_network_host_without_a_token(self):
        err = io.StringIO()
        with mock.patch.object(serve, "make_server", wraps=serve.make_server) as made, \
                mock.patch.object(serve.Server, "serve_forever", side_effect=AssertionError("must not serve")), \
                contextlib.redirect_stderr(err):
            self.assertEqual(serve.main(["serve", "--host", "0.0.0.0", "--port", "0"]), 2)
        self.assertEqual(made.call_args.args[1:], ("0.0.0.0", 0, ""))
        self.assertIn("refusing to listen on 0.0.0.0 without a token", err.getvalue())

    def test_serve_command_passes_the_token_file_on(self):
        write_server_token(TOKEN + "\n")
        with mock.patch.object(serve, "make_server", side_effect=auth.BindRefused("stop here")) as made, \
                contextlib.redirect_stderr(io.StringIO()):
            serve.main(["serve", "--host", "127.0.0.1", "--port", "0"])
        self.assertEqual(made.call_args.args[1:], ("127.0.0.1", 0, TOKEN))


class TokenServerCase(DbCase):
    """A live server on loopback with TOKEN set, and the same token in the server token file."""

    def setUp(self):
        super().setUp()
        write_server_token(TOKEN)
        self.server = serve.make_server(self.db, "127.0.0.1", 0, TOKEN)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def request(self, method: str, path: str, body: dict | None = None, token: str | None = None):
        headers = {"X-BD-Lite": "1"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=10) as response:
                return response.status, json.loads(response.read()), response.headers
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read()), error.headers


class TokenApiTest(TokenServerCase):
    def test_reads_and_writes_without_the_token_are_401(self):
        create = {"actor": "x", "issues": [{"title": "t"}]}
        for method, path, body, token in (("GET", "/api/r/repo/list", None, None), ("GET", "/api/repos", None, "wrong"),
                                          ("POST", "/api/r/repo/create", create, None),
                                          ("POST", "/api/admin/writable", {"writable": False}, "wrong")):
            status, answer, headers = self.request(method, path, body, token)
            self.assertEqual(status, 401, path)
            self.assertEqual(answer["error"], "token missing or wrong: set token in config.json to the server token")
            self.assertEqual(headers["WWW-Authenticate"], 'Bearer realm="bd-lite"')
        # Nothing was written by the refused calls.
        self.assertEqual(self.request("GET", "/api/r/repo/list", token=TOKEN)[:2], (200, []))
        self.assertTrue(self.request("GET", "/api/health", token=TOKEN)[1]["writable"])

    def test_the_right_token_reads_and_writes(self):
        status, created, _ = self.request("POST", "/api/r/repo/create", {"actor": "x", "issues": [{"title": "t"}]},
                                          TOKEN)
        self.assertEqual(status, 200)
        status, listed, _ = self.request("GET", "/api/r/repo/list", token=TOKEN)
        self.assertEqual((status, [item["id"] for item in listed]), (200, [created[0]["id"]]))

    def test_health_without_the_token_says_only_that_it_is_up(self):
        self.assertEqual(self.request("GET", "/api/health")[:2], (200, {"ok": True, "auth": "token"}))
        status, health, _ = self.request("GET", "/api/health", token=TOKEN)
        self.assertEqual((status, health["home"]), (200, str(paths.server_home().resolve())))

    def test_host_check_still_runs_before_the_token(self):
        response = self.server.api.handle("GET", "/api/health", {}, {"Host": "evil.example",
                                                                     "Authorization": f"Bearer {TOKEN}"}, b"")
        self.assertEqual(response.status, 403)

    def test_client_api_sends_its_token(self):
        self.assertEqual(Api(self.url, TOKEN).get("/api/r/repo/list"), [])
        with self.assertRaises(ApiError) as caught:
            Api(self.url).get("/api/r/repo/list")
        self.assertEqual(caught.exception.status, 401)
        self.assertIn("token missing or wrong", caught.exception.error)

    def test_backup_asks_the_server_with_the_server_token(self):
        folder = backup.snapshot_from_server("2030-01-05", base_url=self.url)
        self.assertTrue((folder / "tracker.db").is_file())

    def test_restore_reads_the_server_home_with_the_server_token(self):
        self.assertEqual(restore.server_home_mismatch(self.url), "")

    def test_init_config_knows_its_own_token_server(self):
        self.assertTrue(services.own_server_answers(self.url))
        paths.token_file().unlink()
        self.assertFalse(services.own_server_answers(self.url))


class NoTokenServerTest(DbCase):
    def test_a_loopback_server_with_no_token_ignores_any_authorization(self):
        server = serve.make_server(self.db, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        response = server.api.handle("GET", "/api/r/repo/list", {}, {"Authorization": "Bearer anything"}, b"")
        self.assertEqual(response.status, 200)
        self.assertNotIn(b"auth", server.api.handle("GET", "/api/health", {}, {}, b"").body)


class TokenClientTest(ClientCase):
    def setUp(self):
        super().setUp()
        self.server.api.token = TOKEN

    def test_bd_sends_the_config_token(self):
        config = settings.config_home() / "config.json"
        out, err, code = self.bd("list")
        self.assertEqual(code, 1, (out, err))
        self.assertIn("token missing or wrong", err)
        config.write_text(json.dumps({"server_url": self.url, "real_bd": "", "token": f" {TOKEN} "}),
                          encoding="utf-8")
        self.assertEqual(settings.load_config().token, TOKEN)
        out, err, code = self.bd("create", "--title", "With a token")
        self.assertEqual(code, 0, err)
        out, err, code = self.bd("list")
        self.assertEqual(code, 0, err)
        self.assertIn("With a token", out)
