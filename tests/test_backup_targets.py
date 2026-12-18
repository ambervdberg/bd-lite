"""Each backup target with fakes or a local bare git repo. No network, Azure or S3."""

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from bd_lite.proc import NO_WINDOW
from bd_lite.server import backup, backup_targets, paths
from helpers import TempHomeCase


def git(*args, cwd=None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
                          env={**backup_targets.os.environ, **backup_targets.GIT_ENV}, creationflags=NO_WINDOW)
    return done.stdout.strip()


class TargetCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        paths.server_home().mkdir(parents=True)
        self.folder = self.day("2030-01-09", {"alpha.jsonl": '{"id":"al-1"}\n', "beta.jsonl": '{"id":"be-1"}\n'})

    def day(self, name: str, files: dict[str, str]) -> Path:
        folder = paths.backups_dir() / name
        folder.mkdir(parents=True)
        (folder / "tracker.db").write_bytes(b"SQLite format 3\x00")
        for file_name, text in files.items():
            (folder / file_name).write_text(text, encoding="utf-8")
        return folder

    def set_env(self, text: str) -> None:
        paths.env_file().write_text(text, encoding="utf-8")


class MissingExtrasTest(TempHomeCase):
    def test_set_targets_report_only_missing_modules(self):
        for name, key, module in (("azure", "AZURE_STORAGE_CONNECTION_STRING", "azure.storage.blob"),
                                  ("s3", "S3_BUCKET", "boto3")):
            for spec in (None, object()):
                with self.subTest(name=name, present=spec is not None), \
                        mock.patch.object(importlib.util, "find_spec", return_value=spec) as find:
                    self.assertEqual(backup.missing_extras({key: "value"}), [name] if spec is None else [])
                    find.assert_called_once_with(module)

    def test_unset_targets_need_no_extras(self):
        for env in ({}, {"AZURE_STORAGE_CONNECTION_STRING": "", "S3_BUCKET": ""},
                    {"BACKUP_FOLDER": "/copy", "GIT_REMOTE": "remote"}):
            with self.subTest(env=env), mock.patch.object(importlib.util, "find_spec") as find:
                self.assertEqual(backup.missing_extras(env), [])
                find.assert_not_called()

    def test_lookup_errors_count_as_missing_and_keep_target_order(self):
        for error in (ModuleNotFoundError, ValueError):
            with self.subTest(error=error), mock.patch.object(importlib.util, "find_spec", side_effect=error):
                self.assertEqual(backup.missing_extras({"S3_BUCKET": "bucket",
                                                       "AZURE_STORAGE_CONNECTION_STRING": "conn"}), ["azure", "s3"])


class FolderTargetTest(TargetCase):
    def test_copies_the_day_and_keeps_seven_days(self):
        root = self.tmp / "OneDrive" / "bd-lite"
        for day in range(1, 9):
            (root / f"2030-01-0{day}").mkdir(parents=True)
        (root / "2030-01-09").mkdir()
        (root / "2030-01-09" / "stale.txt").write_text("old", encoding="utf-8")
        backup.send_to_folder(self.folder, {"BACKUP_FOLDER": str(root)})
        self.assertEqual(sorted(p.name for p in (root / "2030-01-09").iterdir()),
                         ["alpha.jsonl", "beta.jsonl", "tracker.db"])
        self.assertEqual(sorted(p.name for p in root.iterdir()), [f"2030-01-0{day}" for day in range(3, 10)])

    def test_a_missing_folder_fails_and_creates_nothing(self):
        root = self.tmp / "nas" / "unmounted"
        with self.assertRaisesRegex(backup.BackupError, "does not exist"):
            backup.send_to_folder(self.folder, {"BACKUP_FOLDER": str(root)})
        self.assertFalse(root.exists())

    def assert_snapshot_survives_matching_destination(self, root):
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        with self.assertRaisesRegex(backup.BackupError, "BACKUP_FOLDER.*local snapshot"):
            backup.send_to_folder(self.folder, {"BACKUP_FOLDER": str(root)})
        self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, before)

    def test_refuses_to_copy_onto_the_local_snapshot(self):
        self.assert_snapshot_survives_matching_destination(self.folder.parent)

    @unittest.skipIf(sys.platform == "win32", "symlinks need extra rights on Windows")
    def test_refuses_to_copy_onto_the_local_snapshot_via_a_symlink(self):
        alias = self.tmp / "backups-alias"
        alias.symlink_to(self.folder.parent, target_is_directory=True)
        self.assert_snapshot_survives_matching_destination(alias)

    @unittest.skipIf(sys.platform == "win32", "symlinks need extra rights on Windows")
    def test_folder_copy_keeps_using_the_root_checked_before_a_symlink_changes(self):
        root = self.tmp / "copy"
        other = self.tmp / "other"
        target = root / self.folder.name
        untouched = other / self.folder.name
        target.mkdir(parents=True)
        untouched.mkdir(parents=True)
        sentinel = untouched / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        alias = self.tmp / "copy-alias"
        alias.symlink_to(root, target_is_directory=True)
        stat = Path.stat

        def stat_then_change_alias(path, **kwargs):
            result = stat(path, **kwargs)
            if path in (target, alias / self.folder.name):
                alias.unlink()
                alias.symlink_to(other, target_is_directory=True)
            return result

        with mock.patch.object(Path, "stat", stat_then_change_alias):
            backup.send_to_folder(self.folder, {"BACKUP_FOLDER": str(alias)})

        self.assertEqual(alias.resolve(), other)
        self.assertTrue(sentinel.is_file(), "copy removed a file under the unchecked root")
        self.assertEqual((target / "tracker.db").read_bytes(), (self.folder / "tracker.db").read_bytes())


class AzureTargetTest(TargetCase):
    def test_uploads_each_file_under_the_day(self):
        client = mock.Mock()
        fake = SimpleNamespace(BlobServiceClient=client)
        with mock.patch.dict(sys.modules, {"azure": SimpleNamespace(), "azure.storage": SimpleNamespace(),
                                           "azure.storage.blob": fake}):
            backup_targets.send_azure(self.folder, {"AZURE_STORAGE_CONNECTION_STRING": "conn"})
        client.from_connection_string.assert_called_once_with("conn")
        container = client.from_connection_string.return_value.get_container_client
        container.assert_called_once_with("bd-lite-backup")
        names = [call.args[0] for call in container.return_value.upload_blob.call_args_list]
        self.assertEqual(names, ["2030-01-09/alpha.jsonl", "2030-01-09/beta.jsonl", "2030-01-09/tracker.db"])

    def test_without_the_extra_says_how_to_install_it(self):
        with mock.patch.dict(sys.modules, {"azure.storage.blob": None}), \
                self.assertRaisesRegex(backup_targets.MissingExtra, r"bd-lite\[azure\]"):
            backup_targets.send_azure(self.folder, {"AZURE_STORAGE_CONNECTION_STRING": "conn"})


class S3TargetTest(TargetCase):
    def test_uploads_each_file_under_prefix_and_day_with_the_env_credentials(self):
        boto3 = mock.Mock()
        env = {"S3_BUCKET": "backups", "S3_ENDPOINT_URL": "https://r2.example", "S3_REGION": "auto",
               "S3_ACCESS_KEY_ID": "key", "S3_SECRET_ACCESS_KEY": "secret", "S3_PREFIX": "/team/"}
        with mock.patch.dict(sys.modules, {"boto3": boto3}):
            backup_targets.send_s3(self.folder, env)
        boto3.client.assert_called_once_with("s3", endpoint_url="https://r2.example", region_name="auto",
                                             aws_access_key_id="key", aws_secret_access_key="secret")
        uploads = [call.args for call in boto3.client.return_value.upload_file.call_args_list]
        self.assertEqual(uploads, [(str(self.folder / name), "backups", f"team/2030-01-09/{name}")
                                   for name in ("alpha.jsonl", "beta.jsonl", "tracker.db")])

    def test_aws_defaults_when_only_the_bucket_is_set(self):
        boto3 = mock.Mock()
        with mock.patch.dict(sys.modules, {"boto3": boto3}):
            backup_targets.send_s3(self.folder, {"S3_BUCKET": "backups"})
        boto3.client.assert_called_once_with("s3", endpoint_url=None, region_name=None,
                                             aws_access_key_id=None, aws_secret_access_key=None)
        keys = [call.args[2] for call in boto3.client.return_value.upload_file.call_args_list]
        self.assertTrue(all(key.startswith("bd-lite-backup/2030-01-09/") for key in keys))

    def test_without_the_extra_says_how_to_install_it(self):
        with mock.patch.dict(sys.modules, {"boto3": None}), \
                self.assertRaisesRegex(backup_targets.MissingExtra, r"bd-lite\[s3\]"):
            backup_targets.send_s3(self.folder, {"S3_BUCKET": "backups"})


class GitTargetTest(TargetCase):
    def setUp(self):
        super().setUp()
        self.remote = self.tmp / "remote.git"
        git("init", "-q", "--bare", str(self.remote))
        self.env = {"GIT_REMOTE": str(self.remote)}

    def remote_files(self, branch="main") -> list[str]:
        return git("ls-tree", "--name-only", branch, cwd=self.remote).splitlines()

    def commits(self, branch="main") -> int:
        return int(git("rev-list", "--count", branch, cwd=self.remote))

    def test_first_run_pushes_the_jsonl_and_never_the_db(self):
        backup_targets.send_git(self.folder, self.env)
        self.assertEqual(self.remote_files(), ["alpha.jsonl", "beta.jsonl"])
        self.assertEqual(git("log", "-1", "--format=%s %an", "main", cwd=self.remote), "backup 2030-01-09 bd-lite")

    def test_a_change_commits_and_no_change_commits_nothing(self):
        backup_targets.send_git(self.folder, self.env)
        same = self.day("2030-01-10", {"alpha.jsonl": '{"id":"al-1"}\n', "beta.jsonl": '{"id":"be-1"}\n'})
        backup_targets.send_git(same, self.env)
        self.assertEqual(self.commits(), 1)
        changed = self.day("2030-01-11", {"alpha.jsonl": '{"id":"al-1"}\n{"id":"al-2"}\n'})
        backup_targets.send_git(changed, self.env)
        self.assertEqual(self.commits(), 2)
        # beta left the tracker, so it leaves the git repo too.
        self.assertEqual(self.remote_files(), ["alpha.jsonl"])

    def test_a_push_from_another_machine_does_not_block_the_next_run(self):
        backup_targets.send_git(self.folder, self.env)
        other = self.tmp / "other"
        git("clone", "-q", "-b", "main", str(self.remote), str(other))
        (other / "README.md").write_text("notes", encoding="utf-8")
        git("add", "README.md", cwd=other)
        git("commit", "-q", "-m", "notes", cwd=other)
        git("push", "-q", "origin", "HEAD:main", cwd=other)
        changed = self.day("2030-01-10", {"alpha.jsonl": '{"id":"al-9"}\n'})
        backup_targets.send_git(changed, self.env)
        self.assertEqual(self.remote_files(), ["README.md", "alpha.jsonl"])

    def test_the_branch_setting_names_the_branch(self):
        backup_targets.send_git(self.folder, {**self.env, "GIT_BRANCH": "backups"})
        self.assertEqual(self.remote_files("backups"), ["alpha.jsonl", "beta.jsonl"])

    def test_a_bad_remote_fails_with_the_git_error(self):
        with self.assertRaisesRegex(RuntimeError, "git fetch failed"):
            backup_targets.send_git(self.folder, {"GIT_REMOTE": str(self.tmp / "no-such-remote")})

    def test_a_broken_clone_folder_is_made_again(self):
        paths.backup_git_dir().mkdir(parents=True)
        (paths.backup_git_dir() / "junk").write_text("x", encoding="utf-8")
        backup_targets.send_git(self.folder, self.env)
        self.assertEqual(self.remote_files(), ["alpha.jsonl", "beta.jsonl"])


class SendToTargetsTest(TargetCase):
    def test_no_target_set_sends_nowhere(self):
        self.set_env("NOTIFY_COMMAND=echo\n")
        self.assertEqual(backup.send_to_targets(self.folder), [])

    def test_each_set_target_runs_in_order_with_the_env(self):
        calls = []
        targets = tuple((name, key, lambda folder, env, name=name: calls.append((name, folder, env["S3_BUCKET"])))
                        for name, key, _ in backup.TARGETS)
        self.set_env("BACKUP_FOLDER=/x\nAZURE_STORAGE_CONNECTION_STRING=c\nS3_BUCKET=b\nGIT_REMOTE=r\n")
        with mock.patch.object(backup, "TARGETS", targets):
            self.assertEqual(backup.send_to_targets(self.folder), ["folder", "azure", "s3", "git"])
        self.assertEqual([name for name, _, _ in calls], ["folder", "azure", "s3", "git"])
        self.assertTrue(all(folder == self.folder and bucket == "b" for _, folder, bucket in calls))

    def test_one_failed_target_does_not_stop_the_others(self):
        sent = []

        def fail(folder, env):
            raise OSError("share offline")

        targets = (("folder", "BACKUP_FOLDER", fail), ("git", "GIT_REMOTE", lambda folder, env: sent.append("git")))
        self.set_env("BACKUP_FOLDER=/x\nGIT_REMOTE=r\n")
        with mock.patch.object(backup, "TARGETS", targets), \
                self.assertRaisesRegex(backup.BackupError, r"folder: share offline \(sent to git\)"):
            backup.send_to_targets(self.folder)
        self.assertEqual(sent, ["git"])

    def test_the_real_targets_map_to_their_keys(self):
        self.assertEqual([(name, key) for name, key, _ in backup.TARGETS], [
            ("folder", "BACKUP_FOLDER"), ("azure", "AZURE_STORAGE_CONNECTION_STRING"), ("s3", "S3_BUCKET"),
            ("git", "GIT_REMOTE")])

    def test_azure_is_no_base_dependency(self):
        text = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("dependencies = []", text)
        self.assertIn('azure = ["azure-storage-blob', text)
        self.assertIn('s3 = ["boto3', text)
