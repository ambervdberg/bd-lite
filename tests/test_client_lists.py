import json
from unittest import mock

from helpers import ClientCase

from bd_lite.server import writes


class ClientListsTest(ClientCase):
    def test_list_notes_only_matching_hidden_closed_items_in_text(self):
        note = "Closed issues are not shown. Add --all to see them.\n"
        active = self.create(labels=["active"])
        closed = self.create(parent=active, labels=["done"])
        self.assertNotIn(note, self.bd("list")[0])
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [closed]))

        out, err, code = self.bd("list")
        self.assertEqual((err, code), ("", 0))
        self.assertTrue(out.endswith(note))
        self.assertNotIn(closed, out)
        self.assertEqual(self.bd("list", "--label", "done"), ("No issues found.\n" + note, "", 0))
        for args in (("list", "--all"), ("list", "--status", "open"), ("list", "--label", "missing"),
                     ("children", active), ("query", "priority=2")):
            with self.subTest(args=args):
                out, err, code = self.bd(*args)
                self.assertEqual((err, code), ("", 0))
                self.assertNotIn(note, out)
        out, err, code = self.bd("list", "--json")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual([item["id"] for item in json.loads(out)], [active])

    def test_attachment_list_files_and_json_oldest_first(self):
        issue = self.create()
        for name, date in (("new.md", "2030-02-01T00:00:00Z"), ("old.md", "2030-01-01T00:00:00Z")):
            (self.repo_dir / name).write_text("# Note", encoding="utf-8")
            with mock.patch("bd_lite.server.clock.now", return_value=date):
                self.assertEqual(self.bd("attach", issue, name, "--actor", "Tester")[2], 0)
        out, err, code = self.bd("attachment", "list", issue)
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(out.splitlines(), ["old.md  text/markdown  6 bytes", "new.md  text/markdown  6 bytes"])
        out, err, code = self.bd("attachment", "list", issue, "--json")
        self.assertEqual((err, code), ("", 0))
        files = json.loads(out)
        self.assertEqual([file["name"] for file in files], ["old.md", "new.md"])
        self.assertEqual(files[0]["created_at"], "2030-01-01T00:00:00Z")
        self.assertEqual((files[0]["content_type"], files[0]["size"]), ("text/markdown", 6))

    def test_attachment_list_empty(self):
        issue = self.create()
        self.assertEqual(self.bd("attachment", "list", issue), ("No attachments.\n", "", 0))
        self.assertEqual(self.bd("attachment", "list", issue, "--json"), ("[]\n", "", 0))

    def test_unknown_item_fails_like_show(self):
        for flags in ((), ("--json",)):
            expected = self.bd("show", "gx-missing", *flags)
            for group in ("attachment", "label"):
                self.assertEqual(self.bd(group, "list", "gx-missing", *flags), expected)

    def test_show_include_comments(self):
        first, second = self.create(), self.create()
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", first, "hi"))
        plain_text = self.bd("show", first, second)
        self.assertEqual(self.bd("show", first, second, "--include-comments"), plain_text)
        plain = json.loads(self.bd("show", first, second, "--json")[0])
        self.assertTrue(plain[0]["comments_omitted"])
        self.assertNotIn("comments", plain[0])
        out, err, code = self.bd("show", first, second, "--json", "--include-comments")
        self.assertEqual((err, code), ("", 0))
        for item in plain:
            item.pop("comments_omitted", None)
            item["comments"] = json.loads(self.bd("comments", item["id"], "--json")[0])
        self.assertEqual(json.loads(out), plain)
        self.assertEqual([len(item["comments"]) for item in plain], [1, 0])

    def test_label_list_sorted_and_empty(self):
        issue = self.create(labels=["zebra", "alpha"])
        self.assertEqual(self.bd("label", "list", issue), ("alpha\nzebra\n", "", 0))
        out, err, code = self.bd("label", "list", issue, "--json")
        self.assertEqual((json.loads(out), err, code), (["alpha", "zebra"], "", 0))
        empty = self.create()
        self.assertEqual(self.bd("label", "list", empty), ("", "", 0))
        self.assertEqual(self.bd("label", "list", empty, "--json"), ("[]\n", "", 0))

    def test_label_list_all_has_no_limit_and_counts_all_items(self):
        for status in ("open", "in_progress", "blocked", "deferred", "closed"):
            issue = self.create(labels=["common", "beta"])
            self.db.write(lambda c: writes.update(c, "gx", "Tester", [issue], fields={"status": status}))
        self.create(ephemeral=True, labels=["common", "alpha"])
        self.create(labels=["alpha"])
        for index in range(51):
            self.create(title=f"Extra {index}", labels=["many"])
        self.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        self.db.write(lambda c: writes.create(c, "ot", "Tester", "", {"title": "Other", "labels": ["outside"]}))
        expected = [{"label": "many", "count": 51}, {"label": "common", "count": 6},
                    {"label": "beta", "count": 5}, {"label": "alpha", "count": 2}]
        self.create(labels=["tie-z", "tie-a"])
        expected += [{"label": "tie-a", "count": 1}, {"label": "tie-z", "count": 1}]
        out, err, code = self.bd("label", "list-all", "--json")
        self.assertEqual((json.loads(out), err, code), (expected, "", 0))
        self.assertEqual(self.bd("label", "list-all"),
                         ("".join(f"{item['label']}  {item['count']}\n" for item in expected), "", 0))
