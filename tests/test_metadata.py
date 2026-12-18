import io
import json
import sqlite3
import sys
from unittest import mock

from helpers import ClientCase, DbCase, TempHomeCase

from bd_lite.admin import cli
from bd_lite.server import issue_json, jsonl, paths, rules, schema, writes
from bd_lite.server.db import Db
from bd_lite.server.errors import BdError

SHAPES = ["pick", "po", "run", "by-hand", "permission"]
HINT = "file it with the task command"


class MetadataWritesTest(DbCase):
    def show(self, issue_id) -> dict:
        with self.db.read() as conn:
            return issue_json.base_dict(conn, issue_json.load(conn, issue_id))

    def update(self, issue_id, **kw) -> dict:
        return self.db.write(lambda c: writes.update(c, "gx", "Claude", [issue_id], **kw))

    def set_rule(self, values=SHAPES, hint=HINT):
        self.db.write(lambda c: rules.set_rule(c, "gx", "human", "shape", values, hint))

    def test_create_set_change_and_unset(self):
        bead = self.create(metadata={"shape": "pick", "team": "x"})
        self.assertEqual(self.show(bead)["metadata"], {"shape": "pick", "team": "x"})
        self.update(bead, set_metadata={"shape": "po"}, unset_metadata=["team"])
        self.assertEqual(self.show(bead)["metadata"], {"shape": "po"})
        self.update(bead, unset_metadata=["shape"])
        self.assertNotIn("metadata", self.show(bead))

    def test_bad_metadata_is_refused(self):
        with self.assertRaises(BdError):
            self.create(metadata={"shape": 3})
        with self.assertRaises(BdError):
            self.create(metadata={" ": "x"})

    def test_rule_refuses_a_create_with_a_missing_or_wrong_value_and_names_the_hint(self):
        self.set_rule()
        for metadata in ({}, {"shape": "guess"}, {"shape": ""}):
            with self.assertRaises(BdError) as caught:
                self.create(labels=["human"], metadata=metadata)
            self.assertIn('needs metadata key "shape" with one of: pick, po, run', caught.exception.message)
            self.assertEqual(caught.exception.stderr[-1], f"Hint: {HINT}")
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0], 0)
        self.assertEqual(self.show(self.create(labels=["human"], metadata={"shape": "run"}))["metadata"], {"shape": "run"})
        self.create(labels=["other"])  # a label with no rule passes

    def test_rule_without_values_needs_any_value(self):
        self.set_rule(values=[], hint="")
        with self.assertRaises(BdError) as caught:
            self.create(labels=["human"])
        self.assertEqual(caught.exception.stderr, [f"Error: {caught.exception.message}"])
        self.assertIn("with a value", caught.exception.message)
        self.create(labels=["human"], metadata={"shape": "anything"})

    def test_old_beads_and_unrelated_writes_pass(self):
        old = self.create(labels=["human"])
        self.set_rule()
        result = self.update(old, fields={"status": "in_progress", "notes": "n"}, add_labels=["extra"],
                             set_metadata={"team": "x"})
        self.assertEqual(result["stderr"], [])
        self.db.write(lambda c: writes.label(c, "gx", "Claude", op="add", issue_ids=[old], label="more"))
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [old]))

    def test_update_that_adds_the_label_or_touches_the_key_is_checked(self):
        bead = self.create()
        self.set_rule()
        result = self.update(bead, add_labels=["human"])
        self.assertEqual(result["exit"], 1)
        self.assertEqual(result["stderr"][1], f"Hint: {HINT}")
        self.assertNotIn("labels", self.show(bead))
        self.assertEqual(self.update(bead, add_labels=["human"], set_metadata={"shape": "po"})["stderr"], [])
        self.assertEqual(self.update(bead, set_metadata={"shape": "bad"})["exit"], 1)
        self.assertEqual(self.update(bead, unset_metadata=["shape"])["exit"], 1)
        self.assertEqual(self.show(bead)["metadata"], {"shape": "po"})
        # Removing the label in the same write lets the key go.
        self.assertEqual(self.update(bead, remove_labels=["human"], unset_metadata=["shape"])["stderr"], [])

    def test_label_add_is_checked(self):
        bead = self.create()
        self.set_rule()
        with self.assertRaises(BdError) as caught:
            self.db.write(lambda c: writes.label(c, "gx", "Claude", op="add", issue_ids=[bead], label="human"))
        self.assertEqual(caught.exception.stderr[-1], f"Hint: {HINT}")
        self.assertNotIn("labels", self.show(bead))

    def test_set_replace_list_and_remove_rules(self):
        self.set_rule(values=["a"])
        self.set_rule(values=["b"], hint="")
        with self.db.read() as conn:
            self.assertEqual(rules.list_rules(conn, "gx"), [{"label": "human", "key": "shape", "values": ["b"], "hint": ""}])
        self.db.write(lambda c: rules.remove_rule(c, "gx", "human", "shape"))
        with self.assertRaises(BdError):
            self.db.write(lambda c: rules.remove_rule(c, "gx", "human", "shape"))
        with self.assertRaises(BdError):
            self.db.write(lambda c: rules.set_rule(c, "gx", "", "shape", [], ""))

    def test_remove_repo_drops_its_rules(self):
        self.set_rule()
        self.db.write(lambda c: writes.remove_repo(c, "repo", False))
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM write_rules").fetchone()[0], 0)

    def test_export_and_import_keep_metadata_and_imports_skip_rules(self):
        bead = self.create(metadata={"shape": "pick"})
        with self.db.read() as conn:
            lines = jsonl.export_lines(conn, "gx", include_all=False)
        self.assertEqual(json.loads(lines[0])["metadata"], {"shape": "pick"})
        self.set_rule()
        record = {"id": "gx-imp", "title": "Imported", "labels": ["human"], "metadata": {"shape": "nope"}}
        odd = {"id": "gx-odd", "title": "Odd", "metadata": "not an object"}
        self.db.write(lambda c: jsonl.import_lines(c, "gx", [json.dumps(record), json.dumps(odd)]))
        self.assertEqual(self.show("gx-imp")["metadata"], {"shape": "nope"})
        self.assertEqual(self.show("gx-odd")["metadata"], "not an object")
        self.assertEqual(self.show(bead)["metadata"], {"shape": "pick"})


class MetadataMigrationTest(TempHomeCase):
    def test_schema_3_rows_gain_empty_metadata_and_imported_metadata_moves_over(self):
        Db(paths.db_path()).close()
        old = sqlite3.connect(paths.db_path())
        old.execute("DROP TABLE issues")
        old.executescript(schema._TABLES.replace(", metadata TEXT NOT NULL DEFAULT '{}');", ");", 1))
        for issue_id, extra in (("gx-a", "{}"), ("gx-b", '{"metadata": {"shape": "po"}, "x": 1}'),
                                ("gx-c", '{"metadata": "text"}')):
            old.execute("INSERT INTO issues(id, prefix, title, created_at, updated_at, extra) VALUES (?, 'gx', 'T', 't', 't', ?)",
                        (issue_id, extra))
        old.execute("DROP TABLE write_rules")
        old.execute("PRAGMA user_version = 3")
        old.commit()
        old.close()

        db = Db(paths.db_path())
        self.addCleanup(db.close)
        with db.read() as conn:
            got = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT id, metadata, extra FROM issues")}
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], schema.SCHEMA_VERSION)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM write_rules").fetchone()[0], 0)
        self.assertEqual(got["gx-a"], ("{}", "{}"))
        self.assertEqual((json.loads(got["gx-b"][0]), json.loads(got["gx-b"][1])), ({"shape": "po"}, {"x": 1}))
        self.assertEqual(got["gx-c"], ("{}", '{"metadata": "text"}'))


class MetadataCommandsTest(ClientCase):
    def make(self, *extra) -> tuple[str, str, int]:
        return self.bd("create", "--title", "Bead", "--silent", "--actor", "Claude", *extra)

    def shown(self, bead) -> dict:
        return json.loads(self.bd("show", bead, "--json")[0])[0]

    def run_cli(self, *args) -> tuple[str, str, int]:
        out, err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8"), io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = cli.main(list(args))
        out.flush()
        err.flush()
        return out.buffer.getvalue().decode("utf-8"), err.buffer.getvalue().decode("utf-8"), code

    def test_meta_flags_in_create_update_show_and_list(self):
        (self.repo_dir / "meta.json").write_text('{"shape": "pick", "team": "a"}', encoding="utf-8")
        bead = self.make("--meta-file", "meta.json", "--meta", "shape=po", "--meta", "note=a=b,c")[0].strip()
        self.assertEqual(self.shown(bead)["metadata"], {"shape": "po", "team": "a", "note": "a=b,c"})
        other = self.make("--meta", "shape=run")[0].strip()
        self.make()
        listed = json.loads(self.bd("list", "--meta", "shape=po", "--json")[0])
        self.assertEqual([(i["id"], i["metadata"]["shape"]) for i in listed], [(bead, "po")])
        self.assertEqual(json.loads(self.bd("list", "--meta", "note=a=b,c", "--meta", "team=a", "--json")[0])[0]["id"], bead)
        self.bd("update", bead, "--meta", "shape=run", "--unset-meta", "team", "--unset-meta", "note", "--actor", "Claude")
        self.assertEqual(self.shown(bead)["metadata"], {"shape": "run"})
        self.assertEqual({i["id"] for i in json.loads(self.bd("list", "--meta", "shape=run", "--json")[0])}, {bead, other})
        self.assertIn("METADATA\n  shape: run\n", self.bd("show", bead)[0])

    def test_bad_meta_flags_are_refused(self):
        self.assertEqual(self.make("--meta", "no-equals")[2], 1)
        (self.repo_dir / "bad.json").write_text('["x"]', encoding="utf-8")
        _, err, code = self.make("--meta-file", "bad.json")
        self.assertEqual(code, 1)
        self.assertIn("one JSON object", err)

    def test_rule_command_and_refusal_with_hint(self):
        out, _, code = self.run_cli("rule", "set", "repo", "--label", "human", "--key", "shape", "--values", "pick,po",
                                    "--hint", HINT)
        self.assertEqual((json.loads(out)["values"], code), (["pick", "po"], 0))
        self.assertEqual(json.loads(self.run_cli("rule", "list", "repo")[0])[0]["hint"], HINT)
        _, err, code = self.make("--labels", "human")
        self.assertEqual(code, 1)
        self.assertEqual(err.splitlines(), ['Error: new bead: label "human" needs metadata key "shape" with one of: pick, po',
                                            f"Hint: {HINT}"])
        bead = self.make("--labels", "human", "--meta", "shape=pick")[0].strip()
        _, err, code = self.bd("update", bead, "--meta", "shape=x", "--actor", "Claude")
        self.assertEqual(code, 1)
        self.assertIn(f"Hint: {HINT}", err)
        self.assertEqual(self.run_cli("rule", "remove", "repo", "--label", "human", "--key", "shape")[2], 0)
        self.assertEqual(self.make("--labels", "human")[2], 0)
        _, err, code = self.run_cli("rule", "set", "nope", "--label", "human", "--key", "shape")
        self.assertEqual(code, 1)
        self.assertIn('no repo named "nope"', err)
