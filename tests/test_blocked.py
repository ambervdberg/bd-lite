import json
from unittest import mock

from helpers import ClientCase, DbCase

from bd_lite.client import commands, text
from bd_lite.client.argv import parse
from bd_lite.server import issue_json, reads, writes

SINGULAR = "1 issue has status blocked without an open dep. See it with: bd list --status blocked"


class BlockedTest(DbCase):
    def test_client_empty_outputs_and_filters(self):
        api = mock.Mock()
        api.get.return_value = []
        ctx = commands.Context(api, "repo", self.tmp, self.tmp)
        result = commands.cmd_blocked(parse(["blocked"]), ctx)
        self.assertEqual(result, commands.Outcome("\n✨ No blocked issues\n\n"))
        api.get.reset_mock()
        result = commands.cmd_blocked(parse(["blocked", "--parent", "gx-1", "-l", "a,b", "--label", "c",
                                             "--label-any", "x,y", "--exclude-label", "z", "--json"]), ctx)
        self.assertEqual(result, commands.Outcome("[]\n"))
        api.get.assert_called_once_with("/api/r/repo/blocked", {"parent": "gx-1", "label": ["a", "b", "c"],
                                                               "label_any": ["x", "y"], "exclude_label": ["z"]})

    def test_client_does_not_count_duplicates_from_an_older_server(self):
        item = {"id": "gx-1", "status": "blocked", "priority": 2, "title": "Wait",
                "blocked_by": ["gx-2"], "blocked_by_count": 1}
        api = mock.Mock()
        api.get.side_effect = [[item], [item, {"id": "gx-2", "status": "open"}]]
        ctx = commands.Context(api, "repo", self.tmp, self.tmp)
        self.assertEqual(commands.cmd_blocked(parse(["blocked"]), ctx), commands.Outcome(text.blocked_text([item])))

    def test_open_closed_and_human_dependencies_use_the_ready_rule(self):
        human = self.create(labels=["human"])
        closed = self.create()
        waiting = self.create(deps=[human])
        available = self.create(deps=[closed])
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [closed]))
        with self.db.read() as conn:
            blocked = reads.blocked(conn, "gx")
            ready = reads.ready(conn, "gx", limit=0)
            expected = issue_json.list_item(conn, issue_json.load(conn, waiting))
        self.assertEqual(blocked, [{**expected, "blocked_by_count": 1, "blocked_by": [human]}])
        self.assertIn(available, {item["id"] for item in ready})
        self.assertFalse({item["id"] for item in blocked} & {item["id"] for item in ready})
        self.assertEqual(text.blocked_text(blocked),
                         f"\n🚫 Blocked issues (1):\n\n[P2] {waiting}: A task\n"
                         f"  Blocked by 1 open dependencies: [{human}]\n\n")

    def test_human_approval_blocks_epic_and_child_until_closed(self):
        approval = self.create(labels=["human"])
        epic = self.create(issue_type="epic", deps=[approval])
        child = self.create(parent=epic)
        with self.db.read() as conn:
            ready = {item["id"] for item in reads.ready(conn, "gx")}
        self.assertNotIn(epic, ready)
        self.assertNotIn(child, ready)

        self.db.write(lambda c: writes.close(c, "gx", "Claude", [approval]))
        with self.db.read() as conn:
            ready = {item["id"] for item in reads.ready(conn, "gx")}
        self.assertIn(epic, ready)
        self.assertIn(child, ready)

    def test_inherited_blocking_and_transitive_parent_filter(self):
        dep = self.create()
        parent = self.create(deps=[dep])
        child = self.create(parent=parent, labels=["team", "ui"])
        grandchild = self.create(parent=child)
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [grandchild], remove_labels=["team", "ui"]))
        with self.db.read() as conn:
            result = reads.blocked(conn, "gx", parent=parent)
            self.assertEqual({i["id"]: i["blocked_by"] for i in result}, {child: [parent], grandchild: [child]})
            self.assertEqual([i["id"] for i in reads.blocked(conn, "gx", parent=parent, labels=("team", "ui"))], [child])
            self.assertEqual(reads.blocked(conn, "gx", labels=("missing",)), [])
            self.assertEqual(reads.blocked(conn, "gx", exclude_labels=("team",), labels_any=("ui",)), [])
            self.assertEqual([i["id"] for i in reads.blocked(conn, "gx", labels_any=("missing", "ui"))], [child])

    def test_candidates_and_order_ignore_rank(self):
        dep = self.create()
        older = self.create(priority=2, deps=[dep])
        newer = self.create(priority=2, deps=[dep])
        first = self.create(priority=1, deps=[dep])
        self.create(ephemeral=True, deps=[dep])
        closed = self.create(deps=[dep])
        self.db.write(lambda c: (writes.close(c, "gx", "Claude", [closed]),
                                c.execute("UPDATE issues SET created_at = '2000-01-01', rank = 0 WHERE id = ?", (older,))))
        with self.db.read() as conn:
            self.assertEqual([i["id"] for i in reads.blocked(conn, "gx")], [first, newer, older])

    def test_other_edge_types_and_missing_targets_do_not_block(self):
        dep = self.create()
        self.create(deps=[f"relates-to:{dep}"])
        waiting = self.create(deps=[dep])
        self.db.write(lambda c: c.execute("DELETE FROM issues WHERE id = ?", (dep,)))
        with self.db.read() as conn:
            self.assertEqual(reads.blocked(conn, "gx"), [])
            self.assertIn(waiting, {i["id"] for i in reads.ready(conn, "gx")})


class BlockedCommandTest(ClientCase):
    def test_empty_text_and_json(self):
        self.assertEqual(self.bd("blocked"), ("\n✨ No blocked issues\n\n", "", 0))
        self.assertEqual(self.bd("blocked", "--json"), ("[]\n", "", 0))

    def test_text_counts_unlisted_status_blocked_after_the_dep_list(self):
        first, second = self.create(), self.create()
        waiting = self.create(deps=[first])
        before, err, code = self.bd("blocked", "--json")
        self.assertEqual((err, code), ("", 0))
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [first, second], fields={"status": "blocked"}))
        self.assertEqual(self.bd("blocked", "--json"), (before, "", 0))
        self.db.write(lambda c: writes.update(c, "gx", "Claude", [waiting], fields={"status": "blocked"}))
        self.assertEqual(self.bd("blocked"), (
            f"\n🚫 Blocked issues (1):\n\n[P2] {waiting}: A task\n"
            f"  Blocked by 1 open dependencies: [{first}]\n\n"
            "2 issues have status blocked without an open dep. See them with: bd list --status blocked\n", "", 0))

    def test_unlisted_text_applies_recursive_parent_and_label_filters(self):
        root = self.create()
        child = self.create(parent=root)
        candidates = [
            self.create(parent=child, labels=["team", "ui"]),
            self.create(parent=child, labels=["ui"]),
            self.create(parent=child, labels=["team"]),
            self.create(parent=child, labels=["team", "ui", "skip"]),
            self.create(labels=["team", "ui"]),
        ]
        self.db.write(lambda c: writes.update(c, "gx", "Claude", candidates, fields={"status": "blocked"}))
        flags = ("--parent", root, "--label", "team", "--label-any", "ui,ux", "--exclude-label", "skip")
        self.assertEqual(self.bd("blocked", *flags), (f"\n{SINGULAR}\n\n", "", 0))
        self.assertEqual(self.bd("blocked", *flags, "--json"), ("[]\n", "", 0))

    def test_status_separates_issue_statuses_from_dependency_blocking(self):
        first, second, deferred, closed = (self.create() for _ in range(4))
        self.create(deps=[first])
        self.db.write(lambda c: (
            writes.update(c, "gx", "Claude", [first, second], fields={"status": "blocked"}),
            writes.defer(c, "gx", "Claude", [deferred]),
            writes.close(c, "gx", "Claude", [closed]),
        ))
        self.assertEqual(self.bd("status"), (
            "\n📊 Issue Database Status\n\nSummary:\n"
            "  Total Issues:           5\n"
            "  Open:                   1\n"
            "  In Progress:            0\n"
            "  Blocked (status):       2\n"
            "  Deferred:               1\n"
            "  Closed:                 1\n\n"
            "  Ready to Work:          0\n"
            "  Blocked by a dep:       1\n\n"
            "For more details, use 'bd list' to see individual issues.\n\n", "", 0))
        out, err, code = self.bd("status", "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(json.loads(out), {"schema_version": 1, "summary": {
            "average_lead_time_hours": 0, "blocked_issues": 1, "closed_issues": 1, "deferred_issues": 1,
            "epics_eligible_for_closure": 0, "in_progress_issues": 0, "open_issues": 1, "pinned_issues": 0,
            "ready_issues": 0, "status_blocked_issues": 2, "total_issues": 5,
        }})
        self.assertEqual(self.bd("ready", "--json"), ("[]\n", "", 0))

    def test_json_filters_and_ready_are_disjoint(self):
        dep = self.create(labels=["human"])
        parent = self.create(deps=[dep])
        child = self.create(parent=parent, labels=["team", "ui"])
        out, err, code = self.bd("blocked", "--parent", parent, "-l", "team,ui", "--label", "team", "--json")
        self.assertEqual((err, code), ("", 0))
        items = json.loads(out)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["id"], items[0]["blocked_by"], items[0]["blocked_by_count"]), (child, [parent], 1))
        self.assertNotIn("schema_version", items[0])
        self.assertIn("dependency_count", items[0])
        ready = json.loads(self.bd("ready", "--json")[0])
        self.assertFalse({i["id"] for i in items} & {i["id"] for i in ready})
        self.assertEqual(json.loads(self.bd("blocked", "--label-any", "ui,other", "--exclude-label", "team", "--json")[0]), [])

    def test_closed_dependency_disappears_from_blocked_and_becomes_ready(self):
        dep = self.create()
        waiting = self.create(deps=[dep])
        self.assertIn(waiting, {i["id"] for i in json.loads(self.bd("blocked", "--json")[0])})
        self.assertEqual(self.bd("close", dep)[2], 0)
        self.assertEqual(json.loads(self.bd("blocked", "--json")[0]), [])
        self.assertIn(waiting, {i["id"] for i in json.loads(self.bd("ready", "--json")[0])})
