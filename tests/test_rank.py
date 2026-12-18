import json
import sqlite3

from helpers import DbCase, ServerCase, TempHomeCase

from bd_lite.server import jsonl, paths, reads, schema, writes
from bd_lite.server.db import Db

_V1_ISSUES = """CREATE TABLE issues(
  id TEXT PRIMARY KEY, prefix TEXT NOT NULL,
  title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', acceptance_criteria TEXT NOT NULL DEFAULT '',
  design TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open', priority INTEGER NOT NULL DEFAULT 2, issue_type TEXT NOT NULL DEFAULT 'task',
  assignee TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '', external_ref TEXT NOT NULL DEFAULT '',
  ephemeral INTEGER NOT NULL DEFAULT 0, defer_until TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
  started_at TEXT NOT NULL DEFAULT '', closed_at TEXT NOT NULL DEFAULT '', close_reason TEXT NOT NULL DEFAULT '',
  extra TEXT NOT NULL DEFAULT '{}');"""


class RankMigrationTest(TempHomeCase):
    def test_schema_1_database_gains_rank_and_keeps_rows(self):
        paths.db_path().parent.mkdir(parents=True, exist_ok=True)
        old = sqlite3.connect(paths.db_path())
        old.executescript(_V1_ISSUES)
        old.execute("INSERT INTO issues(id, prefix, title, priority, created_at, updated_at) "
                    "VALUES ('gx-old', 'gx', 'Old bead', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
        old.execute("PRAGMA user_version = 1")
        old.commit()
        old.close()

        db = Db(paths.db_path())
        self.addCleanup(db.close)

        with db.read() as conn:
            row = conn.execute("SELECT title, priority, rank FROM issues WHERE id = 'gx-old'").fetchone()
            self.assertEqual((row["title"], row["priority"], row["rank"]), ("Old bead", 1, None))
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], schema.SCHEMA_VERSION)


class RankOrderTest(DbCase):
    def setUp(self):
        super().setUp()
        self.a = self.create(title="A", priority=2)
        self.b = self.create(title="B", priority=2)
        self.c = self.create(title="C", priority=2)
        self.urgent = self.create(title="Urgent", priority=0)

    def reorder(self, ids, moved, priority=None):
        return self.db.write(lambda c: writes.reorder(c, "gx", "Claude", ids, moved, priority))

    def test_list_and_ready_follow_rank_inside_a_priority_and_priority_first(self):
        self.reorder([self.b, self.a], self.b)
        with self.db.read() as conn:
            listed = [i["id"] for i in reads.list_issues(conn, "gx", reads.ListFilter())]
            ready = [i["id"] for i in reads.ready(conn, "gx")]

        self.assertEqual(listed, [self.urgent, self.b, self.a, self.c])
        self.assertEqual(ready, [self.urgent, self.b, self.a, self.c])

    def test_unranked_beads_keep_the_old_order_after_ranked_ones(self):
        self.reorder([self.c], self.c)
        with self.db.read() as conn:
            listed = [i["id"] for i in reads.list_issues(conn, "gx", reads.ListFilter())]
            ready = [i["id"] for i in reads.ready(conn, "gx")]

        self.assertEqual(listed, [self.urgent, self.c, self.b, self.a])
        self.assertEqual(ready, [self.urgent, self.c, self.a, self.b])

    def test_rank_shows_in_json_only_when_set(self):
        self.reorder([self.b, self.a], self.b)
        with self.db.read() as conn:
            items = {i["id"]: i for i in reads.list_issues(conn, "gx", reads.ListFilter())}

        self.assertEqual((items[self.b]["rank"], items[self.a]["rank"]), (1, 2))
        self.assertNotIn("rank", items[self.c])

    def test_jsonl_round_trip_keeps_rank(self):
        self.reorder([self.b, self.a], self.b)
        with self.db.read() as conn:
            lines = jsonl.export_lines(conn, "gx", include_all=True)
        exported = {r["id"]: r.get("rank") for r in map(json.loads, lines) if r["_type"] == "issue"}
        self.assertEqual((exported[self.b], exported[self.c]), (1, None))

        self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", lines, []))
        with self.db.read() as conn:
            ranks = {r["id"]: r["rank"] for r in conn.execute("SELECT id, rank FROM issues")}

        self.assertEqual((ranks[self.b], ranks[self.a], ranks[self.c]), (1, 2, None))

    def test_reorder_sets_priority_on_the_moved_bead_and_records_an_event(self):
        self.reorder([self.a, self.urgent, self.b], self.a, priority=0)
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT priority FROM issues WHERE id = ?", (self.a,)).fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT priority FROM issues WHERE id = ?", (self.b,)).fetchone()[0], 2)
            ops = [r["op"] for r in conn.execute("SELECT op FROM events WHERE issue_id = ? ORDER BY seq", (self.a,))]

        self.assertEqual(ops, ["create", "update"])

    def test_changes_feed_carries_every_shifted_rank(self):
        self.reorder([self.urgent, self.a, self.b, self.c], self.a)
        with self.db.read() as conn:
            since = reads.changes(conn, 0)["seq"]

        self.reorder([self.urgent, self.c, self.a, self.b], self.c)
        with self.db.read() as conn:
            changed = reads.changes(conn, since, "repo")
            fresh = reads.list_issues(conn, "gx", reads.ListFilter())

        self.assertEqual({i["id"]: i["rank"] for i in changed["issues"]}, {self.c: 2, self.a: 3, self.b: 4})
        self.assertEqual([i["id"] for i in fresh], [self.urgent, self.c, self.a, self.b])


class ReorderApiTest(ServerCase):
    def make(self, title):
        status, body = self.call("POST", "/api/r/repo/create", {"actor": "Claude", "issues": [{"title": title}]})
        self.assertEqual(status, 200, body)
        return body[0]["id"]

    def post(self, body):
        return self.call("POST", "/api/r/repo/reorder", {"actor": "Claude", **body})

    def test_reorder_answers_with_count_and_moved_id(self):
        a, b = self.make("A"), self.make("B")
        self.assertEqual(self.post({"ids": [b, a], "moved": b}), (200, {"reordered": 2, "moved": b}))
        self.assertEqual(self.post({"ids": [b, a], "moved": a, "priority": 1})[0], 200)
        status, body = self.call("GET", "/api/r/repo/list")
        self.assertEqual([i["id"] for i in body], [a, b])
        self.assertEqual(body[0]["priority"], 1)

    def test_bad_input_is_400(self):
        a, b = self.make("A"), self.make("B")
        for bad in ({"ids": [], "moved": a}, {"ids": "x", "moved": a}, {"ids": [a, a], "moved": a},
                    {"ids": [a, 5], "moved": a}, {"ids": [a, b], "moved": "other"},
                    {"ids": [a, b], "moved": a, "priority": "1"}, {"ids": [a, b], "moved": a, "priority": 9},
                    {"ids": [a, b], "moved": a, "priority": True}):
            status, body = self.post(bad)
            self.assertEqual(status, 400, (bad, body))

    def test_unknown_id_is_404_and_changes_nothing(self):
        a = self.make("A")
        status, _ = self.post({"ids": [a, "gx-zzz"], "moved": a})
        self.assertEqual(status, 404)
        with self.db.read() as conn:
            self.assertIsNone(conn.execute("SELECT rank FROM issues WHERE id = ?", (a,)).fetchone()[0])

    def test_id_of_another_repo_is_400(self):
        a = self.make("A")
        self.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        foreign = self.db.write(lambda c: writes.create(c, "ot", "Claude", "", {"title": "Far"}))["id"]
        status, body = self.post({"ids": [a, foreign], "moved": a})
        self.assertEqual((status, body["error"]), (400, f"{foreign} belongs to another repo"))

    def test_read_only_is_409(self):
        a = self.make("A")
        self.db.write(lambda c: writes.set_writable(c, False))
        self.assertEqual(self.post({"ids": [a], "moved": a})[0], 409)

    def test_missing_header_is_403(self):
        a = self.make("A")
        status, _ = self.call("POST", "/api/r/repo/reorder", {"actor": "x", "ids": [a], "moved": a}, header=False)
        self.assertEqual(status, 403)
