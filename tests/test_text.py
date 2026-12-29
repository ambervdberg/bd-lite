import unittest
from pathlib import Path

from bd_lite.client import text


def item(id_, title, status="open", priority=1, issue_type="task", created="2026-01-01T00:00:00Z", **extra):
    return {"id": id_, "title": title, "status": status, "priority": priority, "issue_type": issue_type,
            "created_at": created, **extra}


class TextTest(unittest.TestCase):
    def test_usage_names_the_switch_command(self):
        self.assertIn("Anything else: switch the repo to beads with bd-lite switch beads --repo .", text.USAGE)

    def test_update_parent_is_documented(self):
        prime = (Path(text.__file__).parent / "prime.md").read_text(encoding="utf-8")
        for content in (text.USAGE, prime):
            self.assertIn("bd update <id> --parent <id>", content)

    def test_list_text_matches_golden_layout(self):
        items = [item("gx-b", "First task", "in_progress", 1, "feature", "2026-01-02T00:00:00Z"),
                 item("gx-a", "Human question", created="2026-01-01T00:00:00Z"),
                 item("gx-c", "Second task", priority=3, issue_type="bug"),
                 item("gx-c.1", "Child", "deferred", 2, parent="gx-c")]
        expected = ("○ gx-a P1 Human question\n◐ gx-b P1 First task\n○ gx-c P3 [bug] Second task\n└── ❄ gx-c.1 P2 Child\n\n"
                    + "-" * 80 + "\nTotal: 4 issues (2 open, 1 in progress)\n\n"
                    "Status: ○ open  ◐ in_progress  ● blocked  ✓ closed  ❄ deferred\n"
                    "Priority: P0–P4 (label only; not a status icon)\n")
        self.assertEqual(text.list_text(items), expected)

    def test_empty_texts(self):
        self.assertEqual(text.list_text([]), "No issues found.\n")
        self.assertEqual(text.ready_text([], True),
                         "\n✨ No ready work found (the rest is blocked, waiting, deferred or in progress)\n\n")
        self.assertEqual(text.ready_text([], False), "\n✨ No open work\n\n")
        self.assertEqual(text.human_text(None), "No human-needed beads found.\n")
        self.assertEqual(text.memories_text([], ""), "No memories stored. Use 'bd remember \"insight\"' to add one.\n")

    def test_ready_text_footer(self):
        self.assertTrue(text.ready_text([item("gx-a", "Human question")], True).startswith(
            "○ gx-a P1 Human question\n\n" + "-" * 80 + "\nReady: 1 issues with no active blockers\n\nStatus:"))

    def test_memories_text(self):
        self.assertEqual(text.memories_text([{"key": "a-fact-to-keep", "value": "a fact to keep"}], ""),
                         "Memories (1):\n\n  a-fact-to-keep\n    a fact to keep\n\n")

    def test_stats_text_with_an_older_server(self):
        summary = {"total_issues": 5, "open_issues": 2, "in_progress_issues": 0, "blocked_issues": 1,
                   "deferred_issues": 0, "closed_issues": 3, "ready_issues": 1}
        self.assertIn("  Blocked (status):       ?\n", text.stats_text({"summary": summary}))

    def test_search_text_line(self):
        found = [item("gx-4id", "Second task", priority=3, issue_type="bug", assignee="Lock", labels=["area:ui", "x1"])]
        self.assertEqual(text.search_text("task", found),
                         "Found 1 issues matching 'task':\ngx-4id [P3] [bug] open @Lock [area:ui x1] - Second task\n")

    def test_show_text_first_two_lines(self):
        shown = item("gx-b8i", "First task", "in_progress", 1, "feature", created_by="Claude", assignee="Claude")
        first, second = text.show_text(shown, []).splitlines()[:2]
        self.assertEqual(first, "◐ gx-b8i · First task   [P1 · IN_PROGRESS]")
        self.assertEqual(second, "Created by: Claude · Assignee: Claude · Type: feature")

    def test_show_text_matches_golden_after_lease_line(self):
        shown = item("gx-92i", "First task", "in_progress", 1, "feature", created_by="Claude", assignee="Claude",
                     created_at="2026-10-15T06:50:00Z", started_at="2026-10-15T06:50:00Z", updated_at="2026-10-15T06:50:00Z",
                     description="Line one of the description.\n\n- a list item\n", acceptance_criteria="- it works\n",
                     dependents=[item("gx-7yx", "Second task", priority=3, issue_type="bug", dependency_type="blocks")])
        comments = [{"created_at": "2026-10-15T06:50:00Z", "author": "Claude", "text": "short comment"},
                    {"created_at": "2026-10-15T06:50:00Z", "author": "Claude", "text": "Comment from file\nsecond line\n"}]
        recorded = (Path(__file__).parent / "golden" / "show_text.out").read_bytes().decode("utf-8")
        recorded = "".join(line for line in recorded.splitlines(keepends=True) if not line.startswith("Lease:"))
        self.assertEqual(text.show_text(shown, comments), recorded)

    def _shown_description(self, description):
        shown = item("px-1", "T", created_by="Claude", created_at="2026-10-15T00:00:00Z", updated_at="2026-10-15T00:00:00Z",
                     description=description)
        return text.show_text(shown, []).split("DESCRIPTION\n\n", 1)[1]

    def test_show_text_without_comments_ends_with_three_blank_lines(self):
        self.assertEqual(self._shown_description("x"), "  x".ljust(78) + "\n\n\n\n")

    def test_show_text_description_with_fence_and_star_bullet(self):
        # As printed by bd 1.3.1: fence lines vanish, the text inside keeps its dashes, a star bullet becomes a dot.
        body = "Para\n\n- a\n\n```\n- x\n- y\n```\n\n* note\n"
        want = ["  Para", "", "  • a", "", "    - x", "    - y", "", "  • note"]
        self.assertEqual(self._shown_description(body), "\n".join(line.ljust(78) for line in want) + "\n\n\n\n")

    def test_show_text_description_with_crlf(self):
        want = ["  line1", "", "  • a", "  • b"]
        self.assertEqual(self._shown_description("line1\r\n\r\n- a\r\n- b\r\n"), "\n".join(line.ljust(78) for line in want) + "\n\n\n\n")

    def test_comments_text_matches_golden(self):
        comments = [{"created_at": "2026-10-15T06:50:00Z", "author": "Claude", "text": "short comment"},
                    {"created_at": "2026-10-15T06:50:00Z", "author": "Claude", "text": "Comment from file\nsecond line\n"}]
        recorded = (Path(__file__).parent / "golden" / "comments_text.out").read_bytes().decode("utf-8")
        self.assertEqual(text.comments_text("gx-92i", comments), recorded)

    def test_dep_list_text(self):
        found = [item("gx-a", "B", priority=2, dependency_type="blocks")]
        self.assertEqual(text.dep_list_text(["gx-b"], found, "down"), "  gx-a: B [P2] (open) via blocks\n\n")
        self.assertEqual(text.dep_list_text(["gx-b"], [], "up"), "\nNo issues depend on gx-b\n")
        edges = [{"issue_id": "gx-b", "depends_on_id": "gx-a", "type": "blocks"}]
        self.assertEqual(text.dep_list_text(["gx-c", "gx-b"], edges, "down"),
                         "\ngx-c has no dependencies\n\n📋 Dependencies of gx-b:\n\n  gx-a via blocks\n\n")

    def test_created_text(self):
        self.assertEqual(text.created_text(item("gx-s8l", "Plain create", priority=4)),
                         "✓ Created issue: gx-s8l — Plain create\n  Priority: P4\n  Status: open\n")
