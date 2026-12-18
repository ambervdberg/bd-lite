"""The Codex, Cursor and Copilot user hooks: ours goes in and out, other entries stay, a rerun adds no copy."""

import json
import os
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase, agent_homes

from bd_lite.admin import agent_hooks


class AgentHooksCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        for patch in (mock.patch.object(Path, "home", return_value=self.home),
                      mock.patch.dict(os.environ, {"PATH": str(self.tmp / "nothing"), **agent_homes(self.home)})):
            patch.start()
            self.addCleanup(patch.stop)
        self.tools = {tool.name: tool for tool in agent_hooks.tools()}

    def read(self, tool):
        return json.loads(tool.file.read_text(encoding="utf-8"))

    def test_tool_paths_follow_the_env_homes(self):
        self.assertEqual(self.tools["Codex"].file, self.home / ".codex" / "hooks.json")
        self.assertEqual(self.tools["Cursor"].file, self.home / ".cursor" / "hooks.json")
        self.assertEqual(self.tools["GitHub Copilot"].file, self.home / ".copilot" / "hooks" / "bd-lite.json")

    def test_found_needs_the_folder_or_the_cli(self):
        codex = self.tools["Codex"]
        self.assertFalse(agent_hooks.found(codex))
        codex.folder.mkdir()
        self.assertTrue(agent_hooks.found(codex))

    def test_install_on_a_new_file_writes_our_entry_and_file_keys(self):
        cursor = self.tools["Cursor"]
        agent_hooks.install(cursor)
        self.assertEqual(self.read(cursor), {"version": 1, "hooks": {"sessionStart": [
            {"command": "bd prime --hook-json=cursor"}]}})

    def test_install_keeps_other_entries_and_rerun_adds_no_copy(self):
        copilot = self.tools["GitHub Copilot"]
        other = {"type": "command", "command": "echo hi"}
        copilot.file.parent.mkdir(parents=True)
        copilot.file.write_text(json.dumps({"version": 1, "hooks": {"sessionStart": [other], "sessionEnd": [other]}}))
        agent_hooks.install(copilot)
        again = agent_hooks.install(copilot)
        self.assertIn("already", again[0])
        data = self.read(copilot)
        self.assertEqual(data["hooks"]["sessionStart"], [other, copilot.entry])
        self.assertEqual(data["hooks"]["sessionEnd"], [other])

    def test_remove_takes_only_ours_and_keeps_the_file(self):
        cursor = self.tools["Cursor"]
        other = {"command": "echo hi"}
        cursor.file.parent.mkdir(parents=True)
        cursor.file.write_text(json.dumps({"version": 1, "hooks": {"sessionStart": [other]}}))
        agent_hooks.install(cursor)
        agent_hooks.remove(cursor)
        self.assertEqual(self.read(cursor), {"version": 1, "hooks": {"sessionStart": [other]}})
        self.assertEqual(agent_hooks.remove(cursor), [])

    def test_remove_deletes_a_file_left_with_only_our_keys(self):
        copilot = self.tools["GitHub Copilot"]
        agent_hooks.install(copilot)
        self.assertIn("removed", agent_hooks.remove(copilot)[0])
        self.assertFalse(copilot.file.exists())

    def test_remove_keeps_a_file_with_other_top_level_keys(self):
        cursor = self.tools["Cursor"]
        cursor.file.parent.mkdir(parents=True)
        cursor.file.write_text(json.dumps({"version": 1, "note": "mine"}))
        agent_hooks.install(cursor)
        agent_hooks.remove(cursor)
        self.assertEqual(self.read(cursor), {"version": 1, "note": "mine", "hooks": {}})

    def test_remove_without_a_file_does_nothing(self):
        self.assertEqual(agent_hooks.remove(self.tools["Codex"]), [])

    def test_broken_json_raises_value_error_and_keeps_the_file(self):
        cursor = self.tools["Cursor"]
        cursor.file.parent.mkdir(parents=True)
        cursor.file.write_text("{broken")
        with self.assertRaises(ValueError):
            agent_hooks.install(cursor)
        self.assertEqual(cursor.file.read_text(), "{broken")

    def test_codex_entry_is_nested_and_runs_the_default_hook_json(self):
        codex = self.tools["Codex"]
        agent_hooks.install(codex)
        entry = self.read(codex)["hooks"]["SessionStart"][0]
        self.assertEqual(entry["hooks"][0]["command"], "bd prime --hook-json")
        agent_hooks.remove(codex)
        self.assertFalse(codex.file.exists())

    def test_codex_install_turns_on_hooks_in_a_new_config(self):
        codex = self.tools["Codex"]
        agent_hooks.install(codex)
        self.assertEqual((codex.folder / "config.toml").read_text(), "[features]\nhooks = true\n")

    def test_codex_install_adds_hooks_under_an_existing_features_section(self):
        codex = self.tools["Codex"]
        config = codex.folder / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('model = "x"\n\n[features]\nweb = true\n\n[other]\na = 1\n')
        agent_hooks.install(codex)
        self.assertEqual(config.read_text(), 'model = "x"\n\n[features]\nhooks = true\nweb = true\n\n[other]\na = 1\n')

    def test_codex_install_appends_features_after_other_sections(self):
        codex = self.tools["Codex"]
        config = codex.folder / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('[other]\nhooks = false\n')
        agent_hooks.install(codex)
        self.assertEqual(config.read_text(), '[other]\nhooks = false\n\n[features]\nhooks = true\n')

    def test_codex_install_keeps_the_users_false_and_says_so(self):
        codex = self.tools["Codex"]
        config = codex.folder / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text("[features]\nhooks = false\n")
        lines = agent_hooks.install(codex)
        self.assertEqual(config.read_text(), "[features]\nhooks = false\n")
        self.assertIn("turned off", lines[-1])
        self.assertTrue(lines[-1].startswith("warning: "))
        self.assertTrue(agent_hooks.install(codex)[-1].startswith("warning: "))

    def test_codex_uninstall_leaves_hooks_on(self):
        codex = self.tools["Codex"]
        agent_hooks.install(codex)
        agent_hooks.remove(codex)
        self.assertIn("hooks = true", (codex.folder / "config.toml").read_text())
