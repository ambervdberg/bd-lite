"""The report a switch to tracker prints first: unsupported bd calls, beads counts, unknown types and statuses."""

import json

from helpers import TempHomeCase
from bd_lite.admin import switch, switch_report
from bd_lite.client import settings
from switch_fixtures import EXPORT, EVENTS, FakeBd, ServerCase, answers


class CommandOfTest(TempHomeCase):
    def test_reads_the_command_as_the_client_parser_does(self):
        self.assertEqual("ready", switch_report.command_of(["ready", "--json"]))
        self.assertEqual("list", switch_report.command_of(["--json", "-C", "folder", "list"]))
        self.assertEqual("dep add", switch_report.command_of(["dep", "add", "a", "b"]))
        self.assertEqual("dolt sql", switch_report.command_of(["dolt", "sql"]))
        self.assertEqual("comments", switch_report.command_of(["comments", "x-1"]))
        self.assertIsNone(switch_report.command_of(["<command>"]))
        self.assertIsNone(switch_report.command_of(["$CMD"]))
        self.assertIsNone(switch_report.command_of([]))


class ScanTest(TempHomeCase):
    def write(self, relative, text):
        path = self.tmp / "repo" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_lists_unsupported_calls_with_their_places_and_skips_supported_ones_and_prose(self):
        self.write("AGENTS.md", "Run `bd ready` first.\nThen `bd gate list` and `bd mol pour x`.\nbd is the tracker\n")
        self.write("scripts/sync.sh", "set -e\nbd dolt push\nbd gate list | head\n")
        self.write(".claude/settings.json", json.dumps({"command": "bd prime && bd swarm status"}))
        self.write(".claude/worktrees/copy/AGENTS.md", "`bd gate list`\n")
        self.write(".claude/tmp/scratch.md", "`bd gate list`\n")
        root = self.tmp / "repo"
        found = switch_report.unsupported_calls(switch_report.repo_files(root), root)
        self.assertEqual({"gate": ["AGENTS.md:2", "scripts/sync.sh:3"], "mol": ["AGENTS.md:2"],
                          "is": ["AGENTS.md:3"], "swarm": [".claude/settings.json:1"]}, found)

    def test_user_hook_files_are_the_claude_and_codex_ones(self):
        self.assertEqual([self.tmp / ".claude" / "settings.json", self.tmp / ".claude" / "settings.local.json",
                          self.tmp / ".codex" / "hooks.json", self.tmp / ".codex" / "config.toml"],
                         switch_report.user_hook_files(self.tmp))


class BuildTest(TempHomeCase):
    def test_decision_is_a_known_type(self):
        lines = [json.dumps({"id": "al-1", "issue_type": "decision"})]
        report = switch_report.build("alpha", self.tmp, lines, [], ["decision"], [])
        self.assertEqual(report.unknown_types, [])

    def test_counts_and_types_and_statuses_bd_lite_does_not_know(self):
        lines = [json.dumps({"_type": "issue", "id": "al-1", "status": "review", "issue_type": "spike",
                             "labels": ["a"], "comments": [{"text": "c"}]}),
                 json.dumps({"_type": "issue", "id": "al-2"}),
                 json.dumps({"_type": "memory", "key": "k", "value": "v"})]
        report = switch_report.build("alpha", self.tmp, lines, ["{}"], ["signal", "molecule"], ["review", "testing"])
        self.assertEqual({"issues": 2, "labels": 1, "deps": 0, "comments": 1, "events": 1}, report.counts)
        self.assertEqual(["molecule", "spike"], report.unknown_types)
        self.assertEqual(["review", "testing"], report.unknown_statuses)

    def test_render_names_each_finding(self):
        report = switch_report.RepoReport("alpha", {"issues": 2, "labels": 1, "deps": 0, "comments": 1, "events": 3},
                                          {"gate": ["AGENTS.md:2"]}, ["spike"], ["review"])
        lines = switch_report.render([report], {"mol": ["/home/u/.claude/settings.json:4"]})
        self.assertEqual(["alpha: 2 issues, 1 labels, 0 deps, 1 comments, 3 events in beads",
                          "  bd gate: bd-lite cannot run it, used in AGENTS.md:2",
                          "  types bd-lite does not know: spike",
                          "  statuses bd-lite does not know: review",
                          "user hook files:",
                          "  bd mol: bd-lite cannot run it, used in /home/u/.claude/settings.json:4"], lines)
        self.assertTrue(switch_report.has_problems([report], {}))
        clean = switch_report.RepoReport("beta", report.counts)
        self.assertFalse(switch_report.has_problems([clean], {}))


class SwitchAsksTest(ServerCase):
    def run_switch(self, bd, go_on):
        out = []
        code = switch.switch("tracker", api=self.api, bd=bd, roots=[], repo=self.repos / "alpha", out=out.append,
                             go_on=go_on, hook_home=self.tmp)
        return code, out

    def test_the_report_comes_first_and_a_no_changes_nothing(self):
        settings.write_mode("beads")
        (self.repos / "alpha" / "AGENTS.md").write_text("Use `bd gate list`.\n", encoding="utf-8")
        (self.tmp / ".claude").mkdir()
        (self.tmp / ".claude" / "settings.json").write_text('{"command": "bd mol pour"}', encoding="utf-8")
        bd = FakeBd(answers("alpha"))
        code, out = self.run_switch(bd, lambda: False)
        self.assertEqual(1, code)
        self.assertEqual(["alpha: 2 issues, 1 labels, 1 deps, 0 comments, 1 events in beads",
                          "  bd gate: bd-lite cannot run it, used in AGENTS.md:1",
                          "user hook files:",
                          f"  bd mol: bd-lite cannot run it, used in {(self.tmp / '.claude' / 'settings.json').as_posix()}:1",
                          "bd-lite: switch stopped, nothing changed"], out)
        self.assertEqual([], self.api.get("/api/repos"))
        self.assertNotIn("dolt pull", bd.verbs("alpha"))
        self.assertFalse(self.progress_file.exists())

    def test_custom_types_and_statuses_come_from_the_beads_config(self):
        bd = FakeBd({**answers("alpha"),
                     ("alpha", "config get"): [None, (0, '{"value": "molecule"}', ""), (0, "review", "")]})
        code, out = self.run_switch(bd, lambda: False)
        self.assertIn("  types bd-lite does not know: molecule", out)
        self.assertIn("  statuses bd-lite does not know: review", out)

    def test_a_yes_goes_on_with_the_switch(self):
        bd = FakeBd(answers("alpha"))
        code, out = self.run_switch(bd, lambda: True)
        self.assertEqual((0, "bd-lite: switched 1 repo to tracker"), (code, out[-1]))
        self.assertEqual({"alpha": "tracker"}, self.api.get("/api/modes")["repos"])
        self.assertTrue(EXPORT and EVENTS)
