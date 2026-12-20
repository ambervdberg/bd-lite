import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from helpers import DbCase

from bd_lite.client import commands
from bd_lite.client.argv import Call
from bd_lite.server import events, issue_json, writes
from bd_lite.server.errors import BdError, NotFound


class CreateTest(DbCase):
    def read(self, fn):
        with self.db.read() as conn:
            return fn(conn)

    def test_create_echo_matches_bd_shape(self):
        made = self.db.write(lambda c: writes.create(c, "gx", "Claude", "g@example.com", {
            "title": "Human question", "description": "Plain body\n", "labels": ["human"], "issue_type": "task", "priority": 1}))
        self.assertRegex(made.pop("id"), r"^gx-[0-9a-z]{3}$")
        for key in ("created_at", "updated_at"):
            self.assertRegex(made.pop(key), r"Z$")
        self.assertEqual(made, {"title": "Human question", "description": "Plain body\n", "status": "open", "priority": 1,
                                "issue_type": "task", "owner": "g@example.com", "created_by": "Claude", "labels": ["human"]})

    def test_priority_zero_is_kept_and_p_form_is_read(self):
        first = self.create(priority=0)
        second = self.create(priority="P3")
        rows = self.read(lambda c: [issue_json.base_dict(c, issue_json.load(c, i)) for i in (first, second)])
        self.assertEqual([r["priority"] for r in rows], [0, 3])

    def test_bad_type_and_priority_are_refused(self):
        with self.assertRaisesRegex(BdError, "invalid issue type: weird"):
            self.create(issue_type="weird")
        with self.assertRaisesRegex(BdError, "invalid priority"):
            self.create(priority="7")

    def test_empty_title_is_refused(self):
        with self.assertRaisesRegex(BdError, "title is required"):
            self.create(title="  ")

    def test_child_gets_dotted_id_parent_dep_and_parent_labels(self):
        parent = self.create(labels=["area:ui", "team"])
        child = self.create(title="Child", parent=parent)
        self.assertEqual(child, f"{parent}.1")
        item = self.read(lambda c: issue_json.list_item(c, issue_json.load(c, child)))
        self.assertEqual(item["labels"], ["area:ui", "team"])
        self.assertEqual(item["parent"], parent)
        self.assertEqual(item["dependencies"][0]["type"], "parent-child")
        self.assertEqual(item["dependency_count"], 0)

    def test_create_refuses_distinct_parents_without_writing(self):
        first = self.create(title="First parent")
        second = self.create(title="Second parent")
        for spec in (
            {"parent": first, "deps": [f"parent-child:{second}"]},
            {"deps": [f"parent-child:{first}", f"parent-child:{second}"]},
            {"deps": [f"parent-child:{first}", f"blocks:{first}", f"parent-child:{second}"]},
        ):
            with self.subTest(spec=spec):
                with self.assertRaisesRegex(BdError, "multiple parents") as caught:
                    self.create(title="Child", **spec)
                self.assertIn(first, str(caught.exception))
                self.assertIn(second, str(caught.exception))
                issues, deps, journal = self.read(lambda c: (
                    c.execute("SELECT id FROM issues").fetchall(),
                    c.execute("SELECT * FROM deps").fetchall(),
                    events.export(c, "gx"),
                ))
                self.assertEqual({row["id"] for row in issues}, {first, second})
                self.assertEqual(deps, [])
                self.assertEqual([(e["op"], e["issue_id"]) for e in journal], [("create", first), ("create", second)])

    def test_create_with_one_parent_and_a_blocker_can_clear_its_parent(self):
        parent = self.create(title="Parent")
        blocker = self.create(title="Blocker")
        child = self.create(parent=parent, deps=[f"parent-child:{parent}", f"blocks:{blocker}"])
        self.assertEqual(self.read(lambda c: issue_json.parent_of(c, child)), parent)

        self.db.write(lambda c: writes.update(c, "gx", "Claude", [child], parent=""))

        item = self.read(lambda c: issue_json.list_item(c, issue_json.load(c, child)))
        self.assertNotIn("parent", item)
        self.assertEqual([(d["type"], d["depends_on_id"]) for d in item["dependencies"]], [("blocks", blocker)])

    def test_signal_is_a_wisp_with_a_discovered_from_dep(self):
        human = self.create(title="Human")
        signal = self.create(title="A signal", issue_type="signal", ephemeral=True, deps=[f"discovered-from:{human}"])
        self.assertRegex(signal, r"^gx-wisp-")
        item = self.read(lambda c: issue_json.list_item(c, issue_json.load(c, signal)))
        self.assertTrue(item["ephemeral"])
        self.assertEqual(item["dependencies"][0]["depends_on_id"], human)
        self.assertEqual(item["dependencies"][0]["metadata"], "{}")

    def test_dep_on_a_missing_bead_is_refused_and_nothing_is_made(self):
        with self.assertRaises(NotFound):
            self.create(deps=["blocks:gx-zzz"])
        self.assertEqual(self.read(lambda c: c.execute("SELECT COUNT(*) FROM issues").fetchone()[0]), 0)

    def test_create_writes_create_then_dep_add_events(self):
        parent = self.create()
        child = self.create(title="Child", parent=parent)
        journal = self.read(lambda c: events.export(c, "gx"))
        self.assertEqual([(e["op"], e["issue_id"]) for e in journal], [("create", parent), ("create", child), ("dep_add", child)])
        self.assertEqual(journal[2]["dep"], {"kind": "parent-child", "target": parent, "metadata": "{}"})
        self.assertNotIn("labels", journal[1]["issue"])
        self.assertEqual(journal[0]["actor"], "Claude")
        self.assertEqual(json.loads(json.dumps(journal[0]["issue"]))["id"], parent)

    def test_settings_and_repos(self):
        self.assertTrue(self.read(writes.is_writable))
        self.db.write(lambda c: writes.set_writable(c, False))
        self.assertFalse(self.read(writes.is_writable))
        self.db.write(lambda c: writes.set_setting(c, "board_actor", "the user"))
        self.assertEqual(self.read(lambda c: writes.get_setting(c, "board_actor")), "the user")
        with self.assertRaises(BdError):
            self.db.write(lambda c: writes.add_repo(c, "a/b", "x"))


class AcceptanceWarningTest(unittest.TestCase):
    warning = "Warning: the description holds an Acceptance heading but no --acceptance was given. Pass --acceptance so the item has acceptance criteria.\n"

    def setUp(self):
        self.ctx = MagicMock(spec=commands.Context)
        self.ctx.api = MagicMock()
        self.ctx.root = Path(".")
        self.ctx.actor.return_value = "Codex"
        self.item = {"id": "gx-abc", "title": "Task", "priority": 2, "status": "open"}
        owner = patch.object(commands.repo_lookup, "git_config", return_value="codex@example.com")
        owner.start()
        self.addCleanup(owner.stop)

    def run_command(self, command, flags, json=False):
        self.ctx.api.post.reset_mock()
        self.ctx.api.post.return_value = [self.item] if command == "create" else {"updated": [self.item]}
        call = Call(command, ["Task" if command == "create" else "gx-abc"], flags, json=json)
        outcome = getattr(commands, f"cmd_{command}")(call, self.ctx)
        self.assertEqual(outcome.code, 0)
        self.ctx.api.post.assert_called_once()
        self.assertTrue(outcome.stdout)
        return outcome

    def test_warns_in_every_output_mode_and_keeps_writing(self):
        for command, modes in (("create", ({}, {"silent": True}, {"json": True})),
                               ("update", ({}, {"json": True}))):
            for mode in modes:
                with self.subTest(command=command, mode=mode):
                    flags = {"description": "Body\n## Acceptance\nMust work"}
                    flags.update({key: value for key, value in mode.items() if key != "json"})
                    outcome = self.run_command(command, flags, json=mode.get("json", False))
                    self.assertEqual(outcome.stderr, self.warning)
                    payload = self.ctx.api.post.call_args.args[1]
                    fields = payload["issues"][0] if command == "create" else payload["set"]
                    self.assertEqual(fields["description"], flags["description"])

    def test_body_file_warns(self):
        for command in ("create", "update"):
            with self.subTest(command=command), patch.object(commands, "_read_file", return_value="## Acceptance\nWorks") as read:
                outcome = self.run_command(command, {"body_file": "/tmp/acceptance.md"})
                self.assertEqual(outcome.stderr, self.warning)
                read.assert_called_once_with(self.ctx, "/tmp/acceptance.md")

    def test_acceptance_suppresses_warning(self):
        for command in ("create", "update"):
            with self.subTest(command=command):
                outcome = self.run_command(command, {"description": "## Acceptance", "acceptance": "Must work"})
                self.assertEqual(outcome.stderr, "")

    def test_heading_levels_case_and_empty_acceptance(self):
        for command in ("create", "update"):
            for level in range(1, 7):
                with self.subTest(command=command, level=level):
                    outcome = self.run_command(command, {"description": "Body\n   " + "#" * level + " aCcEpTaNcE criteria", "acceptance": ""})
                    self.assertEqual(outcome.stderr, self.warning)

    def test_no_heading_has_no_warning(self):
        for command in ("create", "update"):
            for description in (None, "", "Acceptance", "Body with ## Acceptance", "## Acceptances", "####### Acceptance", "    ## Acceptance"):
                with self.subTest(command=command, description=description):
                    flags = {} if description is None else {"description": description}
                    self.assertEqual(self.run_command(command, flags).stderr, "")

    def test_create_file_path_has_no_warning(self):
        with patch.object(commands, "_read_file", return_value="unused"), patch.object(
            commands, "parse_beads_file", return_value=[{"title": "Task", "description": "## Acceptance"}]
        ):
            self.assertEqual(self.run_command("create", {"file": "items.md"}).stderr, "")
