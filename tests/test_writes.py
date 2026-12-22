import threading
from unittest import mock

from helpers import DbCase

from bd_lite.server import delete, events, issue_json, writes
from bd_lite.server.errors import BdError, NotFound


class WritesTest(DbCase):
    def test_update_if_status_open_accepts_a_lapsed_defer(self):
        bead = self.create()
        self.write(lambda c: writes.defer(c, "gx", "Claude", [bead]))
        self.write(lambda c: c.execute("UPDATE issues SET defer_until = '2000-01-01T00:00:00Z' WHERE id = ?", (bead,)))
        result = self.write(lambda c: writes.update(c, "gx", "Claude", [bead], if_status="open", fields={"title": "Awake"}))
        self.assertEqual(result["exit"], 0)
        self.assertEqual(result["updated"], [{"id": bead, "title": "Awake"}])

    def test_delete_reference_update_failure_rolls_back_the_whole_write(self):
        target = self.create(labels=["team"])
        self.create(deps=[target], description=f"See {target}")
        with self.db.read() as conn:
            before = list(conn.iterdump())
        with mock.patch.object(delete.events, "record", side_effect=RuntimeError("reference update failed")):
            with self.assertRaisesRegex(RuntimeError, "reference update failed"):
                self.db.write(lambda c: delete.delete_issues(c, "gx", "Claude", [target],
                                                            force=True, cascade=False, dry_run=False))
        with self.db.read() as conn:
            self.assertEqual(list(conn.iterdump()), before)

    def row(self, issue_id):
        with self.db.read() as conn:
            return dict(issue_json.load(conn, issue_id))

    def labels(self, issue_id):
        with self.db.read() as conn:
            return issue_json.labels_of(conn, issue_id)

    def write(self, fn):
        return self.db.write(fn)

    def test_claim_sets_assignee_status_and_started(self):
        bead = self.create()
        result = self.write(lambda c: writes.update(c, "gx", "Claude", [bead], claim=True))
        self.assertEqual(result["stderr"], [])
        row = self.row(bead)
        self.assertEqual((row["assignee"], row["status"]), ("Claude", "in_progress"))
        self.assertRegex(row["started_at"], r"Z$")

    def test_update_sets_moves_repeats_and_clears_parent(self):
        bead, a, b = self.create(), self.create(), self.create()
        for parent in (a, a, b, ""):
            with self.subTest(parent=parent):
                self.write(lambda c: writes.update(c, "gx", "Claude", [bead], parent=parent))
                with self.db.read() as conn:
                    self.assertEqual(issue_json.parent_of(conn, bead), parent)
                    rows = conn.execute("SELECT depends_on_id FROM deps WHERE issue_id = ? AND type = 'parent-child'",
                                        (bead,)).fetchall()
                self.assertEqual([row[0] for row in rows], [parent] if parent else [])

    def test_update_bad_parent_changes_nothing(self):
        a = self.create()
        bead = self.create(parent=a)
        before = self.row(bead)
        for parent, error, message in (("gx-zzz", NotFound, "no issue found"),
                                       (bead, BdError, "cannot be its own parent")):
            with self.subTest(parent=parent), self.assertRaisesRegex(error, message):
                self.write(lambda c: writes.update(c, "gx", "Claude", [bead], fields={"priority": 4}, parent=parent))
            self.assertEqual(self.row(bead), before)
            with self.db.read() as conn:
                self.assertEqual(issue_json.parent_of(conn, bead), a)

    def test_update_parent_cycle_rolls_back_all_issues_and_fields(self):
        old = self.create()
        parent = self.create(parent=old)
        child = self.create(parent=parent)
        other = self.create()
        before = [self.row(bead) for bead in (other, parent)]
        with self.db.read() as conn:
            journal = events.export(conn, "gx")
        with self.assertRaisesRegex(BdError, "cycle"):
            self.write(lambda c: writes.update(c, "gx", "Claude", [other, parent], fields={"priority": 4}, parent=child))
        self.assertEqual([self.row(bead) for bead in (other, parent)], before)
        with self.db.read() as conn:
            self.assertEqual(issue_json.parent_of(conn, parent), old)
            self.assertEqual(issue_json.parent_of(conn, other), "")
            self.assertEqual(events.export(conn, "gx"), journal)

    def test_claim_by_another_actor_fails_with_bd_lines(self):
        bead = self.create(title="First task")
        self.write(lambda c: writes.update(c, "gx", "Claude", [bead], claim=True))
        result = self.write(lambda c: writes.update(c, "gx", "Other", [bead], claim=True))
        self.assertEqual(result["exit"], 1)
        self.assertEqual(result["stderr"], [f"Error updating {bead}: issue already claimed by Claude",
                                            "Error: 1 of 1 issues failed to update",
                                            f"  {bead}: updating issue: issue already claimed by Claude"])

    def test_if_assignee_is_a_compare_and_set(self):
        bead = self.create()
        ok = self.write(lambda c: writes.update(c, "gx", "Claude", [bead], if_assignee="", fields={"assignee": "Lock"}))
        self.assertEqual(ok["stderr"], [])
        miss = self.write(lambda c: writes.update(c, "gx", "Claude", [bead], if_assignee="", fields={"assignee": "Lock2"}))
        self.assertEqual(miss["exit"], 13)
        self.assertIn(f'assignee mismatch: {bead} is held by "Lock", expected ""', miss["stderr"][0])
        self.assertEqual(self.row(bead)["assignee"], "Lock")

    def test_if_status_mismatch_is_exit_13(self):
        bead = self.create()
        self.write(lambda c: writes.update(c, "gx", "Claude", [bead], fields={"status": "blocked"}))
        miss = self.write(lambda c: writes.update(c, "gx", "Claude", [bead], if_status="open", fields={"status": "in_progress"}))
        self.assertEqual(miss["exit"], 13)
        self.assertIn(f'status mismatch: {bead} has status "blocked", expected "open"', miss["stderr"][0])

    def test_missing_id_fails_alone_and_others_still_update(self):
        bead = self.create()
        result = self.write(lambda c: writes.update(c, "gx", "Claude", [bead, "gx-zzz"], fields={"priority": 4}))
        self.assertEqual([u["id"] for u in result["updated"]], [bead])
        self.assertEqual(result["stderr"], ['Error resolving gx-zzz: no issue found matching "gx-zzz"',
                                            "Error: 1 of 2 issues failed to update",
                                            '  gx-zzz: resolving issue: no issue found matching "gx-zzz"'])
        self.assertEqual(self.row(bead)["priority"], 4)

    def test_labels_and_fields_in_one_update_write_one_event(self):
        bead = self.create(labels=["team"])
        self.write(lambda c: writes.update(c, "gx", "Claude", [bead], add_labels=["x1"], remove_labels=["team"], fields={"priority": 3}))
        self.assertEqual(self.labels(bead), ["x1"])
        with self.db.read() as conn:
            ops = [e["op"] for e in events.export(conn, "gx")]
        self.assertEqual(ops, ["create", "update"])

    def test_unknown_field_and_bad_status_are_refused(self):
        bead = self.create()
        with self.assertRaises(BdError):
            self.write(lambda c: writes.update(c, "gx", "Claude", [bead], fields={"prefix": "zz"}))
        with self.assertRaises(BdError):
            self.write(lambda c: writes.update(c, "gx", "Claude", [bead], fields={"status": "done"}))

    def test_close_refuses_another_assignee_unless_forced(self):
        bead = self.create()
        self.write(lambda c: writes.update(c, "gx", "Claude", [bead], fields={"assignee": "Lock"}))
        with self.assertRaises(BdError) as caught:
            self.write(lambda c: writes.close(c, "gx", "Claude", [bead], reason="Done here"))
        line = f'cannot close {bead}: assignee is "Lock", actor is "Claude"; reclaim or use --force to override'
        self.assertEqual(caught.exception.stderr, [line])
        self.write(lambda c: writes.close(c, "gx", "Claude", [bead], force=True))
        row = self.row(bead)
        self.assertEqual((row["status"], row["close_reason"]), ("closed", "Closed"))

    def test_close_missing_id_names_it(self):
        with self.assertRaisesRegex(BdError, 'resolving ID gx-zzz: no issue found matching "gx-zzz"'):
            self.write(lambda c: writes.close(c, "gx", "Claude", ["gx-zzz"]))

    def test_reopen_clears_close_fields_and_keeps_started(self):
        bead = self.create()
        self.write(lambda c: writes.update(c, "gx", "Claude", [bead], claim=True))
        self.write(lambda c: writes.close(c, "gx", "Claude", [bead]))
        self.write(lambda c: writes.reopen(c, "gx", "Claude", [bead]))
        row = self.row(bead)
        self.assertEqual((row["status"], row["closed_at"], row["close_reason"]), ("open", "", ""))
        self.assertNotEqual(row["started_at"], "")

    def test_defer_with_and_without_until(self):
        one, two = self.create(), self.create()
        self.write(lambda c: writes.defer(c, "gx", "Claude", [one]))
        self.write(lambda c: writes.defer(c, "gx", "Claude", [two], until="2098-12-31T23:00:00Z"))
        self.assertEqual((self.row(one)["status"], self.row(one)["defer_until"]), ("deferred", ""))
        self.assertEqual(self.row(two)["defer_until"], "2098-12-31T23:00:00Z")

    def test_undefer_clears_date_opens_and_records_an_event(self):
        bead = self.create()
        self.write(lambda c: writes.defer(c, "gx", "Claude", [bead], until="2099-01-01T00:00:00Z"))
        self.write(lambda c: c.execute("UPDATE issues SET updated_at = ? WHERE id = ?",
                                      ("2000-01-01T00:00:00Z", bead)))
        result = self.write(lambda c: writes.undefer(c, "gx", "Claude", [bead]))
        self.assertEqual(result, {"undeferred": [{"id": bead, "title": "A task"}]})
        row = self.row(bead)
        self.assertEqual((row["status"], row["defer_until"]), ("open", ""))
        self.assertNotEqual(row["updated_at"], "2000-01-01T00:00:00Z")
        with self.db.read() as conn:
            event = events.export(conn, "gx")[-1]
        self.assertEqual((event["op"], event["issue_id"], event["actor"]), ("update", bead, "Claude"))
        self.assertEqual(event["issue"]["status"], "open")
        self.assertNotIn("defer_until", event["issue"])

    def test_undefer_leaves_other_statuses_unchanged(self):
        opened, closed = self.create(), self.create()
        self.write(lambda c: writes.defer(c, "gx", "Claude", [closed], until="2099-01-01T00:00:00Z"))
        self.write(lambda c: writes.close(c, "gx", "Claude", [closed]))
        before = [self.row(bead) for bead in (opened, closed)]
        result = self.write(lambda c: writes.undefer(c, "gx", "Claude", [opened, closed]))
        self.assertEqual([item["id"] for item in result["undeferred"]], [opened, closed])
        self.assertEqual([self.row(bead) for bead in (opened, closed)], before)
        with self.db.read() as conn:
            journal = events.export(conn, "gx")[-2:]
        self.assertEqual([(e["op"], e["issue_id"], e["actor"]) for e in journal],
                         [("update", opened, "Claude"), ("update", closed, "Claude")])

    def test_dep_add_and_remove_record_events(self):
        a, b = self.create(title="A"), self.create(title="B")
        added = self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=a, depends_on=b, dep_type="discovered-from"))
        self.assertEqual(added, {"issue": {"id": a, "title": "A"}, "depends_on": {"id": b, "title": "B"}, "type": "discovered-from"})
        self.write(lambda c: writes.dep(c, "gx", "Claude", op="remove", issue_id=a, depends_on=b))
        with self.db.read() as conn:
            journal = events.export(conn, "gx")
        self.assertEqual([e["op"] for e in journal][-2:], ["dep_add", "dep_remove"])
        self.assertEqual(journal[-1]["dep"]["kind"], "discovered-from")
        with self.assertRaises(BdError):
            self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=a, depends_on=a))

    def test_defer_to_a_past_date_wakes_the_bead_at_once(self):
        bead = self.create()
        self.write(lambda c: writes.defer(c, "gx", "Claude", [bead], until="1999-12-31T23:00:00Z"))
        self.assertEqual((self.row(bead)["status"], self.row(bead)["defer_until"]), ("open", ""))

    def test_dep_remove_works_when_the_target_is_gone(self):
        a, b = self.create(title="A"), self.create(title="B")
        self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=a, depends_on=b))
        self.write(lambda c: c.execute("DELETE FROM issues WHERE id = ?", (b,)))
        done = self.write(lambda c: writes.dep(c, "gx", "Claude", op="remove", issue_id=a, depends_on=b))
        self.assertEqual(done["depends_on"]["id"], b)
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM deps WHERE issue_id = ?", (a,)).fetchone()[0], 0)

    def test_dep_add_still_refuses_a_missing_target(self):
        a = self.create(title="A")
        with self.assertRaises(NotFound):
            self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=a, depends_on="gx-zzz"))

    def test_dep_add_refuses_a_cycle(self):
        a, b, c = self.create(title="A"), self.create(title="B"), self.create(title="C")
        self.write(lambda conn: writes.dep(conn, "gx", "Claude", op="add", issue_id=a, depends_on=b))
        self.write(lambda conn: writes.dep(conn, "gx", "Claude", op="add", issue_id=b, depends_on=c))
        for dep_type in ("blocks", "parent-child"):
            with self.assertRaisesRegex(BdError, "^adding dependency would create a cycle$"):
                self.write(lambda conn: writes.dep(conn, "gx", "Claude", op="add", issue_id=c, depends_on=a, dep_type=dep_type))
        self.write(lambda conn: writes.dep(conn, "gx", "Claude", op="add", issue_id=c, depends_on=a, dep_type="discovered-from"))

    def test_a_bead_keeps_one_parent(self):
        child, first, second = self.create(title="Child"), self.create(title="First"), self.create(title="Second")

        def add(parent):
            self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=child, depends_on=parent,
                                            dep_type="parent-child"))

        add(first)
        with self.assertRaises(BdError) as refused:
            add(second)
        self.assertEqual(refused.exception.message, f"{child} already has parent {first}: remove it first")
        self.assertEqual(refused.exception.status, 400)
        add(first)
        with self.db.read() as conn:
            self.assertEqual(issue_json.parent_of(conn, child), first)

    def test_a_removed_parent_can_be_replaced(self):
        child, first, second = self.create(title="Child"), self.create(title="First"), self.create(title="Second")
        self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=child, depends_on=first, dep_type="parent-child"))
        self.write(lambda c: writes.dep(c, "gx", "Claude", op="remove", issue_id=child, depends_on=first))
        self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=child, depends_on=second, dep_type="parent-child"))
        with self.db.read() as conn:
            self.assertEqual(issue_json.parent_of(conn, child), second)

    def test_a_child_made_with_a_parent_refuses_a_second_one(self):
        parent, other = self.create(title="Parent"), self.create(title="Other")
        child = self.create(title="Child", parent=parent)
        with self.assertRaisesRegex(BdError, "already has parent"):
            self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=child, depends_on=other, dep_type="parent-child"))
        self.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=child, depends_on=other, dep_type="blocks"))

    def test_dep_add_and_remove_bump_updated_at(self):
        a, b = self.create(), self.create()
        old = "2000-01-01T00:00:00Z"
        for op in ("add", "remove"):
            self.write(lambda c: c.execute("UPDATE issues SET updated_at = ?", (old,)))
            self.write(lambda c: writes.dep(c, "gx", "Claude", op=op, issue_id=a, depends_on=b))
            self.assertNotEqual(self.row(a)["updated_at"], old)
            with self.db.read() as conn:
                self.assertNotEqual(events.export(conn, "gx")[-1]["issue"]["updated_at"], old)

    def test_comment_bumps_updated_at(self):
        # A switch back to beads keeps the newer copy, so a comment-only change must look newer.
        bead = self.create()
        old = "2000-01-01T00:00:00Z"
        self.write(lambda c: c.execute("UPDATE issues SET updated_at = ?", (old,)))
        self.write(lambda c: writes.comment(c, "gx", "Claude", bead, "late comment"))
        self.assertNotEqual(self.row(bead)["updated_at"], old)
        with self.db.read() as conn:
            self.assertNotEqual(events.export(conn, "gx")[-1]["issue"]["updated_at"], old)

    def test_label_add_and_remove(self):
        bead = self.create()
        self.write(lambda c: writes.label(c, "gx", "Claude", op="add", issue_ids=[bead], label="lbl-a"))
        self.assertEqual(self.labels(bead), ["lbl-a"])
        self.write(lambda c: writes.label(c, "gx", "Claude", op="remove", issue_ids=[bead], label="lbl-a"))
        self.assertEqual(self.labels(bead), [])

    def test_comment_and_human_respond(self):
        bead = self.create(title="Human question", labels=["human"])
        made = self.write(lambda c: writes.comment(c, "gx", "Claude", bead, "short comment"))
        self.assertRegex(made["id"], r"^[0-9a-f-]{36}$")
        self.assertEqual(made["title"], "Human question")
        self.write(lambda c: writes.human_respond(c, "gx", "Claude", bead, "Response text\n"))
        row = self.row(bead)
        self.assertEqual((row["status"], row["close_reason"]), ("closed", "Responded"))
        with self.db.read() as conn:
            texts = [c["text"] for c in issue_json.comments_of(conn, bead)]
            journal = events.export(conn, "gx")
        self.assertEqual(texts, ["short comment", "Response: Response text\n"])
        self.assertEqual(journal[-2]["comment"]["source"], "structured")
        self.assertEqual([e["op"] for e in journal][-2:], ["comment", "close"])

    def test_remember_slugs_the_key_and_forget_returns_it(self):
        made = self.write(lambda c: writes.remember(c, "gx", "a fact to keep"))
        self.assertEqual(made, {"key": "a-fact-to-keep", "value": "a fact to keep"})
        self.assertEqual(self.write(lambda c: writes.remember(c, "gx", "x", key="my-key"))["key"], "my-key")
        self.assertEqual(self.write(lambda c: writes.forget(c, "gx", "a-fact-to-keep"))["value"], "a fact to keep")
        with self.assertRaises(BdError):
            self.write(lambda c: writes.forget(c, "gx", "a-fact-to-keep"))

    def test_write_in_another_repo_is_not_found(self):
        self.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        bead = self.create()
        with self.assertRaises(NotFound):
            self.write(lambda c: writes.reopen(c, "ot", "Claude", [bead]))

    def test_ten_threads_claim_one_bead_and_one_wins(self):
        bead = self.create()
        results: list[tuple[str, dict]] = []
        lock = threading.Lock()

        def claim(actor):
            result = self.db.write(lambda c: writes.update(c, "gx", actor, [bead], claim=True))
            with lock:
                results.append((actor, result))

        threads = [threading.Thread(target=claim, args=(f"agent-{n}",)) for n in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        winners = [actor for actor, r in results if not r["stderr"]]
        self.assertEqual(len(winners), 1)
        self.assertEqual(sorted(r["exit"] for _, r in results if r["stderr"]), [1] * 9)
        self.assertEqual(self.row(bead)["assignee"], winners[0])

    def test_claiming_again_as_the_same_actor_succeeds(self):
        bead = self.create()
        self.write(lambda c: writes.update(c, "gx", "Claude", [bead], claim=True))
        again = self.write(lambda c: writes.update(c, "gx", "Claude", [bead], claim=True))
        self.assertEqual((again["exit"], again["stderr"]), (0, []))


class AddRepoPrefixTest(DbCase):
    def test_a_prefix_of_another_repo_is_refused_and_leaves_it_alone(self):
        with self.assertRaises(BdError) as caught:
            self.db.write(lambda c: writes.add_repo(c, "newrepo", "gx"))
        self.assertEqual((caught.exception.status, caught.exception.message),
                         (409, 'prefix "gx" already belongs to repo "repo"'))
        with self.db.read() as conn:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT name, prefix FROM repos")], [("repo", "gx")])

    def test_re_registering_the_same_name_and_prefix_leaves_it_alone(self):
        self.db.write(lambda c: writes.add_repo(c, "repo", "gx"))
        with self.db.read() as conn:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT name, prefix FROM repos")], [("repo", "gx")])


class RemoveRepoTest(DbCase):
    def repo_counts(self) -> list[int]:
        with self.db.read() as conn:
            return [conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("repos", "issues", "events")]

    def test_refuses_while_the_repo_has_issues(self):
        self.create()
        with self.assertRaisesRegex(BdError, "still has 1 issues"):
            self.db.write(lambda c: writes.remove_repo(c, "repo", False))
        self.assertEqual(self.repo_counts(), [1, 1, 1])

    def test_force_removes_the_repo_with_its_issues_and_events(self):
        self.create()
        result = self.db.write(lambda c: writes.remove_repo(c, "repo", True))
        self.assertEqual(result, {"name": "repo", "prefix": "gx", "issues_removed": 1})
        self.assertEqual(self.repo_counts(), [0, 0, 0])

    def test_empty_repo_is_removed_without_force(self):
        self.db.write(lambda c: writes.remove_repo(c, "repo", False))
        self.assertEqual(self.repo_counts(), [0, 0, 0])

    def test_unknown_repo_is_404(self):
        with self.assertRaises(BdError) as caught:
            self.db.write(lambda c: writes.remove_repo(c, "nope", True))
        self.assertEqual(caught.exception.status, 404)
