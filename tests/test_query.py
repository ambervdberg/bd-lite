import unittest

from helpers import DbCase

from bd_lite.server import query, reads, writes
from bd_lite.server.errors import BdError


class ParseTest(unittest.TestCase):
    def test_values_are_bound_and_never_reach_the_sql(self):
        where = query.parse("status=open AND title=\"x'); DROP TABLE issues; --\"")
        self.assertNotIn("DROP", where.sql)
        self.assertEqual(where.params, ("open", "x'); DROP TABLE issues; --"))
        self.assertTrue(where.names_status)

    def test_keywords_parens_and_not(self):
        where = query.parse("(priority<=P1 or label=urgent) and not type=epic")
        self.assertEqual(where.params, (1, "urgent", "epic"))
        self.assertIn(" OR ", where.sql)
        self.assertIn("NOT (", where.sql)
        self.assertFalse(where.names_status)

    def test_duration_means_that_long_ago(self):
        from unittest import mock
        with mock.patch("bd_lite.server.clock.now", return_value="2026-03-31T12:00:00Z"):
            self.assertEqual(query.parse("updated<30d").params, ("2026-03-01T12:00:00Z",))
        self.assertEqual(query.parse("created>=2026-01-31").params, ("2026-01-31T00:00:00Z",))

    def test_a_keyword_after_an_operator_is_a_value(self):
        self.assertEqual(query.parse("label=not OR label=And").params, ("not", "And"))

    def test_a_huge_duration_is_an_invalid_query(self):
        with self.assertRaisesRegex(BdError, "^invalid query: duration 800000d is too long$"):
            query.parse("updated<800000d")

    def test_bad_expressions_say_invalid_query(self):
        for expr in ("", "colour=red", "label>x", "title<x", "(status=open", "status=open)", "priority=high",
                     "status", "status=", "created>yesterday", "status=open AND"):
            with self.subTest(expr), self.assertRaisesRegex(BdError, "^invalid query: "):
                query.parse(expr)


class QueryReadsTest(DbCase):
    def setUp(self):
        super().setUp()
        self.bug = self.create(title="Login bug", issue_type="bug", priority=1, labels=["area:ui"])
        self.task = self.create(title="Write docs", priority=3)
        self.done = self.create(title="Old bug", issue_type="bug", priority=1)
        self.signal = self.create(title="A signal bug", issue_type="signal", ephemeral=True)
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [self.done], force=True))

    def read(self, fn):
        with self.db.read() as conn:
            return [item["id"] for item in fn(conn)]

    def backdate(self, issue_id, when):
        self.db.write(lambda c: c.execute("UPDATE issues SET updated_at=? WHERE id=?", (when, issue_id)))

    def test_query_hides_closed_and_ephemeral_unless_asked(self):
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "title=bug")), [self.bug])
        self.assertEqual(sorted(self.read(lambda c: reads.query_issues(c, "gx", "title=bug", include_closed=True))),
                         sorted([self.bug, self.done]))
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "status=closed")), [self.done])

    def test_query_label_priority_and_limit(self):
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "label=area:ui")), [self.bug])
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "label!=area:ui")), [self.task])
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "priority>P1")), [self.task])
        self.assertEqual(len(self.read(lambda c: reads.query_issues(c, "gx", "priority>=0", limit=1))), 1)

    def test_a_bare_date_is_the_whole_day(self):
        self.db.write(lambda c: c.execute("UPDATE issues SET created_at=? WHERE id=?", ("2026-01-31T10:00:00Z", self.bug)))
        self.db.write(lambda c: c.execute("UPDATE issues SET created_at=? WHERE id=?", ("2026-02-01T00:00:00Z", self.task)))
        for expr, expected in (("created=2026-01-31", [self.bug]), ("created<=2026-01-31", [self.bug]),
                               ("created<2026-01-31", []), ("created>2026-01-31", [self.task]),
                               ("created>=2026-01-31", [self.bug, self.task]), ("created!=2026-01-31", [self.task])):
            with self.subTest(expr):
                self.assertEqual(sorted(self.read(lambda c: reads.query_issues(c, "gx", expr))), sorted(expected))

    def test_label_not_matches_the_label_not(self):
        tagged = self.create(title="Tagged", labels=["not"])
        self.assertEqual(self.read(lambda c: reads.query_issues(c, "gx", "label=not")), [tagged])

    def test_stale_with_a_huge_day_count_is_a_clear_error(self):
        with self.db.read() as conn, self.assertRaisesRegex(BdError, "^invalid number for --days: 800000 is too large$"):
            reads.stale(conn, "gx", days=800000)

    def test_stale_lists_untouched_open_beads_oldest_first(self):
        self.backdate(self.task, "2020-01-01T00:00:00Z")
        self.backdate(self.bug, "2021-01-01T00:00:00Z")
        self.backdate(self.done, "2019-01-01T00:00:00Z")
        self.assertEqual(self.read(lambda c: reads.stale(c, "gx")), [self.task, self.bug])
        self.assertEqual(self.read(lambda c: reads.stale(c, "gx", statuses=("closed",))), [self.done])
        self.assertEqual(self.read(lambda c: reads.stale(c, "gx", days=100000)), [])
