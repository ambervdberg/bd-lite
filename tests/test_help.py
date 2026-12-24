import contextlib
import io
import json
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from helpers import ClientCase

from bd_lite import DOCS_URL
from bd_lite.admin.cli import build_parser
from bd_lite.attachment_types import EXTENSIONS
from bd_lite.client import main, settings, text
from bd_lite.client.argv import BOOL, COMMANDS, GLOBAL, GROUPS, MULTI, OPTIONAL, VALUE, group_usage, parse
from bd_lite.client.help_render import command_help, help_for_words
from bd_lite.client.help_table import HELP

ROOT = Path(__file__).resolve().parents[1]


class HelpTableTest(unittest.TestCase):
    def test_table_matches_parser(self):
        self.assertEqual(HELP.keys(), COMMANDS.keys())
        for name, flags in COMMANDS.items():
            with self.subTest(command=name):
                help = HELP[name]
                self.assertTrue(help.summary.strip())
                self.assertTrue(help.usage.startswith(name))
                self.assertEqual(set(help.options), {dest for dest, _ in flags.values()})
                for dest, kind in flags.values():
                    placeholder, description = help.options[dest]
                    self.assertTrue(description.strip())
                    if kind == BOOL:
                        self.assertEqual(placeholder, "")
                    else:
                        self.assertIn(kind, (VALUE, MULTI, OPTIONAL))
                        self.assertTrue(placeholder.strip())

    def test_attach_help_names_each_allowed_type_and_the_limit(self):
        help_text = command_help("attach")
        for label, _ in EXTENSIONS.values():
            with self.subTest(label=label):
                self.assertIn(label, help_text)
        self.assertIn("10 MB", help_text)

    def test_close_layout(self):
        self.assertEqual(command_help("close"),
                         "Close one or more issues.\n\n"
                         "Usage: bd close <id> [<id>...] [options]\n\n"
                         "Options:\n"
                         "  -r, --reason <text>  why it is closed\n"
                         "  --force              close it even when another person holds it as assignee\n\n"
                         "bd help lists all commands and the options they share.\n")

    def test_tracker_help_exits_before_api_and_repo_lookup(self):
        config = settings.Config(server_url="http://127.0.0.1:1")
        for name in COMMANDS:
            if name == "help":
                continue
            with (self.subTest(command=name),
                  mock.patch.object(main, "Api", side_effect=AssertionError("help called the API")),
                  mock.patch.object(main.repo, "find_root", side_effect=AssertionError("help looked up a repo")),
                  mock.patch.object(main.console, "out") as out):
                self.assertEqual(main._run_tracker([*name.split(), "--help"], config, None), 0)
                out.assert_called_once_with(command_help(name))

    def test_optional_value_and_alias_order(self):
        self.assertIn("--hook-json[=<style>]", command_help("prime"))
        self.assertIn("-l, --label, --labels <labels>", command_help("list"))
        self.assertIn("-l, --label, --labels <labels>", command_help("create"))
        self.assertNotIn("Options:", command_help("version"))
        for flag in GLOBAL:
            if flag.startswith("--"):
                self.assertNotIn(flag, command_help("close"))

    def test_help_values_and_positionals_still_parse(self):
        for words, args, flags in (
            (["create", "--title", "--help"], [], {"title": "--help"}),
            (["close", "--reason", "--help", "x"], ["x"], {"reason": "--help"}),
            (["close", "x", "--", "--help"], ["x", "--help"], {}),
        ):
            with self.subTest(words=words):
                call = parse(words)
                self.assertEqual(call.args, args)
                self.assertEqual(call.flags, flags)

    def test_docs_url_matches_metadata_and_stays_out_of_setup(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["urls"]["Documentation"], DOCS_URL)
        for path in (ROOT / "src/bd_lite/admin").glob("setup*.py"):
            self.assertNotIn("github.io", path.read_text(encoding="utf-8"), str(path))

    def test_admin_help_ends_with_docs(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            build_parser().parse_args(["--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertTrue(output.getvalue().rstrip().endswith(f"Docs: {DOCS_URL}"))

    def test_command_and_group_help_have_no_docs_url(self):
        for name in COMMANDS:
            self.assertNotIn(DOCS_URL, command_help(name))
            self.assertNotIn(DOCS_URL, help_for_words(name.split()))
        for group in GROUPS:
            self.assertNotIn(DOCS_URL, group_usage(group))


class CommandHelpTest(ClientCase):
    def test_each_command_help_and_short_help(self):
        for name, flags in COMMANDS.items():
            if name == "help":
                continue
            with self.subTest(command=name):
                long = self.bd(*name.split(), "--help")
                self.assertEqual(long, self.bd(*name.split(), "-h"))
                out, err, code = long
                self.assertEqual((err, code), ("", 0))
                self.assertTrue(out.startswith(HELP[name].summary))
                self.assertIn(f"Usage: bd {HELP[name].usage}", out)
                for flag in flags:
                    if flag.startswith("--"):
                        self.assertIn(flag, out)

    def test_comments_help_includes_add_help(self):
        out, err, code = self.bd("comments", "--help")
        self.assertEqual((err, code), ("", 0))
        self.assertIn("Usage: bd comments <id>", out)
        self.assertIn(command_help("comments add"), out)
        added, err, code = self.bd("comments", "add", "--help")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(added, command_help("comments add"))
        self.assertNotIn("Usage: bd comments <id>", added)

    def test_help_command_matches_command_flags(self):
        for name in ("close", "label add", "comments"):
            with self.subTest(command=name):
                self.assertEqual(self.bd("help", *name.split()), self.bd(*name.split(), "--help"))
        self.assertEqual(self.bd("help", "label"), (group_usage("label"), "", 0))
        for words in (("nope",), ("close", "extra")):
            self.assertEqual(self.bd("help", *words),
                             ("", f'Error: unknown command "{" ".join(words)}". bd help lists the commands.\n', 1))

    def test_general_help_ends_with_docs(self):
        for args in (("help",), ("help", "--help"), ("help", "-h"), ("help", "close", "--help")):
            with self.subTest(args=args):
                self.assertEqual(self.bd(*args), (text.USAGE, "", 0))
                self.assertTrue(text.USAGE.rstrip().endswith(f"Docs: {DOCS_URL}"))

    def test_help_ignores_json_arguments_and_missing_cwd(self):
        expected = (command_help("close"), "", 0)
        for args in (("close", "x", "-r", "why", "-h"),
                     ("close", "--json", "--help"),
                     ("--json", "close", "--help"),
                     ("-C", str(self.tmp / "missing"), "close", "--help")):
            with self.subTest(args=args):
                self.assertEqual(self.bd(*args), expected)

    def test_help_outside_repo_with_unreachable_server(self):
        folder = self.tmp / "outside"
        folder.mkdir()
        (settings.config_home() / "config.json").write_text(
            json.dumps({"server_url": "http://127.0.0.1:1", "real_bd": ""}), encoding="utf-8")
        self.assertEqual(self.bd("-C", str(folder), "list", "--help"), (command_help("list"), "", 0))

    def test_tracker_help_needs_no_api_or_repo_lookup(self):
        issue_id = self.create()
        with self.db.read() as conn:
            before = list(conn.iterdump())
        config = settings.load_config()
        with (mock.patch.object(main, "Api", side_effect=AssertionError("help called the API")),
              mock.patch.object(main.repo, "find_root", side_effect=AssertionError("help looked up a repo")),
              mock.patch.object(main.console, "out") as out):
            self.assertEqual(main._run_tracker(["close", issue_id, "--help"], config, self.repo_dir), 0)
            out.assert_called_once_with(command_help("close"))
        with (mock.patch.object(main.modes, "mode_for", return_value="tracker"),
              mock.patch.object(main.Api, "get", side_effect=AssertionError("help read from the API")),
              mock.patch.object(main.Api, "post", side_effect=AssertionError("help wrote to the API"))):
            self.assertEqual(self.bd("close", issue_id, "--help"), (command_help("close"), "", 0))
        with self.db.read() as conn:
            self.assertEqual(list(conn.iterdump()), before)

    def test_beads_mode_still_uses_native_help(self):
        with (mock.patch.object(main.modes, "mode_for", return_value="beads"),
              mock.patch.object(main.passthrough, "run_real_bd", return_value=0) as native):
            self.assertEqual(self.bd("close", "--help"), ("", "", 0))
            native.assert_called_once_with(["close", "--help"], "")

    def test_unknown_command_still_is_unsupported(self):
        out, err, code = self.bd("bogus", "--help")
        self.assertEqual((out, code), ("", 2))
        self.assertIn("bogus: not supported by bd-lite.", err)

    def test_dolt_push_without_help_stays_a_no_op(self):
        self.assertEqual(self.bd("dolt", "push"), ("bd-lite: no sync needed\n", "", 0))
