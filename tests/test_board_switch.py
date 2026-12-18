"""The saved board switch gates pages while API access stays available."""

import json

from helpers import DbCase

from bd_lite.server import writes
from bd_lite.server.api import Api
from bd_lite.server.db import Db


class BoardSwitchTest(DbCase):
    def request(self, method, path, body=None, token="", authenticated=True, query=None):
        headers = {"X-BD-Lite": "1"}
        if token and authenticated:
            headers["Authorization"] = f"Bearer {token}"
        return Api(self.db, token).handle(method, path, query or {}, headers, json.dumps(body).encode())

    def reopen(self):
        path = self.db.path
        self.db.close()
        self.db = Db(path)
        self.addCleanup(self.db.close)

    def test_fresh_database_is_off(self):
        with self.db.read() as conn:
            self.assertFalse(writes.is_board_on(conn))
        for path in ("/api/settings", "/api/health"):
            response = self.request("GET", path)
            self.assertEqual(response.status, 200)
            self.assertIs(json.loads(response.body)["board"], False)
            self.assertIs(json.loads(response.body)["board_startup"], False)

    def assert_board_state(self, board, startup):
        with self.db.read() as conn:
            self.assertEqual(writes.get_setting(conn, "board"), "1" if board else "0")
            self.assertEqual(writes.get_setting(conn, "board_startup"), "1" if startup else "0")

    def test_fresh_start_saves_off(self):
        self.db.write(writes.apply_board_startup)
        self.assert_board_state(False, False)

    def test_upgrade_saved_on_becomes_startup_on(self):
        self.db.write(lambda c: writes.set_board_on(c, True))
        self.db.write(writes.apply_board_startup)
        self.assert_board_state(True, True)

    def test_upgrade_saved_off_becomes_startup_off(self):
        self.db.write(lambda c: writes.set_board_on(c, False))
        self.db.write(writes.apply_board_startup)
        self.assert_board_state(False, False)

    def test_second_start_keeps_saved_startup_choice(self):
        self.db.write(lambda c: writes.set_board_on(c, True))
        self.db.write(writes.apply_board_startup)
        self.db.write(lambda c: writes.set_board_startup(c, False))
        self.db.write(writes.apply_board_startup)
        self.assert_board_state(False, False)

    def test_stop_with_startup_on_restarts_on(self):
        self.request("POST", "/api/admin/board-startup", {"startup": True})
        self.db.write(writes.apply_board_startup)
        self.request("POST", "/api/admin/board", {"board": False})
        self.reopen()
        self.db.write(writes.apply_board_startup)
        self.assert_board_state(True, True)

    def test_start_with_startup_off_restarts_off(self):
        self.request("POST", "/api/admin/board-startup", {"startup": False})
        self.request("POST", "/api/admin/board", {"board": True})
        self.reopen()
        self.db.write(writes.apply_board_startup)
        self.assert_board_state(False, False)

    def test_startup_changes_leave_served_board_unchanged(self):
        for board in (True, False):
            self.db.write(lambda c: writes.set_board_on(c, board))
            for startup in (True, False):
                response = self.request("POST", "/api/admin/board-startup", {"startup": startup})
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.body), {"board_startup": startup})
                self.assert_board_state(board, startup)

    def test_startup_route_validates_boolean_with_writes_off(self):
        self.db.write(lambda c: writes.set_writable(c, False))
        self.assertEqual(self.request("POST", "/api/admin/board-startup", {"startup": True}).status, 200)
        for body in ({}, {"startup": "true"}, {"startup": 1}, {"startup": 0},
                     {"startup": None}, {"startup": []}, {"startup": {}}):
            response = self.request("POST", "/api/admin/board-startup", body)
            self.assertEqual(response.status, 400)
            self.assertEqual(json.loads(response.body)["error"], "bad request: startup must be true or false")

    def test_health_and_settings_report_independent_board_fields(self):
        self.db.write(lambda c: writes.set_board_startup(c, True))
        for path in ("/api/health", "/api/settings"):
            saved = json.loads(self.request("GET", path).body)
            self.assertIs(saved["board"], False)
            self.assertIs(saved["board_startup"], True)

    def test_upgrade_defaults_to_off(self):
        self.db.write(lambda c: c.execute("DELETE FROM settings WHERE key = 'board'"))
        self.reopen()
        with self.db.read() as conn:
            self.assertFalse(writes.is_board_on(conn))
            self.assertEqual(writes.get_setting(conn, "board"), "0")

    def test_database_reopen_keeps_current_board_state(self):
        self.assertEqual(self.request("POST", "/api/admin/board", {"board": True}).status, 200)
        self.reopen()
        with self.db.read() as conn:
            self.assertTrue(writes.is_board_on(conn))

    def test_switch_works_with_writes_off_and_validates_boolean(self):
        self.db.write(lambda c: writes.set_writable(c, False))
        for on in (True, False):
            response = self.request("POST", "/api/admin/board", {"board": on})
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.body), {"board": on})
        for value in ("true", 1, 0, None, [], {}):
            response = self.request("POST", "/api/admin/board", {"board": value})
            self.assertEqual(response.status, 400)
            self.assertEqual(json.loads(response.body)["error"], "bad request: board must be true or false")
        self.assertEqual(self.request("POST", "/api/admin/board", {}).status, 400)

    def test_off_pages_ignore_token_and_keep_api_working(self):
        for token in ("", "secret"):
            for authenticated in (True, False):
                for path in ("/board", "/board/login"):
                    response = self.request("GET", path, token=token, authenticated=authenticated,
                                            query={"token": ["x"]})
                    self.assertEqual(response.status, 404)
                    self.assertEqual(response.content_type, "text/html; charset=utf-8")
                    self.assertIn(b"bd-lite board start", response.body)
                    self.assertIn(b"bd-lite board startup on", response.body)
                    self.assertNotIn(b"<script", response.body)
            for path in ("/api/health", "/api/settings", "/api/repos"):
                self.assertEqual(self.request("GET", path, token=token).status, 200)
        response = self.request("GET", "/api/health", token="secret", authenticated=False)
        self.assertEqual(json.loads(response.body), {"ok": True, "auth": "token"})

    def test_on_pages_keep_board_and_login_behavior(self):
        self.db.write(lambda c: writes.set_board_on(c, True))
        self.assertEqual(self.request("GET", "/board").status, 200)
        self.assertEqual(self.request("GET", "/board/login").status, 303)
        self.assertEqual(self.request("GET", "/board", token="secret", authenticated=False).status, 401)
        self.assertEqual(self.request("GET", "/board/login", token="secret").status, 401)
        response = self.request("GET", "/board/login", token="secret", query={"token": ["secret"]})
        self.assertEqual(response.status, 303)
