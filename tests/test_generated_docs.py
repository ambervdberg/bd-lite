import json
import re
import unittest
from unittest import mock

from bd_lite.client.argv import COMMANDS, GLOBAL, GROUPS, VALUE
from bd_lite.server.api import ADMIN_WRITES, GET_ROUTES, REPO_READS, REPO_WRITES
from scripts import gen_api_docs, gen_support
from scripts.genblock import END, START, replace_block


class GeneratedDocsTest(unittest.TestCase):
    def test_docs_are_current(self):
        for module, script in ((gen_support, "gen_support"), (gen_api_docs, "gen_api_docs")):
            with self.subTest(script=script):
                message = f"Run uv run --locked python scripts/{script}.py"
                try:
                    generated = module.generate()
                except ValueError as error:
                    self.fail(f"{message}: {error}")
                self.assertEqual(module.DOC.read_text(encoding="utf-8"), generated, message)
                self.assertNotIn(b"\r", module.DOC.read_bytes())

    def test_version_promise_stays_outside_the_generated_block(self):
        promise = ("From 1.0.0 on, commands, flags, exit codes and `--json` fields change or go away only in a major version. "
                   "New ones come in a minor version. Other printed text may change in any release.")
        text = gen_support.generate()
        self.assertIn(promise, text[:text.index(START)])

    def test_board_commands_include_open_and_startup(self):
        text = gen_support.generate()
        for command in ("bd-lite board start --open", "bd-lite board stop",
                        "bd-lite board startup on", "bd-lite board startup off"):
            self.assertIn(f"`{command}`", text)
        self.assertIn("Serve the board when your computer starts.", text)
        self.assertIn("Keep the board off when your computer starts.", text)
        self.assertNotIn("serve the board on startup or keep it off", text)
        self.assertNotIn("--print", text)

    def test_exit_codes_stay_outside_the_generated_block(self):
        text = gen_support.generate()
        self.assertIn("## Exit codes", text[text.index(END):])
        for code in (0, 1, 2, 13, 130):
            self.assertIn(f"- `{code}`:", text[text.index(END):])

    def test_fake_command_causes_drift(self):
        with mock.patch.dict(COMMANDS, {"fake-command": {}}):
            self.assertNotEqual(gen_support.DOC.read_text(encoding="utf-8"), gen_support.generate())

    def test_accepted_flag_is_removed_from_refused_flags(self):
        with mock.patch.dict(COMMANDS["ready"], {"--priority": ("limit", VALUE)}):
            text = gen_support.generate()
        table = text.split("<!-- generated:flags:start -->")[1].split("<!-- generated:flags:end -->")[0]
        row = next(line for line in table.splitlines() if line.startswith("| `ready` |"))
        self.assertNotIn("`--priority`", row)
        self.assertIn("`--assignee`", row)
        self.assertNotEqual(gen_support.DOC.read_text(encoding="utf-8"), text)

    def test_accepted_missing_command_is_removed(self):
        with mock.patch.dict(COMMANDS, {"edit": {}}):
            text = gen_support.generate()
        table = text.split("<!-- generated:missing:start -->")[1].split("<!-- generated:missing:end -->")[0]
        row = next(line for line in table.splitlines() if line.startswith("| Items |"))
        self.assertNotIn("`edit`", row)
        self.assertIn("`create-form`", row)

    def test_accepted_group_subcommand_is_removed(self):
        with mock.patch.dict(GROUPS, {"label": (*GROUPS["label"], "propagate")}):
            text = gen_support.generate()
        table = text.split("<!-- generated:missing:start -->")[1].split("<!-- generated:missing:end -->")[0]
        self.assertNotIn("`label propagate`", table)

    def test_command_matching_uses_leading_words_and_longest_form(self):
        with mock.patch.dict(COMMANDS, {"assign": {}, "q": {}, "label": {}}):
            for command in ('assign <id> <name>', 'q "<title>"', 'dep add <id1> <id2>'):
                with self.subTest(command=command):
                    self.assertTrue(gen_support.accepted_command(command))
            self.assertFalse(gen_support.accepted_command("label propagate"))
            self.assertFalse(gen_support.accepted_command("dolt"))
            table = gen_support.missing_tables()["replacements"]
            self.assertNotIn("`assign <id> <name>`", table)
            self.assertNotIn('`q "<title>"`', table)

    def test_empty_rows_and_their_notes_are_removed(self):
        reference = json.loads((gen_support.ROOT / "scripts" / "beads_1_3_1.json").read_text(encoding="utf-8"))
        with mock.patch.dict(GLOBAL, {flag: ("unused", VALUE)
                                     for names in reference["flags"].values() for flag in names}):
            self.assertEqual(gen_support.missing_tables()["flags"], "| Command | Refused flags |\n| --- | --- |")
        with mock.patch.dict(COMMANDS, {"github": {}, "gitlab": {}, "jira": {}, "linear": {},
                                       "ado": {}, "notion": {}, "mail": {}, "dolt": {}}):
            table = gen_support.missing_tables()["missing"]
            self.assertNotIn("| Other trackers |", table)
            self.assertNotIn("apart from the three above", table)

    def test_beads_flag_reference_has_commands_and_flag_names(self):
        reference = json.loads((gen_support.ROOT / "scripts" / "beads_1_3_1.json").read_text(encoding="utf-8"))
        for command, flags in reference["flags"].items():
            with self.subTest(command=command):
                self.assertTrue(command.strip())
                self.assertTrue(all(flag.startswith("-") for flag in flags))

    def test_api_headings_keep_placeholders_inside_code(self):
        text = gen_api_docs.DOC.read_text(encoding="utf-8")
        for heading in re.findall(r"^#{1,6} .+$", text, re.MULTILINE):
            without_code = re.sub(r"`[^`]*`", "", heading)
            self.assertNotRegex(without_code, r"<[A-Za-z_][\w-]*>", heading)

    def test_fake_route_is_refused_in_each_table(self):
        for table, key in ((GET_ROUTES, "/api/fake"), (REPO_READS, "fake"),
                           (REPO_WRITES, "fake"), (ADMIN_WRITES, "fake")):
            with self.subTest(key=key, table=id(table)), mock.patch.dict(table, {key: object()}):
                with self.assertRaisesRegex(ValueError, "route documentation mismatch: missing"):
                    gen_api_docs.generate()

    def test_removed_route_is_refused(self):
        with mock.patch.dict(GET_ROUTES):
            del GET_ROUTES["/api/health"]
            with self.assertRaisesRegex(ValueError, "stale.*health"):
                gen_api_docs.generate()

    def test_aliases_are_grouped_and_global_flags_listed_once(self):
        text = gen_support.generate()
        self.assertIn("\n## Command list\n", text)
        self.assertNotIn("\n## Commands\n", text)
        self.assertIn("`-n, --limit` (value)", text)
        self.assertIn("`--label, --labels, -l` (value, repeats)", text)
        self.assertIn("`--hook-json` (optional value with =)", text)
        flags = [name for group in re.findall(r"`([^`]+)`", text[text.index(START):]) for name in group.split(", ")]
        for flag in GLOBAL:
            self.assertEqual(flags.count(flag), 1)

    def test_regeneration_notes_follow_generated_blocks(self):
        for module in (gen_support, gen_api_docs):
            with self.subTest(module=module.__name__):
                text = module.generate()
                self.assertNotIn("Regenerate", text[:text.index(END)])
                self.assertIn("Regenerate this reference with", text[text.index(END):])

    def test_unknown_local_command_requires_classification(self):
        with mock.patch.object(gen_support, "LOCAL", (*gen_support.LOCAL, "fake-local")):
            with self.assertRaisesRegex(ValueError, "no-op classification.*fake-local"):
                gen_support.generate()


class GeneratedBlockTest(unittest.TestCase):
    def test_named_blocks_are_independent(self):
        original = f"{START}\nmain\n{END}\n<!-- generated:flags:start -->\nold\n<!-- generated:flags:end -->\n"
        expected = original.replace("\nold\n", "\nnew\n")
        self.assertEqual(replace_block(original, "new", "flags"), expected)
        self.assertEqual(replace_block(expected, "new", "flags"), expected)

    def test_named_markers_require_one_ordered_pair(self):
        start, end = "<!-- generated:flags:start -->", "<!-- generated:flags:end -->"
        for text in ("", start, end, f"{end}\n{start}\n", f"{start}\n{start}\n{end}\n",
                     f"{start}\n{end}\n{end}\n", f"inline {start}\n{end}\n", f"{start}\ninline {end}\n"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "marker lines"):
                replace_block(text, "new", "flags")

    def test_replaces_only_the_block(self):
        original = f"Hand-written intro.\n\n{START}\nold\n{END}\n\nHand-written ending.\n"
        expected = f"Hand-written intro.\n\n{START}\nnew\n{END}\n\nHand-written ending.\n"
        self.assertEqual(replace_block(original, "new\n"), expected)
        self.assertEqual(replace_block(expected, "new\n"), expected)

    def test_missing_duplicate_reversed_or_inline_markers_fail(self):
        for text in ("", START, END, f"{END}\n{START}\n", f"{START}\n{START}\n{END}\n",
                     f"inline {START}\n{END}\n", f"{START}\ninline {END}\n"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "marker lines"):
                replace_block(text, "new")
