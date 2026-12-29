import json
import unittest
from unittest import mock

from helpers import ClientCase

from bd_lite.client import commands, text
from bd_lite.server import writes


COMMANDS = (("ready",), ("list",), ("search", "Limit task"), ("query", "status=open"))
NOTE = "... more rows, use --limit 0 to see all\n"


class LimitOutputTest(ClientCase):
    def test_list_closed_notice_follows_truncation_notice(self):
        self.create()
        self.create()
        closed = self.create()
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [closed]))
        out, err, code = self.bd("list", "--limit", "1")
        self.assertEqual((err, code), ("", 0))
        self.assertTrue(out.endswith(NOTE + "Closed issues are not shown. Add --all to see them.\n"))

    def test_limits_plain_and_json(self):
        for number in range(51):
            self.create(title=f"Limit task {number}", description="Details")
        for args in COMMANDS:
            all_out, err, code = self.bd(*args, "--limit", "0", "--json")
            self.assertEqual((err, code), ("", 0))
            all_items = json.loads(all_out)
            self.assertEqual(len(all_items), 51)
            default = 10 if args[0] == "ready" else 50
            cases = (((), default, True), (("--limit", "2"), 2, True),
                     (("-n", "2"), 2, True), (("--limit", "51"), 51, False),
                     (("--limit", "52"), 51, False), (("--limit", "0"), 51, False))
            for flags, count, cut in cases:
                for as_json in (False, True):
                    with self.subTest(command=args[0], flags=flags, json=as_json):
                        out, err, code = self.bd(*args, *flags, *(("--json",) if as_json else ()))
                        self.assertEqual(code, 0, err)
                        shown = all_items[:count]
                        if as_json:
                            self.assertEqual(out, json.dumps(shown, indent=2, ensure_ascii=False) + "\n")
                            self.assertEqual(err, NOTE if cut else "")
                        else:
                            if args[0] == "ready":
                                expected = text.ready_text(shown, True)
                            elif args[0] == "search":
                                expected = text.search_text(args[1], shown)
                            else:
                                expected = text.list_text(shown)
                            self.assertEqual(out, expected + (NOTE if cut else ""))
                            self.assertEqual(err, "")

    def test_empty_results_have_no_note(self):
        for args in COMMANDS:
            for flags in ((), ("--json",)):
                with self.subTest(command=args[0], flags=flags):
                    out, err, code = self.bd(*args, *flags)
                    self.assertEqual((err, code), ("", 0))
                    self.assertNotIn(NOTE.strip(), out)
                    if flags:
                        self.assertEqual(json.loads(out), [])

    def test_list_brief(self):
        for number in range(3):
            self.create(title=f"Limit task {number}", description="Details", notes="Notes")
        for flags in ((), ("--json",)):
            out, err, code = self.bd("list", "--brief", "-n", "2", *flags)
            self.assertEqual(code, 0, err)
            if flags:
                items = json.loads(out)
                self.assertEqual(len(items), 2)
                self.assertTrue(all(not commands._BRIEF_DROPS.intersection(item) for item in items))
                self.assertEqual(err, NOTE)
            else:
                self.assertIn("Total: 2 issues", out)
                self.assertTrue(out.endswith(NOTE))
                self.assertEqual(err, "")

    def test_help_names_unlimited_option(self):
        out, err, code = self.bd("help")
        self.assertEqual((err, code), ("", 0))
        line = next(line for line in out.splitlines() if "--limit 0" in line)
        self.assertIn("all rows", line)
        for args in COMMANDS:
            with self.subTest(command=args[0]):
                self.assertIn(args[0], line)
                out, err, code = self.bd(args[0], "--help")
                self.assertEqual((err, code), ("", 0))
                self.assertIn("maximum rows, 0 for all", out)


class LimitRequestTest(unittest.TestCase):
    def test_limit_request_preserves_server_parsing(self):
        from bd_lite.client.argv import parse

        for args in COMMANDS:
            for value, requested in (("2", "3"), ("0", "0"), ("-1", "-1"),
                                     ("abc", "abc"), ("+2", "+2"), (" 2", " 2"), ("", ""), ("²", "²")):
                with self.subTest(command=args[0], limit=value):
                    ctx = mock.Mock()
                    ctx.api.get.return_value = []
                    outcome = commands.HANDLERS[args[0]](parse([*args, f"--limit={value}", "--json"]), ctx)
                    self.assertEqual(ctx.api.get.call_args.args[1]["limit"], requested)
                    self.assertEqual((outcome.stdout, outcome.stderr), ("[]\n", ""))
