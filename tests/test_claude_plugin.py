"""The bd-lite Claude Code plugin and the agent steps of setup and uninstall. The claude command is always faked."""

import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase, agent_homes

from bd_lite import agents_md
from bd_lite.admin import agent_hooks, claude_plugin, setup_agents


class ClaudePluginCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        for patch in (mock.patch.object(Path, "home", return_value=self.home),
                      mock.patch.dict(os.environ, {"PATH": str(self.tmp / "nothing"), **agent_homes(self.home)}),
                      mock.patch.object(claude_plugin, "claude_cli", return_value="claude")):
            patch.start()
            self.addCleanup(patch.stop)
        self.runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))

    def switches(self, plugins: dict) -> None:
        (self.claude / "settings.json").write_text(json.dumps({"enabledPlugins": plugins}))

    def calls(self) -> list[list[str]]:
        return [call.args[0][1:] for call in self.runner.call_args_list]

    def test_install_copies_the_plugin_and_runs_claude(self):
        claude_plugin.install(self.runner)
        target = claude_plugin.marketplace_dir()
        plugin = json.loads((target / "plugins" / "bd-lite" / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(plugin["hooks"]["SessionStart"][0]["hooks"][0]["command"], "bd prime")
        self.assertEqual(plugin["hooks"]["PreCompact"][0]["hooks"][0]["command"], "bd prime")
        self.assertEqual(self.calls(), [["plugin", "install", "bd-lite", "--marketplace", str(target), "--scope", "user"]])

    def test_rerun_when_installed_refreshes_the_copy_only(self):
        self.switches({claude_plugin.PLUGIN_ID: True})
        lines = claude_plugin.install(self.runner)
        self.assertIn("already installed", lines[0])
        self.runner.assert_not_called()
        self.assertTrue((claude_plugin.marketplace_dir() / ".claude-plugin" / "marketplace.json").exists())

    def test_installed_but_off_plugin_is_enabled_and_refreshed(self):
        self.switches({claude_plugin.PLUGIN_ID: False, "other@market": True})
        claude_plugin.install(self.runner)
        self.assertEqual(self.calls(), [["plugin", "enable", claude_plugin.PLUGIN_ID, "--scope", "user"]])
        self.assertTrue((claude_plugin.marketplace_dir() / ".claude-plugin/marketplace.json").exists())

    def test_a_failed_claude_call_raises_with_its_output(self):
        self.runner.return_value = subprocess.CompletedProcess([], 1, "", "no such marketplace")
        with self.assertRaisesRegex(claude_plugin.PluginError, "no such marketplace"):
            claude_plugin.install(self.runner)

    def test_no_claude_command_raises(self):
        with mock.patch.object(claude_plugin, "claude_cli", return_value=None):
            with self.assertRaises(claude_plugin.PluginError):
                claude_plugin.install(self.runner)

    def test_beads_plugins_lists_only_beads_ones_that_are_on(self):
        self.switches({"beads@beads": True, "beads@other": False, "other@beads": True})
        self.assertEqual(claude_plugin.beads_plugins(), [("beads@beads", "user")])

    def test_scope_precedence_and_all_enabled_scopes(self):
        root = self.tmp / "repo"
        (root / ".git").mkdir(parents=True)
        folder = root / ".claude"
        folder.mkdir()
        nested = root / "nested"
        nested.mkdir()
        self.switches({"beads@x": True, claude_plugin.PLUGIN_ID: True})
        project = folder / "settings.json"
        local = folder / "settings.local.json"
        project.write_text(json.dumps({"enabledPlugins": {"beads@x": True}}))
        local.write_text(json.dumps({"enabledPlugins": {"beads@x": True}}))
        self.assertEqual(claude_plugin.beads_plugins(nested),
                         [("beads@x", "user"), ("beads@x", "project"), ("beads@x", "local")])
        local.write_text(json.dumps({"enabledPlugins": {"beads@x": False}}))
        self.assertEqual(claude_plugin.beads_plugins(nested), [])
        local.unlink()
        project.write_text(json.dumps({"enabledPlugins": {"beads@x": False}}))
        self.assertEqual(claude_plugin.beads_plugins(nested), [])
        local.write_text(json.dumps({"enabledPlugins": {"beads@x": True, claude_plugin.PLUGIN_ID: False}}))
        self.assertEqual(claude_plugin.beads_plugins(nested), [("beads@x", "user"), ("beads@x", "local")])
        self.assertTrue(claude_plugin.installed())
        self.assertEqual(claude_plugin.enabled_plugins(), [claude_plugin.PLUGIN_ID, "beads@x"])
        self.runner.assert_not_called()

    def test_unreadable_settings_count_as_no_plugins(self):
        (self.claude / "settings.json").write_text("{broken")
        self.assertEqual(claude_plugin.beads_plugins(), [])
        self.assertFalse(claude_plugin.installed())

    def test_remove_uninstalls_only_ours(self):
        claude_plugin.install(self.runner)
        self.switches({claude_plugin.PLUGIN_ID: True, "other@x": True})
        self.runner.reset_mock()
        claude_plugin.remove(self.runner)
        self.assertEqual(self.calls(), [["plugin", "uninstall", claude_plugin.PLUGIN_ID, "--scope", "user"],
                                        ["plugin", "marketplace", "remove", "bd-lite"]])
        self.assertFalse(claude_plugin.marketplace_dir().exists())

    def test_remove_when_not_installed_calls_nothing(self):
        self.assertEqual(claude_plugin.remove(self.runner), [])
        self.runner.assert_not_called()


class SetupAgentsTest(ClaudePluginCase):
    def setUp(self):
        super().setUp()
        self.repo = self.home / "repos" / "app"
        (self.repo / ".git").mkdir(parents=True)
        (self.home / ".cursor").mkdir()

    def test_found_tools_have_order_state_and_no_agents_file(self):
        tools = setup_agents.tools(self.runner)
        self.assertEqual([tool.name for tool in tools], ["Claude Code", "Cursor"])
        self.assertFalse(any(tool.connected for tool in tools))
        for tool in tools:
            tool.connect()
        self.assertFalse((self.repo / "AGENTS.md").exists())
        self.assertTrue(setup_agents.tools(self.runner)[1].connected)

    def test_all_tools_are_listed_in_the_requested_order(self):
        (self.home / ".codex").mkdir()
        (self.home / ".copilot").mkdir()
        self.assertEqual([tool.name for tool in setup_agents.tools(self.runner)],
                         ["Claude Code", "Codex", "Cursor", "GitHub Copilot"])

    def test_remove_all_removes_old_agents_sections_and_keeps_other_hooks(self):
        cursor = {tool.name: tool for tool in agent_hooks.tools()}["Cursor"]
        cursor.file.write_text(json.dumps({"version": 1, "hooks": {"sessionStart": [{"command": "echo hi"}]}}))
        (self.repo / "AGENTS.md").write_text("# Mine\n" + agents_md.SECTION)
        for tool in setup_agents.tools(self.runner):
            tool.connect()
        self.switches({claude_plugin.PLUGIN_ID: True})
        setup_agents.remove_all(self.runner, self.repo)
        self.assertEqual((self.repo / "AGENTS.md").read_text(), "# Mine\n")
        self.assertEqual(json.loads(cursor.file.read_text())["hooks"]["sessionStart"], [{"command": "echo hi"}])
        self.assertFalse(claude_plugin.marketplace_dir().exists())
