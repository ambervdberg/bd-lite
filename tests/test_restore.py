import io
import os
import sqlite3
from contextlib import redirect_stderr
from unittest import mock

from bd_lite import services
from bd_lite.client.api import Unreachable
from bd_lite.server import backup, paths, restore, serve, writes
from bd_lite.server.db import Db
from helpers import TempHomeCase

STAMP = "20300109-033000"


class RestoreCase(TempHomeCase):
    """A live tracker.db with two issues and a backup of it taken when it had one."""

    def setUp(self):
        super().setUp()
        db = Db(paths.db_path())
        db.write(lambda c: writes.add_repo(c, "repo", "gx"))
        db.write(lambda c: writes.create(c, "gx", "Claude", "", {"title": "In the backup"}))
        self.folder = self.tmp / "snap" / "2030-01-09"
        with db.read() as conn:
            backup.write_snapshot(conn, self.folder)
        db.write(lambda c: writes.create(c, "gx", "Claude", "", {"title": "After the backup"}))
        db.close()
        self.events = []
        # No test reaches a real server: the health check finds nothing listening.
        api = mock.patch.object(restore, "Api")
        self.api = api.start()
        self.addCleanup(api.stop)
        self.api.return_value.get.side_effect = Unreachable("http://127.0.0.1:1")

    def run_restore(self, argument, **kwargs) -> int:
        kwargs.setdefault("stop", lambda: self.events.append("stop"))
        kwargs.setdefault("start", lambda: self.events.append("start"))
        kwargs.setdefault("ask", lambda prompt: "y")
        kwargs.setdefault("check_service", lambda: "")
        return restore.main(str(argument), url="http://127.0.0.1:1", stamp=STAMP, **kwargs)

    def live_titles(self) -> list[str]:
        with sqlite3.connect(paths.db_path()) as conn:
            return [row[0] for row in conn.execute("SELECT title FROM issues ORDER BY title")]


class CheckTest(RestoreCase):
    def test_a_good_backup_shows_schema_and_counts(self):
        info = restore.check_backup(self.folder / "tracker.db")
        self.assertEqual(info.counts["issues"], 1)
        self.assertEqual(info.counts["repos"], 1)
        self.assertEqual(info.repos, [("repo", 1)])
        self.assertIn("issues: 1", restore.describe(info))

    def test_the_check_leaves_no_files_next_to_the_backup(self):
        restore.check_backup(self.folder / "tracker.db")
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["repo.jsonl", "tracker.db"])

    def test_bad_files_are_refused(self):
        text = self.tmp / "notes.txt"
        text.write_text("not a database " * 100, encoding="utf-8")
        empty = self.tmp / "empty.db"
        sqlite3.connect(empty).close()
        other = self.tmp / "other.db"
        with sqlite3.connect(other) as conn:
            conn.execute("CREATE TABLE things(x)")
            conn.execute("PRAGMA user_version = 1")
        newer = self.tmp / "newer.db"
        newer.write_bytes((self.folder / "tracker.db").read_bytes())
        conn = sqlite3.connect(newer)
        conn.execute("PRAGMA user_version = 99")
        conn.close()
        pending = self.tmp / "pending" / "tracker.db"
        pending.parent.mkdir()
        pending.write_bytes((self.folder / "tracker.db").read_bytes())
        pending.with_name("tracker.db-wal").write_bytes(b"x")
        cases = {self.tmp / "missing.db": "no backup file", text: "no readable SQLite DB", empty: "no bd-lite tracker DB",
                 other: "missing tables: repos", newer: "newer bd-lite", paths.db_path(): "live tracker.db",
                 pending: "holds writes"}
        for path, message in cases.items():
            with self.subTest(path=path.name):
                with self.assertRaisesRegex(restore.RestoreError, message):
                    restore.check_backup(path)

    def test_a_folder_names_its_tracker_db(self):
        self.assertEqual(restore.backup_file(str(self.folder)), self.folder / "tracker.db")
        self.assertEqual(restore.backup_file(str(self.tmp / "x.db")), self.tmp / "x.db")


class RestoreTest(RestoreCase):
    def test_restored_old_database_adopts_saved_board_on_start(self):
        with sqlite3.connect(self.folder / "tracker.db") as conn:
            conn.execute("DELETE FROM settings WHERE key = 'board_startup'")
            conn.execute("UPDATE settings SET value = '1' WHERE key = 'board'")
        conn.close()
        self.assertEqual(self.run_restore(self.folder, yes=True), 0)
        db = Db(paths.db_path())
        self.addCleanup(db.close)
        db.write(writes.apply_board_startup)
        with db.read() as conn:
            self.assertTrue(writes.is_board_on(conn))
            self.assertEqual(writes.get_setting(conn, "board_startup"), "1")

    def test_restores_a_good_backup_and_keeps_the_old_db(self):
        before = paths.db_path().read_bytes()
        self.assertEqual(self.run_restore(self.folder / "tracker.db"), 0)
        self.assertEqual(self.events, ["stop", "start"])
        self.assertEqual(self.live_titles(), ["In the backup"])
        aside = paths.server_home() / f"tracker.db.before-restore-{STAMP}"
        self.assertEqual(aside.read_bytes(), before)

    def test_wal_and_shm_move_aside_too(self):
        for name in ("tracker.db-wal", "tracker.db-shm"):
            (paths.server_home() / name).write_bytes(b"x")
        self.assertEqual(self.run_restore(self.folder), 0)
        for name in ("tracker.db-wal", "tracker.db-shm"):
            self.assertFalse((paths.server_home() / name).exists())
            self.assertTrue((paths.server_home() / f"{name}.before-restore-{STAMP}").exists())

    def test_a_bad_file_changes_nothing_and_stops_nothing(self):
        before = paths.db_path().read_bytes()
        bad = self.tmp / "bad.db"
        bad.write_text("nope", encoding="utf-8")
        self.assertEqual(self.run_restore(bad), 1)
        self.assertEqual(self.events, [])
        self.assertEqual(paths.db_path().read_bytes(), before)

    def test_no_answer_cancels(self):
        for answer in ("", "n", "no", "maybe"):
            with self.subTest(answer=answer):
                self.assertEqual(self.run_restore(self.folder, ask=lambda prompt: answer), 0)
        self.assertEqual(self.events, [])
        self.assertEqual(len(self.live_titles()), 2)

    def test_missing_service_is_refused_before_any_change(self):
        before = paths.db_path().read_bytes()
        ask = mock.Mock(side_effect=AssertionError("asked"))
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(self.run_restore(self.folder, ask=ask,
                                             check_service=lambda: "server service is missing"), 1)
        self.assertEqual(self.events, [])
        self.assertEqual(paths.db_path().read_bytes(), before)
        self.assertEqual(list(paths.server_home().glob("*.before-restore-*")), [])
        ask.assert_not_called()
        self.assertEqual(stderr.getvalue(), "restore refused: server service is missing. "
                         "Run bd-lite install-services first, since the server could not start again after the swap.\n")

    def test_yes_skips_the_question(self):
        def ask(prompt):
            raise AssertionError("asked")

        self.assertEqual(self.run_restore(self.folder, yes=True, ask=ask), 0)

    def test_a_server_that_will_not_stop_changes_nothing(self):
        def stop():
            raise services.ServiceError("port 8790 is still in use")

        self.assertEqual(self.run_restore(self.folder, stop=stop), 1)
        self.assertEqual(len(self.live_titles()), 2)
        self.assertEqual([p.name for p in paths.server_home().glob("*.before-restore-*")], [])

    def test_a_failed_copy_puts_the_old_db_back_and_starts_the_server(self):
        before = paths.db_path().read_bytes()
        with mock.patch.object(restore.shutil, "copyfileobj", side_effect=OSError("disk full")):
            self.assertEqual(self.run_restore(self.folder), 1)
        self.assertEqual(self.events, ["stop", "start"])
        self.assertEqual(paths.db_path().read_bytes(), before)
        self.assertEqual(sorted(p.name for p in paths.server_home().iterdir() if "restore" in p.name), [])

    def test_a_partial_copy_leaves_the_live_db_and_an_existing_stage_link_untouched(self):
        db = paths.db_path()
        old_stage = db.with_name(f"tracker.db.restore-{STAMP}.tmp")
        old_stage.hardlink_to(db)
        before = db.read_bytes()
        intact_at_restart = []

        def partial_copy(_source, target):
            target.write(b"partial backup")
            raise OSError("disk full")

        def partial_copy_to_path(source, path):
            with path.open("wb") as target:
                partial_copy(source, target)

        def start():
            intact_at_restart.append(db.read_bytes() == before)

        stderr = io.StringIO()
        with (
            mock.patch.object(restore.shutil, "copyfile", side_effect=partial_copy_to_path),
            mock.patch.object(restore.shutil, "copyfileobj", side_effect=partial_copy),
            redirect_stderr(stderr),
        ):
            self.assertEqual(self.run_restore(self.folder, start=start), 1)

        self.assertEqual(intact_at_restart, [True])
        self.assertTrue(old_stage.samefile(db))
        self.assertEqual(list(db.parent.glob("tracker.db.restore-*.tmp")), [old_stage])
        self.assertIn("disk full", stderr.getvalue())

    def test_a_failed_sidecar_move_restores_every_file_before_restart(self):
        db = paths.db_path()
        wal = db.with_name("tracker.db-wal")
        shm = db.with_name("tracker.db-shm")
        wal.write_bytes(b"wal before")
        shm.write_bytes(b"shm before")
        before = {path: path.read_bytes() for path in (db, wal, shm)}
        replace = restore.os.replace
        at_restart = []

        def refuse_move(source, target):
            if source == shm:
                raise OSError("shm move refused")
            return replace(source, target)

        def start():
            self.events.append("start")
            at_restart.append(({path: path.read_bytes() for path in before if path.is_file()},
                               list(db.parent.glob("*.before-restore-*"))))

        stderr = io.StringIO()
        with mock.patch.object(restore.os, "replace", side_effect=refuse_move), redirect_stderr(stderr):
            self.assertEqual(self.run_restore(self.folder, start=start), 1)
        self.assertEqual(self.events, ["stop", "start"])
        self.assertEqual(at_restart, [(before, [])])
        self.assertIn("shm move refused", stderr.getvalue())

    def test_a_denied_sidecar_stat_restores_the_original_db_before_restart(self):
        db = paths.db_path()
        wal = db.with_name("tracker.db-wal")
        wal.write_bytes(b"wal before")
        before = (db.read_bytes(), wal.read_bytes())
        stat = os.stat
        at_restart = []

        def refuse_wal_stat(path, **kwargs):
            if path in (wal, str(wal)):
                raise PermissionError(f"WAL stat denied: {wal}")
            return stat(path, **kwargs)

        def start():
            at_restart.append((db.read_bytes(), wal.read_bytes()) == before)

        stderr = io.StringIO()
        with mock.patch.object(os, "stat", refuse_wal_stat), redirect_stderr(stderr):
            self.assertEqual(self.run_restore(self.folder, start=start), 1)
        self.assertEqual(at_restart, [True])
        self.assertIn(f"WAL stat denied: {wal}", stderr.getvalue())
        self.assertEqual(list(db.parent.glob("*restore-*")), [])

    def test_a_denied_db_stat_after_rollback_keeps_the_server_stopped_and_reports_why(self):
        db = paths.db_path()
        wal = db.with_name("tracker.db-wal")
        wal.write_bytes(b"wal before")
        before = db.read_bytes()
        replace = os.replace
        stat = os.stat
        rolled_back = False

        def refuse_wal_move(source, target):
            nonlocal rolled_back
            if source == wal:
                raise OSError("wal move refused")
            replace(source, target)
            if target == db:
                rolled_back = True

        def refuse_db_check(path, **kwargs):
            if rolled_back and path in (db, str(db)):
                raise PermissionError("DB stat denied")
            return stat(path, **kwargs)

        stderr = io.StringIO()
        with (
            mock.patch.object(os, "replace", refuse_wal_move),
            mock.patch.object(os, "stat", refuse_db_check),
            redirect_stderr(stderr),
        ):
            self.assertEqual(self.run_restore(self.folder), 1)
        self.assertEqual(self.events, ["stop"])
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(wal.read_bytes(), b"wal before")
        for detail in ("server left stopped", "wal move refused", "DB stat denied", str(db)):
            self.assertIn(detail, stderr.getvalue())
        self.assertNotIn("no database in place", stderr.getvalue())

    def test_a_failed_rollback_keeps_the_server_stopped_and_reports_recovery(self):
        db = paths.db_path()
        wal = db.with_name("tracker.db-wal")
        aside = wal.with_name(f"{wal.name}.before-restore-{STAMP}")
        shm = db.with_name("tracker.db-shm")
        wal.write_bytes(b"wal before")
        shm.write_bytes(b"shm before")
        before = db.read_bytes()
        replace = restore.os.replace

        def refuse_moves(source, target):
            if source == shm:
                raise OSError("shm move refused")
            if source == aside:
                raise OSError("wal rollback refused")
            return replace(source, target)

        stderr = io.StringIO()
        with mock.patch.object(restore.os, "replace", side_effect=refuse_moves), redirect_stderr(stderr):
            self.assertEqual(self.run_restore(self.folder), 1)
        self.assertEqual(self.events, ["stop"])
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(aside.read_bytes(), b"wal before")
        self.assertFalse(wal.exists())
        self.assertEqual(shm.read_bytes(), b"shm before")
        for detail in ("server left stopped", "shm move refused", "wal rollback refused", str(aside), str(wal)):
            self.assertIn(detail, stderr.getvalue())

    def test_a_failed_restore_without_an_original_db_leaves_the_server_stopped(self):
        paths.db_path().unlink()
        stderr = io.StringIO()
        with (
            mock.patch.object(restore.shutil, "copyfileobj", side_effect=OSError("disk full")),
            redirect_stderr(stderr),
        ):
            self.assertEqual(self.run_restore(self.folder), 1)
        self.assertEqual(self.events, ["stop"])
        self.assertIn("disk full", stderr.getvalue())
        self.assertIn(f"no database in place at {paths.db_path()}", stderr.getvalue())

    def test_a_server_on_another_home_is_refused(self):
        self.api.return_value.get.side_effect = None
        self.api.return_value.get.return_value = {"home": str(self.tmp / "elsewhere")}
        self.assertEqual(self.run_restore(self.folder), 1)
        self.assertEqual(self.events, [])

    def test_the_server_on_this_home_may_be_restored(self):
        self.api.return_value.get.side_effect = None
        self.api.return_value.get.return_value = {"home": str(paths.server_home().resolve())}
        self.assertEqual(self.run_restore(self.folder), 0)

    def test_a_server_that_does_not_start_says_the_backup_is_in_place(self):
        def start():
            raise services.ServiceError("server does not answer")

        self.assertEqual(self.run_restore(self.folder, start=start), 1)
        self.assertEqual(self.live_titles(), ["In the backup"])


class CommandTest(TempHomeCase):
    def test_serve_main_runs_the_restore(self):
        with mock.patch.object(serve.run_log, "redirect_output"), \
                mock.patch.object(restore, "main", return_value=0) as run:
            self.assertEqual(serve.main(["restore-backup", "x.db", "--yes"]), 0)
        run.assert_called_once_with("x.db", yes=True)

    def test_default_stop_and_start_are_the_services(self):
        self.assertIs(restore.main.__kwdefaults__["stop"], services.stop_server)
        self.assertIs(restore.main.__kwdefaults__["start"], services.start_server)
        self.assertIs(restore.main.__kwdefaults__["check_service"], services.server_service_missing)
