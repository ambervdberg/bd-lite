import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from helpers import ClientCase, TempHomeCase

from bd_lite.admin import bd_path, cli, setup_find
from bd_lite.client import modes, settings
from bd_lite.server import reads, writes


class UpdateCheckCliTest(TempHomeCase):
    def test_update_check_on_and_off(self):
        for state in ("on", "off"):
            with self.subTest(state=state), mock.patch.object(cli, "Api") as api, \
                    mock.patch.object(cli.console, "out") as out:
                api.return_value.post.return_value = {"update_check": state == "on"}
                self.assertEqual(cli.main(["update-check", state]), 0)
                api.return_value.post.assert_called_once_with("/api/admin/update-check", {"on": state == "on"})
                self.assertEqual(json.loads(out.call_args.args[0]), {"update_check": state == "on"})


class AdminCliTest(ClientCase):
    def run_cli(self, *args):
        # console writes bytes to the stream buffer, so the fake stream must be a real text wrapper
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "stdout", out):
            code = cli.main(list(args))
        out.flush()
        return out.buffer.getvalue().decode("utf-8"), code

    def test_status_json(self):
        out, code = self.run_cli("status", "--json")
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((report["mode"], report["reachable"], report["writable"], report["repos"]), ("tracker", True, True, 1))

    def test_status_empty_real_bd_is_none_in_text_and_empty_in_json(self):
        out, code = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("real_bd: none", out.splitlines())
        out, code = self.run_cli("status", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["real_bd"], "")

    def test_status_names_a_missing_token_and_works_with_it(self):
        self.server.api.token = "s3cret"
        out, code = self.run_cli("status", "--json")
        report = json.loads(out)
        self.assertEqual((code, report["reachable"]), (1, True))
        self.assertEqual(report["token"], "missing or wrong: set token in config.json to the server token")
        self.assertNotIn("writable", report)
        config = settings.config_home() / "config.json"
        config.write_text(json.dumps({**json.loads(config.read_text(encoding="utf-8")), "token": "s3cret"}),
                          encoding="utf-8")
        out, code = self.run_cli("status", "--json")
        report = json.loads(out)
        self.assertEqual((code, report["writable"], report["repos"]), (0, True, 1))
        self.assertNotIn("token", report)

    def test_status_shows_the_last_backup(self):
        from bd_lite.server import backup

        out, _ = self.run_cli("status", "--json")
        self.assertEqual(json.loads(out)["backup"], "none yet")
        backup.write_status("2030-01-09", "server not answering", "2030-01-09T03:30:00Z")
        out, _ = self.run_cli("status", "--json")
        self.assertEqual(json.loads(out)["backup"], "failed 2030-01-09 at 2030-01-09T03:30:00Z: server not answering")
        backup.write_status("2030-01-10", None, "2030-01-10T03:30:00Z")
        out, _ = self.run_cli("status")
        self.assertIn("backup: ok 2030-01-10 at 2030-01-10T03:30:00Z", out)

    def test_status_from_an_older_server_says_the_backup_is_unknown(self):
        self.assertEqual(cli._backup_line(None), "none yet")
        with mock.patch.object(cli.Api, "get", side_effect=lambda path: {"writable": True, "schema": 2, "version": "x"}
                               if path == "/api/health" else []):
            out, _ = self.run_cli("status", "--json")
        self.assertEqual(json.loads(out)["backup"], "unknown, the server is older")

    def test_status_lists_the_unsupported_calls_from_the_log(self):
        from bd_lite.client import unsupported_log

        out, _ = self.run_cli("status", "--json")
        self.assertEqual(json.loads(out)["unsupported_calls"], [])
        self.assertNotIn("unsupported calls", self.run_cli("status")[0])
        unsupported_log.record("gate", "alpha", now=1893553440.0)
        unsupported_log.record("gate", "beta", now=1893553440.0)
        out, _ = self.run_cli("status", "--json")
        self.assertEqual(json.loads(out)["unsupported_calls"],
                         [{"command": "gate", "calls": 2, "last": "2030-01-02 03:04", "repos": ["alpha", "beta"]}])
        out, _ = self.run_cli("status")
        self.assertIn(f"unsupported calls (log: {unsupported_log.log_path()}):\n"
                      "  bd gate: 2 calls, last 2030-01-02 03:04 UTC, in alpha, beta\n", out)

    def test_status_when_the_server_is_down(self):
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": "http://127.0.0.1:9"}), encoding="utf-8")
        out, code = self.run_cli("status", "--json")
        self.assertEqual((json.loads(out)["reachable"], code), (False, 1))

    def test_add_repo_and_writable(self):
        out, code = self.run_cli("add-repo", "app", "app")
        self.assertEqual((json.loads(out), code), ({"name": "app", "prefix": "app"}, 0))
        out, code = self.run_cli("writable", "off")
        self.assertEqual(json.loads(out), {"writable": False})

    def test_remove_repo_refuses_while_the_repo_has_issues(self):
        self.create()
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "stderr", err):
            out, code = self.run_cli("remove-repo", "repo")
        err.flush()
        self.assertEqual((out, code), ("", 1))
        self.assertIn("still has 1 issues", err.buffer.getvalue().decode("utf-8"))

    def test_remove_repo_force_removes_the_repo_and_its_issues(self):
        self.create()
        out, code = self.run_cli("remove-repo", "repo", "--force")
        self.assertEqual((json.loads(out), code), ({"name": "repo", "prefix": "gx", "issues_removed": 1}, 0))
        out, _ = self.run_cli("status", "--json")
        self.assertEqual(json.loads(out)["repos"], 0)

    def test_remove_repo_help_says_what_force_does(self):
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["remove-repo", "--help"])
        help_text = " ".join(out.getvalue().split())
        self.assertIn("Refuses while the repo still has issues", help_text)
        self.assertIn("--force removes the repo together with its issues", help_text)

    def test_rename_repo_keeps_the_data_under_the_new_name(self):
        bead = self.create()
        self.run_cli("rule", "set", "repo", "--label", "x", "--key", "k")
        self.server.api.db.write(lambda c: writes.set_modes(c, {"repo": "beads"}, None))
        rules, _ = self.run_cli("rule", "list", "repo")
        out, code = self.run_cli("rename-repo", "repo", "moved")
        self.assertEqual((json.loads(out), code), ({"name": "moved", "prefix": "gx"}, 0))
        self.assertEqual(self.run_cli("rule", "list", "moved")[0], rules)
        self.assertEqual(modes.read_cache()["repos"], {"moved": "beads"})
        with self.server.api.db.read() as conn:
            self.assertEqual(reads.prefix_of(conn, "moved"), "gx")
            self.assertEqual([r[0] for r in conn.execute("SELECT id FROM issues WHERE prefix = 'gx'")], [bead])

    def test_rename_repo_refusals_change_nothing(self):
        self.run_cli("add-repo", "other", "ot")
        for old, new in (("nope", "moved"), ("repo", "other"), ("repo", "repo"), ("repo", "a/b"), ("repo", "")):
            with self.subTest(old=old, new=new), mock.patch.object(cli.console, "err"):
                self.assertEqual(self.run_cli("rename-repo", old, new), ("", 1))
                with self.server.api.db.read() as conn:
                    self.assertEqual([r["name"] for r in reads.repos(conn)], ["other", "repo"])

    def test_rename_repo_is_blocked_during_a_tracker_switch(self):
        self.server.api.db.write(lambda c: writes.set_setting(c, writes.TRACKER_SWITCH, '{"id": "s"}'))
        with mock.patch.object(cli.console, "err"):
            self.assertEqual(self.run_cli("rename-repo", "repo", "moved"), ("", 1))
        with self.server.api.db.read() as conn:
            self.assertEqual([r["name"] for r in reads.repos(conn)], ["repo"])

    def test_api_error_prints_the_error_and_returns_its_exit_code(self):
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "stderr", err):
            out, code = self.run_cli("add-repo", "other", "bad prefix")
        err.flush()
        self.assertEqual((out, code), ("", 1))
        self.assertIn("Error: ", err.buffer.getvalue().decode("utf-8"))

    # `bd-lite status` warns when the bd this process would run is not bd-lite's own bd.

    def make_bd(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        bd = folder / ("bd.exe" if sys.platform == "win32" else "bd")
        bd.write_text("#!/bin/sh\nprintf '%s\\n' 'bd 1.0'\n", encoding="utf-8")
        bd.chmod(0o755)
        self.assertFalse(bd.resolve().is_relative_to(Path(sys.prefix).resolve()))
        return bd

    def status_with_path(self, path):
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(str(part) for part in path)}), \
                mock.patch.object(sys, "stderr", err):
            out, code = self.run_cli("status", "--json")
        err.flush()
        return json.loads(out), err.buffer.getvalue().decode("utf-8"), code

    def test_status_does_not_warn_when_bd_lites_bd_comes_first(self):
        own = self.make_bd(settings.bin_dir())
        native = self.make_bd(self.tmp / "native")
        report, err, code = self.status_with_path([own.parent, native.parent])
        self.assertEqual((report["bd_is_bd_lite"], err, code), (True, "", 0))
        self.assertTrue(os.path.samefile(report["bd_on_path"], own))

    def test_status_warns_when_another_bd_comes_first(self):
        self.make_bd(settings.bin_dir())
        native = self.make_bd(self.tmp / "native")
        report, err, code = self.status_with_path([native.parent, settings.bin_dir()])
        self.assertEqual((report["bd_is_bd_lite"], code), (False, 0))
        self.assertIn(f"bd on PATH is {native}", err)
        self.assertIn("Restart what started before setup, since it keeps its old PATH: open shells and agent sessions.", err)

    def test_status_warns_when_bd_lites_bin_is_not_on_path(self):
        self.make_bd(settings.bin_dir())
        native = self.make_bd(self.tmp / "native")
        report, err, _ = self.status_with_path([native.parent])
        self.assertFalse(report["bd_is_bd_lite"])
        self.assertIn(str(settings.bin_dir()), err)

    def test_status_warns_when_no_bd_is_on_path(self):
        self.make_bd(settings.bin_dir())
        report, err, _ = self.status_with_path([self.tmp / "empty"])
        self.assertEqual((report["bd_on_path"], report["bd_is_bd_lite"]), (None, False))
        self.assertIn("no bd on PATH", err)

    def test_status_warns_when_bd_lites_bd_is_not_installed(self):
        native = self.make_bd(self.tmp / "native")
        report, err, _ = self.status_with_path([native.parent, settings.bin_dir()])
        self.assertFalse(report["bd_is_bd_lite"])
        self.assertIn(f"bd on PATH is {native}", err)

    @unittest.skipIf(sys.platform == "win32", "symlinks need extra rights on Windows")
    def test_status_counts_a_symlink_to_bd_lites_bd_as_bd_lites(self):
        # uv tool install puts symlinks into the bin folder on Linux
        target = self.make_bd(self.tmp / "tool-venv")
        settings.bin_dir().mkdir(parents=True, exist_ok=True)
        (settings.bin_dir() / "bd").symlink_to(target)
        report, err, _ = self.status_with_path([settings.bin_dir()])
        self.assertEqual((report["bd_is_bd_lite"], err), (True, ""))

    def test_text_status_names_bd_on_path(self):
        own = self.make_bd(settings.bin_dir())
        with mock.patch.dict(os.environ, {"PATH": str(own.parent)}):
            out, _ = self.run_cli("status")
        self.assertIn("bd_is_bd_lite: True", out)


class BdOnPathTest(TempHomeCase):
    def test_samefile_needs_no_client_probe(self):
        own = settings.bin_dir() / ("bd.exe" if sys.platform == "win32" else "bd")
        own.parent.mkdir(parents=True)
        own.write_text("")
        own.chmod(0o755)
        with mock.patch.object(setup_find, "is_bd_lite_client", side_effect=AssertionError("unexpected probe")):
            self.assertTrue(bd_path.is_bd_lite(str(own)))

    @unittest.skipIf(sys.platform == "win32", "uses a POSIX executable")
    def test_status_checks_bd_version_outside_config_bin(self):
        other = self.tmp / "bd"
        self.assertFalse(other.resolve().is_relative_to(Path(sys.prefix).resolve()))
        for version, accepted in (("bd-lite 1.2.3", True), ("bd 1.2.3", False)):
            with self.subTest(version=version):
                other.write_text(f"#!/bin/sh\nprintf '%s\\n' '{version}'\n", encoding="utf-8")
                other.chmod(0o755)
                api = mock.Mock()
                api.get.side_effect = [{"writable": True, "schema": 1, "version": "1.2.3"}, []]
                with mock.patch.object(cli.shutil, "which", side_effect=[str(other), None]), \
                        mock.patch.object(cli.console, "out") as out, mock.patch.object(cli.console, "err") as err:
                    self.assertEqual(cli._status(api, True), 0)
                self.assertEqual(json.loads(out.call_args.args[0])["bd_is_bd_lite"], accepted)
                warning = err.call_args.args[0]
                if accepted:
                    self.assertEqual(warning, "")
                else:
                    self.assertIn(f"bd on PATH is {other}", warning)
                    self.assertIn("Restart what started before setup, since it keeps its old PATH: open shells and agent sessions.", warning)
