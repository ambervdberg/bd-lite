import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from helpers import ClientCase, DbCase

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


class AcceptanceRefusalTest(unittest.TestCase):
    def setUp(self):
        self.ctx = MagicMock(spec=commands.Context)
        self.ctx.api = MagicMock()
        self.ctx.root = Path(".")
        self.ctx.actor.return_value = "Codex"
        self.ctx.path.side_effect = lambda action: f"/api/r/gx/{action}"
        self.item = {"id": "gx-abc", "title": "Task", "priority": 2, "status": "open"}
        self.ctx.api.get.return_value = [self.item]
        owner = patch.object(commands.repo_lookup, "git_config", return_value="codex@example.com")
        owner.start()
        self.addCleanup(owner.stop)

    def run_command(self, command, flags, json=False, ids=None):
        self.ctx.api.post.reset_mock()
        self.ctx.api.post.return_value = [self.item] if command == "create" else {"updated": [self.item]}
        call = Call(command, ["Task"] if command == "create" else ids or ["gx-abc"], flags, json=json)
        return getattr(commands, f"cmd_{command}")(call, self.ctx)

    def assert_refused(self, command, flags, json=False, ids=None, missing_id=None):
        with self.assertRaisesRegex(commands.ArgvError, r"move.*--acceptance") as caught:
            self.run_command(command, flags, json=json, ids=ids)
        if missing_id:
            self.assertIn(missing_id, str(caught.exception))
        self.ctx.api.post.assert_not_called()

    def assert_passes(self, command, flags, ids=None):
        outcome = self.run_command(command, flags, ids=ids)
        self.assertEqual(outcome.code, 0)
        self.assertEqual(outcome.stderr, "")
        self.assertTrue(outcome.stdout)
        self.ctx.api.post.assert_called_once()
        return self.ctx.api.post.call_args.args[1]

    def test_refuses_label_shapes_and_case(self):
        for command in ("create", "update"):
            for label in ("Acceptance criteria:", "Acceptance:", "## Acceptance", "**Acceptance criteria:**",
                          "Acceptance", "__Acceptance criteria:__", "**Acceptance**:", "aCcEpTaNcE CrItErIa:"):
                with self.subTest(command=command, label=label):
                    self.assert_refused(command, {"description": f"Body\n{label}\n- Must work"},
                                        missing_id="gx-abc" if command == "update" else None)

    def test_refuses_heading_levels_and_empty_acceptance(self):
        for command in ("create", "update"):
            for level in range(1, 7):
                with self.subTest(command=command, level=level):
                    self.assert_refused(command, {"description": "Body\n   " + "#" * level + " aCcEpTaNcE criteria",
                                                  "acceptance": ""})

    def test_refuses_plain_acceptance_label(self):
        for command in ("create", "update"):
            with self.subTest(command=command):
                self.assert_refused(command, {"description": "Change: set ...\n\nAcceptance criteria:\n- The first line ..."})

    def test_refuses_in_every_output_mode(self):
        for command, modes in (("create", ({}, {"silent": True}, {"json": True})),
                               ("update", ({}, {"json": True}))):
            for mode in modes:
                with self.subTest(command=command, mode=mode):
                    flags = {"description": "## Acceptance", **{k: v for k, v in mode.items() if k != "json"}}
                    self.assert_refused(command, flags, json=mode.get("json", False))

    def test_body_file_is_refused(self):
        for command in ("create", "update"):
            with self.subTest(command=command), patch.object(commands, "_read_file", return_value="## Acceptance\nWorks") as read:
                self.assert_refused(command, {"body_file": "acceptance.md"})
                read.assert_called_once_with(self.ctx, "acceptance.md")

    def test_acceptance_flag_passes_without_show(self):
        for command in ("create", "update"):
            with self.subTest(command=command):
                payload = self.assert_passes(command, {"description": "## Acceptance", "acceptance": "Must work"})
                fields = payload["issues"][0] if command == "create" else payload["set"]
                self.assertEqual(fields["acceptance_criteria"], "Must work")
                self.ctx.api.get.assert_not_called()

    def test_non_labels_pass(self):
        for command in ("create", "update"):
            for description in (None, "", "A sentence mentioning acceptance criteria.", "Body with ## Acceptance",
                                "## Acceptances", "####### Acceptance", "    ## Acceptance", "    Acceptance criteria:"):
                with self.subTest(command=command, description=description):
                    flags = {} if description is None else {"description": description}
                    self.assert_passes(command, flags)

    def test_create_file_path_passes(self):
        with patch.object(commands, "_read_file", return_value="unused"), patch.object(
            commands, "parse_beads_file", return_value=[{"title": "Task", "description": "### Acceptance"}]
        ):
            self.assert_passes("create", {"file": "items.md"})

    def test_update_with_stored_acceptance_passes(self):
        self.ctx.api.get.return_value = [{**self.item, "acceptance_criteria": "Must work"}]
        self.assert_passes("update", {"description": "Acceptance:"})
        self.ctx.api.get.assert_called_once_with("/api/r/gx/show", {"id": ["gx-abc"]})

    def test_update_checks_each_stored_acceptance(self):
        ids = ["gx-abc", "gx-def"]
        for acceptance in (None, ""):
            with self.subTest(acceptance=acceptance):
                self.ctx.api.get.reset_mock()
                self.ctx.api.get.return_value = [{**self.item, "acceptance_criteria": "Must work"},
                                                 {**self.item, "id": "gx-def", "acceptance_criteria": acceptance}]
                self.assert_refused("update", {"description": "Acceptance:"}, ids=ids, missing_id="gx-def")
                self.ctx.api.get.assert_called_once_with("/api/r/gx/show", {"id": ids})
        self.ctx.api.get.return_value[1]["acceptance_criteria"] = "Also works"
        self.assert_passes("update", {"description": "Acceptance:"}, ids=ids)

    def test_update_clearing_acceptance_is_refused_without_show(self):
        self.ctx.api.get.return_value = [{**self.item, "acceptance_criteria": "Must work"}]
        self.assert_refused("update", {"description": "Acceptance:", "acceptance": ""})
        self.ctx.api.get.assert_not_called()

    def test_update_without_new_description_skips_check(self):
        self.assert_passes("update", {"acceptance": ""})
        self.ctx.api.get.assert_not_called()


class CreateLabelAliasTest(ClientCase):
    def test_label_and_labels_add_the_same_labels(self):
        for flags, expected in (
            (("--label", "a", "--label", "b,c"), ["a", "b", "c"]),
            (("--label=a", "--labels", "b", "-l", "c"), ["a", "b", "c"]),
            (("--labels", "a,b", "-l", "c"), ["a", "b", "c"]),
        ):
            out, err, code = self.bd("create", "Task", *flags, "--json")
            self.assertEqual((err, code), ("", 0), flags)
            self.assertEqual(json.loads(out)["labels"], expected, flags)
