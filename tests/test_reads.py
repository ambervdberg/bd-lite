from helpers import DbCase

from bd_lite.server import issue_json, reads, writes
from bd_lite.server.errors import BdError


class ReadsTest(DbCase):
    def setUp(self):
        super().setUp()
        # The golden scene: second blocks on first, a human question, a child, a signal.
        self.second = self.create(title="Second task", issue_type="bug", priority=2, labels=["area:ui", "team"])
        self.human = self.create(title="Human question", priority=1, labels=["human"])
        self.first = self.create(title="First task", issue_type="feature", priority=1)
        self.signal = self.create(title="A signal", issue_type="signal", ephemeral=True, deps=[f"discovered-from:{self.human}"])
        self.child = self.create(title="Child", parent=self.second)
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=self.second, depends_on=self.first))
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [self.first], claim=True))
        self.db.write(lambda c: writes.defer(c, "gx", "Claude", [self.child]))

    def read(self, fn):
        with self.db.read() as conn:
            return fn(conn)

    def ids(self, items):
        return [item["id"] for item in items]

    def test_ready_is_open_unblocked_not_ephemeral(self):
        self.assertEqual(self.ids(self.read(lambda c: reads.ready(c, "gx", limit=0))), [self.human])
        self.assertEqual(self.read(lambda c: reads.ready(c, "gx", exclude_labels=("human", "triage", "po"), limit=0)), [])

    def test_ready_lists_an_assigned_open_bead(self):
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [self.human], force=True))
        self.db.write(lambda c: writes.reopen(c, "gx", "Claude", [self.first]))
        self.assertEqual(self.ids(self.read(lambda c: reads.ready(c, "gx", limit=0))), [self.first])

    def test_list_status_filter_and_order(self):
        items = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(statuses=("open", "in_progress"), limit=0)))
        self.assertEqual(self.ids(items), [self.first, self.human, self.second])
        self.assertEqual(items[2]["dependencies"][0]["depends_on_id"], self.first)
        self.assertEqual((items[0]["dependent_count"], items[2]["dependency_count"]), (1, 1))

    def test_list_default_hides_closed_and_ephemeral(self):
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [self.human], force=True))
        default = self.ids(self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter())))
        self.assertNotIn(self.human, default)
        self.assertNotIn(self.signal, default)
        everything = self.ids(self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(all=True, limit=0))))
        self.assertIn(self.human, everything)
        signals = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(include_ephemeral=True, issue_type="signal", statuses=("open",))))
        self.assertEqual(self.ids(signals), [self.signal])

    def test_list_only_ephemeral_combines_with_other_filters(self):
        bug = self.create(title="Ephemeral bug", issue_type="bug", ephemeral=True, labels=["retro"])
        closed = self.create(title="Closed signal", issue_type="signal", ephemeral=True, labels=["retro"])
        self.create(title="Normal signal", issue_type="signal", labels=["retro"])
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [closed], force=True))
        cases = [
            ({}, [self.signal, bug]),
            ({"include_ephemeral": True}, [self.signal, bug]),
            ({"issue_type": "signal"}, [self.signal]),
            ({"statuses": ("closed",)}, [closed]),
            ({"all": True}, [self.signal, bug, closed]),
            ({"labels": ("retro",)}, [bug]),
            ({"issue_type": "signal", "all": True, "labels": ("retro",)}, [closed]),
            ({"issue_type": "signal", "all": True, "statuses": ("open",), "labels": ("retro",)}, []),
        ]
        for flags, expected in cases:
            with self.subTest(flags=flags):
                flt = reads.ListFilter(only_ephemeral=True, **flags)
                items = self.read(lambda c: reads.list_issues(c, "gx", flt))
                self.assertCountEqual(self.ids(items), expected)

    def test_list_label_filters_title_and_limit(self):
        flt = reads.ListFilter(labels=("area:ui", "team"), exclude_labels=("human",), limit=0)
        self.assertEqual(self.ids(self.read(lambda c: reads.list_issues(c, "gx", flt))), [self.child, self.second])
        titled = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(title_contains="TASK")))
        self.assertEqual(sorted(self.ids(titled)), sorted([self.first, self.second]))
        self.assertEqual(len(self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(limit=1)))), 1)

    def test_closed_after_and_created_after(self):
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [self.human], force=True))
        closed = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(all=True, closed_after="2000-01-01T00:00:00Z")))
        self.assertEqual(self.ids(closed), [self.human])
        later = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(all=True, created_after="2999-01-01T00:00:00Z")))
        self.assertEqual(later, [])

    def test_show_brief_deps_and_dependents(self):
        first, second = self.read(lambda c: reads.show(c, "gx", [self.first, self.second], include_dependents=True))
        self.assertEqual(first["dependents"][0]["id"], self.second)
        self.assertEqual(first["dependents"][0]["created_at"], "0001-01-01T00:00:00Z")
        self.assertEqual(second["dependencies"][0]["dependency_type"], "blocks")
        self.assertEqual(second["dependents"][0]["dependency_type"], "parent-child")
        plain = self.read(lambda c: reads.show(c, "gx", [self.first]))[0]
        self.assertNotIn("dependents", plain)

    def test_show_comments_omitted_flag(self):
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", self.first, "hi"))
        self.assertTrue(self.read(lambda c: reads.show(c, "gx", [self.first]))[0]["comments_omitted"])

    def test_show_missing_has_bd_json_error(self):
        with self.assertRaises(BdError) as caught:
            self.read(lambda c: reads.show(c, "gx", ["gx-zzz"]))
        self.assertEqual(caught.exception.json_body["error"], "no issues found matching the provided IDs")
        self.assertEqual(caught.exception.stderr, ["Issue gx-zzz not found", "Hint: this ID may have never existed, or may reference a deleted/purged record with no trace left in the live database — try 'bd history gx-zzz'"])

    def test_children_and_search(self):
        children = self.read(lambda c: reads.children(c, "gx", self.second))
        self.assertEqual((self.ids(children), children[0]["parent"]), ([self.child], self.second))
        self.assertEqual(self.ids(self.read(lambda c: reads.search(c, "gx", "task"))), [self.first, self.second])

    def found(self, text, **kwargs):
        return self.ids(self.read(lambda c: reads.search(c, "gx", text, **kwargs)))

    def test_closed_search_text_scope_and_unicode(self):
        titled = self.create(title="ÉCOLE", labels=["ÉQUIPE:ui"])
        described = self.create(title="Other", description="ÉCOLE", deps=[self.first])
        commented = self.create(title="Comment only")
        self.comment(commented, "école")
        for bead in (titled, described, commented, self.signal):
            self.close(bead, "école")
        self.db.write(lambda c: c.execute("UPDATE issues SET closed_at = '2000-01-01T00:00:00Z' WHERE status = 'closed'"))
        self.db.write(lambda c: (writes.add_repo(c, "other", "ot"),
                                writes.create(c, "ot", "Claude", "", {"title": "ÉCOLE", "status": "closed"})))
        found = self.read(lambda c: reads.closed_search(c, "gx", " École "))
        self.assertEqual(found["total"], 2)
        self.assertEqual(self.ids(found["items"]), sorted([titled, described]))
        dependent = next(item for item in found["items"] if item["id"] == described)
        self.assertEqual(dependent["dependencies"][0]["depends_on_id"], self.first)
        self.assertEqual(self.ids(self.read(lambda c: reads.closed_search(c, "gx", described))["items"]), [described])
        self.assertEqual(self.ids(self.read(lambda c: reads.closed_search(c, "gx", "école", label=" équipe "))["items"]), [titled])
        self.assertEqual(self.read(lambda c: reads.closed_search(c, "gx", "école", issue_type="signal"))["total"], 0)

    def test_closed_search_counts_orders_and_filters_before_cut(self):
        beads = []
        for index in range(25):
            bead = self.create(title="Needle", priority=0 if index < 3 else 2,
                               issue_type="bug" if index < 3 else "task", labels=["Team:UI"] if index < 3 else [])
            self.close(bead, "Done")
            self.db.write(lambda c: c.execute("UPDATE issues SET closed_at = ? WHERE id = ?",
                                             (f"2000-01-{index + 1:02d}T00:00:00Z", bead)))
            beads.append(bead)
        found = self.read(lambda c: reads.closed_search(c, "gx", "needle"))
        self.assertEqual(found["total"], 25)
        self.assertEqual(self.ids(found["items"]), list(reversed(beads))[:20])
        for flags in ({"label": " UI "}, {"issue_type": "bug"}, {"priority": 0},
                      {"label": "ui", "issue_type": "bug", "priority": 0}):
            with self.subTest(flags=flags):
                found = self.read(lambda c: reads.closed_search(c, "gx", "needle", **flags))
                self.assertEqual((self.ids(found["items"]), found["total"]), (list(reversed(beads[:3])), 3))

    def comment(self, issue_id, text):
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", issue_id, text))

    def close(self, issue_id, reason):
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [issue_id], reason=reason, force=True))

    def test_search_reads_comments_once_per_issue(self):
        self.comment(self.first, "Wrote MODES.json")
        self.comment(self.first, "modes.json again")
        self.assertEqual(self.found("modes.json"), [self.first])

    def test_search_reads_close_reason_and_hash_number(self):
        self.close(self.human, "Merged in PR 1229")
        for text in ("pr 1229", "1229", "#1229"):
            self.assertEqual(self.found(text), [self.human], text)
        # Only a query of # and digits drops the #.
        self.assertEqual(self.found("PR #1229"), [])

    def test_search_ranks_title_and_description_before_comment_and_reason(self):
        # human and first sort before second, so only the rank can put second on top.
        self.close(self.human, "needle")
        self.comment(self.first, "needle")
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [self.second], fields={"description": "needle"}))
        titled = self.create(title="Needle", priority=4)
        self.assertEqual(self.found("needle"), [self.second, titled, self.first, self.human])
        self.assertEqual(self.found("needle", limit=2), [self.second, titled])
        self.assertEqual(self.found("needle", statuses=("closed",)), [self.human])

    def test_human_list_is_none_when_empty(self):
        self.assertEqual(self.ids(self.read(lambda c: reads.human_list(c, "gx"))), [self.human])
        self.assertNotIn("dependency_count", self.read(lambda c: reads.human_list(c, "gx"))[0])
        self.db.write(lambda c: writes.human_respond(c, "gx", "Claude", self.human, "ok"))
        self.assertIsNone(self.read(lambda c: reads.human_list(c, "gx")))

    def test_blocked_follows_the_parent(self):
        self.assertEqual(self.read(lambda c: reads.blocked_ids(c, "gx")), {self.second, self.child})

    def test_stats_summary(self):
        summary = self.read(lambda c: reads.stats(c, "gx"))["summary"]
        self.assertEqual(summary["total_issues"], 4)
        self.assertEqual((summary["open_issues"], summary["in_progress_issues"], summary["deferred_issues"]), (2, 1, 1))
        self.assertEqual((summary["blocked_issues"], summary["ready_issues"]), (2, 1))

    def test_memories_filter(self):
        self.db.write(lambda c: writes.remember(c, "gx", "a fact to keep"))
        self.db.write(lambda c: writes.remember(c, "gx", "other", key="zz"))
        self.assertEqual(self.read(lambda c: reads.memories(c, "gx", "fact")), [{"key": "a-fact-to-keep", "value": "a fact to keep"}])

    def test_changes_lists_touched_beads_after_a_seq(self):
        start = self.read(lambda c: reads.changes(c, 0))["seq"]
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", self.first, "x"))
        changed = self.read(lambda c: reads.changes(c, start, "repo"))
        self.assertEqual([(i["id"], i["repo"]) for i in changed["issues"]], [(self.first, "repo")])
        self.assertGreater(changed["seq"], start)

    def test_label_any_and_external_contains(self):
        tagged = self.create(title="Tagged", labels=["po"], external_ref="app:release-1.2")
        any_of = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(labels_any=("po", "human"), limit=0)))
        self.assertEqual(sorted(self.ids(any_of)), sorted([self.human, tagged]))
        refs = self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(all=True, external_contains="release-1", limit=0)))
        self.assertEqual(self.ids(refs), [tagged])

    def test_ready_lists_a_deferred_bead_whose_date_passed(self):
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [self.human], force=True))
        later = self.create(title="Later")
        self.db.write(lambda c: writes.defer(c, "gx", "Claude", [later], until="2098-01-01T00:00:00Z"))
        self.assertEqual(self.read(lambda c: reads.ready(c, "gx", limit=0)), [])
        self.db.write(lambda c: c.execute("UPDATE issues SET defer_until = '2000-01-01T00:00:00Z' WHERE id = ?", (later,)))
        woken, = self.read(lambda c: reads.ready(c, "gx", limit=0))
        self.assertEqual((woken["id"], woken["status"]), (later, "open"))
        self.assertNotIn("defer_until", woken)

    def test_issue_source_has_every_table_column_and_rowid(self):
        with self.db.read() as conn:
            table_columns = {row[1] for row in conn.execute("PRAGMA table_info(issues)")}
            source_columns = {column[0] for column in conn.execute(f"SELECT * FROM {issue_json.ISSUES} LIMIT 0").description}
        self.assertEqual(source_columns, table_columns | {"rowid"})

    def test_lapsed_defer_is_open_in_reads_and_status_filters(self):
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [self.child], add_labels=("human",)))
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=self.human, depends_on=self.child))
        self.db.write(lambda c: c.execute(
            "UPDATE issues SET defer_until = '2000-01-01T00:00:00Z', updated_at = '2000-01-01T00:00:00Z' WHERE id = ?",
            (self.child,)))
        results = [
            self.read(lambda c: reads.show(c, "gx", [self.child])),
            self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter())),
            self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(statuses=("open",)))),
            self.read(lambda c: reads.query_issues(c, "gx", "status=open")),
            self.read(lambda c: reads.search(c, "gx", "Child")),
            self.read(lambda c: reads.human_list(c, "gx")),
            self.read(lambda c: reads.stale(c, "gx")),
            self.read(lambda c: reads.blocked(c, "gx")),
            self.read(lambda c: reads.dep_list(c, "gx", [self.second], direction="up")),
            self.read(lambda c: reads.dep_tree(c, "gx", self.second, direction="up")),
        ]
        for items in results:
            with self.subTest(items=items):
                item, = [item for item in items if item["id"] == self.child]
                self.assertEqual(item["status"], "open")
                self.assertNotIn("defer_until", item)
        self.assertEqual(self.read(lambda c: reads.list_issues(c, "gx", reads.ListFilter(statuses=("deferred",)))), [])
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "status=deferred")), [])
        summary = self.read(lambda c: reads.stats(c, "gx"))["summary"]
        self.assertEqual((summary["open_issues"], summary["deferred_issues"]), (3, 0))
        shown, = self.read(lambda c: reads.show(c, "gx", [self.second], include_dependents=True))
        self.assertEqual(shown["dependents"][0]["status"], "open")
        shown, = self.read(lambda c: reads.show(c, "gx", [self.human]))
        self.assertEqual(shown["dependencies"][0]["status"], "open")
        with self.db.read() as conn:
            stored = conn.execute("SELECT status, defer_until FROM issues WHERE id = ?", (self.child,)).fetchone()
        self.assertEqual(tuple(stored), ("deferred", "2000-01-01T00:00:00Z"))

    def test_deferred_without_a_date_or_with_a_future_date_stays_deferred(self):
        for until in ("", "2098-01-01T00:00:00Z"):
            with self.subTest(until=until):
                bead = self.create(title="Deferred")
                self.db.write(lambda c: writes.defer(c, "gx", "Claude", [bead], until=until))
                shown, = self.read(lambda c: reads.show(c, "gx", [bead]))
                listed, = [item for item in self.read(lambda c: reads.list_issues(
                    c, "gx", reads.ListFilter(statuses=("deferred",)))) if item["id"] == bead]
                for item in (shown, listed):
                    self.assertEqual(item["status"], "deferred")
                    self.assertEqual(item.get("defer_until", ""), until)
                self.assertNotIn(bead, self.ids(self.read(lambda c: reads.ready(c, "gx", limit=0))))

    def test_ready_preserves_open_beads_with_defer_dates(self):
        for until, expected in (("", True), ("2000-01-01T00:00:00Z", True), ("2098-01-01T00:00:00Z", False)):
            with self.subTest(until=until):
                self.db.write(lambda c: c.execute("UPDATE issues SET defer_until = ? WHERE id = ?", (until, self.human)))
                items = self.read(lambda c: reads.ready(c, "gx", limit=0))
                self.assertEqual(self.human in self.ids(items), expected)

    def test_dep_list_shapes(self):
        down, = self.read(lambda c: reads.dep_list(c, "gx", [self.second]))
        self.assertEqual((down["id"], down["dependency_type"]), (self.first, "blocks"))
        up = self.read(lambda c: reads.dep_list(c, "gx", [self.second], direction="up"))
        self.assertEqual([(i["id"], i["dependency_type"]) for i in up], [(self.child, "parent-child")])
        self.assertEqual(self.read(lambda c: reads.dep_list(c, "gx", [self.second], direction="up", dep_type="blocks")), [])
        edges = self.read(lambda c: reads.dep_list(c, "gx", [self.second, self.child], dep_type="blocks"))
        self.assertEqual([(e["issue_id"], e["depends_on_id"]) for e in edges], [(self.second, self.first)])
        with self.assertRaises(BdError) as caught:
            self.read(lambda c: reads.dep_list(c, "gx", ["gx-zzz"]))
        self.assertEqual(caught.exception.json_body["error"], 'resolving gx-zzz: no issue found matching "gx-zzz"')

    def test_prefix_of_unknown_repo(self):
        with self.assertRaisesRegex(BdError, "not in a bd-lite repo"):
            self.read(lambda c: reads.prefix_of(c, "nope"))

    def test_changes_since_skips_older_events(self):
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", self.first, "x"))
        mid = self.read(lambda c: reads.changes(c, 0))["seq"]
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", self.second, "y"))
        changed = self.read(lambda c: reads.changes(c, mid))
        self.assertEqual(self.ids(changed["issues"]), [self.second])

    def test_show_counts_every_edge_type(self):
        target = self.create(title="Target")
        blocker = self.create(title="Blocker")
        parent = self.create(title="Parent")
        found_from = self.create(title="Found from")
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=target, depends_on=blocker))
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=target, depends_on=parent, dep_type="parent-child"))
        self.db.write(lambda c: writes.dep(c, "gx", "Claude", op="add", issue_id=target, depends_on=found_from, dep_type="discovered-from"))
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", target, "note"))
        shown = self.read(lambda c: reads.show(c, "gx", [target]))[0]
        self.assertEqual((shown["dependency_count"], shown["dependent_count"], shown["comment_count"]), (3, 0, 1))
        up = self.read(lambda c: reads.show(c, "gx", [blocker]))[0]
        self.assertEqual((up["dependency_count"], up["dependent_count"]), (0, 1))
