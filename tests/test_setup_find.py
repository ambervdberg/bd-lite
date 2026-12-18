"""What setup looks for: the beads bd, suggested repo folders and the repos in them. Temp folders only."""

import os
import stat
import subprocess
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase

from bd_lite.admin import setup_find
from bd_lite.client import settings


def fake_bd(folder: Path, name: str = "bd") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def version_runner(stdout: str):
    return mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout, ""))


class FindBeadsBdTest(TempHomeCase):
    def test_saved_real_bd_that_exists_wins(self):
        saved = fake_bd(self.tmp / "saved")
        other = fake_bd(self.tmp / "other")
        found = setup_find.find_beads_bd(str(saved), search_path=str(other.parent), runner=version_runner("bd 1.3.1"))
        self.assertEqual(found, str(saved))

    def test_missing_saved_real_bd_falls_back_to_path(self):
        beads = fake_bd(self.tmp / "beads")
        found = setup_find.find_beads_bd(str(self.tmp / "gone" / "bd"), search_path=str(beads.parent),
                                         runner=version_runner("bd version 1.3.1"))
        self.assertEqual(found, str(beads))

    def test_own_bin_folder_is_skipped(self):
        fake_bd(settings.bin_dir())
        beads = fake_bd(self.tmp / "beads")
        search = os.pathsep.join([str(settings.bin_dir()), str(beads.parent)])
        self.assertEqual(setup_find.find_beads_bd("", search_path=search, runner=version_runner("bd 1.3.1")), str(beads))

    def test_bd_lite_client_elsewhere_is_skipped(self):
        old = fake_bd(self.tmp / "old")
        beads = fake_bd(self.tmp / "beads")
        answers = {str(old): "bd-lite 0.1.6", str(beads): "bd version 1.3.1"}
        runner = mock.Mock(side_effect=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, answers[cmd[0]], ""))
        search = os.pathsep.join([str(old.parent), str(beads.parent)])
        self.assertEqual(setup_find.find_beads_bd("", search_path=search, runner=runner), str(beads))

    def test_bd_inside_the_tool_venv_is_bd_lite(self):
        venv = self.tmp / "venv"
        bd = fake_bd(venv / "bin")
        runner = version_runner("bd 1.3.1")
        self.assertTrue(setup_find.is_bd_lite_client(bd, tool_prefix=venv, runner=runner))
        runner.assert_not_called()

    def test_bd_that_cannot_run_is_not_bd_lite(self):
        bd = fake_bd(self.tmp / "beads")
        runner = mock.Mock(side_effect=OSError("exec format error"))
        self.assertFalse(setup_find.is_bd_lite_client(bd, tool_prefix=self.tmp / "venv", runner=runner))

    def test_no_bd_anywhere(self):
        (self.tmp / "empty").mkdir()
        self.assertEqual(setup_find.find_beads_bd("", search_path=str(self.tmp / "empty")), "")


class RootsAndReposTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()

    def repo(self, path: Path, beads: bool = False) -> Path:
        (path / ".git").mkdir(parents=True)
        if beads:
            (path / ".beads").mkdir()
        return path

    def test_suggests_the_current_folder_and_existing_code_folders(self):
        (self.home / "repos").mkdir()
        (self.home / "code").mkdir()
        work = self.home / "work"
        work.mkdir()
        self.assertEqual(setup_find.suggest_roots(work, self.home), [work, self.home / "repos", self.home / "code"])

    def test_inside_a_repo_suggests_its_parent(self):
        (self.home / "repos").mkdir()
        inside = self.repo(self.home / "repos" / "app")
        self.assertEqual(setup_find.suggest_roots(inside, self.home), [self.home / "repos"])

    def test_home_itself_is_not_suggested(self):
        self.assertEqual(setup_find.suggest_roots(self.home, self.home), [])

    def test_lists_git_repos_in_name_order(self):
        root = self.home / "repos"
        self.repo(root / "b-app", beads=True)
        self.repo(root / "a-lib")
        (root / "notes").mkdir()
        (root / "file.txt").write_text("x", encoding="utf-8")
        found = setup_find.list_repos([root, self.home / "missing"])
        self.assertEqual([r.name for r in found], ["a-lib", "b-app"])

    def test_worktree_style_git_file_counts_as_a_repo(self):
        root = self.home / "repos"
        (root / "wt").mkdir(parents=True)
        (root / "wt" / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        self.assertEqual([r.name for r in setup_find.list_repos([root])], ["wt"])
