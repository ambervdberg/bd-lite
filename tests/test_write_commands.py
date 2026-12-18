import json
import os
from unittest import mock

from helpers import ClientCase, TempHomeCase


class WriteCommandsTest(ClientCase):
    def make(self, *extra):
        out, err, code = self.bd("create", "--title", "First task", "--silent", "--actor", "Claude", *extra)
        self.assertEqual(code, 0, err)
        return out.strip()

    def test_create_and_update_refuse_decision_type(self):
        bead = self.make()
        for args in (("create", "--title", "Decision"), ("update", bead)):
            with self.subTest(command=args[0]):
                _, err, code = self.bd(*args, "--type", "decision", "--actor", "Claude")
                self.assertEqual(code, 1)
                self.assertIn("invalid issue type: decision", err)

    def test_imported_decision_can_be_updated_and_filtered(self):
        line = json.dumps({"_type": "issue", "id": "gx-abc", "title": "Imported", "status": "open", "priority": 2,
                           "issue_type": "decision", "created_at": "2026-01-01T00:00:00Z",
                           "updated_at": "2026-01-01T00:00:00Z"})
        (self.repo_dir / "in.jsonl").write_text(line + "\n", encoding="utf-8")
        _, err, code = self.bd("import", "in.jsonl")
        self.assertEqual(code, 0, err)
        _, err, code = self.bd("update", "gx-abc", "--title", "Renamed", "--actor", "Claude")
        self.assertEqual(code, 0, err)
        out, err, code = self.bd("list", "--type", "decision", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual([(item["id"], item["title"], item["issue_type"]) for item in json.loads(out)],
                         [("gx-abc", "Renamed", "decision")])

    def test_create_text_json_and_file(self):
        out, _, _ = self.bd("create", "--title", "Plain create", "--type", "chore", "--priority", "4", "--actor", "Claude")
        self.assertRegex(out, r"^✓ Created issue: gx-[0-9a-z]+ — Plain create\n  Priority: P4\n  Status: open\n$")
        out, _, _ = self.bd("create", "--title", "Q", "--labels", "human", "--json", "--actor", "Claude")
        made = json.loads(out)
        self.assertEqual((made["schema_version"], list(made), made["owner"]), (1, sorted(made), "g@example.com"))
        (self.repo_dir / "in.md").write_text("## A\n### Priority\n1\n## B\n", encoding="utf-8")
        out, _, _ = self.bd("create", "-f", "in.md", "--json", "--actor", "Claude")
        self.assertEqual([m["title"] for m in json.loads(out)], ["A", "B"])

    def test_create_body_file_from_stdin_and_parent(self):
        parent = self.make("--labels", "team")
        out, _, _ = self.bd("create", "--title", "Child", "--parent", parent, "--body-file", "-", "--silent",
                            "--actor", "Claude", stdin="Body from stdin\n".encode("utf-8"))
        child = out.strip()
        self.assertEqual(child, f"{parent}.1")
        shown = json.loads(self.bd("show", child, "--json")[0])[0]
        self.assertEqual((shown["description"], shown["labels"]), ("Body from stdin\n", ["team"]))

    def test_body_file_stores_lf_line_ends(self):
        (self.repo_dir / "crlf.md").write_bytes(b"line one\r\nline two\r\n\r\nlast\r\n")
        out, _, _ = self.bd("create", "--title", "Crlf", "--body-file", "crlf.md", "--silent", "--actor", "Claude")
        shown = json.loads(self.bd("show", out.strip(), "--json")[0])[0]
        self.assertEqual(shown["description"], "line one\nline two\n\nlast\n")

    def test_update_body_file_replaces_the_description(self):
        bead = self.make("--description", "old")
        (self.repo_dir / "body.md").write_bytes(b"new line one\r\nnew line two\r\n")
        self.bd("update", bead, "--body-file", "body.md", "--actor", "Claude")
        shown = json.loads(self.bd("show", bead, "--json")[0])[0]
        self.assertEqual(shown["description"], "new line one\nnew line two\n")

    def test_update_parent_set_preserve_and_clear(self):
        parent, bead = self.make(), self.make()
        for flags, expected in ((("--parent", parent), parent), (("--priority", "4"), parent),
                                (("--parent", ""), "")):
            with self.subTest(flags=flags):
                _, err, code = self.bd("update", bead, *flags, "--actor", "Claude")
                self.assertEqual(code, 0, err)
                shown = json.loads(self.bd("show", bead, "--json")[0])[0]
                # show carries the parent as a parent-child dependency, as native bd does.
                parents = [d["id"] for d in shown.get("dependencies", []) if d["dependency_type"] == "parent-child"]
                self.assertEqual(parents, [expected] if expected else [])

    def test_update_status_open_clears_the_date_and_makes_the_bead_ready(self):
        bead = self.make()
        _, err, code = self.bd("defer", bead, "--until", "2099-01-01", "--actor", "Claude")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.bd("ready", "--limit", "0", "--json")[0]), [])

        _, err, code = self.bd("update", bead, "--status", "open", "--actor", "Claude")
        self.assertEqual(code, 0, err)
        shown = json.loads(self.bd("show", bead, "--json")[0])[0]
        self.assertEqual(shown["status"], "open")
        self.assertNotIn("defer_until", shown)
        self.assertEqual([item["id"] for item in json.loads(self.bd("ready", "--limit", "0", "--json")[0])], [bead])

    def test_undefer_repairs_a_legacy_open_bead_with_a_date(self):
        bead = self.make()
        self.db.write(lambda c: c.execute("UPDATE issues SET defer_until = ? WHERE id = ?",
                                          ("2099-01-01T00:00:00Z", bead)))
        self.assertEqual(json.loads(self.bd("ready", "--limit", "0", "--json")[0]), [])

        _, err, code = self.bd("undefer", bead, "--actor", "Claude")
        self.assertEqual(code, 0, err)
        shown = json.loads(self.bd("show", bead, "--json")[0])[0]
        self.assertEqual(shown["status"], "open")
        self.assertNotIn("defer_until", shown)
        self.assertEqual([item["id"] for item in json.loads(self.bd("ready", "--limit", "0", "--json")[0])], [bead])

    def test_update_sends_parent_only_when_given(self):
        bead = self.make()
        with mock.patch("bd_lite.client.api.Api.post", return_value={"updated": []}) as post:
            for flags in ((), ("--parent", "gx-2"), ("--parent", "")):
                self.bd("update", bead, *flags, "--actor", "Claude")
                body = post.call_args.args[1]
                if flags:
                    self.assertEqual(body["parent"], flags[1])
                else:
                    self.assertNotIn("parent", body)

    def test_body_file_without_final_newline_gets_none_added(self):
        (self.repo_dir / "bare.md").write_bytes(b"no newline at the end")
        out, _, _ = self.bd("create", "--title", "Bare", "--body-file", "bare.md", "--silent", "--actor", "Claude")
        shown = json.loads(self.bd("show", out.strip(), "--json")[0])[0]
        self.assertEqual(shown["description"], "no newline at the end")

    def test_create_design_file_keeps_every_line(self):
        (self.repo_dir / "design.md").write_bytes(b"## Plan\r\n\n```py\nx = 1\n```\n")
        out, _, _ = self.bd("create", "--title", "Designed", "--design-file", "design.md", "--silent", "--actor", "Claude")
        shown = json.loads(self.bd("show", out.strip(), "--json")[0])[0]
        self.assertEqual(shown["design"], "## Plan\r\n\n```py\nx = 1\n```\n")

    def test_update_design_file_replaces_the_design(self):
        bead = self.make("--design", "old")
        (self.repo_dir / "design.md").write_text("new line one\nnew line two\n", encoding="utf-8", newline="\n")
        self.bd("update", bead, "--design-file", "design.md", "--actor", "Claude")
        shown = json.loads(self.bd("show", bead, "--json")[0])[0]
        self.assertEqual(shown["design"], "new line one\nnew line two\n")

    def test_update_claim_and_conflict_exit_codes(self):
        bead = self.make()
        self.assertEqual(self.bd("update", bead, "--claim", "--actor", "Claude")[0], f"✓ Updated issue: {bead} — First task\n")
        _, err, code = self.bd("update", bead, "--claim", "--actor", "Other")
        self.assertEqual(code, 1)
        self.assertEqual(err.splitlines()[0], f"Error updating {bead}: issue already claimed by Claude")
        _, err, code = self.bd("update", bead, "--if-assignee", "", "--assignee", "X", "--actor", "Claude")
        self.assertEqual(code, 13)

    def test_close_reopen_defer(self):
        bead = self.make()
        self.assertEqual(self.bd("close", bead, "--actor", "Claude")[0], f"✓ Closed {bead} — First task: Closed\n")
        self.assertEqual(self.bd("reopen", bead, "--actor", "Claude")[0], f"↻ Reopened {bead}\n")
        self.assertEqual(self.bd("defer", bead, "--until", "2099-01-01", "--actor", "Claude")[0], f"* Deferred {bead}\n")
        self.assertRegex(json.loads(self.bd("show", bead, "--json")[0])[0]["defer_until"], r"^2099-01-01T|^2098-12-31T")
        _, err, code = self.bd("close", "gx-zzz", "--actor", "Claude")
        self.assertEqual((err, code), ('Error: resolving ID gx-zzz: no issue found matching "gx-zzz"\n', 1))

    def test_undefer_text_and_json(self):
        one, two = self.make(), self.make()
        for extra in ((), ("--json",)):
            with self.subTest(extra=extra):
                self.assertEqual(self.bd("defer", one, two, "--until", "2099-01-01", "--actor", "Claude")[2], 0)
                out, err, code = self.bd("undefer", one, two, "--actor", "Claude", *extra)
                self.assertEqual((err, code), ("", 0))
                if extra:
                    self.assertEqual(json.loads(out), [{"id": bead, "title": "First task"} for bead in (one, two)])
                else:
                    self.assertEqual(out, f"* Undeferred {one}\n* Undeferred {two}\n")
                shown = json.loads(self.bd("show", one, two, "--json")[0])
                self.assertEqual([(r["status"], r.get("defer_until", "")) for r in shown], [("open", ""), ("open", "")])

    def test_undefer_without_id_has_the_usual_usage_error(self):
        out, err, code = self.bd("undefer", "--actor", "Claude")
        reopen = self.bd("reopen", "--actor", "Claude")
        self.assertEqual((out, err, code), (reopen[0], reopen[1].replace("reopen", "undefer"), reopen[2]))
        self.assertIn("usage: bd undefer <id> [<id>...]", err)
        self.assertNotEqual(code, 0)

    def test_defer_reason_lands_as_a_comment(self):
        bead = self.make()
        self.bd("defer", bead, "--until", "2099-01-01", "--reason", "Not this quarter", "--actor", "Claude")
        comments = json.loads(self.bd("comments", bead, "--json")[0])
        self.assertEqual([(c["text"], c["author"]) for c in comments], [("Deferred: Not this quarter", "Claude")])

    def test_defer_stores_the_z_form_the_server_requires(self):
        bead = self.make()
        self.bd("defer", bead, "--until", "2099-01-01", "--actor", "Claude")
        stored = json.loads(self.bd("show", bead, "--json")[0])[0]["defer_until"]
        self.assertRegex(stored, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_dep_label_comment_lines(self):
        a, b = self.make(), self.make()
        self.assertEqual(self.bd("dep", "add", a, b, "--actor", "Claude")[0],
                         f"✓ Added dependency: {a} (First task) depends on {b} (First task) (blocks)\n")
        self.assertEqual(self.bd("dep", "remove", a, b, "--actor", "Claude")[0],
                         f"✓ Removed dependency: {a} (First task) → {b} (First task)\n")
        self.assertEqual(self.bd("dep", "add", a, b, "-t", "discovered-from", "--actor", "Claude")[0],
                         f"✓ Added dependency: {a} (First task) was discovered from {b} (First task) (discovered-from)\n")
        self.assertEqual(self.bd("label", "add", a, "lbl-a", "--actor", "Claude")[0], f"✓ Added label 'lbl-a' to {a}\n")
        self.assertEqual(self.bd("label", "remove", a, "lbl-a", "--actor", "Claude")[0], f"✓ Removed label 'lbl-a' from {a}\n")
        self.assertEqual(self.bd("comment", a, "short comment", "--actor", "Claude")[0], f"✓ Comment added to {a} — First task\n")
        (self.repo_dir / "c.md").write_text("Comment from file\nsecond line\n", encoding="utf-8", newline="\n")
        self.assertEqual(self.bd("comments", "add", a, "-f", "c.md", "--actor", "Claude")[0], f"Comment added to {a}\n")
        self.assertEqual(self.bd("comment", a, "--file", "c.md", "--actor", "Claude")[0], f"✓ Comment added to {a} — First task\n")
        texts = [c["text"] for c in json.loads(self.bd("comments", a, "--json")[0])]
        self.assertEqual(texts, ["short comment", "Comment from file\nsecond line\n", "Comment from file\nsecond line\n"])

    def test_human_respond_remember_forget(self):
        bead = self.make("--labels", "human")
        (self.repo_dir / "r.md").write_text("Yes\n", encoding="utf-8")
        self.assertEqual(self.bd("human", "respond", bead, "--file", "r.md", "--actor", "Claude")[0],
                         f"✔ Bead {bead} closed with response.\n")
        self.assertEqual(self.bd("remember", "a fact to keep", "--actor", "Claude")[0], "Remembered [a-fact-to-keep]: a fact to keep\n")
        self.assertEqual(self.bd("forget", "a-fact-to-keep", "--actor", "Claude")[0], "Forgot [a-fact-to-keep]: a fact to keep\n")

    def test_import_reads_a_file(self):
        line = json.dumps({"_type": "issue", "id": "gx-abc", "title": "Imported", "status": "open", "priority": 2,
                           "issue_type": "task", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"})
        (self.repo_dir / "in.jsonl").write_text(line + "\n", encoding="utf-8")
        out, err, code = self.bd("import", "in.jsonl")
        self.assertEqual((out, err, code), ("", "Imported 1 issues from in.jsonl\n", 0))

    def test_defer_to_a_past_date_warns_on_stderr(self):
        bead = self.create(title="Wake")
        _, err, code = self.bd("defer", bead, "--until", "2000-01-01", "--actor", "Claude")
        self.assertEqual(code, 0)
        self.assertEqual(err.splitlines()[1], "  Did you mean a future date? Use --until=+1h or --until=tomorrow")
        self.assertRegex(err.splitlines()[0], r'^! Defer date "\d{4}-\d\d-\d\d \d\d:\d\d" is in the past\. Issue will appear in bd ready immediately\.$')

    def test_children_of_a_missing_bead(self):
        out, err, code = self.bd("children", "gx-zzz")
        self.assertEqual((out, err, code), ("", "Error: error checking parent issue: not found: issue gx-zzz\n", 1))

    def test_actor_defaults_to_git_user_name(self):
        out, _, _ = self.bd("create", "--title", "No actor", "--json")
        self.assertEqual(json.loads(out)["created_by"], "Golden")

    def test_read_only_server_says_so(self):
        from bd_lite.server import writes
        self.db.write(lambda c: writes.set_writable(c, False))
        _, err, code = self.bd("create", "--title", "x", "--actor", "Claude")
        self.assertEqual((err, code), ("Error: tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on\n", 1))

    def test_events_tail_since_prints_only_newer_json_lines(self):
        bead = self.make()
        earlier = json.loads(self.bd("events", "tail", "--since", "0")[0].splitlines()[-1])["seq"]
        self.bd("update", bead, "--title", "Renamed", "--actor", "Claude")
        self.bd("label", "add", bead, "lbl-a", "--actor", "Claude")
        out, _, code = self.bd("events", "tail", "--since", str(earlier))
        lines = out.splitlines()
        self.assertEqual(code, 0)
        self.assertTrue(lines)
        self.assertTrue(all(json.loads(line)["seq"] > earlier for line in lines))

    def test_comment_stdin_refuses_positional_text(self):
        bead = self.make()
        _, err, code = self.bd("comment", bead, "--stdin", "more", "--actor", "Claude", stdin=b"x\n")
        self.assertEqual((err, code), ('Error: cannot combine positional text "more" with --stdin\n', 1))

    def test_comment_body_file_keeps_text(self):
        body = "$HOME stays literal\n`echo hello`\n\nlast line  \n\n"
        (self.repo_dir / "comment.md").write_bytes(body.encode("utf-8"))
        for command in (("comment",), ("comments", "add")):
            with self.subTest(command=command):
                bead = self.make()
                _, err, code = self.bd(*command, bead, "--body-file", "comment.md", "--actor", "Claude")
                self.assertEqual(code, 0, err)
                comments = json.loads(self.bd("comments", bead, "--json")[0])
                self.assertEqual([c["text"] for c in comments], [body])

    def test_comment_body_file_from_stdin_keeps_text(self):
        body = "$HOME\n`literal`\n\nlast line  \n\n"
        for command in (("comment",), ("comments", "add")):
            with self.subTest(command=command):
                bead = self.make()
                _, err, code = self.bd(*command, bead, "--body-file", "-", "--actor", "Claude",
                                       stdin=body.encode("utf-8"))
                self.assertEqual(code, 0, err)
                comments = json.loads(self.bd("comments", bead, "--json")[0])
                self.assertEqual([c["text"] for c in comments], [body])

    def test_comment_body_file_refuses_positional_text(self):
        bead = self.make()
        for command in (("comment",), ("comments", "add")):
            with self.subTest(command=command):
                _, err, code = self.bd(*command, bead, "more", "--body-file", "missing.md", "--actor", "Claude")
                self.assertEqual((err, code), ('Error: cannot combine positional text "more" with --body-file\n', 2))
        self.assertEqual(json.loads(self.bd("comments", bead, "--json")[0]), [])

    def test_comment_body_file_refuses_other_input_flags(self):
        bead = self.make()
        for command in (("comment",), ("comments", "add")):
            for other in (("--file", "missing.md"), ("-f", "missing.md"), ("--stdin",)):
                with self.subTest(command=command, other=other):
                    _, err, code = self.bd(*command, bead, "--body-file", "missing.md", *other, "--actor", "Claude")
                    self.assertEqual(code, 2)
                    self.assertIn("--body-file", err)
                    self.assertIn("--stdin" if other[0] == "--stdin" else "--file", err)
        self.assertEqual(json.loads(self.bd("comments", bead, "--json")[0]), [])

    def test_prime_comments_names_body_file(self):
        out, err, code = self.bd("prime")
        self.assertEqual(code, 0, err)
        comments = out.split("## Comments\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("bd comment <id> --body-file <file>", comments)
        self.assertIn("`-` reads stdin", comments)
        self.assertNotIn("bd comments add", comments)


class MinorEdgeCasesTest(WriteCommandsTest):
    def test_update_json_partial_failure_prints_json(self):
        bead = self.make()
        out, _, code = self.bd("update", bead, "gx-zzz", "--priority", "1", "--json", "--actor", "Claude")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["updated"][0]["id"], bead)

    def test_beads_actor_env_names_the_writer(self):
        with mock.patch.dict(os.environ, {"BEADS_ACTOR": "Env Actor", "CLAUDECODE": "1", "CODEX_THREAD_ID": "thread"}):
            out, err, code = self.bd("create", "--title", "By env", "--silent")
        self.assertEqual(code, 0, err)
        shown, _, _ = self.bd("show", out.strip(), "--json")
        self.assertEqual(json.loads(shown)[0]["created_by"], "Env Actor")

    def test_actor_flag_beats_beads_actor(self):
        with mock.patch.dict(os.environ, {"BEADS_ACTOR": "Env Actor", "CLAUDECODE": "1", "CODEX_THREAD_ID": "thread"}):
            out, _, _ = self.bd("create", "--title", "By flag", "--silent", "--actor", "Flag Actor")
        shown, _, _ = self.bd("show", out.strip(), "--json")
        self.assertEqual(json.loads(shown)[0]["created_by"], "Flag Actor")


class HandlerTableTest(ClientCase):
    def test_every_command_has_a_handler_or_is_local(self):
        from bd_lite.client import argv, commands
        for name in argv.COMMANDS:
            self.assertTrue(name in commands.HANDLERS or name in commands.LOCAL, name)


class ExportOutputTest(ClientCase):
    def test_output_file_has_lf_line_ends_like_bd(self):
        self.bd("create", "--title", "A", "--silent", "--actor", "Claude")
        self.bd("export", "--output", "out.jsonl")
        data = (self.repo_dir / "out.jsonl").read_bytes()
        self.assertTrue(data)
        self.assertNotIn(b"\r", data)


class ActorOrderTest(TempHomeCase):
    def actor(self, env, git_name="Git Writer", explicit_actor=""):
        from bd_lite.client import commands

        actor_env = {variable: "" for variable, _ in commands.AGENT_ACTORS}
        actor_env.update({"BEADS_ACTOR": "", **env})
        ctx = commands.Context(mock.Mock(), "repo", self.tmp, self.tmp,
                               explicit_actor=explicit_actor)
        with mock.patch.dict(os.environ, actor_env), \
                mock.patch.object(commands.repo_lookup, "git_config", return_value=git_name):
            return ctx.actor()

    def test_flag_beats_every_fallback(self):
        self.assertEqual(self.actor({"BEADS_ACTOR": "Env", "CLAUDECODE": "1"}, "Git", explicit_actor="Flag"), "Flag")

    def test_beads_actor_beats_agent(self):
        self.assertEqual(self.actor({"BEADS_ACTOR": "Env", "CODEX_THREAD_ID": "thread"}), "Env")

    def test_each_known_agent_beats_git_and_user(self):
        # codex-cli 0.172.0 sets CODEX_THREAD_ID for the shell commands it runs, as seen in its binary.
        for variable, expected in (("CLAUDECODE", "Claude Code"), ("COPILOT_CLI", "GitHub Copilot"),
                                   ("CODEX_THREAD_ID", "Codex")):
            with self.subTest(variable=variable):
                self.assertEqual(self.actor({variable: "1", "USERNAME": "Windows", "USER": "Unix"}), expected)

    def test_git_name_beats_username_and_user(self):
        self.assertEqual(self.actor({"USERNAME": "Windows", "USER": "Unix"}), "Git Writer")

    def test_username_beats_user(self):
        self.assertEqual(self.actor({"USERNAME": "Windows", "USER": "Unix"}, ""), "Windows")

    def test_user_is_the_last_fallback(self):
        self.assertEqual(self.actor({"USERNAME": "", "USER": "Unix"}, ""), "Unix")

    def test_empty_agent_variables_do_not_mask_git(self):
        self.assertEqual(self.actor({"CLAUDECODE": "", "COPILOT_CLI": "", "CODEX_THREAD_ID": ""}), "Git Writer")
