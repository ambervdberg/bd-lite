"""Switch to beads: each repo goes into its Dolt DB, regular beads before wisps, then the counts are checked."""

import json
import subprocess
import unittest

from bd_lite.admin import switch, switch_state
from bd_lite.client import settings
from bd_lite.client.api import ApiError
from switch_fixtures import FakeBd, ServerCase


class ToBeadsTest(ServerCase):
    def setUp(self):
        super().setUp()
        self.seed("alpha", "al", [{"title": "Plain"}, {"title": "Signal", "issue_type": "signal", "ephemeral": True}])
        self.seed("beta", "be", [{"title": "Other"}])
        self.api.post("/api/r/alpha/remember", {"actor": "test", "text": "Keep me", "key": "note"})
        settings.write_mode("tracker")
        self.found = switch.find_repos([self.repos], FakeBd())
        self.progress = switch_state.Progress(self.progress_file, "beads")
        self.progress.set_repos(["alpha", "beta"])

    def fake_bd(self, answers=None):
        """A FakeBd whose export answers what it imported, as beads does."""
        return FakeBd(answers)

    def records(self, name):
        text = self.api.get_text(f"/api/r/{name}/export", {"all": "1"})
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def export_without(self, name, key):
        """bd's export answer: what bd-lite holds for the repo, with `key` emptied in each bead or the memories gone."""
        records = [record if record.get("_type", "issue") != "issue" else {**record, key: []}
                   for record in self.records(name) if key != "memory" or record.get("_type") != "memory"]
        return 0, "".join(json.dumps(record) + "\n" for record in records), ""

    def test_each_repo_is_imported_regular_first_then_wisps_then_checked_and_pushed(self):
        bd = self.fake_bd()
        self.assertEqual([], switch.to_beads(self.api, self.found, bd, self.progress))
        self.assertEqual(["config get", "config set", "import -", "import -", "export --all", "export --all",
                          "dolt remote", "dolt push"], bd.verbs("alpha"))
        self.assertEqual({"default": "beads", "repos": {"alpha": "beads", "beta": "beads"}},
                         self.api.get("/api/modes"))
        imports = [(args, text) for name, args, text in bd.calls if name == "alpha" and args[0] == "import"]
        self.assertEqual(["import", "-", "--json"], imports[0][0])
        self.assertIn('"Plain"', imports[0][1])
        self.assertIn('"key":"note"', imports[0][1])
        self.assertNotIn('"Signal"', imports[0][1])
        self.assertIn('"Signal"', imports[1][1])
        self.assertEqual(["config get", "config set", "import -", "export --all", "export --all", "dolt remote",
                          "dolt push"], bd.verbs("beta"))
        self.assertEqual("beads", settings.read_mode())
        # The repos refuse writes by their beads mode, so writes go back on for repos switched on their own.
        self.assertTrue(self.writable())
        self.assertEqual([("alpha", "done"), ("beta", "done")], self.repo_states())

    def test_without_sync_nothing_is_pushed(self):
        bd = self.fake_bd()
        switch.to_beads(self.api, self.found, bd, self.progress, sync=False)
        self.assertEqual(["config get", "config set", "import -", "import -", "export --all", "export --all"],
                         bd.verbs("alpha"))

    def test_a_label_dep_and_memory_removed_in_bd_lite_go_from_beads_too(self):
        plain = next(record for record in self.records("alpha") if record["title"] == "Plain")
        beads = [{**plain, "labels": ["gone"],
                  "dependencies": [{"issue_id": plain["id"], "depends_on_id": "al-old", "type": "blocks"}]},
                 {"_type": "memory", "key": "note", "value": "Keep me"},
                 {"_type": "memory", "key": "old-note", "value": "v"},
                 {"_type": "issue", "id": "al-only-in-dolt", "title": "Left alone", "labels": ["x"]}]
        bd = self.fake_bd({("alpha", "export --all"): [(0, "".join(json.dumps(r) + "\n" for r in beads), ""), None]})
        switch.to_beads(self.api, self.found, bd, self.progress)
        removals = [args for name, args, _ in bd.calls if name == "alpha" and args[0] in ("label", "dep", "forget")]
        self.assertEqual([["label", "remove", plain["id"], "gone", "--actor", switch.ACTOR],
                          ["dep", "remove", plain["id"], "al-old", "--actor", switch.ACTOR],
                          ["forget", "old-note", "--actor", switch.ACTOR]], removals)
        self.assertEqual("beads", settings.read_mode())

    def test_a_label_missing_in_beads_after_the_import_fails_the_repo(self):
        self.api.post("/api/r/beta/create", {"actor": "test", "owner": "", "issues": [{"title": "Tagged",
                                                                                     "labels": ["keep"]}]})
        bd = self.fake_bd({("beta", "export --all"): self.export_without("beta", "labels")})
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertRegex(str(caught.exception), r"^beta: labels missing in beads after the import: be-\w+ keep$")
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())

    def test_a_memory_missing_in_beads_after_the_import_fails_the_repo(self):
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, FakeBd({("alpha", "export --all"): self.export_without("alpha", "memory")}),
                            self.progress)
        self.assertEqual("alpha: memories missing in beads after the import: note", str(caught.exception))

    def test_a_row_bd_skipped_as_stale_fails_the_repo(self):
        stale = (0, json.dumps({"stale_skipped_ids": ["be-1"]}), "")
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, self.fake_bd({("beta", "import -"): stale}), self.progress)
        self.assertEqual("beta: beads has newer rows than bd-lite, not imported: be-1", str(caught.exception))
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())

    def test_a_failed_import_turns_writes_back_on_and_keeps_tracker_mode(self):
        bd = self.fake_bd({("beta", "import -"): (1, "", "Error: bad line\n")})
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertEqual("beta: bd import failed: Error: bad line", str(caught.exception))
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())
        state = json.loads(self.progress_file.read_text(encoding="utf-8"))
        self.assertEqual({"name": "beta", "state": "failed", "error": str(caught.exception)}, state["repos"][1])

    def test_a_bad_json_line_from_bd_turns_writes_back_on(self):
        # json raises ValueError, which must end the switch like a bd error and never leave writes off.
        bd = FakeBd({("alpha", "export --all"): (0, "not json\n", "")})
        with self.assertRaises(switch.SwitchError):
            switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())

    def test_a_failed_push_is_a_warning_and_the_mode_still_flips(self):
        bd = self.fake_bd({("alpha", "dolt push"): (1, "", "fatal: no auth\n")})
        warnings = switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertEqual(["alpha: push failed: fatal: no auth"], warnings)
        self.assertEqual("beads", settings.read_mode())
        state = json.loads(self.progress_file.read_text(encoding="utf-8"))
        self.assertEqual({"name": "alpha", "state": "done", "error": "push failed: fatal: no auth"}, state["repos"][0])

    def test_a_repo_without_a_dolt_remote_is_not_pushed_and_the_mode_still_flips(self):
        bd = self.fake_bd({("alpha", "dolt remote"): (0, "No remotes configured.\n", "")})
        warnings = switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertEqual(["alpha: no Dolt remote, push skipped"], warnings)
        self.assertNotIn("dolt push", bd.verbs("alpha"))
        self.assertIn("dolt push", bd.verbs("beta"))
        self.assertEqual("beads", settings.read_mode())

    def test_a_failed_remote_list_counts_as_no_remote(self):
        bd = self.fake_bd({("alpha", "dolt remote"): (1, "", "boom\n")})
        self.assertFalse(switch.has_remote(self.found[0], bd))

    def test_from_a_backup_folder_the_server_is_not_asked(self):
        description = "one\u2028two\u2029three"
        self.seed("alpha", "al", [{"title": "Unicode", "description": description}])
        folder = self.root / "backup"
        folder.mkdir()
        for name in ("alpha", "beta"):
            text = self.api.get_text(f"/api/r/{name}/export", {"all": "1"})
            (folder / f"{name}.jsonl").write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
        dead = switch.Api("http://127.0.0.1:1")
        bd = self.fake_bd()
        switch.to_beads(dead, self.found, bd, self.progress, backup=switch.read_backup(folder))
        self.assertIn(description, [json.loads(line).get("description") for line in bd.imported["alpha"].values()])
        self.assertEqual("beads", settings.read_mode())
        # The live server was never told to stop writes.
        self.assertTrue(self.writable())

    def test_a_timed_out_push_is_a_warning_and_the_mode_still_flips(self):
        bd = self.fake_bd({("alpha", "dolt push"): subprocess.TimeoutExpired("bd", 300)})
        warnings = switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertEqual(["alpha: push failed: timed out"], warnings)
        self.assertEqual("beads", settings.read_mode())

    def test_a_timed_out_remote_list_counts_as_no_remote(self):
        bd = self.fake_bd({("alpha", "dolt remote"): subprocess.TimeoutExpired("bd", 300)})
        self.assertFalse(switch.has_remote(self.found[0], bd))

    def test_a_failed_writes_off_call_ends_the_switch_with_tracker_mode_kept(self):
        class Refusing:
            def post(self, path, body):
                if body["writable"] is False:
                    raise ApiError(500, "no way", 1, [], None)
                return {}

        with self.assertRaises(switch.SwitchError):
            switch.to_beads(Refusing(), self.found, self.fake_bd(), self.progress)
        self.assertEqual("tracker", settings.read_mode())

    def test_a_dep_missing_in_beads_after_the_import_fails_the_repo(self):
        self.api.post("/api/r/beta/create", {"actor": "test", "owner": "", "issues": [{"title": "Second"}]})
        ids = [record["id"] for record in self.records("beta")]
        self.api.post("/api/r/beta/dep", {"actor": "test", "op": "add", "issue": ids[0], "depends_on": ids[1]})
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, self.fake_bd({("beta", "export --all"): self.export_without("beta", "dependencies")}),
                            self.progress)
        self.assertRegex(str(caught.exception), r"^beta: deps missing in beads after the import: be-\w+ be-\w+$")
        self.assertEqual("tracker", settings.read_mode())

    def test_a_count_mismatch_stops_the_switch_and_keeps_tracker_mode(self):
        # beads lost the wisp, so it holds fewer issues than bd-lite.
        plain = [record for record in self.records("alpha") if record.get("title") != "Signal"]
        export = (0, "".join(json.dumps(record) + "\n" for record in plain), "")
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, self.fake_bd({("alpha", "export --all"): export}), self.progress)
        self.assertEqual("alpha: counts differ after the switch: issues bd-lite 2, beads 1", str(caught.exception))
        self.assertEqual("tracker", settings.read_mode())
        self.assertEqual({"default": "tracker", "repos": {"alpha": "tracker", "beta": "tracker"}},
                         self.api.get("/api/modes"))
        self.assertTrue(self.writable())

    def test_signal_is_merged_into_the_custom_types_before_the_import(self):
        bd = self.fake_bd({("alpha", "config get"): (0, '{"key": "types.custom", "value": "spike,chore"}\n', "")})
        switch.to_beads(self.api, self.found, bd, self.progress)
        alpha = [args for name, args, _ in bd.calls if name == "alpha"]
        self.assertEqual(["config", "get", "types.custom", "--json"], alpha[0])
        self.assertEqual(["config", "set", "types.custom", "spike,chore,signal", "--actor", switch.ACTOR], alpha[1])
        self.assertEqual("import", alpha[2][0])

    def test_a_repo_that_has_signal_already_gets_no_config_set(self):
        bd = self.fake_bd({("alpha", "config get"): (0, "signal\n", "")})
        switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertNotIn("config set", bd.verbs("alpha"))

    def test_a_failed_custom_types_set_stops_the_switch_before_the_import(self):
        bd = self.fake_bd({("alpha", "config set"): (1, "", "Error: locked\n")})
        with self.assertRaises(switch.SwitchError) as caught:
            switch.to_beads(self.api, self.found, bd, self.progress)
        self.assertEqual("alpha: bd config set types.custom signal failed: Error: locked", str(caught.exception))
        self.assertNotIn("import -", bd.verbs("alpha"))
        self.assertEqual("tracker", settings.read_mode())

    def test_a_repo_born_in_bd_lite_gets_bd_init_with_its_prefix_first(self):
        born = switch.RepoDir("beta", self.root / "repos" / "beta", "be", born=True)
        bd = self.fake_bd()
        switch.to_beads(self.api, [self.found[0], born], bd, self.progress)
        beta = [args for name, args, _ in bd.calls if name == "beta"]
        self.assertEqual(["init", "--prefix", "be", "--actor", switch.ACTOR], beta[0])
        self.assertNotIn("init", bd.verbs("alpha")[0])

    def test_one_repo_leaves_the_default_and_the_mode_file(self):
        progress = switch_state.Progress(self.progress_file, "beads")
        progress.set_repos(["alpha"])
        switch.to_beads(self.api, self.found[:1], self.fake_bd(), progress, default=False)
        self.assertEqual({"default": "tracker", "repos": {"alpha": "beads", "beta": "tracker"}},
                         self.api.get("/api/modes"))
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())


class CustomTypesTest(unittest.TestCase):
    def test_reads_json_bare_and_unset_values(self):
        self.assertEqual(["a", "b"], switch.config_list('{"key": "types.custom", "value": "a, b"}'))
        self.assertEqual(["a"], switch.config_list("a\n"))
        self.assertEqual([], switch.config_list(""))
        self.assertEqual([], switch.config_list("types.custom (not set)"))
        self.assertEqual([], switch.config_list('{"key": "types.custom", "value": null}'))
