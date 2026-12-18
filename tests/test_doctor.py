"""Doctor reads isolated config and repo files and asks only a fake server."""

import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase, agent_homes

from bd_lite import agents_md
from bd_lite.admin import agent_hooks, claude_plugin, cli, setup_find
from bd_lite.client import settings
from bd_lite.client.api import ApiError, Unreachable


class DoctorTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.root = self.tmp / "repo"
        (self.root / ".git").mkdir(parents=True)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        for patch in (mock.patch.object(Path, "home", return_value=self.home),
                      mock.patch.dict(os.environ, {"PATH": str(settings.bin_dir()), **agent_homes(self.home)}),
                      mock.patch("subprocess.run", side_effect=AssertionError("unexpected subprocess"))):
            patch.start()
            self.addCleanup(patch.stop)
        settings.config_home().mkdir(parents=True)
        self.config()
        (settings.config_home() / "mode").write_text("tracker\n")
        self.bd = self.executable(settings.bin_dir())
        (self.root / "AGENTS.md").write_text(agents_md.SECTION)
        self.health = {"writable": True}
        self.repos = [{"name": "repo", "prefix": "rp"}]
        self.api = mock.Mock()
        self.api.get.side_effect = self.get
        self.tools = {tool.name: tool for tool in agent_hooks.tools()}

    def config(self, **values):
        (settings.config_home() / "config.json").write_text(json.dumps({
            "server_url": "http://fake.invalid:1", "token": "test-token", **values}))

    def executable(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ("bd.exe" if sys.platform == "win32" else "bd")
        path.touch()
        path.chmod(0o755)
        return path

    def get(self, path):
        value = self.health if path == "/api/health" else self.repos
        if isinstance(value, Exception):
            raise value
        return value

    def run_doctor(self, as_json=True):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(cli, "Api", return_value=self.api) as api, \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            code = cli.main(["doctor", "--json"] if as_json else ["doctor"])
        api.assert_called_once_with("http://fake.invalid:1", "test-token")
        self.api.post.assert_not_called()
        out.flush()
        err.flush()
        return out.buffer.getvalue().decode(), err.buffer.getvalue().decode(), code

    def checks(self):
        out, _, _ = self.run_doctor()
        return {check["name"]: check for check in json.loads(out)}

    def assert_state(self, name, state, fix=None):
        check = self.checks()[name]
        self.assertEqual(check["state"], state, check)
        if fix is not None:
            self.assertEqual(check["fix"], fix)
        elif state != "ok":
            self.assertTrue(check["fix"])
        else:
            self.assertEqual(check["fix"], "")
        return check

    def plugin(self, on=True, beads=None):
        folder = self.home / ".claude"
        folder.mkdir(exist_ok=True)
        plugins = {claude_plugin.PLUGIN_ID: on}
        plugins.update(beads or {})
        (folder / "settings.json").write_text(json.dumps({"enabledPlugins": plugins}))

    def hook(self, name):
        tool = self.tools[name]
        tool.file.parent.mkdir(parents=True, exist_ok=True)
        tool.file.write_text(json.dumps({"hooks": {tool.event: [tool.entry]}}))
        if name == "Codex":
            (tool.folder / "config.toml").write_text("[features]\nhooks = true\n")
        return tool

    def test_all_ok_json_and_exit_zero(self):
        self.plugin()
        for name in self.tools:
            self.hook(name)
        out, err, code = self.run_doctor()
        checks = json.loads(out)
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(len(checks), 10)
        self.assertTrue(all(check["state"] == "ok" and check["fix"] == "" for check in checks))
        self.assertTrue(all(set(check) == {"name", "state", "fix", "detail"} for check in checks))
        self.assertEqual(self.api.get.call_args_list, [mock.call("/api/health"), mock.call("/api/repos")])

    def test_server_readonly_warns_only_in_tracker(self):
        self.health = {"writable": False}
        self.assert_state("server", "warn", "bd-lite writable on")
        self.assertEqual(self.run_doctor()[2], 0)
        real = self.tmp / "native"
        real.touch()
        self.config(real_bd=str(real))
        (settings.config_home() / "mode").write_text("beads")
        self.assert_state("server", "ok")

    def test_server_unreachable_and_wrong_token_fail(self):
        for health, fix in ((Unreachable("fake"), "bd-lite start"),
                            (ApiError(500, "broken", 1, [], None), "bd-lite start"),
                            ({"auth": "token"}, None)):
            with self.subTest(health=health):
                self.health = health
                check = self.assert_state("server", "fail", fix)
                self.assertEqual(self.run_doctor()[2], 1)
                if fix is None:
                    self.assertIn('"token"', check["fix"])
                    self.assertIn("config.json", check["fix"])

    def test_path_ok_warn_and_fail(self):
        self.assert_state("bd on PATH", "ok")
        other = self.executable(self.tmp / "other")
        with mock.patch.dict(os.environ, {"PATH": str(other.parent)}):
            with mock.patch.object(setup_find, "is_bd_lite_client", return_value=True):
                self.assert_state("bd on PATH", "warn", "bd-lite setup")
                self.bd.unlink()
                self.assert_state("bd on PATH", "ok")
            with mock.patch.object(setup_find, "is_bd_lite_client", return_value=False):
                self.assert_state("bd on PATH", "fail", "bd-lite setup")
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp / "empty")}):
            self.assert_state("bd on PATH", "fail", "bd-lite setup")

    def test_missing_mode_file_defaults_to_tracker(self):
        (settings.config_home() / "mode").unlink()
        mode, check = cli.doctor.check_mode()
        self.assertEqual(mode, "tracker")
        self.assertEqual(check, {"name": "mode", "state": "ok", "fix": "",
                                 "detail": "no mode file, tracker is the default"})

    def test_mode_missing_bad_unreadable_and_beads_without_real_bd(self):
        path = settings.config_home() / "mode"
        self.assert_state("mode", "ok")
        path.unlink()
        self.assert_state("mode", "ok")
        for content in (b"wrong", b"beads", b"\xff"):
            with self.subTest(content=content):
                path.write_bytes(content)
                self.assert_state("mode", "fail", "bd-lite setup")
        path.unlink()
        path.mkdir()
        self.assert_state("mode", "fail", "bd-lite setup")
        path.rmdir()
        path.write_text("beads")
        self.config(real_bd=str(self.tmp / "missing"))
        self.assert_state("mode", "fail")
        real = self.tmp / "real-bd"
        real.touch()
        self.config(real_bd=str(real))
        self.assert_state("mode", "ok")

    def test_claude_missing_off_and_on(self):
        self.assertNotIn("Claude Code", self.checks())
        (self.home / ".claude").mkdir()
        self.assert_state("Claude Code", "warn", "bd-lite setup")
        self.plugin(False)
        self.assert_state("Claude Code", "warn", "claude plugin enable bd-lite@bd-lite")
        self.plugin()
        self.assert_state("Claude Code", "ok")

    def test_each_hook_absent_missing_present_broken_and_unreadable(self):
        for name, tool in self.tools.items():
            with self.subTest(name=name):
                self.assertNotIn(name, self.checks())
                tool.folder.mkdir(parents=True)
                self.assert_state(name, "warn", "bd-lite setup")
                self.hook(name)
                self.assert_state(name, "ok")
                for data in (b"{broken", b"\xff", b"[]", b'{"hooks": []}'):
                    tool.file.write_bytes(data)
                    self.assert_state(name, "fail", f"Repair {tool.file}, then run bd-lite setup")
                tool.file.unlink()
                tool.file.mkdir()
                self.assert_state(name, "fail", f"Repair {tool.file}, then run bd-lite setup")

    def test_hook_other_commands_do_not_count(self):
        tool = self.hook("Cursor")
        tool.file.write_text(json.dumps({"hooks": {tool.event: [{"command": "echo hi"}]}}))
        self.assert_state("Cursor", "warn")

    def test_codex_feature_false_warns_and_absent_is_ok(self):
        tool = self.hook("Codex")
        path = tool.folder / "config.toml"
        path.unlink()
        self.assert_state("Codex", "ok")
        path.write_text("[other]\nhooks = false\n")
        self.assert_state("Codex", "ok")
        path.write_text("[features]\nhooks = false\n")
        self.assert_state("Codex", "warn", "codex features enable hooks")
        path.write_bytes(b"\xff")
        self.assert_state("Codex", "fail")

    def test_beads_plugins_warn_per_scope_only_while_ours_is_on(self):
        self.assert_state("beads plugin", "ok")
        self.plugin(beads={"beads@beads": True})
        folder = self.root / ".claude"
        folder.mkdir()
        (folder / "settings.json").write_text(json.dumps({"enabledPlugins": {"beads@local": True}}))
        checks = [check for check in json.loads(self.run_doctor()[0]) if check["name"] == "beads plugin"]
        self.assertEqual([(check["state"], check["fix"]) for check in checks], [
            ("warn", "claude plugin disable beads@beads --scope user"),
            ("warn", "claude plugin disable beads@local --scope project")])
        self.plugin(False, {"beads@beads": True})
        self.assert_state("beads plugin", "ok")

    def test_repo_unregistered_fixes_and_unreachable_warning(self):
        self.assert_state("repo registered", "ok")
        self.repos = []
        self.assert_state("repo registered", "fail", "bd init")
        (self.root / ".beads").mkdir()
        self.assert_state("repo registered", "fail", "bd-lite add-repo repo <prefix>")
        (settings.config_home() / "mode").write_text("beads")
        self.assert_state("repo registered", "warn", f"bd-lite switch tracker --repo {self.root}")
        self.repos = Unreachable("fake")
        self.assert_state("repo registered", "warn", "bd-lite start")

    def test_agents_section_missing_partial_broken_unreadable_and_source_checkout(self):
        path = self.root / "AGENTS.md"
        self.assert_state("AGENTS.md", "ok")
        path.unlink()
        self.assert_state("AGENTS.md", "warn",
                          "Add a line to AGENTS.md that says to run bd prime at the start of each session")
        path.write_text(agents_md.BEGIN)
        self.assert_state("AGENTS.md", "warn",
                          "Add a line to AGENTS.md that says to run bd prime at the start of each session")
        repair = f"Save {path} as readable UTF-8"
        path.write_bytes(b"\xff")
        self.assert_state("AGENTS.md", "fail", repair)
        path.unlink()
        path.mkdir()
        self.assert_state("AGENTS.md", "fail", repair)
        package = self.root / "src" / "bd_lite"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
        self.assertIn("skipped", self.assert_state("AGENTS.md", "ok")["detail"])

    def test_outside_repo_skips_repo_checks_and_sends_json_note_to_stderr(self):
        os.chdir(self.home)
        out, err, code = self.run_doctor()
        self.assertEqual(code, 0)
        self.assertNotIn("repo registered", {check["name"] for check in json.loads(out)})
        self.assertIn("Outside a git repo", err)
        out, err, code = self.run_doctor(False)
        self.assertEqual((err, code), ("", 0))
        self.assertIn("Outside a git repo", out)

    def test_text_has_one_line_per_check_and_a_fix_for_each_problem(self):
        self.health = {"writable": False}
        (self.root / "AGENTS.md").unlink()
        self.bd.unlink()
        out, err, code = self.run_doctor(False)
        self.assertEqual((err, code), ("", 1))
        self.assertEqual(len(out.splitlines()), 6)
        self.assertIn("warn server: tracker writes are off. Fix: bd-lite writable on", out)
        for line in out.splitlines():
            if line.startswith(("warn ", "fail ")):
                self.assertIn(". Fix: ", line)

    def test_run_writes_no_files_or_directories(self):
        self.plugin(beads={"beads@beads": True})
        self.hook("Codex")
        (self.tools["Codex"].folder / "config.toml").write_text("[features]\nhooks = false\n")
        self.tools["Cursor"].folder.mkdir()
        (self.root / "AGENTS.md").unlink()

        def snapshot():
            return {str(path.relative_to(self.tmp)): (path.stat().st_mtime_ns,
                    path.read_bytes() if path.is_file() else None) for path in self.tmp.rglob("*")}

        before = snapshot()
        self.run_doctor()
        self.run_doctor(False)
        self.assertEqual(snapshot(), before)
