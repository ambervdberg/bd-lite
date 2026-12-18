"""Which repos a switch takes, and what it reads from beads."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bd_lite.admin import setup_config, switch, switch_safety
from bd_lite.client import modes
from helpers import TempHomeCase
from switch_fixtures import FakeBd, make_repos


class RepoRootsTest(TempHomeCase):
    def test_the_roots_come_from_the_env_path_style(self):
        with mock.patch.dict(os.environ, {"BD_LITE_ROOTS": f"one{os.pathsep}two{os.pathsep}"}):
            self.assertEqual([Path("one"), Path("two")], switch.repo_roots())

    def test_without_the_env_the_roots_come_from_the_config(self):
        setup_config.init_config(None, "http://127.0.0.1:1", f"{self.tmp / 'a'}{os.pathsep}{self.tmp / 'b'}")
        with mock.patch.dict(os.environ, {"BD_LITE_ROOTS": ""}):
            self.assertEqual([(self.tmp / "a").resolve(), (self.tmp / "b").resolve()], switch.repo_roots())

    def test_with_no_env_and_no_saved_roots_there_are_none(self):
        with mock.patch.dict(os.environ, {"BD_LITE_ROOTS": ""}):
            self.assertEqual([], switch.repo_roots())

    def test_the_wait_outlasts_the_client_mode_cache(self):
        self.assertEqual(modes.CACHE_SECONDS + 2, switch.CACHE_WAIT)


class FindReposTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_only_folders_with_a_beads_database_count_and_bd_names_the_prefix(self):
        root = make_repos(self.tmp / "r", "beta", "alpha")
        (root / "hooks-only" / ".beads" / "hooks").mkdir(parents=True)
        (root / "plain").mkdir()
        bd = FakeBd({("beta", "config get"): (0, "be-x\n", "")})
        found = switch.find_repos([root], bd)
        self.assertEqual([("alpha", "al"), ("beta", "be-x")], [(repo.name, repo.prefix) for repo in found])

    def test_a_missing_root_is_skipped(self):
        self.assertEqual([], switch.find_repos([self.tmp / "nowhere"], FakeBd()))

    def test_a_repo_without_a_prefix_stops_the_switch(self):
        root = make_repos(self.tmp / "r", "alpha")
        with self.assertRaises(switch.SwitchError) as caught:
            switch.find_repos([root], FakeBd({("alpha", "config get"): (1, "", "Error: no config\n")}))
        self.assertIn("alpha", str(caught.exception))
        self.assertIn("no config", str(caught.exception))

    def test_the_same_name_under_two_roots_stops_the_switch(self):
        first, second = make_repos(self.tmp / "a", "alpha"), make_repos(self.tmp / "b", "alpha")
        with self.assertRaises(switch.SwitchError):
            switch.find_repos([first, second], FakeBd())


def line(**fields):
    return json.dumps({"_type": "issue", **fields})


class SplitWispsTest(unittest.TestCase):
    def test_regular_then_wisps_then_regular_beads_that_point_at_a_wisp(self):
        memory = json.dumps({"_type": "memory", "key": "k", "value": "v"})
        plain = line(id="al-1")
        wisp = line(id="al-wisp-2", ephemeral=True, dependencies=[{"depends_on_id": "al-1"}])
        pointing = line(id="al-3", dependencies=[{"depends_on_id": "al-wisp-2"}])
        regular, wisps, again = switch.split_wisps([plain, wisp, pointing, memory, ""])
        self.assertEqual([plain, pointing, memory], regular)
        self.assertEqual([wisp], wisps)
        self.assertEqual([pointing], again)


class CountLinesTest(unittest.TestCase):
    def test_labels_deps_and_comments_are_summed_and_memories_skipped(self):
        lines = [line(id="a", labels=["x", "y"], dependencies=[{}], comments=[{}, {}, {}]), line(id="b"),
                 json.dumps({"_type": "memory", "key": "k", "value": "v"})]
        self.assertEqual({"issues": 2, "labels": 2, "deps": 1, "comments": 3, "events": 7},
                         switch_safety.count_lines(lines, 7))


class ReadBeadsSideTest(unittest.TestCase):
    def setUp(self):
        self.repo = switch.RepoDir("alpha", Path("alpha"), "al")

    def test_the_export_and_the_journal_come_back_as_lines(self):
        bd = FakeBd({("alpha", "export --all"): (0, "L1\nL2\n", ""), ("alpha", "events export"): (0, "E1\n", "")})
        self.assertEqual((["L1", "L2"], ["E1"]), switch.read_beads_side(self.repo, bd))
        self.assertEqual([["export", "--all"], ["events", "export", "--json"]], [args for _, args, _ in bd.calls])

    def test_a_pruned_journal_is_read_from_its_oldest_record(self):
        pruned = (126, '{"code": "events_journal_truncated", "floor": 5}', "")
        bd = FakeBd({("alpha", "events export"): pruned, ("alpha", "events tail"): (0, "E5\n", "")})
        self.assertEqual(["E5"], switch.read_beads_side(self.repo, bd)[1])
        self.assertEqual(["events", "tail", "--since", "4"], bd.calls[-1][1])

    def test_a_failed_export_names_the_repo_and_what_bd_said(self):
        bd = FakeBd({("alpha", "export --all"): (1, "", "Error: database locked\n")})
        with self.assertRaises(switch.SwitchError) as caught:
            switch.read_beads_side(self.repo, bd)
        self.assertEqual("alpha: bd export --all failed: Error: database locked", str(caught.exception))
