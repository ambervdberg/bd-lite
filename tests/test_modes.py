"""Per repo modes: the server holds them, writes follow them, and the client caches them for 30 s."""

import json
import sqlite3
import sys
from unittest import mock

from helpers import ClientCase, ServerCase, TempHomeCase

from bd_lite.client import modes, passthrough, settings
from bd_lite.client.api import Api
from bd_lite.server import paths, schema, writes
from bd_lite.server.db import Db


class ServerModesTest(ServerCase):
    def test_new_repos_are_tracker_and_the_default_is_tracker(self):
        self.assertEqual((200, {"default": "tracker", "repos": {"repo": "tracker"}}), self.call("GET", "/api/modes"))

    def test_admin_mode_sets_repos_and_the_default_in_one_write(self):
        status, body = self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}, "default": "beads"})
        self.assertEqual((200, {"default": "beads", "repos": {"repo": "beads"}}), (status, body))

    def test_admin_mode_refuses_an_unknown_repo_and_changes_nothing(self):
        status, body = self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads", "ghost": "beads"},
                                                             "default": "beads"})
        self.assertEqual((404, "no repo named ghost"), (status, body["error"]))
        self.assertEqual({"default": "tracker", "repos": {"repo": "tracker"}}, self.call("GET", "/api/modes")[1])

    def test_admin_mode_refuses_an_unknown_mode(self):
        status, body = self.call("POST", "/api/admin/mode", {"default": "dolt"})
        self.assertEqual((400, "unknown mode: 'dolt'"), (status, body["error"]))

    def test_admin_mode_works_while_writes_are_off(self):
        self.db.write(lambda conn: writes.set_writable(conn, False))
        self.assertEqual(200, self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})[0])

    def test_a_write_to_a_beads_repo_is_refused_with_the_mode(self):
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        status, body = self.call("POST", "/api/r/repo/create", {"actor": "t", "owner": "", "issues": [{"title": "x"}]})
        self.assertEqual((409, {"mode": "beads"}), (status, body["json"]))

    def test_other_repos_stay_writable(self):
        self.call("POST", "/api/admin/repos", {"name": "other", "prefix": "ot"})
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        status, _ = self.call("POST", "/api/r/other/create", {"actor": "t", "owner": "", "issues": [{"title": "x"}]})
        self.assertEqual(200, status)

    def test_reads_of_a_beads_repo_still_work(self):
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.assertEqual(200, self.call("GET", "/api/r/repo/list")[0])

    def test_writes_off_answers_409_before_an_unknown_repo_404(self):
        # A 404 would send bd to beads during a switch, and that write would be lost.
        self.db.write(lambda conn: writes.set_writable(conn, False))
        status, body = self.call("POST", "/api/r/ghost/create", {"actor": "t", "owner": "", "issues": [{"title": "x"}]})
        self.assertEqual(409, status, body)

    def test_settings_list_the_beads_repos_for_the_board(self):
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.assertEqual(["repo"], self.call("GET", "/api/settings")[1]["beads_repos"])

    def test_re_adding_a_repo_keeps_its_mode(self):
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.call("POST", "/api/admin/repos", {"name": "repo", "prefix": "gx"})
        self.assertEqual({"repo": "beads"}, self.call("GET", "/api/modes")[1]["repos"])


class ModeMigrationTest(TempHomeCase):
    def _schema_2_db(self, writable: str) -> None:
        paths.db_path().parent.mkdir(parents=True, exist_ok=True)
        old = sqlite3.connect(paths.db_path())
        old.executescript("CREATE TABLE repos(name TEXT PRIMARY KEY, prefix TEXT NOT NULL UNIQUE);"
                          "CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
                          "INSERT INTO repos VALUES ('repo', 'gx');"
                          f"INSERT INTO settings VALUES ('writable', '{writable}'), ('board_actor', 'board');")
        old.execute("PRAGMA user_version = 2")
        old.commit()
        old.close()

    def _modes(self) -> tuple[str, dict]:
        db = Db(paths.db_path())
        self.addCleanup(db.close)
        with db.read() as conn:
            self.assertEqual(schema.SCHEMA_VERSION, conn.execute("PRAGMA user_version").fetchone()[0])
            return writes.default_mode(conn), writes.repo_modes(conn)

    def test_a_writable_tracker_starts_in_tracker_mode(self):
        self._schema_2_db("1")
        self.assertEqual(("tracker", {"repo": "tracker"}), self._modes())

    def test_a_read_only_tracker_was_in_beads_mode(self):
        self._schema_2_db("0")
        self.assertEqual(("beads", {"repo": "beads"}), self._modes())


class ClientCacheTest(ServerCase):
    def setUp(self):
        super().setUp()
        self.api = Api(self.url)

    def test_the_first_call_asks_the_server_and_saves_the_cache(self):
        self.assertEqual("tracker", modes.mode_for("repo", self.api, now=1000.0))
        self.assertEqual({"repo": "tracker"}, modes.read_cache()["repos"])

    def test_a_young_cache_answers_without_the_server(self):
        modes.mode_for("repo", self.api, now=1000.0)
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.assertEqual("tracker", modes.mode_for("repo", self.api, now=1000.0 + modes.CACHE_SECONDS - 1))

    def test_an_old_cache_is_fetched_again(self):
        modes.mode_for("repo", self.api, now=1000.0)
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.assertEqual("beads", modes.mode_for("repo", self.api, now=1000.0 + modes.CACHE_SECONDS))

    def test_an_unknown_repo_and_no_repo_get_the_default(self):
        self.call("POST", "/api/admin/mode", {"default": "beads"})
        self.assertEqual(("beads", "beads"), (modes.mode_for("ghost", self.api), modes.mode_for(None, self.api)))

    def test_a_cache_for_another_server_is_not_used(self):
        modes.mode_for("repo", self.api, now=1000.0)
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        other = Api(self.url + "/")  # base_url drops the slash, so build one that differs
        other.base_url = self.url.replace("127.0.0.1", "localhost")
        self.assertEqual("beads", modes.mode_for("repo", other, now=1001.0))

    def test_server_down_uses_the_last_cache_of_any_age(self):
        modes.mode_for("repo", self.api, now=1000.0)
        down = Api("http://127.0.0.1:1")
        cache = modes.read_cache()
        cache["server_url"] = down.base_url
        modes.cache_path().write_text(json.dumps(cache), encoding="utf-8")
        settings.write_mode("beads")
        self.assertEqual("tracker", modes.mode_for("repo", down, now=999999.0))

    def test_server_down_and_no_cache_uses_the_mode_file(self):
        settings.write_mode("beads")
        self.assertEqual("beads", modes.mode_for("repo", Api("http://127.0.0.1:1")))

    def test_a_broken_cache_counts_as_none(self):
        settings.config_home().mkdir(parents=True, exist_ok=True)
        modes.cache_path().write_text("{not json", encoding="utf-8")
        self.assertIsNone(modes.read_cache())
        self.assertEqual("tracker", modes.mode_for("repo", self.api))


class ClientHandoffTest(ClientCase):
    def setUp(self):
        super().setUp()
        (settings.config_home() / "config.json").write_text(
            json.dumps({"server_url": self.url, "real_bd": sys.executable}), encoding="utf-8")
        self.handed = []
        patch = mock.patch.object(passthrough, "run_real_bd", lambda args, real_bd: self.handed.append(args) or 7)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_beads_repo_goes_to_beads_before_the_parse(self):
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.assertEqual(7, self.bd("gate", "list")[2])
        self.assertEqual([["gate", "list"]], self.handed)

    def test_a_409_beads_answer_refreshes_the_cache_and_hands_the_call_to_beads(self):
        self.bd("list")  # caches tracker
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        self.assertEqual(7, self.bd("create", "--title", "x")[2])
        self.assertEqual([["create", "--title", "x"]], self.handed)
        self.assertEqual("beads", modes.read_cache()["repos"]["repo"])

    def test_without_a_beads_bd_the_409_shows_the_server_message(self):
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": self.url, "real_bd": ""}),
                                                             encoding="utf-8")
        self.bd("list")
        self.call("POST", "/api/admin/mode", {"repos": {"repo": "beads"}})
        _, err, code = self.bd("create", "--title", "x")
        self.assertEqual((1, "Error: repo is in beads mode, bd-lite does not take writes for it\n"), (code, err))
        self.assertEqual([], self.handed)

    def test_the_c_folder_picks_the_repo_for_the_mode(self):
        (self.tmp / "other" / ".git").mkdir(parents=True)
        self.call("POST", "/api/admin/repos", {"name": "other", "prefix": "ot"})
        self.call("POST", "/api/admin/mode", {"repos": {"other": "beads"}})
        self.assertEqual(7, self.bd("-C", str(self.tmp / "other"), "list")[2])
        self.assertEqual(0, self.bd("list")[2])
        self.assertEqual(1, len(self.handed))
