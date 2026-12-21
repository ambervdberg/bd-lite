import json
from unittest import mock

from helpers import ClientCase, DbCase

from bd_lite.client import commands, text
from bd_lite.client.argv import parse
from bd_lite.server import issue_json, reads, writes
from bd_lite.server.errors import BdError


class DepTreeTest(DbCase):
    def test_client_depth_one_and_json_are_rendered_from_flat_list(self):
        leaf = self.create()
        root = self.create(deps=[leaf])
        api = mock.Mock()
        ctx = commands.Context(api, "repo", self.tmp, self.tmp)
        with self.db.read() as conn:
            api.get.return_value = reads.dep_tree(conn, "gx", root)
        result = commands.cmd_dep_tree(parse(["dep", "tree", root, "-d", "1"]), ctx)
        self.assertEqual(result.stdout, f"\n🌲 Dependency tree for {root}:\n\n{root}: A task [P2] (open) [READY]\n\n")
        api.get.assert_called_once_with("/api/r/repo/dep-tree", {"id": root, "direction": "down", "max_depth": "2"})
        api.reset_mock()
        result = commands.cmd_dep_tree(parse(["dep", "tree", root, "--reverse", "--show-all-paths", "--json"]), ctx)
        self.assertEqual(json.loads(result.stdout), api.get.return_value)
        self.assertTrue(result.stdout.startswith("[\n  {\n"))
        api.get.assert_called_once_with("/api/r/repo/dep-tree", {"id": root, "direction": "up", "max_depth": "50"})

    def test_chain_text_json_shape_and_depth_limit(self):
        leaf = self.create(title="Leaf")
        middle = self.create(title="Middle", deps=[leaf])
        root = self.create(title="Root", deps=[middle])
        with self.db.read() as conn:
            items = reads.dep_tree(conn, "gx", root)
            for index, item in enumerate(items):
                row = issue_json.list_item(conn, issue_json.load(conn, item["id"]))
                extra = {"depth": index, "parent_id": "" if index == 0 else items[index - 1]["id"], "truncated": False}
                if index:
                    extra["edge_from_parent"] = "blocks"
                self.assertEqual(item, {**row, **extra})
            self.assertEqual([i["id"] for i in reads.dep_tree(conn, "gx", root, max_depth=1)], [root])
        self.assertEqual(text.dep_tree_text(items, "down"),
                         f"\n🌲 Dependency tree for {root}:\n\n{root}: Root [P2] (open) [BLOCKED]\n"
                         f"└── {middle}: Middle [P2] (open) [blocks]\n"
                         f"    └── {leaf}: Leaf [P2] (open) [blocks]\n\n")

    def test_diamond_visits_shared_node_once_in_preorder(self):
        leaf = self.create()
        left = self.create(deps=[leaf])
        right = self.create(deps=[leaf])
        root = self.create(deps=[left, right])
        self.db.write(lambda c: c.execute("UPDATE deps SET created_at = '2000-01-01' WHERE issue_id = ? AND depends_on_id = ?",
                                         (root, left)))
        with self.db.read() as conn:
            items = reads.dep_tree(conn, "gx", root)
        self.assertEqual([i["id"] for i in items], [root, left, leaf, right])
        self.assertIn(f"├── {left}", text.dep_tree_text(items, "down"))
        self.assertIn(f"│   └── {leaf}", text.dep_tree_text(items, "down"))
        self.assertEqual(items[2]["parent_id"], left)

    def test_cycle_ends_and_relates_to_is_not_followed(self):
        first = self.create()
        second = self.create(deps=[first])
        other = self.create()
        self.db.write(lambda c: (writes.dep(c, "gx", "Claude", op="add", issue_id=first, depends_on=second,
                                           dep_type="discovered-from"),
                                 writes.dep(c, "gx", "Claude", op="add", issue_id=first, depends_on=other,
                                            dep_type="relates-to")))
        with self.db.read() as conn:
            self.assertEqual([i["id"] for i in reads.dep_tree(conn, "gx", first)], [first, second])

    def test_up_both_and_ready_marker(self):
        target = self.create(title="Target")
        root = self.create(title="Root", deps=[f"discovered-from:{target}"])
        dependent = self.create(deps=[root])
        with self.db.read() as conn:
            up = reads.dep_tree(conn, "gx", root, direction="up")
            both = reads.dep_tree(conn, "gx", root, direction="both")
            down = reads.dep_tree(conn, "gx", root)
        self.assertEqual([i["id"] for i in up], [root, dependent])
        self.assertEqual(set(i["id"] for i in both), {target, root, dependent})
        self.assertIn("🌲 Dependent tree", text.dep_tree_text(up, "up"))
        self.assertIn("🌲 Full dependency graph", text.dep_tree_text(both, "both"))
        self.assertIn(f"{root}: Root [P2] (open) [READY]", text.dep_tree_text(down, "down"))

    def test_root_marker_counts_open_and_in_progress_blocks_only(self):
        leaf = self.create()
        root = self.create(deps=[leaf])
        for status, marker in (("in_progress", "BLOCKED"), ("closed", "READY")):
            self.db.write(lambda c: writes.update(c, "gx", "Claude", [leaf], fields={"status": status}))
            with self.db.read() as conn:
                result = text.dep_tree_text(reads.dep_tree(conn, "gx", root), "down")
            self.assertIn(f"{root}: A task [P2] (open) [{marker}]", result)

    def test_isolated_root_and_bad_parameters(self):
        root = self.create()
        with self.db.read() as conn:
            for direction, words in (("down", "dependencies"), ("up", "dependents"), ("both", "dependencies or dependents")):
                items = reads.dep_tree(conn, "gx", root, direction=direction)
                self.assertEqual(text.dep_tree_text(items, direction), f"\n{root} has no {words}\n")
            for kwargs, message in (({"max_depth": 0}, "--max-depth must be >= 1"),
                                    ({"direction": "sideways"}, "--direction must be 'down', 'up', or 'both'")):
                with self.assertRaises(BdError) as caught:
                    reads.dep_tree(conn, "gx", root, **kwargs)
                self.assertEqual(caught.exception.message, message)
            errors = []
            for get in (lambda: reads.show(conn, "gx", ["gx-missing"]), lambda: reads.dep_tree(conn, "gx", "gx-missing")):
                with self.assertRaises(BdError) as caught:
                    get()
                errors.append(vars(caught.exception))
            self.assertEqual(*errors)


class DepTreeCommandTest(ClientCase):
    def test_chain_text_and_json(self):
        leaf = self.create(title="Leaf")
        root = self.create(title="Root", deps=[leaf])
        self.assertEqual(self.bd("dep", "tree", root),
                         (f"\n🌲 Dependency tree for {root}:\n\n{root}: Root [P2] (open) [BLOCKED]\n"
                          f"└── {leaf}: Leaf [P2] (open) [blocks]\n\n", "", 0))
        out, err, code = self.bd("dep", "tree", root, "--json", "--show-all-paths")
        self.assertEqual((err, code), ("", 0))
        items = json.loads(out)
        self.assertEqual([(i["id"], i["depth"], i["parent_id"], i["truncated"]) for i in items],
                         [(root, 0, "", False), (leaf, 1, root, False)])
        self.assertNotIn("schema_version", items[0])
        self.assertNotIn("edge_from_parent", items[0])
        self.assertEqual(items[1]["edge_from_parent"], "blocks")

    def test_reverse_direction_and_max_depth_one(self):
        leaf = self.create()
        root = self.create(deps=[leaf])
        self.assertEqual(self.bd("dep", "tree", leaf, "--reverse"), self.bd("dep", "tree", leaf, "--direction", "up"))
        items = json.loads(self.bd("dep", "tree", root, "-d", "1", "--json")[0])
        self.assertEqual([i["id"] for i in items], [root])
        out, err, code = self.bd("dep", "tree", root, "--max-depth", "1")
        self.assertEqual((err, code), ("", 0))
        self.assertIn(f"{root}: A task [P2] (open)", out)
        self.assertNotIn(leaf, out)

    def test_unknown_id_matches_show(self):
        for flags in ((), ("--json",)):
            self.assertEqual(self.bd("dep", "tree", "gx-missing", *flags), self.bd("show", "gx-missing", *flags))

    def test_bad_args(self):
        for flags, error in ((("--max-depth", "0"), "--max-depth must be >= 1"),
                              (("--direction", "sideways"), "--direction must be 'down', 'up', or 'both'")):
            self.assertEqual(self.bd("dep", "tree", "gx-any", *flags), ("", f"Error: {error}\n", 1))
        for args in ((), ("a", "b")):
            self.assertEqual(self.bd("dep", "tree", *args), ("", "Error: usage: bd dep tree <id> [options]\n", 1))
