import json
from pathlib import Path

from helpers import DbCase

from bd_lite.server import events, jsonl, reads, writes
from bd_lite.server.errors import BdError

GOLDEN = Path(__file__).parent / "golden"


def _lines(name):
    return [line for line in (GOLDEN / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def _by_id(lines):
    records = [json.loads(line) for line in lines]
    return {r.get("id") or f"memory:{r['key']}": r for r in records}


def _issue_ids(lines):
    return [r["id"] for r in map(json.loads, lines) if r["_type"] == "issue"]


def _event(seq, ts, issue_id="gx-a"):
    return json.dumps({"seq": seq, "ts": ts, "op": "create", "issue_id": issue_id, "issue": {"id": issue_id, "title": "T"}})


class JsonlTest(DbCase):
    def test_golden_export_round_trips(self):
        original = _lines("export_all.out")
        self.db.write(lambda c: jsonl.import_lines(c, "gx", original))
        with self.db.read() as conn:
            again = jsonl.export_lines(conn, "gx", include_all=True)
        self.assertEqual(_by_id(again), _by_id(original))

    def test_plain_export_leaves_out_wisps_and_memories(self):
        self.db.write(lambda c: jsonl.import_lines(c, "gx", _lines("export_all.out")))
        with self.db.read() as conn:
            plain = [json.loads(line) for line in jsonl.export_lines(conn, "gx", include_all=False)]
        self.assertTrue(all(r["_type"] == "issue" and not r.get("ephemeral") for r in plain))

    def test_round_trip_drops_attachment_count_from_list_item(self):
        issue_id = self.create()
        with self.db.read() as conn:
            original = jsonl.export_lines(conn, "gx", include_all=True)
        listed = json.loads(original[0])
        listed.pop("_type")
        listed["attachment_count"] = 3
        self.db.write(lambda c: jsonl.import_lines(c, "gx", [json.dumps(listed)]))
        with self.db.read() as conn:
            extra = conn.execute("SELECT extra FROM issues WHERE id = ?", (issue_id,)).fetchone()[0]
            self.assertEqual(json.loads(extra), {})
            self.assertEqual(jsonl.export_lines(conn, "gx", include_all=True), original)

    def test_unknown_fields_survive_in_extra(self):
        line = json.dumps({"_type": "issue", "id": "gx-abc", "title": "T", "status": "open", "priority": 2,
                           "issue_type": "task", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
                           "pinned": True, "estimated_minutes": 30})
        self.db.write(lambda c: jsonl.import_lines(c, "gx", [line]))
        with self.db.read() as conn:
            record = json.loads(jsonl.export_lines(conn, "gx", include_all=True)[0])
        self.assertEqual((record["pinned"], record["estimated_minutes"]), (True, 30))

    def test_export_order_matches_bd(self):
        original = _lines("export_all.out")
        self.db.write(lambda c: jsonl.import_lines(c, "gx", original))
        with self.db.read() as conn:
            again = jsonl.export_lines(conn, "gx", include_all=True)
        self.assertEqual(_issue_ids(again), _issue_ids(original))

    def test_import_twice_is_an_upsert(self):
        lines = _lines("export_all.out")
        self.db.write(lambda c: jsonl.import_lines(c, "gx", lines))
        self.db.write(lambda c: jsonl.import_lines(c, "gx", lines))
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0],
                             sum(1 for line in lines if json.loads(line)["_type"] == "issue"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0],
                             sum(len(json.loads(line).get("comments", [])) for line in lines))

    def test_same_comment_id_in_two_issues_keeps_both(self):
        def record(issue_id):
            return json.dumps({"_type": "issue", "id": issue_id, "title": issue_id,
                               "comments": [{"id": "c1", "author": "a", "text": f"on {issue_id}", "created_at": "2026-01-01T00:00:00Z"}]})
        lines = [record("gx-a"), record("gx-b")]
        self.db.write(lambda c: jsonl.import_lines(c, "gx", lines))
        self.db.write(lambda c: jsonl.import_lines(c, "gx", lines))
        with self.db.read() as conn:
            rows = conn.execute("SELECT issue_id, text FROM comments ORDER BY issue_id").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("gx-a", "on gx-a"), ("gx-b", "on gx-b")])

    def test_replace_repo_swaps_beads_and_adds_events_once(self):
        stale = self.create(title="Made here before the switch")
        issue_lines, event_lines = _lines("export_all.out"), _lines("events_export.out")
        first = self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", issue_lines, event_lines))
        self.assertEqual(first["events"], len(event_lines))
        again = self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", issue_lines, event_lines))
        self.assertEqual(again["events"], 0)
        with self.db.read() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM issues WHERE id = ?", (stale,)).fetchone())
            journal = events.export(conn, "gx")
            self.assertEqual(journal[0]["op"], "create")
            self.assertEqual(len(journal), 1 + len(event_lines))
            self.assertEqual(writes.get_setting(conn, "beads_seq:gx"), str(json.loads(event_lines[-1])["seq"]))
            self.assertEqual(reads.prefix_of(conn, "repo"), "gx")

    def test_replace_repo_keeps_other_repos(self):
        self.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        keep = self.db.write(lambda c: writes.create(c, "ot", "Claude", "", {"title": "Other repo bead"}))["id"]
        self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", _lines("export_all.out"), []))
        with self.db.read() as conn:
            self.assertIsNotNone(conn.execute("SELECT 1 FROM issues WHERE id = ?", (keep,)).fetchone())

    def test_a_restarted_beads_journal_is_taken_again(self):
        old = [_event(1, "2026-01-01T00:00:00Z"), _event(2, "2026-01-01T00:00:01Z")]
        self.assertEqual(self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", [], old))["events"], 2)
        self.assertEqual(self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", [], old))["events"], 0)
        # A re-clone or a migration starts bd's seq at 1 again, with another first event.
        restarted = [_event(1, "2030-01-01T00:00:00Z", "gx-b")]
        self.assertEqual(self.db.write(lambda c: jsonl.replace_repo(c, "repo", "gx", [], restarted))["events"], 1)

    def test_import_refuses_an_id_of_another_repo(self):
        self.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        theirs = self.db.write(lambda c: writes.create(c, "ot", "Claude", "", {"title": "Other repo bead"}))["id"]
        line = json.dumps({"_type": "issue", "id": theirs, "title": "Taken over"})
        with self.assertRaisesRegex(BdError, f"^{theirs} belongs to another repo$"):
            self.db.write(lambda c: jsonl.import_lines(c, "gx", [line]))

    def test_import_with_events_writes_one_create_per_bead(self):
        lines = _lines("export_all.out")
        self.db.write(lambda c: jsonl.import_lines(c, "gx", lines, record_events=True))
        with self.db.read() as conn:
            journal = events.export(conn, "gx")
        issues = [json.loads(line)["id"] for line in lines if json.loads(line)["_type"] == "issue"]
        self.assertEqual([(e["op"], e["issue_id"]) for e in journal], [("create", i) for i in issues])
