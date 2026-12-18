import json
import shutil
import socket
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from threading import Event, Lock
from types import SimpleNamespace
from unittest import mock

from bd_lite.admin import switch
from bd_lite.client import settings
from bd_lite.client.api import Api, Unreachable
from bd_lite.proc import NO_WINDOW
from bd_lite.server import backup, clock, paths, serve, writes
from helpers import DbCase, ServerCase, TempHomeCase
from switch_fixtures import FakeBd, make_repos

DAY = date(2030, 1, 9)


class BackupCase(ServerCase):
    def setUp(self):
        super().setUp()
        now = clock.now()

        def seed(conn):
            conn.execute("INSERT INTO repos(name, prefix) VALUES ('alpha', 'al')")
            conn.execute(
                "INSERT INTO issues(id, prefix, title, created_at, updated_at) VALUES ('al-1x2', 'al', 'First', ?, ?)",
                (now, now),
            )

        self.db.write(seed)

    def snapshot(self, day: str) -> Path:
        return backup.snapshot_from_server(day, base_url=self.url)

    def run_main(self, **kwargs) -> int:
        kwargs.setdefault("alert", mock.Mock(return_value=True))
        kwargs.setdefault("snapshot", self.snapshot)
        return backup.main(today=DAY, **kwargs)


class BackupRouteTest(BackupCase):
    def test_route_writes_db_copy_and_repo_jsonl(self):
        status, body = self.call("POST", "/api/admin/backup", {"day": "2030-01-09"})
        folder = paths.backups_dir() / "2030-01-09"
        self.assertEqual(status, 200)
        self.assertEqual(Path(body["folder"]), folder)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["alpha.jsonl", "repo.jsonl", "tracker.db"])
        with sqlite3.connect(folder / "tracker.db") as copy:
            self.assertEqual(copy.execute("SELECT count(*) FROM issues").fetchone()[0], 1)
        lines = (folder / "alpha.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line)["id"] for line in lines], ["al-1x2"])

    def test_overlapping_same_day_requests_keep_latest_db_and_exports_together(self):
        body = {"day": DAY.isoformat()}
        folder = paths.backups_dir() / body["day"]
        first_at_export, resume_first, second_waiting_or_done = Event(), Event(), Event()
        export_lines = backup.jsonl.export_lines
        lock = getattr(backup, "_snapshot_lock", Lock())

        class ObservedLock:
            def __enter__(self):
                if not lock.acquire(blocking=False):
                    second_waiting_or_done.set()
                    lock.acquire()

            def __exit__(self, *_):
                lock.release()

        def pause_before_export(*args, **kwargs):
            if not first_at_export.is_set():
                first_at_export.set()
                if not resume_first.wait(5):
                    raise TimeoutError("first request was never released")
            return export_lines(*args, **kwargs)

        def request_backup():
            return self.call("POST", "/api/admin/backup", body)

        def repeat_backup():
            try:
                return request_backup()
            finally:
                second_waiting_or_done.set()

        def add_beta(conn):
            writes.add_repo(conn, "beta", "be")
            return writes.create(conn, "be", "test", "", {"title": "New work"})["id"]

        with (mock.patch.object(backup, "_snapshot_lock", ObservedLock(), create=True),
              mock.patch.object(backup.jsonl, "export_lines", pause_before_export), ThreadPoolExecutor(2) as requests):
            first = requests.submit(request_backup)
            try:
                self.assertTrue(first_at_export.wait(5), "first request did not reach export")
                beta_id = self.db.write(add_beta)
                second = requests.submit(repeat_backup)
                # With no lock, let the second request publish before the first finishes exporting.
                self.assertTrue(second_waiting_or_done.wait(5), "second request did not reach the server")
            finally:
                resume_first.set()
            for request in (first, second):
                self.assertEqual(request.result(), (200, {"folder": str(folder.resolve())}))

        with closing(sqlite3.connect(folder / "tracker.db")) as copy:
            self.assertEqual(copy.execute("SELECT id, title FROM issues WHERE prefix = 'be'").fetchall(),
                             [(beta_id, "New work")])
        self.assertEqual({p.name for p in folder.glob("*.jsonl")}, {"alpha.jsonl", "beta.jsonl", "repo.jsonl"})
        beta = [json.loads(line) for line in (folder / "beta.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(issue["id"], issue["title"]) for issue in beta], [(beta_id, "New work")])

    def test_route_names_a_refused_repo_name(self):
        self.db.write(lambda conn: conn.execute("INSERT INTO repos(name, prefix) VALUES ('a:b', 'zz')"))
        status, body = self.call("POST", "/api/admin/backup", {"day": "2030-01-09"})
        self.assertEqual(status, 500)
        self.assertIn("backup failed", json.dumps(body))
        self.assertIn("a:b", json.dumps(body))

    def test_route_works_while_read_only(self):
        # A fresh DB has writable off, and the backup must still run.
        self.db.write(lambda conn: writes.set_writable(conn, False))
        status, _ = self.call("POST", "/api/admin/backup", {"day": "2030-01-09"})
        self.assertEqual(status, 200)

    def test_failed_same_day_export_preserves_the_previous_snapshot(self):
        body = {"day": DAY.isoformat()}

        def seed_beta(conn):
            writes.add_repo(conn, "beta", "be")
            writes.create(conn, "be", "test", "", {"title": "Keep this backup"})

        self.db.write(seed_beta)
        status, answer = self.call("POST", "/api/admin/backup", body)
        self.assertEqual(status, 200)
        assert isinstance(answer, dict)
        folder = Path(answer["folder"])
        before = {path.name: path.read_bytes() for path in folder.iterdir()}
        self.db.write(lambda conn: writes.remove_repo(conn, "beta", force=True))

        with mock.patch.object(backup.jsonl, "export_lines", side_effect=OSError("export failed")):
            status, _ = self.call("POST", "/api/admin/backup", body)
        self.assertEqual(status, 500)
        self.assertEqual({path.name for path in folder.iterdir()}, set(before))
        for name, content in before.items():
            self.assertTrue((folder / name).read_bytes() == content, f"{name} changed after the failed export")

    def test_route_refuses_a_bad_day_and_writes_nothing(self):
        before = sorted(p.name for p in paths.server_home().iterdir())
        for body in ({"day": "../x"}, {"day": ""}, {"day": "2030-1-9"}, {}):
            with self.subTest(body=body):
                status, answer = self.call("POST", "/api/admin/backup", body)
                self.assertEqual(status, 400)
                self.assertIn("day must look like 2030-01-31", answer["error"])
        self.assertFalse(paths.backups_dir().exists())
        self.assertEqual(sorted(p.name for p in paths.server_home().iterdir()), before)

    def test_route_refuses_unicode_digits_in_the_day(self):
        status, _ = self.call("POST", "/api/admin/backup", {"day": "٢٠٣٠-٠١-٠٩"})
        self.assertEqual(status, 400)
        self.assertFalse(paths.backups_dir().exists())

    def test_repo_names_that_leave_the_folder_are_refused(self):
        for name in ("C:", "a:b"):
            with self.subTest(name=name):
                self.db.write(lambda conn: conn.execute("INSERT INTO repos(name, prefix) VALUES (?, 'zz')", (name,)))
                folder = self.tmp / "snap"
                with self.db.read() as conn, self.assertRaises(backup.BackupError):
                    backup.write_snapshot(conn, folder)
                self.db.write(lambda conn: conn.execute("DELETE FROM repos WHERE name = ?", (name,)))
                shutil.rmtree(folder, ignore_errors=True)

    def test_route_needs_the_header(self):
        status, _ = self.call("POST", "/api/admin/backup", {"day": "2030-01-09"}, header=False)
        self.assertEqual(status, 403)


class BackupRerunTest(DbCase):
    def test_same_day_rerun_excludes_removed_repo(self):
        issue_id = self.create(title="Before rerun")

        def seed_removed_repo(conn):
            writes.add_repo(conn, "beta", "be")
            writes.create(conn, "be", "test", "", {"title": "Removed work"})

        self.db.write(seed_removed_repo)
        roots = make_repos(self.tmp / "repos", "repo", "beta")
        target = self.tmp / "target"
        target.mkdir()
        folder = paths.backups_dir() / DAY.isoformat()

        def snapshot(day):
            dated = paths.backups_dir() / day
            with self.db.read() as conn:
                backup.write_snapshot(conn, dated)
            return dated

        def revise(conn):
            writes.remove_repo(conn, "beta", force=True)
            writes.update(conn, "gx", "test", [issue_id], fields={"title": "After rerun"})

        with mock.patch.object(backup, "read_env", return_value={backup.FOLDER_KEY: str(target)}):
            self.assertEqual(backup.main(today=DAY, alert=mock.Mock(), snapshot=snapshot), 0)
            self.assertEqual({p.name for p in folder.glob("*.jsonl")}, {"repo.jsonl", "beta.jsonl"})
            self.assertTrue((target / folder.name / "beta.jsonl").is_file())
            self.db.write(revise)
            self.assertEqual(backup.main(today=DAY, alert=mock.Mock(), snapshot=snapshot), 0)

        with closing(sqlite3.connect(folder / "tracker.db")) as copy:
            names = {name for (name,) in copy.execute("SELECT name FROM repos")}
        self.assertEqual(names, {"repo"})
        lines = (folder / "repo.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([(issue["id"], issue["title"]) for issue in map(json.loads, lines)], [(issue_id, "After rerun")])
        with self.subTest(check="snapshot registry"):
            self.assertEqual({p.name for p in folder.glob("*.jsonl")}, {f"{name}.jsonl" for name in names})
        with self.subTest(check="folder target"):
            self.assertEqual({p.name for p in (target / folder.name).glob("*.jsonl")}, {"repo.jsonl"})
        with self.subTest(check="recovery discovery"):
            found = switch._repos_for_beads(mock.Mock(spec=Api), [roots], None, FakeBd(), switch.read_backup(folder))
            self.assertEqual([repo.name for repo in found], ["repo"])


class PruneLocalTest(TempHomeCase):
    def test_prune_removes_only_previous_snapshots_of_old_days(self):
        root = paths.backups_dir()
        for day in range(1, 10):
            (root / f"2030-01-0{day}").mkdir(parents=True)
        old = root / ".2030-01-01.previous"
        orphan = root / ".2029-12-31.previous"
        kept = root / ".2030-01-03.previous"
        unrelated = [root / ".notes", root / ".2030-01-01.previous-notes"]
        for folder in (old, orphan, kept, *unrelated):
            folder.mkdir()
        backup.prune_local(root, 7)
        self.assertFalse(old.exists())
        self.assertFalse(orphan.exists())
        for folder in (kept, *unrelated):
            self.assertTrue(folder.is_dir())

    def test_prune_keeps_previous_of_protected_day(self):
        root = paths.backups_dir()
        for day in range(1, 9):
            (root / f"2031-01-0{day}").mkdir(parents=True)
        today = root / "2030-01-09"
        previous = backup.previous_snapshot(today)
        previous.mkdir()
        backup.prune_local(root, 7, protect=today)
        self.assertTrue(previous.is_dir())


class BackupMainTest(BackupCase):
    def test_lost_snapshot_reply_still_sends_the_complete_upload_copy(self):
        post = Api.post
        replies = []
        uploaded = {}

        def lose_first_reply(api, path, body):
            result = post(api, path, body)
            replies.append(result)
            if len(replies) == 1:
                raise Unreachable(api.base_url)
            return result

        def snapshot(day, *, upload_dir):
            return snapshot_from_server(day, self.url, pause=0, upload_dir=upload_dir)

        def upload(folder):
            uploaded["jsonl"] = json.loads((folder / "alpha.jsonl").read_text(encoding="utf-8"))["title"]
            with closing(sqlite3.connect(folder / "tracker.db")) as conn:
                uploaded["db"] = conn.execute("SELECT title FROM issues WHERE id = 'al-1x2'").fetchone()[0]
            return []

        snapshot_from_server = backup.snapshot_from_server
        with (mock.patch.object(Api, "post", lose_first_reply),
              mock.patch.object(backup, "snapshot_from_server", snapshot)):
            self.assertEqual(backup.main(today=DAY, alert=mock.Mock(), upload=upload), 0)
        self.assertEqual(len(replies), 2)
        self.assertEqual(uploaded, {"jsonl": "First", "db": "First"})

    def test_refused_duplicate_does_not_change_status_or_alert(self):
        self.assertEqual(self.run_main(), 0)
        status = backup.read_status()
        alerts = []
        with backup._publish_lock():
            self.assertEqual(self.run_main(alert=alerts.append), 1)
        self.assertEqual(backup.read_status(), status)
        self.assertEqual(alerts, [])

    def test_s3_publishes_one_complete_snapshot_during_a_same_day_rerun(self):
        paths.env_file().write_text("S3_BUCKET=backups\n", encoding="utf-8")
        first_jsonl, resume_first = Event(), Event()
        published = {}
        client = mock.Mock()
        boto3 = SimpleNamespace(client=mock.Mock(return_value=client))

        def upload(path, bucket, key):
            file = Path(path)
            if file.name == "tracker.db":
                with closing(sqlite3.connect(file)) as conn:
                    published[key] = conn.execute("SELECT title FROM issues WHERE id = 'al-1x2'").fetchone()[0]
            elif file.name == "alpha.jsonl":
                published[key] = json.loads(file.read_text(encoding="utf-8"))["title"]
                first_jsonl.set()
                if not resume_first.wait(5):
                    raise TimeoutError("first upload was never released")

        client.upload_file.side_effect = upload
        server_port = settings.port_of(self.url)
        with (mock.patch.object(settings, "server_port", return_value=server_port),
              mock.patch.dict(sys.modules, {"boto3": boto3}), ThreadPoolExecutor(1) as jobs):
            first = jobs.submit(backup.main, today=DAY, alert=mock.Mock())
            try:
                self.assertTrue(first_jsonl.wait(5), "the first command did not reach S3")
                self.db.write(lambda conn: writes.update(conn, "al", "test", ["al-1x2"], fields={"title": "New"}))
                # Direct API snapshots can still run, but cannot change the files being sent.
                self.assertEqual(self.call("POST", "/api/admin/backup", {"day": DAY.isoformat()})[0], 200)
                second = backup.main(today=DAY, alert=mock.Mock(), upload=lambda _: [])
            finally:
                resume_first.set()
            self.assertEqual(first.result(), 0)
        self.assertEqual(published, {"bd-lite-backup/2030-01-09/alpha.jsonl": "First",
                                     "bd-lite-backup/2030-01-09/tracker.db": "First"})
        self.assertEqual(second, 1)

    def test_prune_keeps_the_newest_days_and_other_folders(self):
        root = paths.backups_dir()
        for day in range(1, 10):
            (root / f"2030-01-0{day}").mkdir(parents=True)
        (root / "notes").mkdir()
        backup.prune_local(root, 7)
        self.assertEqual(sorted(p.name for p in root.iterdir()),
                         [f"2030-01-0{day}" for day in range(3, 10)] + ["notes"])

    def test_prune_never_removes_the_protected_folder(self):
        root = paths.backups_dir()
        for day in range(1, 9):
            (root / f"2031-01-0{day}").mkdir(parents=True)
        today = root / "2030-01-09"
        today.mkdir()
        backup.prune_local(root, 7, protect=today)
        self.assertTrue(today.exists())
        self.assertFalse((root / "2031-01-01").exists())

    def test_failed_upload_keeps_todays_copy_when_the_clock_is_behind(self):
        for day in range(1, 9):
            (paths.backups_dir() / f"2031-01-0{day}").mkdir(parents=True)

        def failing_upload(folder):
            raise OSError("network is down")

        self.assertEqual(self.run_main(upload=failing_upload), 1)
        self.assertTrue((paths.backups_dir() / "2030-01-09" / "tracker.db").exists())

    def test_server_answering_on_the_third_try_backs_up_without_a_dm(self):
        answers = [Unreachable("u"), Unreachable("u"), {"folder": str(self.tmp / "f")}]
        sleeps = []
        with mock.patch.object(backup, "Api") as api:
            api.return_value.post.side_effect = answers
            folder = backup.snapshot_from_server("2030-01-09", base_url="http://x", sleep=sleeps.append)
        self.assertEqual(folder, self.tmp / "f")
        self.assertEqual(sleeps, [10, 10])

    def test_server_never_answering_alerts_once_after_the_wait(self):
        sleeps = []
        alert = mock.Mock(return_value=True)

        def snapshot(day):
            with mock.patch.object(backup, "Api") as api:
                api.return_value.post.side_effect = Unreachable("u")
                return backup.snapshot_from_server(day, base_url="http://x", sleep=sleeps.append)

        self.assertEqual(self.run_main(alert=alert, snapshot=snapshot), 1)
        alert.assert_called_once()
        self.assertIn("server not answering", alert.call_args.args[0])
        self.assertEqual(sum(sleeps), 300)

    def test_default_url_is_the_local_server(self):
        with mock.patch.object(backup, "Api") as api:
            api.return_value.post.return_value = {"folder": "f"}
            backup.snapshot_from_server("2030-01-09")
        api.assert_called_once_with("http://127.0.0.1:8790", "")
        api.return_value.post.assert_called_once_with("/api/admin/backup", {"day": "2030-01-09"})

    def test_no_backup_env_keeps_a_local_copy_and_succeeds(self):
        # The default target is the local folder, so a backup needs no account and no backup.env.
        alert = mock.Mock(return_value=True)
        self.assertFalse(paths.env_file().exists())
        self.assertEqual(backup.main(today=DAY, alert=alert, snapshot=self.snapshot, now=lambda: "2030-01-09T03:30:00Z"), 0)
        self.assertTrue((paths.backups_dir() / "2030-01-09" / "tracker.db").exists())
        alert.assert_not_called()
        self.assertEqual(backup.read_status(), {"ok": True, "day": "2030-01-09", "at": "2030-01-09T03:30:00Z", "error": ""})

    def test_failure_writes_a_failed_status(self):
        def failing_upload(folder):
            raise OSError("network is down")

        self.assertEqual(self.run_main(upload=failing_upload, now=lambda: "2030-01-09T03:30:00Z"), 1)
        status = backup.read_status()
        self.assertFalse(status["ok"])
        self.assertEqual(status["error"], "network is down")
        self.assertEqual(status["day"], "2030-01-09")

    def test_a_later_good_run_clears_the_failed_status(self):
        def failing_upload(folder):
            raise OSError("network is down")

        self.run_main(upload=failing_upload)
        self.assertEqual(self.run_main(upload=lambda folder: []), 0)
        self.assertTrue(backup.read_status()["ok"])

    def test_upload_failure_alerts_and_keeps_the_newest_days(self):
        for day in range(1, 9):
            (paths.backups_dir() / f"2030-01-0{day}").mkdir(parents=True)
        alert = mock.Mock(return_value=True)

        def failing_upload(folder):
            raise OSError("network is down")

        self.assertEqual(self.run_main(alert=alert, upload=failing_upload), 1)
        self.assertEqual(sorted(p.name for p in paths.backups_dir().iterdir() if p.is_dir()),
                         [f"2030-01-0{day}" for day in range(3, 10)])
        self.assertTrue((paths.backups_dir() / "2030-01-09" / "tracker.db").exists())
        self.assertIn("network is down", alert.call_args.args[0])

    def test_server_down_alerts(self):
        with socket.socket() as closed:
            closed.bind(("127.0.0.1", 0))
            dead_url = f"http://127.0.0.1:{closed.getsockname()[1]}"
        alert = mock.Mock(return_value=True)
        code = self.run_main(alert=alert, upload=lambda folder: [],
                             snapshot=lambda day: backup.snapshot_from_server(day, base_url=dead_url, retries=0))
        self.assertEqual(code, 1)
        alert.assert_called_once()
        self.assertIn("server not answering", alert.call_args.args[0])
        self.assertEqual([p.name for p in paths.backups_dir().iterdir()], ["last-backup.json"])

    def test_backup_process_never_opens_tracker_db(self):
        # Patch backup's own sqlite3 name, not the shared module: the server thread opens tracker.db through db.
        connect = mock.Mock(wraps=sqlite3.connect)
        spy = SimpleNamespace(connect=connect, Row=sqlite3.Row)
        with mock.patch.object(backup, "sqlite3", spy):
            self.assertEqual(self.run_main(upload=lambda folder: []), 0)
        opened = [call.args[0] for call in connect.call_args_list if call.args]
        self.assertNotIn(paths.db_path(), opened)

    def test_success_prints_and_returns_zero(self):
        alert = mock.Mock()
        self.assertEqual(self.run_main(alert=alert, upload=lambda folder: []), 0)
        alert.assert_not_called()


class ReadEnvTest(TempHomeCase):
    def test_read_env_skips_comments_and_quotes(self):
        path = self.tmp / "backup.env"
        path.write_text('# secret\nAZURE_STORAGE_CONNECTION_STRING="a=b;c=d"\n\n', encoding="utf-8")
        self.assertEqual(backup.read_env(path), {"AZURE_STORAGE_CONNECTION_STRING": "a=b;c=d"})


class StatusTest(TempHomeCase):
    def test_no_run_yet_is_none(self):
        self.assertIsNone(backup.read_status())

    def test_an_unreadable_status_reads_as_a_failure_that_says_so(self):
        for text in ("{not json", "[1]"):
            with self.subTest(text=text):
                backup.status_path().parent.mkdir(parents=True, exist_ok=True)
                backup.status_path().write_text(text, encoding="utf-8")
                status = backup.read_status()
                self.assertFalse(status["ok"])
                self.assertIn("cannot read", status["error"])

    def test_server_down_still_writes_the_status(self):
        def snapshot(day):
            raise backup.BackupError("server not answering at http://x")

        self.assertEqual(backup.main(today=DAY, alert=mock.Mock(), snapshot=snapshot), 1)
        self.assertIn("server not answering", backup.read_status()["error"])


class NotifyTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        paths.env_file().parent.mkdir(parents=True, exist_ok=True)

    def set_command(self, command):
        paths.env_file().write_text(f"NOTIFY_COMMAND={command}\n", encoding="utf-8")

    def test_runs_the_command_with_the_message_last_and_no_window(self):
        self.set_command("hermes send --to 'telegram:123'")
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        with mock.patch.object(backup.os, "name", "posix"):
            self.assertTrue(backup.notify("backup failed: boom", run=run))
        self.assertEqual(run.call_args.args[0], ["hermes", "send", "--to", "telegram:123", "backup failed: boom"])
        self.assertEqual(run.call_args.kwargs["creationflags"], NO_WINDOW)

    def test_windows_paths_keep_their_backslashes(self):
        args = backup.notify_command_args('"C:\\Program Files\\hermes.exe" send', "boom", windows=True)
        self.assertEqual(args, ["C:\\Program Files\\hermes.exe", "send", "boom"])

    def test_no_command_set_does_nothing(self):
        run = mock.Mock()
        self.assertFalse(backup.notify("boom", run=run))
        run.assert_not_called()

    def test_a_failing_command_is_false_not_a_crash(self):
        self.set_command("missing-notifier")
        for run in (mock.Mock(side_effect=FileNotFoundError("missing-notifier")),
                    mock.Mock(return_value=subprocess.CompletedProcess([], 3, "", "nope"))):
            with self.subTest(run=run):
                self.assertFalse(backup.notify("boom", run=run))

    def test_main_runs_the_notify_command_on_failure_with_the_host_name(self):
        self.set_command("notify-me")

        def snapshot(day):
            raise backup.BackupError("server not answering at http://x")

        with mock.patch.object(backup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.assertEqual(backup.main(today=DAY, snapshot=snapshot), 1)
        message = run.call_args.args[0][-1]
        self.assertEqual(run.call_args.args[0][0], "notify-me")
        self.assertIn(socket.gethostname(), message)
        self.assertIn("server not answering", message)


class BackupCommandTest(TempHomeCase):
    def test_serve_main_runs_the_backup(self):
        with mock.patch.object(serve.run_log, "redirect_output") as redirect, \
                mock.patch.object(backup, "main", return_value=0) as run:
            self.assertEqual(serve.main(["backup"]), 0)
        redirect.assert_called_once_with("backup")
        run.assert_called_once_with()
