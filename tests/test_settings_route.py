import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bd_lite.server import update_check, writes
from bd_lite.server.api import Api
from bd_lite.server.db import Db


class SettingsRouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Db(Path(self.tmp) / "tracker.db")
        self.api = Api(self.db)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, body):
        return self.api.handle("POST", "/api/admin/settings", {}, {"X-BD-Lite": "1"}, json.dumps(body).encode())

    def settings(self):
        response = self.api.handle("GET", "/api/settings", {}, {}, b"")
        self.assertEqual(response.status, 200)
        return json.loads(response.body)

    def test_update_check_default_and_new_version(self):
        self.db.write(lambda conn: writes.set_setting(conn, "update_newest", "1.1.0"))
        with mock.patch.object(update_check, "VERSION", "1.0.0"):
            for editable in (True, False):
                with self.subTest(editable=editable), mock.patch.object(update_check, "is_editable", return_value=editable):
                    settings = self.settings()
                    self.assertEqual(settings["update_check"], not editable)
                    self.assertEqual(settings["new_version"], None if editable else "1.1.0")

    def test_update_check_on_and_off(self):
        for on in (True, False):
            with self.subTest(on=on):
                response = self.api.handle("POST", "/api/admin/update-check", {}, {"X-BD-Lite": "1"},
                                           json.dumps({"on": on}).encode())
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.body), {"update_check": on})
                self.assertEqual(self.settings()["update_check"], on)
                self.assertIsNone(self.settings()["new_version"])
                with self.db.read() as conn:
                    self.assertEqual(writes.get_setting(conn, "update_check"), "1" if on else "0")

    def test_update_check_rejects_non_bool(self):
        for on in ("true", 1, 0, None, [], {}):
            with self.subTest(on=on):
                response = self.api.handle("POST", "/api/admin/update-check", {}, {"X-BD-Lite": "1"},
                                           json.dumps({"on": on}).encode())
                self.assertEqual(response.status, 400)
                self.assertEqual(json.loads(response.body)["error"], "bad request: on must be true or false")
        with self.db.read() as conn:
            self.assertEqual(writes.get_setting(conn, "update_check"), "")

    def test_sets_board_actor_while_read_only(self):
        # A fresh DB has writable off, so this also proves the route works while read-only.
        response = self.post({"key": "board_actor", "value": "The User"})
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.body), {"key": "board_actor", "value": "The User"})
        with self.db.read() as conn:
            self.assertEqual(writes.get_setting(conn, "board_actor"), "The User")

    def test_refuses_other_keys(self):
        response = self.post({"key": "writable", "value": "1"})
        self.assertEqual(response.status, 400)
        self.assertIn("unknown setting: writable", json.loads(response.body)["error"])

    def test_refuses_empty_and_multi_line_values(self):
        for value in ("", "  ", "a\nb", "a\rb"):
            with self.subTest(value=value):
                self.assertEqual(self.post({"key": "board_actor", "value": value}).status, 400)

    def test_needs_the_header(self):
        response = self.api.handle("POST", "/api/admin/settings", {}, {}, b'{"key": "board_actor", "value": "x"}')
        self.assertEqual(response.status, 403)
