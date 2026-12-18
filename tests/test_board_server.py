"""The board's two server routes: the page itself and the settings the page reads."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bd_lite import VERSION
from bd_lite.server import board, writes
from bd_lite.server.api import Api
from bd_lite.server.db import Db

WRITE_HEADERS = {"X-BD-Lite": "1", "Content-Type": "application/json"}


def spec(title: str) -> dict:
    return {"title": title, "description": "", "acceptance_criteria": "", "design": "", "notes": "", "priority": 2,
            "issue_type": "task", "labels": [], "assignee": "", "parent": "", "ephemeral": False, "deps": [],
            "external_ref": ""}


class BoardRouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = Db(Path(self.tmp.name) / "tracker.db")
        self.api = Api(self.db)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def get(self, path: str):
        return self.api.handle("GET", path, {}, {}, b"")

    def post(self, path: str, body: dict):
        return self.api.handle("POST", path, {}, WRITE_HEADERS, json.dumps(body).encode("utf-8"))

    def test_board_is_html_with_frame_ancestors(self):
        self.db.write(lambda conn: writes.set_board_on(conn, True))
        origins = "http://127.0.0.1:8765 https://pc.tail1.ts.net:8443"
        with mock.patch.dict(os.environ, {"BD_LITE_FRAME_ANCESTORS": origins}):
            answer = self.get("/board")

        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.content_type, "text/html; charset=utf-8")
        self.assertEqual(answer.headers["Content-Security-Policy"],
                         "frame-ancestors 'self' http://127.0.0.1:8765 https://pc.tail1.ts.net:8443")
        page = answer.body.decode("utf-8")
        self.assertIn('const ALLOWED_PARENTS = ["http://127.0.0.1:8765", "https://pc.tail1.ts.net:8443"];', page)
        for placeholder in ("/*CSS*/", "/*MARKDOWN*/", "/*JS*/", "/*DRAG*/", "/*PARENTS*/"):
            self.assertNotIn(placeholder, page)

    def test_a_hostile_origin_cannot_close_the_script(self):
        page = board.render(["http://x</script><script>window.hacked=1</script>"])

        self.assertNotIn("</script><script>window.hacked", page)
        self.assertIn(r"http://x<\/script><script>window.hacked=1<\/script>", page)

    def test_default_frame_ancestors_are_self_only(self):
        self.db.write(lambda conn: writes.set_board_on(conn, True))
        with mock.patch.dict(os.environ):
            os.environ.pop("BD_LITE_FRAME_ANCESTORS", None)
            self.assertEqual(self.get("/board").headers["Content-Security-Policy"], "frame-ancestors 'self'")

    def test_settings_report_writable_actor_and_seq(self):
        self.db.write(lambda conn: writes.set_setting(conn, "update_check", "1"))
        self.assertEqual(json.loads(self.get("/api/settings").body),
                         {"board": False, "board_startup": False, "writable": False, "board_actor": "board", "beads_repos": [],
                          "new_version": None, "version": VERSION, "update_check": True, "seq": 0})

        self.db.write(lambda conn: writes.set_writable(conn, True))
        self.post("/api/admin/repos", {"name": "demo", "prefix": "dm"})
        self.post("/api/r/demo/create", {"actor": "t", "owner": "", "issues": [spec("One")]})

        settings = json.loads(self.get("/api/settings").body)
        self.assertTrue(settings["writable"])
        self.assertGreater(settings["seq"], 0)


if __name__ == "__main__":
    unittest.main()
