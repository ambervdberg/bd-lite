import sqlite3
import threading
from pathlib import Path

from helpers import TempHomeCase

from bd_lite.server import clock, paths, schema
from bd_lite.server.db import Db


class PathsTest(TempHomeCase):
    def test_server_home_follows_env(self):
        self.assertEqual(paths.server_home(), self.tmp / "server")
        self.assertEqual(paths.db_path(), self.tmp / "server" / "tracker.db")
        self.assertEqual(paths.env_file(), self.tmp / "server" / "backup.env")

    def test_clock_is_utc_seconds(self):
        self.assertRegex(clock.now(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class DbTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.db = Db(paths.db_path())
        self.addCleanup(self.db.close)

    def test_schema_version_and_seeded_settings(self):
        with self.db.read() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], schema.SCHEMA_VERSION)
            settings = dict(conn.execute("SELECT key, value FROM settings").fetchall())
        self.assertEqual(settings, {"board": "0", "writable": "0", "board_actor": "board", "default_mode": "tracker"})

    def test_wal_is_on(self):
        with self.db.read() as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_reopen_keeps_data_and_settings(self):
        self.db.write(lambda c: c.execute("UPDATE settings SET value='1' WHERE key='writable'"))
        self.db.close()
        again = Db(paths.db_path())
        self.addCleanup(again.close)
        with again.read() as conn:
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='writable'").fetchone()[0], "1")

    def test_failed_write_rolls_back(self):
        def boom(conn):
            conn.execute("INSERT INTO repos(name, prefix) VALUES ('a', 'a')")
            raise RuntimeError("stop")
        with self.assertRaises(RuntimeError):
            self.db.write(boom)
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM repos").fetchone()[0], 0)

    def test_failed_commit_rolls_back_and_next_write_works(self):
        real = self.db._writer

        class FailingCommitOnce:
            failed = False

            def __getattr__(self, name):
                return getattr(real, name)

            def execute(self, sql, *args):
                if sql == "COMMIT" and not self.failed:
                    self.failed = True
                    raise sqlite3.OperationalError("disk full")
                return real.execute(sql, *args)

        self.db._writer = FailingCommitOnce()
        with self.assertRaises(sqlite3.OperationalError):
            self.db.write(lambda c: c.execute("INSERT INTO repos(name, prefix) VALUES ('a', 'a')"))
        self.db.write(lambda c: c.execute("INSERT INTO repos(name, prefix) VALUES ('b', 'b')"))
        with self.db.read() as conn:
            self.assertEqual([r[0] for r in conn.execute("SELECT name FROM repos")], ["b"])

    def test_parallel_writes_never_lock(self):
        self.db.write(lambda c: c.execute("INSERT INTO settings(key, value) VALUES ('n', '0')"))

        def bump(conn):
            value = int(conn.execute("SELECT value FROM settings WHERE key='n'").fetchone()[0])
            conn.execute("UPDATE settings SET value=? WHERE key='n'", (str(value + 1),))

        errors: list[Exception] = []

        def worker():
            for _ in range(20):
                try:
                    self.db.write(bump)
                except sqlite3.Error as error:
                    errors.append(error)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='n'").fetchone()[0], "200")

    def test_db_creates_its_folder(self):
        nested = Db(self.tmp / "deep" / "x" / "t.db")
        self.addCleanup(nested.close)
        self.assertTrue(Path(self.tmp / "deep" / "x" / "t.db").exists())


class SchemaGuardTest(TempHomeCase):
    def test_a_database_from_a_newer_build_is_refused_and_keeps_its_version(self):
        Db(paths.db_path()).close()
        conn = sqlite3.connect(paths.db_path())
        conn.execute(f"PRAGMA user_version = {schema.SCHEMA_VERSION + 1}")
        conn.close()
        with self.assertRaisesRegex(RuntimeError, "newer bd-lite"):
            Db(paths.db_path())
        conn = sqlite3.connect(paths.db_path())
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], schema.SCHEMA_VERSION + 1)
        conn.close()

    def test_commits_are_synced_fully(self):
        db = Db(paths.db_path())
        self.addCleanup(db.close)
        with db.read() as conn:
            self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 2)
