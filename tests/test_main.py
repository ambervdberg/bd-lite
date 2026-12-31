import ast
import json
import os
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from helpers import ClientCase, TempHomeCase

from bd_lite import VERSION
from bd_lite.client import argv, commands, passthrough, settings
from bd_lite.client.commands import PRIME_FILE
from bd_lite.proc import NO_WINDOW
from bd_lite.server import writes


TITLE_RULE = "When you name an item to the user, write its title, never only its id."


def prime_guide(rule=TITLE_RULE):
    return PRIME_FILE.read_text(encoding="utf-8").replace("{item_rule}", rule)


class PrimeUpdateCheckTest(TempHomeCase):
    def prime(self, api, repo="repo", *flags):
        ctx = commands.Context(api, repo, self.tmp, self.tmp)
        return commands.run(argv.parse(["prime", *flags]), ctx)

    def test_prime_starts_with_new_version_notice(self):
        api = mock.Mock()
        api.get.side_effect = [[], {"new_version": "1.1.0"}]
        result = self.prime(api)
        self.assertEqual((result.stderr, result.code), ("", 0))
        self.assertEqual(result.stdout, "bd-lite 1.1.0 is out. Ask the user if you should run `bd-lite upgrade`.\n\n"
                         + prime_guide())
        self.assertEqual(api.get.call_args_list, [mock.call("/api/r/repo/memories"), mock.call("/api/settings")])

    def test_prime_without_new_version_and_with_settings_errors(self):
        for result in ({"new_version": None, "board": False}, {"new_version": None}, {},
                       commands.Unreachable("http://localhost:1"),
                       commands.ApiError(500, "down", 1, [], None)):
            with self.subTest(result=result):
                api = mock.Mock()
                api.get.side_effect = [[], result]
                self.assertEqual(self.prime(api), commands.Outcome(prime_guide()))
                self.assertEqual(api.get.call_args_list, [mock.call("/api/r/repo/memories"), mock.call("/api/settings")])

    def test_prime_board_rule_uses_server_url_and_encoded_repo(self):
        for repo, encoded in (("repo", "repo"), ("my repo (a)+#", "my%20repo%20%28a%29%2B%23")):
            for base, clean in (("http://127.0.0.1:8790/", "http://127.0.0.1:8790"),
                                ("https://test-user-info:secret@example.test:8790/tracker/?token=private#hidden",
                                 "https://example.test:8790/tracker"),
                                ("http://test-user-info:secret@[::1]:8790/", "http://[::1]:8790")):
                for flags in ((), ("--hook-json",)):
                    with self.subTest(repo=repo, base=base, flags=flags):
                        api = mock.Mock(base_url=base, token="private")
                        api.get.side_effect = [[], {"board": True}]
                        result = self.prime(api, repo, *flags)
                        rule = (
                            "When you name an item to the user, write its title as a link to the board, never only its id: "
                            f"`[<title>]({clean}/board?repo={encoded}#bead=<id>)`. "
                            "If other rules in this session name another link, use that one."
                        )
                        output = (json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
                                  if flags else result.stdout)
                        self.assertEqual(output, prime_guide(rule))
                        self.assertEqual((result.stderr, result.code), ("", 0))
                        for secret in ("test-user-info", "secret", "private", "hidden"):
                            self.assertNotIn(secret, result.stdout + result.stderr)
                        self.assertEqual(api.get.call_args_list,
                                         [mock.call(f"/api/r/{encoded}/memories"), mock.call("/api/settings")])

    def test_prime_unreachable_prints_title_rule_without_credentials(self):
        url = "https://test-user-info:secret@example.test:8790/tracker/?token=private#hidden"
        for flags in ((), ("--hook-json",)):
            with self.subTest(flags=flags):
                api = mock.Mock(base_url=url, token="private")
                api.get.side_effect = commands.Unreachable(url)
                result = self.prime(api, "repo", *flags)
                output = (json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
                          if flags else result.stdout)
                self.assertEqual(output, prime_guide())
                self.assertEqual((result.stderr, result.code),
                                 ("bd-lite server not reachable at https://example.test:8790/tracker\n", 0))
                for secret in ("test-user-info", "secret", "private", "hidden"):
                    self.assertNotIn(secret, result.stdout + result.stderr)
                api.get.assert_called_once_with("/api/r/repo/memories")

    def test_prime_local_rules_replace_the_item_rule(self):
        settings.config_home().mkdir(parents=True)
        (settings.config_home() / "prime-local.md").write_text("## Rules\n\n- Use local rules.\n", encoding="utf-8")
        for board in (False, True):
            with self.subTest(board=board):
                api = mock.Mock(base_url="http://127.0.0.1:8790")
                api.get.side_effect = [[], {"board": board}]
                result = self.prime(api)
                self.assertIn("## Rules\n\n- Use local rules.\n\n## Find work", result.stdout)
                self.assertNotIn("When you name an item", result.stdout)
                self.assertNotIn("{item_rule}", result.stdout)
                self.assertEqual((result.stderr, result.code), ("", 0))

    def test_prime_memory_budget_counts_the_board_rule(self):
        api = mock.Mock(base_url="http://127.0.0.1:8790")
        api.get.side_effect = [[{"key": str(n), "value": "x" * 80} for n in range(200)], {"board": True}]
        with mock.patch.dict(os.environ, {"BD_PRIME_MAX_MEMORIES": ""}):
            result = self.prime(api)
        self.assertIn("title as a link to the board", result.stdout)
        self.assertLessEqual(len(result.stdout), commands.PRIME_MAX_CHARS)
        self.assertRegex(result.stdout, r"- \d+ more: run `bd memories` to see all\.\n$")


class MainTest(ClientCase):
    def setUp(self):
        super().setUp()
        # The prime tests here expect the rule without a board link. PrimeUpdateCheckTest covers the link.
        self.db.write(lambda c: writes.set_board_on(c, False))

    def test_search_all_includes_closed_issues(self):
        opened = self.create(title="Update open")
        closed = self.create(title="Update done")
        self.db.write(lambda c: writes.close(c, "gx", "t", [closed]))
        for args in (("search", "Update", "--json"),
                     ("search", "Update", "--json", "--all"),
                     ("search", "Update", "--json", "-a")):
            with self.subTest(args=args):
                out, err, code = self.bd(*args)
                self.assertEqual((err, code), ("", 0))
                issues = {item["id"]: item for item in json.loads(out)}
                self.assertEqual(set(issues), {opened, closed})
                self.assertEqual(issues[closed]["status"], "closed")

    def test_list_ephemeral_reaches_the_server_filter(self):
        self.create(title="Normal signal", issue_type="signal")
        signal = self.create(title="Ephemeral signal", issue_type="signal", ephemeral=True)
        for extra in ((), ("--include-ephemeral",)):
            with self.subTest(extra=extra):
                out, err, code = self.bd("list", "--ephemeral", "--json", *extra)
                self.assertEqual((err, code), ("", 0))
                self.assertEqual([item["id"] for item in json.loads(out)], [signal])

    def _new_modules(self) -> list[str]:
        script = ("import sys; before = set(sys.modules); import bd_lite.client.main; "
                  "print([m for m in sys.modules if m not in before])")
        out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, creationflags=NO_WINDOW)
        self.assertEqual(out.returncode, 0, out.stderr)
        return ast.literal_eval(out.stdout)

    def test_client_imports_only_the_standard_library(self):
        # Only what the import adds: the venv's .pth already loaded _virtualenv, and __main__ is never stdlib.
        foreign = [m for m in self._new_modules()
                   if m.split(".")[0] not in sys.stdlib_module_names and m.split(".")[0] != "bd_lite"]
        self.assertEqual(foreign, [])

    def test_client_does_not_load_the_server_or_admin(self):
        # The client ships to machines without the server.
        loaded = [m for m in self._new_modules() if m.startswith(("bd_lite.server", "bd_lite.admin"))]
        self.assertEqual(loaded, [])

    def test_prime_names_only_commands_bd_lite_parses(self):
        spans = sorted(set(re.findall(r"`(bd [^`]+)`", PRIME_FILE.read_text(encoding="utf-8"))))
        self.assertTrue(spans)
        for span in spans:
            with self.subTest(span):
                tokens = shlex.split(re.sub(r"<[^>]*>", "x", span))[1:]
                try:
                    argv.parse(tokens)
                except argv.GroupUsage as usage:
                    self.assertTrue(usage.help, "only a `--help` span may name a group with no subcommand")

    def test_prime_covers_commands_agents_need(self):
        skip = {
            "init": "Repo setup belongs to the user.",
            "version": "Version checks belong to install troubleshooting.",
            "import": "Bulk imports belong to data migration.",
            "export": "Bulk exports belong to data migration.",
            "events export": "Event exports belong to audit tooling.",
            "events tail": "Event polling belongs to integrations.",
            "dolt push": "Compatibility call that does nothing.",
            "dolt pull": "Compatibility call that does nothing.",
            "dolt remote": "Compatibility call that does nothing.",
            "hooks run": "Compatibility call for beads git hooks.",
            "stats": "Repo totals are listed by bd help.",
            "status": "Repo totals are listed by bd help.",
            "count": "Issue counts are listed by bd help.",
            "history": "Change history is listed by bd help.",
            "stale": "Stale issue lookup is listed by bd help.",
            "children": "Child issue lookup is listed by bd help.",
            "comments add": "The guide uses bd comment for adding comments.",
        }
        commands = set(argv.COMMANDS) | {f"{group} {sub}" for group, subs in argv.GROUPS.items() for sub in subs}
        self.assertLessEqual(skip.keys(), commands)
        guide = PRIME_FILE.read_text(encoding="utf-8")
        for command in sorted(commands - skip.keys()):
            with self.subTest(command=command):
                self.assertRegex(guide, rf"`bd {re.escape(command)}(?=[ `])")

    def test_beads_mode_hands_the_call_to_real_bd(self):
        self.db.write(lambda conn: writes.set_modes(conn, {self.repo_dir.name: "beads"}, None))
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": self.url, "real_bd": sys.executable}), encoding="utf-8")
        self.assertEqual([sys.executable, passthrough.READONLY_OFF, "list"], self.handed_on("list"))

    def test_the_mode_file_answers_when_the_server_is_down_and_nothing_is_cached(self):
        settings.write_mode("beads")
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": "http://127.0.0.1:1", "real_bd": sys.executable}), encoding="utf-8")
        self.assertEqual([sys.executable, passthrough.READONLY_OFF, "list"], self.handed_on("list"))

    def handed_on(self, *args):
        """The command bd hands to the real bd. Its exit code comes back as bd's own."""
        with mock.patch.object(passthrough.subprocess, "run", return_value=subprocess.CompletedProcess([], 3)) as run:
            self.assertEqual(3, self.bd(*args)[2])
        return run.call_args[0][0]

    def test_the_server_mode_wins_over_the_mode_file(self):
        settings.write_mode("beads")
        _, _, code = self.bd("list")
        self.assertEqual(code, 0)

    def test_outside_a_repo(self):
        before = os.getcwd()
        os.chdir(self.tmp)
        try:
            from bd_lite.client import main
            code = main.main(["list"])
        finally:
            os.chdir(before)
        self.assertEqual(code, 1)

    @unittest.skipUnless(sys.platform == "win32", "only Windows paths ignore letter case")
    def test_a_cwd_in_other_letter_case_finds_the_repo(self):
        # An agent's shell may report C:\MY-APP, while the server knows the repo by its real folder name.
        before = os.getcwd()
        os.chdir(str(self.repo_dir).upper())
        try:
            from bd_lite.client import main
            code = main.main(["list"])
        finally:
            os.chdir(before)
        self.assertEqual(code, 0)

    def test_repo_the_server_does_not_know(self):
        (self.tmp / "unknown" / ".git").mkdir(parents=True)
        _, err, code = self.bd("-C", str(self.tmp / "unknown"), "list")
        self.assertEqual((err, code), ("not in a bd-lite repo, run bd init\n", 1))

    def _unknown_beads_repo(self, config: str | None) -> Path:
        folder = self.tmp / "native"
        (folder / ".git").mkdir(parents=True)
        (folder / ".beads").mkdir()
        if config is not None:
            (folder / ".beads" / "config.yaml").write_text(config, encoding="utf-8")
        return folder

    def test_unknown_repo_with_beads_folder_prints_the_add_repo_command(self):
        folder = self._unknown_beads_repo('# prefix for new beads\nissue-prefix: "nat"  # native\n')
        _, err, code = self.bd("-C", str(folder), "list")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("not in a bd-lite repo. Register it empty with: bd-lite add-repo native nat (it imports no beads)."), err)

    def test_unknown_repo_with_beads_folder_and_no_config_uses_a_placeholder_prefix(self):
        folder = self._unknown_beads_repo(None)
        _, err, code = self.bd("-C", str(folder), "list")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("not in a bd-lite repo. Register it empty with: bd-lite add-repo native <prefix> (it imports no beads)."), err)

    def test_unknown_repo_with_config_but_no_prefix_key_uses_a_placeholder_prefix(self):
        folder = self._unknown_beads_repo("no-db: true\n")
        _, err, _ = self.bd("-C", str(folder), "list")
        self.assertTrue(err.startswith("not in a bd-lite repo. Register it empty with: bd-lite add-repo native <prefix> (it imports no beads)."), err)

    def test_prefix_falls_back_to_the_last_touched_bead_id(self):
        from bd_lite.client import repo

        cases = {"app-0wc\n": "app", "bd-lite-ek5.1\n": "bd-lite", "": None, "\n": None, "nodash": None}
        for content, expected in cases.items():
            with self.subTest(content=content):
                folder = self.tmp / f"touched-{len(content)}-{expected}"
                (folder / ".beads").mkdir(parents=True)
                (folder / ".beads" / "config.yaml").write_text("# issue-prefix: old\n", encoding="utf-8")
                (folder / ".beads" / "last-touched").write_text(content, encoding="utf-8")
                self.assertEqual(repo.beads_prefix(folder), expected)

    def test_config_prefix_wins_over_last_touched(self):
        from bd_lite.client import repo

        folder = self._unknown_beads_repo("issue-prefix: cfg\n")
        (folder / ".beads" / "last-touched").write_text("app-0wc\n", encoding="utf-8")
        self.assertEqual(repo.beads_prefix(folder), "cfg")

    def test_hint_uses_the_last_touched_prefix(self):
        folder = self._unknown_beads_repo("# issue-prefix: old\n")
        (folder / ".beads" / "last-touched").write_text("app-0wc\n", encoding="utf-8")
        _, err, _ = self.bd("-C", str(folder), "list")
        self.assertTrue(err.startswith("not in a bd-lite repo. Register it empty with: bd-lite add-repo native app (it imports no beads)."), err)

    def test_beads_folder_outside_git_says_the_git_repo_is_missing(self):
        folder = self.tmp / "plain"
        (folder / ".beads").mkdir(parents=True)
        (folder / ".beads" / "config.yaml").write_text("issue-prefix: pl\n", encoding="utf-8")
        _, err, code = self.bd("-C", str(folder), "list")
        self.assertEqual((err, code), ("not in a git repo: bd-lite reads the repo name from the git root\n", 1))

    def test_folder_outside_git_says_the_git_repo_is_missing(self):
        folder = self.tmp / "no-git"
        folder.mkdir()
        _, err, code = self.bd("-C", str(folder), "create", "--title", "Lost")
        self.assertEqual((err, code), ("not in a git repo: bd-lite reads the repo name from the git root\n", 1))

    def test_ready_says_no_open_work_when_every_issue_is_closed(self):
        issue = self.bd("create", "--title", "Only", "--silent")[0].strip()
        self.bd("close", issue)
        out, _, code = self.bd("ready")
        self.assertEqual((out, code), ("\n✨ No open work\n\n", 0))

    def test_single_dash_long_flags_do_not_change_the_issue(self):
        issue = self.create(description="Original description")
        show = ("show", issue, "--json")
        before = self.bd(*show)
        self.assertEqual(before[1:], ("", 0))
        for command, flag, value in (("close", "-reason", "done"), ("update", "-description", "text")):
            with self.subTest(flag=flag):
                out, err, code = self.bd(command, issue, flag, value)
                self.assertEqual((out, code), ("", 1))
                self.assertTrue(err.startswith(f"Error: unknown flag: {flag}"), err)
                self.assertIn(f"-{flag}", err)
                self.assertEqual(self.bd(*show), before)

    def test_server_down(self):
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": "http://127.0.0.1:9"}), encoding="utf-8")
        out, err, code = self.bd("ready")
        self.assertEqual((err, code), ("bd-lite server not reachable at http://127.0.0.1:9\n", 1))

    def test_unsupported_command(self):
        out, err, code = self.bd("doctor")
        self.assertEqual((err, code), ("doctor: not supported by bd-lite.\n", 2))

    def test_unsupported_command_only_suggests_beads_when_real_bd_is_a_file(self):
        for real_bd, hint in ((str(self.tmp), ""), (sys.executable, " Flip to beads if you need it.")):
            with self.subTest(real_bd=real_bd):
                (settings.config_home() / "config.json").write_text(json.dumps({"server_url": self.url, "real_bd": real_bd}), encoding="utf-8")
                self.assertEqual(self.bd("doctor"), ("", f"doctor: not supported by bd-lite.{hint}\n", 2))

    def test_worktree_points_to_git_even_when_real_bd_is_set(self):
        for real_bd in (None, sys.executable):
            (settings.config_home() / "config.json").write_text(json.dumps({"server_url": self.url, "real_bd": real_bd}), encoding="utf-8")
            for args in (("worktree",), ("worktree", "--help"), ("worktree", "add", "other")):
                with self.subTest(real_bd=real_bd, args=args):
                    self.assertEqual(self.bd(*args), ("", "worktree: bd-lite needs no bd worktree. Use git worktree instead, such as git worktree add <path> -b <branch>.\n", 2))

    def test_worktree_is_logged(self):
        from bd_lite.client import unsupported_log

        self.bd("worktree")
        self.assertEqual([("worktree", 1, ["repo"])],
                         [(entry["command"], entry["calls"], entry["repos"]) for entry in unsupported_log.summary()])

    def test_group_help_lists_its_subcommands_and_exits_0(self):
        for tokens, lines in ((("label", "--help"), ("bd label add <id>", "bd label remove <id>")),
                              (("attachment", "--help"), ("bd attachment get <id> <name>",))):
            out, err, code = self.bd(*tokens)
            self.assertEqual((err, code), ("", 0))
            for line in lines:
                self.assertIn(line, out)

    def test_bare_group_and_unknown_subcommand_point_to_the_usage(self):
        for tokens in (("label",), ("label", "bogus"), ("attachment",)):
            out, err, code = self.bd(*tokens)
            self.assertEqual((out, code), ("", 2))
            self.assertIn("not a bd-lite subcommand", err)
            self.assertIn(f"bd {tokens[0]} runs these subcommands:", err)
            self.assertNotIn("not supported by bd-lite", err)

    def test_fully_unsupported_group_keeps_the_old_message(self):
        out, err, code = self.bd("gate", "--help")
        self.assertEqual((err, code), ("gate: not supported by bd-lite.\n", 2))

    def test_an_unsupported_command_is_logged_with_its_repo(self):
        from bd_lite.client import unsupported_log

        self.bd("gate", "list")
        self.assertEqual([("gate", 1, ["repo"])],
                         [(entry["command"], entry["calls"], entry["repos"]) for entry in unsupported_log.summary()])

    def test_dolt_sync_is_a_no_op(self):
        self.assertEqual(self.bd("dolt", "push", "--force"), ("bd-lite: no sync needed\n", "", 0))
        self.assertEqual(self.bd("dolt", "pull", "--remote", "origin"), ("bd-lite: no sync needed\n", "", 0))
        self.assertEqual(self.bd("dolt", "push"), ("bd-lite: no sync needed\n", "", 0))
        self.assertEqual(self.bd("dolt", "pull"), ("bd-lite: no sync needed\n", "", 0))
        self.assertEqual(self.bd("dolt", "remote", "list"), ("bd-lite: no sync needed\n", "", 0))

    def test_git_hooks_are_a_no_op(self):
        self.assertEqual(self.bd("hooks", "run", "pre-commit"), ("", "", 0))
        self.assertEqual(self.bd("hooks", "run", "prepare-commit-msg", ".git/COMMIT_EDITMSG", "message"), ("", "", 0))
        self.assertEqual(self.bd("hooks", "run", "post-checkout", "a1b2", "c3d4", "1"), ("", "", 0))
        self.assertEqual(self.bd("hooks", "run", "pre-push", "origin", "https://github.com/x/y.git"), ("", "", 0))

    def test_version(self):
        out, _, code = self.bd("version")
        release = VERSION.split("+")[0]
        self.assertEqual(out, f"bd (bd-lite {release})" + (f" dev build {VERSION}" if release != VERSION else "") + "\n")
        self.assertIsNotNone(re.search(r"\(bd-lite ([0-9]+\.[0-9]+\.[0-9]+)\)", out))

    def test_version_of_a_checkout_build_keeps_the_release_readable(self):
        with mock.patch.object(commands, "VERSION", "1.1.0+gabc1234"):
            out, _, code = self.bd("version")
        self.assertEqual((out, code), ("bd (bd-lite 1.1.0) dev build 1.1.0+gabc1234\n", 0))
        self.assertEqual(re.search(r"\(bd-lite ([0-9]+\.[0-9]+\.[0-9]+)\)", out).group(1), "1.1.0")

    def test_prime_prints_the_guide_and_memories(self):
        self.db.write(lambda c: writes.remember(c, "gx", "always say hi"))
        out, _, code = self.bd("prime")
        self.assertEqual(code, 0)
        self.assertIn("# bd: the issue tracker for this repo", out)
        self.assertIn("`bd` (bd-lite) tracks this repo. Other sessions see your changes at once, with nothing to sync.", out)
        self.assertNotIn("shared server", out)
        self.assertIn("- **always-say-hi**: always say hi", out)

    def test_prime_adds_local_notes_before_memories(self):
        notes = "Use the local tools.\nKeep changes small.\n"
        (settings.config_home() / "prime-local.md").write_text(notes, encoding="utf-8-sig")
        self.db.write(lambda c: writes.remember(c, "gx", "always say hi"))
        guide = prime_guide()
        local = "\n## Local notes\n\n" + notes
        self.assertEqual(self.bd("prime"),
                         (guide + local + "\n## Saved memories\n\n- **always-say-hi**: always say hi\n", "", 0))
        self.assertEqual(self.bd("prime", "--no-memories"), (guide + local, "", 0))

    def test_prime_ignores_missing_empty_or_unreadable_local_notes(self):
        self.db.write(lambda c: writes.remember(c, "gx", "always say hi"))
        baseline = self.bd("prime")
        path = settings.config_home() / "prime-local.md"
        for content in (None, b"", b" \n\t", b"\xff", "directory"):
            with self.subTest(content=content):
                if content == "directory":
                    path.mkdir()
                elif content is not None:
                    path.write_bytes(content)
                self.assertEqual(self.bd("prime"), baseline)
                if path.is_dir():
                    path.rmdir()
                elif path.exists():
                    path.unlink()

    def test_prime_replaces_a_section_in_place(self):
        local = "## Memories\n\nUse the local memory process.\n\n### Details\n\nKeep this detail.\n"
        (settings.config_home() / "prime-local.md").write_text(local, encoding="utf-8")
        guide = prime_guide()
        original = "## Memories" + guide.split("## Memories", 1)[1].split("## Unsupported commands", 1)[0]
        out, err, code = self.bd("prime", "--no-memories")
        self.assertEqual((out, err, code), (guide.replace(original, local + "\n"), "", 0))
        self.assertNotIn("bd remember", out)
        self.assertNotIn("## Local notes", out)

    def test_prime_has_no_signals_section_and_shows_a_local_one(self):
        guide = prime_guide()
        self.assertNotIn("Signals", guide)
        local = "## Signals\n\nUse the local signal process.\n"
        (settings.config_home() / "prime-local.md").write_text(local, encoding="utf-8")
        self.assertEqual(self.bd("prime", "--no-memories"), (guide + "\n## Local notes\n\n" + local, "", 0))

    def test_prime_appends_unknown_sections_and_heading_free_notes(self):
        guide = prime_guide()
        for local in ("Plain notes with no final newline", "\nPlain notes.\n\n### Details\nMore notes.\n",
                      "## Machine tools\n\nUse local tools.\n\n### Details\nKeep this detail.\n"):
            with self.subTest(local=local):
                (settings.config_home() / "prime-local.md").write_text(local, encoding="utf-8")
                expected = guide + "\n## Local notes\n\n" + local.rstrip() + "\n"
                self.assertEqual(self.bd("prime", "--no-memories"), (expected, "", 0))

    def test_prime_mixes_replacements_and_unmatched_notes_without_losing_repeats(self):
        local = ("Preamble.\n\n## Memories\n\nFirst local memory rule.\n\n"
                 "## Machine tools\n\nUse local tools.\n\n## Rules\n\nLocal rules.\n\n"
                 "## Memories\n\nSecond local memory rule.\n\n## More notes\n\nLast note.\n")
        (settings.config_home() / "prime-local.md").write_text(local, encoding="utf-8")
        guide = prime_guide()
        expected = re.sub(r"## Rules\n.*?(?=## Find work)", "## Rules\n\nLocal rules.\n\n", guide, flags=re.S)
        expected = re.sub(r"## Memories\n.*?(?=## Unsupported commands)",
                          "## Memories\n\nFirst local memory rule.\n\n## Memories\n\nSecond local memory rule.\n\n",
                          expected, flags=re.S)
        expected += "\n## Local notes\n\nPreamble.\n\n## Machine tools\n\nUse local tools.\n\n## More notes\n\nLast note.\n"
        self.assertEqual(self.bd("prime", "--no-memories"), (expected, "", 0))

    def test_prime_prints_local_notes_when_the_server_is_unreachable(self):
        notes = "Use the local tools.\n"
        (settings.config_home() / "prime-local.md").write_text(notes, encoding="utf-8")
        with mock.patch.object(commands.Api, "get", side_effect=commands.Unreachable(self.url)):
            out, err, code = self.bd("prime")
        self.assertEqual(out, prime_guide() + "\n## Local notes\n\n" + notes)
        self.assertEqual((err, code), (f"bd-lite server not reachable at {self.url}\n", 0))

    def test_prime_no_memories_leaves_them_out(self):
        self.db.write(lambda c: writes.remember(c, "gx", "always say hi"))
        out, _, code = self.bd("prime", "--no-memories")
        self.assertEqual(code, 0)
        self.assertIn("# bd: the issue tracker for this repo", out)
        self.assertNotIn("always say hi", out)

    def test_prime_covers_each_topic(self):
        guide = prime_guide()
        self.assertLessEqual(len(guide), 4_800)
        self.assertEqual(re.findall(r"^## (.+)$", guide, re.M),
                         ["Rules", "Find work", "Claim", "Create", "Update and close", "Deps", "Comments",
                          "Attachments", "The human queue", "Memories", "Unsupported commands"])
        for topic in ("bd ready", "--claim", "--acceptance", "bd close", "bd dep add", "bd comment", "bd human list",
                      "bd remember", "exits 2"):
            with self.subTest(topic):
                self.assertIn(topic, guide)
        self.assertNotIn("retro", guide)
        self.assertNotIn("my-key", guide)
        create = guide.split("## Create\n", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("--labels", create)
        self.assertEqual(guide.count("--labels"), 1)
        self.assertIn(
            "- Leave new issues `open`. If one waits on another, add a dep and don't change its status.",
            create.splitlines(),
        )
        update = guide.split("## Update and close\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("--status", update)
        self.assertIn("open, in_progress, blocked, deferred, closed", update)
        self.assertIn(
            "- Use `blocked` only for a cause outside bd, and name it in a comment. Use `deferred` only when the user puts work aside.",
            update.splitlines(),
        )
        deps = guide.split("## Deps\n", 1)[1].split("\n## ", 1)[0].splitlines()
        self.assertIn("- Group work with `--parent`. Add a `blocks` dep where order matters.", deps)
        self.assertIn(
            "- Labels are optional filters. Don't repeat status, parent or deps in them. Children copy their parent's labels.",
            deps,
        )
        human = guide.split("## The human queue\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn(
            "- Not approved yet? Create an approval issue with the `human` label and make the epic depend on it. Its children stay out of `bd ready` until it closes.",
            human.splitlines(),
        )
        claim = guide.split("## Claim\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn('--claim --actor "<your name>"', claim)
        self.assertIn("git user name", claim)

    def test_prime_keeps_many_memories_under_the_claude_code_cap(self):
        for n in range(200):
            self.db.write(lambda c, n=n: writes.remember(c, "gx", f"{n} fact number " + "x" * 80))
        notes = "Local rules.\n" * 100
        replacement = "## Memories\n\n" + "Local memory rules.\n" * 100
        (settings.config_home() / "prime-local.md").write_text(notes + "\n" + replacement, encoding="utf-8")
        with mock.patch.dict(os.environ, {"BD_PRIME_MAX_MEMORIES": ""}):  # the size cap is under test, not the count cap
            out, _, code = self.bd("prime")
        self.assertIn("\n## Local notes\n\n" + notes, out)
        self.assertIn(replacement + "\n## Unsupported commands", out)
        self.assertEqual(code, 0)
        self.assertLessEqual(len(out), commands.PRIME_MAX_CHARS)
        self.assertRegex(out, r"- \d+ more: run `bd memories` to see all\.\n$")
        self.assertIn("fact number", out)

    def test_prime_with_few_memories_has_no_more_line(self):
        self.db.write(lambda c: writes.remember(c, "gx", "always say hi"))
        self.assertNotIn("more: run", self.bd("prime")[0])

    def test_prime_hook_json_wraps_the_guide_for_each_tool(self):
        (settings.config_home() / "prime-local.md").write_text("Use local tools.\n", encoding="utf-8")
        self.db.write(lambda c: writes.remember(c, "gx", "always say hi"))
        plain = self.bd("prime")[0]
        self.assertIn("\n## Local notes\n\nUse local tools.\n", plain)
        default = json.loads(self.bd("prime", "--hook-json")[0])
        self.assertEqual(default, {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": plain}})
        self.assertEqual(json.loads(self.bd("prime", "--hook-json=cursor")[0]), {"additional_context": plain})
        self.assertEqual(json.loads(self.bd("prime", "--hook-json=copilot")[0]), {"additionalContext": plain})

    def test_prime_hook_json_refuses_an_unknown_style(self):
        _, err, code = self.bd("prime", "--hook-json=vim")
        self.assertEqual(code, 1)
        self.assertIn("unknown --hook-json style: vim", err)

    def test_prime_hook_json_in_an_untracked_repo_is_an_empty_object(self):
        (settings.config_home() / "prime-local.md").write_text("Use local tools.\n", encoding="utf-8")
        other = self.tmp / "other-repo"
        (other / ".git").mkdir(parents=True)
        self.assertEqual(self.bd("-C", str(other), "prime"), ("", "", 0))
        out, _, code = self.bd("-C", str(other), "prime", "--hook-json")
        self.assertEqual((out, code), ("{}\n", 0))

    def test_status_prints_what_stats_prints(self):
        self.create(title="One")
        self.assertEqual(self.bd("status", "--json"), self.bd("stats", "--json"))
        self.assertEqual(self.bd("status"), self.bd("stats"))

    def test_count_counts_closed_beads_unless_status_is_given(self):
        self.create(title="Open one", priority=1)
        closed = self.create(title="Closed one")
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [closed]))
        self.assertEqual(self.bd("count"), ("2\n", "", 0))
        self.assertEqual(json.loads(self.bd("count", "--status", "open", "--json")[0]), {"count": 1})

    def test_query_prints_text_and_json_and_count_takes_an_expression(self):
        bug = self.create(title="Login bug", issue_type="bug", priority=1)
        self.create(title="Write docs", priority=3)
        closed = self.create(title="Old bug", issue_type="bug")
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [closed]))
        out, err, code = self.bd("query", "type=bug", "AND", "priority<=1")
        self.assertEqual((err, code), ("", 0))
        self.assertIn(bug, out)
        self.assertNotIn(closed, out)
        self.assertEqual([item["id"] for item in json.loads(self.bd("query", "type=bug", "--all", "--json")[0])], [bug, closed])
        self.assertEqual(self.bd("count", "type=bug"), ("2\n", "", 0))
        self.assertEqual(json.loads(self.bd("count", "type=bug AND priority=1", "--json")[0]), {"count": 1})
        out, err, code = self.bd("query", "colour=red")
        self.assertEqual(code, 1)
        self.assertIn("invalid query: unknown field 'colour'", err)

    def test_stale_lists_beads_untouched_for_the_given_days(self):
        old = self.create(title="Old task")
        self.create(title="Fresh task")
        self.db.write(lambda c: c.execute("UPDATE issues SET updated_at=? WHERE id=?", ("2020-01-01T00:00:00Z", old)))
        out, err, code = self.bd("stale", "--days", "60")
        self.assertEqual((err, code), ("", 0))
        self.assertTrue(out.startswith("Stale issues (1 untouched for 60+ days):"))
        self.assertIn(f"{old}", out)
        self.assertIn("(updated 2020-01-01)", out)
        self.assertEqual([item["id"] for item in json.loads(self.bd("stale", "--json")[0])], [old])
        self.assertEqual(self.bd("stale", "--status", "closed")[0], "No stale issues (none untouched for 30 days).\n")
        self.assertEqual(self.bd("stale", "--days", "soon")[2], 1)

    def test_huge_day_counts_fail_with_a_clear_message(self):
        for args, message in ((("stale", "--days", "800000"), "invalid number for --days: 800000 is too large"),
                              (("query", "updated<800000d"), "invalid query: duration 800000d is too long")):
            with self.subTest(args):
                _, err, code = self.bd(*args)
                self.assertEqual(code, 1)
                self.assertIn(message, err)
                self.assertNotIn("internal error", err)

    def test_history_lists_the_events_of_one_bead(self):
        bead = self.create(title="First task")
        self.create(title="Other task")
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [bead], claim=True))
        out, err, code = self.bd("history", bead)
        self.assertEqual((err, code), ("", 0))
        self.assertTrue(out.startswith(f"History of {bead} (2 events):"))
        self.assertIn("by Claude  [in_progress] First task", out)
        events = json.loads(self.bd("history", bead, "--json")[0])
        self.assertEqual([event["issue"]["id"] for event in events], [bead, bead])
        _, err, code = self.bd("history", "gx-zzz")
        self.assertEqual(code, 1)
        self.assertIn("gx-zzz", err)

    def test_prime_outside_a_repo_is_silent(self):
        before = os.getcwd()
        os.chdir(self.tmp)
        try:
            from bd_lite.client import main
            self.assertEqual(main.main(["prime"]), 0)
            with mock.patch.object(main.console, "out") as out:
                self.assertEqual(main.main(["prime", "--hook-json=cursor"]), 0)
            out.assert_called_once_with("{}\n")
        finally:
            os.chdir(before)

    def test_read_commands_print_json_and_text(self):
        bead = self.create(title="First task", priority=1)
        out, _, code = self.bd("list", "--json", "-n", "0")
        self.assertEqual((json.loads(out)[0]["id"], code), (bead, 0))
        self.assertIn(f"○ {bead} P1 First task", self.bd("ready")[0])
        self.assertEqual(json.loads(self.bd("show", bead, "--json")[0])[0]["title"], "First task")
        self.assertEqual(self.bd("human", "list", "--json")[0], "null\n")
        self.assertEqual(json.loads(self.bd("dep", "list", bead, "--json")[0]), [])
        self.assertEqual(json.loads(self.bd("events", "export", "--json")[0].splitlines()[0])["op"], "create")

    def test_children_text_starts_at_the_parent(self):
        parent = self.create(title="Parent")
        child = self.bd("create", "--title", "Kid", "--parent", parent, "--silent")[0].strip()
        lines = self.bd("children", parent)[0].splitlines()
        self.assertEqual((lines[0], lines[1]), (f"○ {parent} P2 Parent", f"└── ○ {child} P2 Kid"))

    def test_utf8_output_on_a_cp1252_pipe(self):
        self.create(title="Café ✓")
        env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
        out = subprocess.run([sys.executable, "-m", "bd_lite.client.main", "list"], cwd=self.repo_dir, env=env,
                             capture_output=True, creationflags=NO_WINDOW)
        self.assertEqual(out.returncode, 0, out.stderr.decode("utf-8", "replace"))
        self.assertIn("Café ✓", out.stdout.decode("utf-8"))


class CwdFlagTest(ClientCase):
    def test_mode_lookup_and_parse_use_the_same_folder_for_all_c_forms(self):
        from bd_lite.client.main import _start_folder

        folder = self.tmp / "another folder"
        folder.mkdir()
        for flag in (["-C", str(folder)], [f"-C={folder}"], [f"-C{folder}"]):
            for args in ([*flag, "list"], ["list", *flag]):
                with self.subTest(args=args):
                    self.assertEqual(Path(argv.parse(args).cwd).resolve(), folder.resolve())
                    self.assertEqual(_start_folder(args), folder.resolve())

    def test_a_missing_c_folder_fails_like_bd_instead_of_using_the_parent_repo(self):
        missing = self.repo_dir / "no-such-folder"
        out, err, code = self.bd("-C", str(missing), "list")
        self.assertEqual((out, code), ("", 1))
        self.assertRegex(err, r'^Error: cannot use -C directory ".*no-such-folder": ')
