"""The client's log of bd calls bd-lite could not run, read back by `bd-lite status`."""

import io
import json
from unittest import mock

from helpers import TempHomeCase
from bd_lite.admin import cli
from bd_lite.client import commands, main, settings
from bd_lite.client.argv import ArgvError, parse
from bd_lite.client import unsupported_log

# 2030-01-02 03:04 UTC and one hour later
EARLY = 1893553440.0
LATE = EARLY + 3600


class UnsupportedLogTest(TempHomeCase):
    def test_summary_counts_calls_per_command_with_the_last_time_and_the_repos(self):
        unsupported_log.record("gate", "alpha", now=EARLY)
        unsupported_log.record("mol", None, now=EARLY)
        unsupported_log.record("gate", "beta", now=LATE)
        unsupported_log.record("gate", "alpha", now=EARLY)
        self.assertEqual([{"command": "gate", "calls": 3, "last": "2030-01-02 04:04", "repos": ["alpha", "beta"]},
                          {"command": "mol", "calls": 1, "last": "2030-01-02 03:04", "repos": []}],
                         unsupported_log.summary())

    def test_no_log_is_an_empty_summary(self):
        self.assertEqual([], unsupported_log.summary())

    def test_a_broken_line_is_skipped(self):
        unsupported_log.record("gate", "alpha", now=EARLY)
        with unsupported_log.log_path().open("a", encoding="utf-8") as log:
            log.write('{"time": 1, "comm\n')
        self.assertEqual(1, unsupported_log.summary()[0]["calls"])

    def test_past_the_max_size_the_log_keeps_its_newer_half(self):
        with mock.patch.object(unsupported_log, "MAX_SIZE", 500):
            for index in range(20):
                unsupported_log.record(f"c{index}", "alpha", now=EARLY + index)
        lines = unsupported_log.log_path().read_text(encoding="utf-8").splitlines()
        self.assertLess(unsupported_log.log_path().stat().st_size, 1000)
        self.assertEqual("c19", json.loads(lines[-1])["command"])
        self.assertNotIn("c0", [json.loads(line)["command"] for line in lines])

    def test_a_failed_write_is_dropped(self):
        unsupported_log.log_path().parent.mkdir(parents=True)
        unsupported_log.log_path().mkdir()  # a folder where the file should be
        unsupported_log.record("gate", "alpha")
        self.assertEqual([], unsupported_log.summary())


class RefusedFlagTest(TempHomeCase):
    def run_tracker(self, *args):
        with mock.patch.object(main.console, "err") as err:
            code = main._run_tracker(list(args), settings.Config(), self.tmp / "repo")
        return "".join(call.args[0] for call in err.call_args_list), code

    def test_refused_flag_logs_only_its_name_and_keeps_stderr_and_exit(self):
        for tokens, shown, logged in ((["--x=secret"], "--x", "--x"),
                                       (["--x", "secret"], "--x", "--x"),
                                       (["--bare"], "--bare", "--bare"),
                                       (["-x"], "-x", "-x"),
                                       (["-x=secret"], "-x=secret", "-x"),
                                       (["-xsecret"], "-xsecret", "-x"),
                                       (["-q1"], "-q1", "-q"),
                                       (["-qv"], "-qv", "-q")):
            with self.subTest(tokens=tokens):
                unsupported_log.log_path().unlink(missing_ok=True)
                self.assertEqual(self.run_tracker("update", "gx-id", *tokens),
                                 (f"Error: unknown flag: {shown}\n", 1))
                entry = json.loads(unsupported_log.log_path().read_text(encoding="utf-8"))
                self.assertEqual((entry["command"], entry["repo"]), (f"update {logged}", "repo"))
                self.assertNotIn("secret", unsupported_log.log_path().read_text(encoding="utf-8"))

    def test_item_text_and_unknown_global_flags_are_not_logged(self):
        for tokens in (("update", "gx-id", "- buy milk"), ("update", "gx-id", "--- notes here"),
                       ("update", "gx-id", "--bad flag=secret"), ("--x=secret", "update", "gx-id")):
            with self.subTest(tokens=tokens):
                self.assertEqual(self.run_tracker(*tokens)[1], 1)
                self.assertEqual(unsupported_log.summary(), [])

    def test_known_flag_missing_or_bad_value_is_not_logged(self):
        self.assertEqual(self.run_tracker("update", "gx-id", "--notes"),
                         ("Error: flag needs an argument: --notes\n", 1))
        ctx = commands.Context(api=mock.Mock(), repo="repo", root=self.tmp, cwd=self.tmp)
        with mock.patch.object(main.repo, "find_root", return_value=self.tmp / "repo"), \
                mock.patch.object(main.commands, "Context", return_value=ctx):
            self.assertEqual(self.run_tracker("defer", "gx-id", "--until", "bad-date"),
                             ("Error: invalid date: bad-date\n", 1))
        self.assertEqual(unsupported_log.summary(), [])

    def test_group_command_and_flags_after_separator(self):
        self.assertEqual(self.run_tracker("label", "list", "gx-id", "--x")[1], 1)
        self.assertEqual(unsupported_log.summary()[0]["command"], "label list --x")
        self.assertEqual(parse(["create", "--", "--x=secret"]).args, ["--x=secret"])
        with self.assertRaises(ArgvError):
            parse(["--x"])

    def test_status_lists_refused_flags(self):
        self.run_tracker("update", "gx-id", "--x=secret")
        api = mock.Mock()
        api.get.side_effect = lambda path: {"writable": True, "schema": 6, "version": "test"} if path == "/api/health" else []
        for as_json in (False, True):
            out = io.StringIO()
            with mock.patch.object(cli.console, "out", side_effect=out.write), \
                    mock.patch.object(cli.console, "err"), mock.patch.object(cli, "is_bd_lite", return_value=True):
                self.assertEqual(cli._status(api, as_json), 0)
            if as_json:
                self.assertEqual(json.loads(out.getvalue())["unsupported_calls"][0]["command"], "update --x")
            else:
                self.assertIn("bd update --x: 1 calls", out.getvalue())
                self.assertIn("in repo", out.getvalue())
