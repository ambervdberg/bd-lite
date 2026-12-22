import json

from helpers import ClientCase

from bd_lite.server import writes


class StatusFlagTest(ClientCase):
    def setUp(self):
        super().setUp()
        self.open = self.create(title="Match open")
        self.closed = self.create(title="Match closed")
        self.busy = self.create(title="Match busy")
        self.db.write(lambda c: writes.close(c, "gx", "t", [self.closed]))
        self.assertEqual(self.bd("update", self.busy, "--status", "in_progress")[2], 0)
        self.every = {self.open, self.closed, self.busy}

    def run_json(self, *args):
        out, err, code = self.bd(*args, "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def ids(self, *args):
        return {item["id"] for item in self.run_json(*args)}

    def test_search_filters_by_status(self):
        for flags, expected in ((("--status", "open"), {self.open}),
                                (("-s", "closed"), {self.closed}),
                                (("--status=open,closed",), {self.open, self.closed}),
                                (("--status", "open", "--status", "closed"), {self.open, self.closed})):
            with self.subTest(flags=flags):
                self.assertEqual(self.ids("search", "Match", *flags), expected)

    def test_search_filters_before_the_limit(self):
        # Closed sorts after open issues of the same priority, so a filter after the limit would find nothing.
        first = self.run_json("search", "Match", "--limit", "1")[0]["id"]
        self.assertNotEqual(first, self.closed)
        self.assertEqual(self.ids("search", "Match", "--status", "closed", "--limit", "1"), {self.closed})

    def test_search_without_status_or_with_all_finds_every_status(self):
        plain = self.run_json("search", "Match")
        self.assertEqual({item["id"] for item in plain}, self.every)
        for value in ("all", "open,all"):
            with self.subTest(value=value):
                self.assertEqual(self.run_json("search", "Match", "--status", value), plain)

    def test_list_status_all_includes_closed(self):
        self.assertEqual(self.ids("list"), {self.open, self.busy})
        for value in ("all", "open,all"):
            with self.subTest(value=value):
                self.assertEqual(self.ids("list", "--status", value), self.every)

    def test_count_status_all_equals_count(self):
        for flags in ((), ("--status", "all"), ("-s", "closed,all")):
            with self.subTest(flags=flags):
                self.assertEqual(self.run_json("count", *flags), {"count": 3})
        self.assertEqual(self.run_json("count", "--status", "open"), {"count": 1})

    def test_help_names_all(self):
        for command in ("search", "list", "count"):
            with self.subTest(command=command):
                out, err, code = self.bd(command, "--help")
                self.assertEqual((err, code), ("", 0))
                self.assertIn("all means every status, closed included", " ".join(out.split()))
