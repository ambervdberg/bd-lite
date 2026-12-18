"""The Origin check on writes: the board's own page and tools pass, other pages are refused."""

import json
import os
from unittest import mock

from helpers import DbCase

from bd_lite.server import serve

CREATE = json.dumps({"actor": "board", "issues": [{"title": "t"}]}).encode("utf-8")


class OriginTest(DbCase):
    def setUp(self):
        super().setUp()
        server = serve.make_server(self.db, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.api = server.api

    def write(self, headers: dict):
        return self.api.handle("POST", "/api/r/repo/create", {}, {"X-BD-Lite": "1", **headers}, CREATE)

    def test_no_origin_passes_since_bd_sends_none(self):
        self.assertEqual(self.write({"Host": "127.0.0.1:8790"}).status, 200)
        self.assertEqual(self.write({}).status, 200)

    def test_the_board_page_on_its_own_host_passes(self):
        for host in ("127.0.0.1:8790", "localhost:8790", "[::1]:8790"):
            self.assertEqual(self.write({"Host": host, "Origin": f"http://{host}"}).status, 200, host)

    def test_other_origins_are_refused(self):
        for origin in ("http://evil.example", "http://127.0.0.1:3000", "http://localhost:8790", "null",
                       "file://", "ftp://127.0.0.1:8790", "http://127.0.0.1:8790.evil.example"):
            response = self.write({"Host": "127.0.0.1:8790", "Origin": origin})
            self.assertEqual(response.status, 403, origin)
            self.assertEqual(json.loads(response.body)["error"], f"origin not allowed: {origin}")

    def test_a_refused_write_saves_nothing(self):
        self.write({"Host": "127.0.0.1:8790", "Origin": "http://evil.example"})
        response = self.api.handle("GET", "/api/r/repo/list", {}, {}, b"")
        self.assertEqual(json.loads(response.body), [])

    def test_admin_writes_get_the_check_too(self):
        response = self.api.handle("POST", "/api/admin/writable", {}, {"X-BD-Lite": "1", "Host": "127.0.0.1:8790",
                                                                       "Origin": "http://evil.example"},
                                   b'{"writable": false}')
        self.assertEqual(response.status, 403)

    def test_tailscale_serve_origin_passes_on_the_allowed_name(self):
        with mock.patch.dict(os.environ, {"BD_LITE_ALLOWED_HOSTS": "box.tail1.ts.net"}):
            # tailscale serve passes the name on as the Host, with or without the tailnet port.
            for host in ("box.tail1.ts.net", "box.tail1.ts.net:2443"):
                response = self.write({"Host": host, "Origin": "https://box.tail1.ts.net:2443"})
                self.assertEqual(response.status, 200, host)
            refused = self.write({"Host": "box.tail1.ts.net", "Origin": "https://other.tail1.ts.net"})
            self.assertEqual(refused.status, 403)

    def test_a_write_with_a_foreign_host_is_refused_even_from_its_own_origin(self):
        # A DNS rebinding page reaches 127.0.0.1 under its own name, so Origin and Host match and only the Host
        # check stops it.
        response = self.write({"Host": "rebind.evil.example:8790", "Origin": "http://rebind.evil.example:8790"})
        self.assertEqual((response.status, json.loads(response.body)["error"]),
                         (403, "host not allowed: rebind.evil.example:8790"))
        self.assertEqual(json.loads(self.api.handle("GET", "/api/r/repo/list", {}, {}, b"").body), [])

    def test_reads_ignore_the_origin(self):
        response = self.api.handle("GET", "/api/repos", {}, {"Origin": "http://evil.example"}, b"")
        self.assertEqual(response.status, 200)
