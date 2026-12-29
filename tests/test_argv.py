import unittest

from bd_lite.client.argv import ArgvError, GroupUsage, UnknownFlag, Unsupported, parse


class ArgvTest(unittest.TestCase):
    def test_blocked_dep_tree_and_delete_flags(self):
        self.assertEqual(parse(["blocked", "--parent", "gx-1", "-l", "a,b", "--label", "c",
                                "--label-any", "x,y", "--exclude-label", "z"]).flags,
                         {"parent": "gx-1", "label": ["a,b", "c"], "label_any": ["x,y"], "exclude_label": ["z"]})
        self.assertEqual(parse(["dep", "tree", "gx-1", "-d", "2", "--direction=both", "--reverse",
                                "--show-all-paths"]).flags,
                         {"max_depth": "2", "direction": "both", "reverse": True, "show_all_paths": True})
        self.assertEqual(parse(["delete", "gx-1", "-f", "--cascade", "--dry-run", "--from-file", "ids"]).flags,
                         {"force": True, "cascade": True, "dry_run": True, "from_file": "ids"})
        for flag in ("--status", "--format", "--max-rows"):
            with self.subTest(flag=flag), self.assertRaises(ArgvError):
                parse(["dep", "tree", "gx-1", flag, "x"])

    def test_dolt_sync_compatibility_flags(self):
        self.assertEqual(parse(["dolt", "push", "--force"]).flags, {"force": True})
        self.assertEqual(parse(["dolt", "pull", "--remote", "origin"]).flags, {"remote": "origin"})
        with self.assertRaises(ArgvError):
            parse(["dolt", "pull", "--remote"])

    def test_list_ephemeral_flag(self):
        self.assertEqual(parse(["list", "--ephemeral"]).flags, {"ephemeral": True})

    def test_hook_json_alone_and_with_a_style(self):
        self.assertEqual(parse(["prime", "--hook-json"]).flags["hook_json"], "default")
        self.assertEqual(parse(["prime", "--hook-json=cursor"]).flags["hook_json"], "cursor")
        # An optional value never eats the next word, so a later flag still parses.
        self.assertEqual(parse(["prime", "--hook-json", "--no-memories"]).flags,
                         {"hook_json": "default", "no_memories": True})

    def test_global_flags_before_and_after_the_command(self):
        call = parse(["-C", "/x", "--json", "ready", "--exclude-label", "human,triage,po", "-n", "0", "--actor", "Claude"])
        self.assertEqual((call.command, call.cwd, call.json, call.actor), ("ready", "/x", True, "Claude"))
        self.assertEqual(call.flags, {"exclude_label": ["human,triage,po"], "limit": "0"})

    def test_labels_is_an_alias_of_label_on_each_read_command(self):
        for command in ("list", "ready", "count"):
            self.assertEqual(parse([command, "--labels", "human"]).flags, parse([command, "--label", "human"]).flags)
            self.assertEqual(parse([command, "--labels=human"]).flags, {"label": ["human"]})

    def test_two_word_commands(self):
        self.assertEqual(parse(["dep", "add", "a", "b", "-t", "discovered-from"]).command, "dep add")
        self.assertEqual(parse(["comments", "add", "a", "-f", "x.md"]).flags, {"file": "x.md"})
        self.assertEqual(parse(["comments", "gx-1"]).command, "comments")
        self.assertEqual(parse(["human", "respond", "gx-1", "--file", "r.md"]).args, ["gx-1"])
        self.assertEqual(parse(["dolt", "push"]).command, "dolt push")
        self.assertEqual(parse(["dolt", "remote", "list"]).command, "dolt remote")
        self.assertEqual(parse(["dep", "list", "a", "--direction=up", "-t", "blocks"]).flags, {"direction": "up", "type": "blocks"})
        self.assertEqual(parse(["events", "tail", "--since", "3"]).flags, {"since": "3"})

    def test_empty_value_is_still_a_value(self):
        call = parse(["update", "gx-1", "--if-assignee", "", "--assignee", "Lock"])
        self.assertEqual(call.flags, {"if_assignee": "", "assignee": "Lock"})
        self.assertEqual(parse(["update", "gx-1", "--if-assignee="]).flags, {"if_assignee": ""})

    def test_update_parent(self):
        self.assertEqual(parse(["update", "gx-1", "--parent", "gx-2"]).flags, {"parent": "gx-2"})
        self.assertEqual(parse(["update", "gx-1", "--parent", ""]).flags, {"parent": ""})
        self.assertEqual(parse(["update", "gx-1", "--parent="]).flags, {"parent": ""})

    def test_equals_form_and_repeated_multi_flags(self):
        call = parse(["update", "gx-1", "--priority=1", "--add-label", "a", "--add-label", "b"])
        self.assertEqual(call.flags, {"priority": "1", "add_label": ["a", "b"]})

    def test_short_value_flags_take_attached_values(self):
        separated = parse(["list", "-n", "0"])
        for flag in ("-n0", "-n=0"):
            with self.subTest(flag=flag):
                self.assertEqual(parse(["list", flag]), separated)
        self.assertEqual(parse(["update", "gx-1", "-p1", "-d="]).flags, {"priority": "1", "description": ""})

    def test_short_multi_flags_take_repeated_attached_values(self):
        self.assertEqual(parse(["list", "-sopen", "-sin_progress"]).flags, {"status": ["open", "in_progress"]})

    def test_single_dash_long_flag_with_equals_stays_unknown(self):
        with self.assertRaisesRegex(UnknownFlag, r"^unknown flag: -reason=x.*--reason") as caught:
            parse(["close", "gx-1", "-reason=x"])
        self.assertEqual(caught.exception.flag, "-r")

    def test_unknown_flag_is_an_error_in_bd_words(self):
        with self.assertRaisesRegex(ArgvError, "^unknown flag: --bogus$"):
            parse(["list", "--bogus"])

    def test_value_flag_at_the_end_needs_a_value(self):
        with self.assertRaises(ArgvError):
            parse(["list", "--status"])

    def test_unsupported_commands_name_themselves(self):
        for tokens, name in ((["doctor"], "doctor"), (["mol", "pour", "x"], "mol"), (["gate", "--help"], "gate")):
            with self.assertRaises(Unsupported) as caught:
                parse(tokens)
            self.assertEqual(caught.exception.command, name)

    def test_a_group_without_a_known_subcommand_raises_group_usage(self):
        for tokens, group, unknown, help in ((["label", "--help"], "label", "", True), (["label"], "label", "", False),
                                             (["dep", "cycles", "x"], "dep", "cycles", False),
                                             (["attachment", "-h"], "attachment", "", True)):
            with self.assertRaises(GroupUsage) as caught:
                parse(tokens)
            self.assertEqual((caught.exception.group, caught.exception.unknown, caught.exception.help),
                             (group, unknown, help))

    def test_init_takes_beads_prefix_flags(self):
        self.assertEqual(parse(["init", "--prefix", "ab"]).flags, {"prefix": "ab"})
        self.assertEqual(parse(["init", "--non-interactive", "-p", "ab"]).flags, {"non_interactive": True, "prefix": "ab"})

    def test_query_stale_and_history_flags(self):
        self.assertEqual(parse(["query", "type=bug", "-a", "-n", "5"]).flags, {"all": True, "limit": "5"})
        self.assertEqual(parse(["stale", "-d", "14", "-s", "open"]).flags, {"days": "14", "status": ["open"]})
        self.assertEqual(parse(["history", "gx-1"]).args, ["gx-1"])

    def test_no_command_is_help_and_dash_version_is_version(self):
        self.assertEqual(parse([]).command, "help")
        self.assertEqual(parse(["--version"]).command, "version")

    def test_double_dash_ends_flags_and_lone_dash_is_positional(self):
        self.assertEqual(parse(["comment", "gx-1", "--", "--not-a-flag"]).args, ["gx-1", "--not-a-flag"])
        self.assertEqual(parse(["import", "-"]).args, ["-"])

    def test_every_flag_the_research_list_uses_parses(self):
        for tokens in (
            ["search", "q", "--all"],
            ["list", "--status", "open,in_progress", "-n", "0", "--json"],
            ["list", "--label", "x", "--all", "--created-after", "2026-01-01", "--closed-after", "2026-01-01"],
            ["list", "--title-contains", "deploy", "--include-ephemeral", "--type", "signal", "--status", "open"],
            ["show", "a", "b", "--include-dependents", "--brief-deps", "--json"],
            ["create", "-f", "x.md", "--json"],
            ["create", "--title", "t", "--body-file", "b.md", "--labels", "a,b", "--type", "task", "--priority", "1"],
            ["create", "--title", "t", "--description", "d", "--acceptance", "a", "--silent", "--parent", "p"],
            ["create", "--ephemeral", "--type", "signal", "--deps", "discovered-from:gx-1"],
            ["update", "a", "--claim"], ["update", "a", "--status", "open", "--if-status", "blocked"],
            ["update", "a", "--remove-label", "x", "--title", "t", "--notes", "n", "--design", "d", "--body-file", "b.md"],
            ["close", "a", "b", "--reason", "Done", "--force"], ["reopen", "a"], ["undefer", "a"],
            ["defer", "a", "--until", "2099-01-01"],
            ["create", "--title", "t", "--design-file", "d.md"], ["update", "a", "--design-file", "d.md"],
            ["defer", "a", "--until", "2099-01-01", "--reason", "later"], ["prime", "--no-memories"], ["status", "--json"],
            ["count", "--status", "open", "-t", "task", "-a", "x", "-l", "y", "--json"],
            ["dep", "remove", "a", "b"], ["label", "add", "a", "x"], ["label", "remove", "a", "x"],
            ["comment", "a", "text"], ["human", "list", "--json"], ["stats", "--json"], ["memories", "kw"],
            ["remember", "fact", "--key", "k"], ["forget", "k"], ["search", "q", "--json"], ["children", "a"],
            ["events", "export", "--json"], ["export", "--all"], ["prime"], ["version"], ["dolt", "pull"],
            ["list", "--label-any", "triage,po", "--status", "open", "-n", "0", "--json"],
            ["list", "--all", "--external-contains", "app:release", "-n", "0", "--json"],
            ["dep", "list", "a", "b", "--direction=up", "-t", "blocks", "--json"], ["comment", "a", "--file", "c.md"],
            ["update", "a", "--external-ref", "team:gx-1"], ["dolt", "remote", "list"],
            ["list", "--status=in_progress", "--brief", "-n", "0", "--json"], ["create", "--title", "t", "--stdin"],
            ["update", "a", "--stdin"], ["comment", "a", "--stdin"],
            ["query", "status=open AND priority<=1", "-n", "0", "--all", "--json"], ["count", "type=bug", "--json"],
            ["stale", "--days", "30", "--status", "open,in_progress", "-n", "10", "--json"], ["history", "a", "--json"],
        ):
            parse(tokens)


class GroupUsageTableTest(unittest.TestCase):
    def test_every_group_subcommand_has_a_usage_line_that_starts_with_its_name(self):
        from bd_lite.client.argv import GROUP_USAGE, GROUPS

        expected = {f"{group} {sub}" for group, subs in GROUPS.items() for sub in subs}
        self.assertEqual(set(GROUP_USAGE), expected)
        for name, line in GROUP_USAGE.items():
            self.assertTrue(line.startswith(name), name)
