"""The page script install fails loudly when npm ci fails and skips only when node or npm is missing."""

import unittest
from unittest import mock

import page_script


def _setup(which, run_result):
    page_script._install_jsdom_or_reason.cache_clear()
    with (
        mock.patch.object(page_script.shutil, "which", side_effect=which),
        mock.patch.object(page_script, "_jsdom_matches_lock", return_value=False),
        mock.patch.object(page_script, "_run", return_value=run_result),
    ):
        try:
            page_script.PageScriptCase.setUpClass()
        finally:
            page_script._install_jsdom_or_reason.cache_clear()


class InstallTest(unittest.TestCase):
    def test_failed_npm_ci_fails_with_the_npm_error(self):
        with self.assertRaisesRegex(AssertionError, "npm ci for jsdom failed.*ENOTFOUND"):
            _setup(lambda name: "/bin/" + name, (1, "", "npm ERR! ENOTFOUND registry"))

    def test_missing_npm_skips(self):
        with self.assertRaises(unittest.SkipTest):
            _setup(lambda name: "/bin/node" if name == "node" else None, (0, "", ""))

    def test_missing_node_skips(self):
        with self.assertRaises(unittest.SkipTest):
            _setup(lambda name: "/bin/npm" if name == "npm" else None, (0, "", ""))

    def test_good_install_runs_the_tests(self):
        _setup(lambda name: "/bin/" + name, (0, "", ""))
