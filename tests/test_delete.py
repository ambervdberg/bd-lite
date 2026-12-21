import json
from unittest import mock

from helpers import ClientCase, DbCase

from bd_lite.client import commands, text
from bd_lite.client.argv import parse
from bd_lite.server import attachments, delete, events, issue_json, reads, writes
from bd_lite.server.errors import BdError


class DeleteFeedTest(DbCase):
    def feed(self, since):
        with self.db.read() as conn:
            return reads.changes(conn, since)

    def test_feed_reports_a_deleted_id_to_a_board_that_polled_before(self):
        target = self.create()
        start = self.feed(0)["seq"]
        self.db.write(lambda c: delete.delete_issues(c, "gx", "Claude", [target], force=True, cascade=False, dry_run=False))
        after = self.feed(start)
        self.assertEqual((after["deleted"], after["issues"]), ([target], []))
        self.assertGreater(after["seq"], start)

    def test_feed_stays_quiet_for_a_board_that_polled_after_the_delete(self):
        target = self.create()
        self.db.write(lambda c: delete.delete_issues(c, "gx", "Claude", [target], force=True, cascade=False, dry_run=False))
        now = self.feed(0)["seq"]
        self.assertEqual(self.feed(now)["deleted"], [])

    def test_a_board_that_never_saw_the_item_still_gets_the_marker_from_zero(self):
        target = self.create()
        self.db.write(lambda c: delete.delete_issues(c, "gx", "Claude", [target], force=True, cascade=False, dry_run=False))
        self.assertEqual(self.feed(0)["deleted"], [target])


class DeleteTest(DbCase):
    def remove(self, ids, *, force=False, cascade=False, dry_run=False):
        return self.db.write(lambda c: delete.delete_issues(c, "gx", "Claude", ids, force=force,
                                                           cascade=cascade, dry_run=dry_run))

    def snapshot(self):
        with self.db.read() as conn:
            return list(conn.iterdump())

    def test_preview_and_dry_run_change_nothing_and_count_each_dep_once(self):
        target = self.create(labels=["team"])
        dependent = self.create(deps=[target])
        before = self.snapshot()
        preview = self.remove([target, dependent])
        self.assertFalse(preview["deleted"])
        self.assertEqual(preview["dependencies_removed"], 1)
        self.assertEqual(preview["labels_removed"], 1)
        self.assertEqual(preview["events_removed"], 3)
        self.assertEqual(preview["orphaned_issues"], [])
        self.assertEqual(self.snapshot(), before)
        dry = self.remove([target], force=True, dry_run=True)
        self.assertFalse(dry["deleted"])
        self.assertEqual(self.snapshot(), before)
        self.assertIn("Would orphan: 1 issues", text.delete_text(dry))
        self.assertTrue(text.delete_text(dry).endswith("\n(Dry-run mode - no changes made)\n"))

    def test_delete_removes_every_owned_row_and_both_dep_directions(self):
        outbound = self.create()
        target = self.create(labels=["team"], deps=[outbound])
        dependent = self.create(deps=[target])
        self.db.write(lambda c: (writes.comment(c, "gx", "Claude", target, "Comment"),
                                attachments.insert(c, "gx", "Claude", target, "note.md", b"# Note"),
                                c.execute("UPDATE issues SET updated_at = '2000-01-01' WHERE id IN (?, ?)",
                                          (outbound, dependent))))
        result = self.remove([target], force=True)
        self.assertTrue(result["deleted"])
        self.assertEqual(result["dependencies_removed"], 2)
        self.assertEqual(result["orphaned_issues"], [dependent])
        self.assertEqual(result["references_updated"], 0)
        with self.db.read() as conn:
            for table, field in (("issues", "id"), ("deps", "issue_id"), ("deps", "depends_on_id"),
                                 ("labels", "issue_id"), ("comments", "issue_id"),
                                 ("attachments", "issue_id")):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {field} = ?", (target,)).fetchone()[0], 0)
            self.assertIn(dependent, {i["id"] for i in reads.ready(conn, "gx")})
            self.assertEqual([r[0] for r in conn.execute("SELECT op FROM events WHERE issue_id = ?", (target,))], ["deleted"])
            self.assertNotIn(target, {e["issue_id"] for e in events.export(conn, "gx")})
            updates = [e for e in events.export(conn, "gx") if e["op"] == "update"]
            self.assertEqual({e["issue_id"] for e in updates}, {dependent, outbound})
            for event in updates:
                self.assertNotEqual(event["issue"]["updated_at"], "2000-01-01")
                self.assertEqual(event["actor"], "Claude")

    def test_rewrites_whole_word_references_only_in_connected_issues(self):
        target = self.create()
        body = f"{target}, ({target}) {target}suffix prefix{target}"
        dependent = self.create(deps=[target], description=body, notes=body, design=body, acceptance_criteria=body)
        unrelated = self.create(description=body)
        result = self.remove([target], force=True)
        self.assertEqual(result["references_updated"], 1)
        self.assertEqual(result["references"], [{"id": dependent, "title": "A task"}])
        expected = f"[deleted:{target}], ([deleted:{target}]) {target}suffix prefix{target}"
        with self.db.read() as conn:
            row = issue_json.load(conn, dependent)
            for field in ("description", "notes", "design", "acceptance_criteria"):
                self.assertEqual(row[field], expected)
            self.assertEqual(issue_json.load(conn, unrelated)["description"], body)

    def test_missing_ids_and_wrong_repo_abort_everything(self):
        target = self.create()
        before = self.snapshot()
        for ids, error in ((["gx-absent"], "issue gx-absent not found"),
                           ([target, "gx-z", "gx-a"], "issues not found: gx-z, gx-a"),
                           ([target, "gx-z"], "issue gx-z not found"), ([], "no issue IDs provided")):
            with self.subTest(ids=ids), self.assertRaises(BdError) as caught:
                self.remove(ids, force=True)
            self.assertEqual(caught.exception.message, error)
            self.assertEqual(self.snapshot(), before)
        self.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        with self.assertRaisesRegex(BdError, f"issue {target} not found"):
            self.db.write(lambda c: delete.delete_issues(c, "ot", "Claude", [target], force=True, cascade=False, dry_run=False))

    def test_dependents_refusal_then_force_orphans(self):
        target = self.create()
        dependent = self.create(deps=[f"relates-to:{target}"])
        before = self.snapshot()
        result = self.remove([target])
        self.assertEqual(result["error"], f"issue {target} has dependents not in deletion set. "
                         "Use --cascade to delete them or --force to orphan them")
        self.assertEqual(self.snapshot(), before)
        result = self.remove([target], force=True)
        self.assertEqual(result["orphaned_issues"], [dependent])
        with self.db.read() as conn:
            self.assertIsNotNone(issue_json.load(conn, dependent))
            self.assertEqual(issue_json.full_deps(conn, dependent), [])

    def test_cascade_is_transitive_across_all_dep_types_and_deduplicates(self):
        target = self.create()
        dependent = self.create(deps=[f"relates-to:{target}"])
        child = self.create(parent=dependent)
        grandchild = self.create(deps=[f"discovered-from:{child}"])
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=target, depends_on=grandchild,
                                          dep_type="discovered-from"))
        before = self.snapshot()
        preview = self.remove([target, target], cascade=True)
        self.assertEqual(preview["issue_ids"], [target, dependent, child, grandchild])
        self.assertEqual(preview["dependencies_removed"], 4)
        self.assertNotIn("error", preview)
        self.assertEqual(self.snapshot(), before)
        result = self.remove([target], force=True, cascade=True)
        self.assertEqual(result["issue_ids"], preview["issue_ids"])
        self.assertEqual(result["orphaned_issues"], [])
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0], 0)

    def test_regex_escaped_child_ids_and_batch_references_are_replaced_once(self):
        parent = self.create()
        child = self.create(parent=parent)
        body = f"{parent} {child} {child.replace('.', 'x')}"
        other = self.create(deps=[child], description=body)
        result = self.remove([parent, child], force=True)
        self.assertEqual(result["references_updated"], 1)
        with self.db.read() as conn:
            self.assertEqual(issue_json.load(conn, other)["description"],
                             f"[deleted:{parent}] [deleted:{child}] {child.replace('.', 'x')}")

    def test_single_preview_and_success_text(self):
        target = self.create(title="Remove me")
        result = self.remove([target])
        self.assertEqual(text.delete_text(result),
                         f"\n⚠️  DELETE PREVIEW\n\nIssue to delete:\n  {target}: Remove me\n"
                         "\nDependency links to remove: 0\n"
                         "\nConnected issues where text references will be updated:\n  (none have text references)\n"
                         f"\nThis operation cannot be undone!\nTo proceed, run: bd delete {target} --force\n\n")
        self.assertEqual(text.delete_text(self.remove([target], force=True)),
                         f"✓ Deleted {target}\n  Removed 0 dependency link(s)\n  Updated text references in 0 issue(s)\n")

    def test_preview_orders_outbound_before_inbound_and_lists_references(self):
        outbound, target = self.create(), self.create()
        inbound = self.create(deps=[target], description=f"See {target}")
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=target, depends_on=outbound))
        preview = text.delete_text(self.remove([target]))
        self.assertIn(f"Dependency links to remove: 2\n  {target} → {outbound} (blocks)\n  {inbound} → {target} (inbound)\n", preview)
        self.assertIn(f"Connected issues where text references will be updated:\n  {inbound}: A task\n", preview)
        dry = text.delete_text(self.remove([target], dry_run=True, force=True))
        self.assertNotIn("cannot be undone", dry)
        self.assertNotIn("To proceed", dry)

    def test_batch_and_cascade_preview_and_success_text(self):
        target = self.create()
        dependent = self.create(deps=[target])
        preview = text.delete_text(self.remove([target], cascade=True))
        self.assertIn("Issues to delete (2):", preview)
        self.assertIn("⚠ Cascade mode enabled - will also delete all dependent issues", preview)
        self.assertIn("Would delete: 2 issues\nWould remove: 1 dependencies, 0 labels, 3 events\n", preview)
        self.assertIn(f"To proceed with cascade deletion, run: bd delete {target} {dependent} --cascade --force\n", preview)
        result = text.delete_text(self.remove([target], force=True, cascade=True))
        self.assertEqual(result, "✓ Deleted 2 issue(s)\n  Removed 1 dependency link(s)\n  Removed 0 label(s)\n"
                         "  Removed 3 event(s)\n  Updated text references in 0 issue(s)\n")

    def test_client_json_uses_public_preview_refusal_and_result_shapes(self):
        target = self.create()
        api = mock.Mock()
        ctx = commands.Context(api, "repo", self.tmp, self.tmp, explicit_actor="Claude")
        api.post.return_value = self.remove([target])
        preview = commands.cmd_delete(parse(["delete", target, "--json"]), ctx)
        self.assertEqual(json.loads(preview.stdout),
                         {"preview": True, "dry_run": False, "issue_ids": [target], "cascade": False,
                          "would_delete": 1, "would_remove_dependencies": 0, "would_remove_labels": 0,
                          "would_remove_events": 1, "would_orphan": 0, "schema_version": 1})
        dependent = self.create(deps=[target])
        api.post.return_value = self.remove([target])
        refused = commands.cmd_delete(parse(["delete", target, "--json"]), ctx)
        self.assertEqual(refused.code, 1)
        self.assertEqual(set(json.loads(refused.stdout)), {"preview", "dry_run", "issue_ids", "cascade", "error", "schema_version"})
        api.post.return_value = self.remove([target], force=True, dry_run=True)
        dry = commands.cmd_delete(parse(["delete", target, "--force", "--dry-run", "--json"]), ctx)
        self.assertEqual(dry.code, 0)
        self.assertTrue(json.loads(dry.stdout)["dry_run"])
        api.post.return_value = self.remove([target], force=True)
        result = commands.cmd_delete(parse(["delete", target, "--force", "--json"]), ctx)
        self.assertEqual(json.loads(result.stdout), {"deleted": target, "dependencies_removed": 1,
                                                    "references_updated": 0, "schema_version": 1})
        api.post.return_value = self.remove([dependent], force=True, cascade=True)
        result = commands.cmd_delete(parse(["delete", dependent, "--cascade", "--force", "--json"]), ctx)
        self.assertEqual(json.loads(result.stdout), {"deleted": [dependent], "deleted_count": 1,
                          "dependencies_removed": 0, "labels_removed": 0, "events_removed": 3,
                          "references_updated": 0, "orphaned_issues": [], "schema_version": 1})

    def test_client_from_file_is_relative_to_call_folder_and_adds_to_args(self):
        first, second = self.create(), self.create()
        folder = self.tmp / "call"
        folder.mkdir()
        (folder / "ids.txt").write_text(f"# comment\n\n  {second}  \n", encoding="utf-8")
        api = mock.Mock()
        api.post.return_value = self.remove([first, second])
        ctx = commands.Context(api, "repo", self.tmp, folder, explicit_actor="Claude")
        result = commands.cmd_delete(parse(["delete", first, "--from-file", "ids.txt"]), ctx)
        api.post.assert_called_once_with("/api/r/repo/delete", {"actor": "Claude", "ids": [first, second],
                                                               "force": False, "cascade": False, "dry_run": False})
        self.assertIn("Issues to delete (2):", result.stdout)
        self.assertIn(f"To proceed, run: bd delete {first} {second} --force", result.stdout)


class DeleteCommandTest(ClientCase):
    def test_preview_and_force_json_shapes(self):
        target = self.create()
        out, err, code = self.bd("delete", target, "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(json.loads(out), {"preview": True, "dry_run": False, "issue_ids": [target], "cascade": False,
                                          "would_delete": 1, "would_remove_dependencies": 0, "would_remove_labels": 0,
                                          "would_remove_events": 1, "would_orphan": 0, "schema_version": 1})
        self.assertEqual(self.bd("show", target)[2], 0)
        out, err, code = self.bd("delete", target, "--force", "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(json.loads(out), {"deleted": target, "dependencies_removed": 0, "references_updated": 0,
                                          "schema_version": 1})
        self.assertEqual(self.bd("show", target)[2], 1)

    def test_refused_preview_text_and_json(self):
        target = self.create()
        self.create(deps=[target])
        out, err, code = self.bd("delete", target)
        error = f"issue {target} has dependents not in deletion set. Use --cascade to delete them or --force to orphan them"
        self.assertIn("DELETE PREVIEW", out)
        self.assertEqual((err, code), (f"Error: {error}\n", 1))
        out, err, code = self.bd("delete", target, "--json")
        self.assertEqual((err, code), (f"Error: {error}\n", 1))
        self.assertEqual(json.loads(out), {"preview": True, "dry_run": False, "issue_ids": [target], "cascade": False,
                                          "error": error, "schema_version": 1})
        self.assertEqual(self.bd("show", target)[2], 0)

    def test_dry_run_overrides_force(self):
        target = self.create()
        out, err, code = self.bd("delete", target, "--force", "--dry-run", "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertTrue(json.loads(out)["dry_run"])
        self.assertTrue(json.loads(out)["preview"])
        self.assertEqual(self.bd("show", target)[2], 0)

    def test_from_file_adds_ids_and_batch_success_shape(self):
        first = self.create(labels=["team"])
        second = self.create(deps=[first])
        folder = self.repo_dir / "call"
        folder.mkdir()
        (folder / "ids.txt").write_text(f"# ignored\n\n{second}\n", encoding="utf-8")
        out, err, code = self.bd("-C", str(folder), "delete", first, "--from-file", "ids.txt", "-f", "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(json.loads(out), {"deleted": [first, second], "deleted_count": 2, "dependencies_removed": 1,
                                          "labels_removed": 1, "events_removed": 3, "references_updated": 0,
                                          "orphaned_issues": [], "schema_version": 1})

    def test_cascade_force_and_batch_orphans(self):
        target = self.create()
        dependent = self.create(deps=[target])
        out, err, code = self.bd("delete", target, "--cascade", "--force", "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(json.loads(out)["deleted"], [target, dependent])
        self.assertEqual(json.loads(out)["orphaned_issues"], [])
        first, second = self.create(), self.create()
        orphan = self.create(deps=[first, second])
        out, err, code = self.bd("delete", first, second, "--force")
        self.assertEqual((err, code), ("", 0))
        self.assertIn(f"  ⚠ Orphaned 1 issue(s): {orphan}\n", out)
        self.assertIn("  Removed 2 dependency link(s)\n", out)
        self.assertIn(orphan, {i["id"] for i in json.loads(self.bd("ready", "--json")[0])})

    def test_no_ids_and_missing_id_batch_leave_everything_unchanged(self):
        target = self.create()
        self.assertEqual(self.bd("delete"), ("", "Error: no issue IDs provided\n", 1))
        for args in (("gx-absent",), (target, "gx-absent")):
            self.assertEqual(self.bd("delete", *args, "--force"), ("", "Error: issue gx-absent not found\n", 1))
        self.assertEqual(self.bd("show", target)[2], 0)
