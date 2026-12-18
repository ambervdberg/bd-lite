from unittest import mock

from helpers import TempHomeCase

from bd_lite.server import errors, ids, paths
from bd_lite.server.db import Db


def _insert(conn, issue_id):
    conn.execute("INSERT INTO issues(id, prefix, title, created_at, updated_at) VALUES (?, 'gx', 't', 'x', 'x')", (issue_id,))


class IdsTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.db = Db(paths.db_path())
        self.addCleanup(self.db.close)

    def test_new_id_is_prefix_and_three_base36(self):
        new = self.db.write(lambda c: ids.new_id(c, "gx"))
        self.assertRegex(new, r"^gx-[0-9a-z]{3}$")

    def test_ephemeral_id_is_a_wisp(self):
        new = self.db.write(lambda c: ids.new_id(c, "gx", ephemeral=True))
        self.assertRegex(new, r"^gx-wisp-[0-9a-z]{3}$")

    def test_clash_grows_the_suffix(self):
        self.db.write(lambda c: _insert(c, "gx-aaa"))
        with mock.patch("bd_lite.server.ids.secrets.choice", return_value="a"):
            new = self.db.write(lambda c: ids.new_id(c, "gx"))
        self.assertEqual(new, "gx-aaaa")

    def test_child_ids_count_up(self):
        self.db.write(lambda c: _insert(c, "gx-4id"))
        self.assertEqual(self.db.write(lambda c: ids.child_id(c, "gx-4id")), "gx-4id.1")
        self.db.write(lambda c: _insert(c, "gx-4id.1"))
        self.db.write(lambda c: _insert(c, "gx-4id.1.1"))
        self.assertEqual(self.db.write(lambda c: ids.child_id(c, "gx-4id")), "gx-4id.2")


class ErrorsTest(TempHomeCase):
    def test_read_only_is_409_with_the_spec_text(self):
        error = errors.ReadOnly()
        self.assertEqual(error.status, 409)
        self.assertEqual(error.message, "tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on")

    def test_not_found_names_the_id(self):
        error = errors.NotFound("gx-zzz")
        self.assertEqual(error.message, 'no issue found matching "gx-zzz"')
        self.assertEqual(error.status, 404)
        self.assertEqual(error.exit_code, 1)
