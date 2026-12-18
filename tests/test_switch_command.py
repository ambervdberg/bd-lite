"""`bd-lite switch`: one at a time, only the repos the server knows go to beads, and a dry run writes nothing."""

import contextlib
import io
import json
import os
import time
from pathlib import Path
from unittest import mock

from bd_lite.admin import cli, switch, switch_state
from bd_lite.client import main, modes, passthrough, settings
from bd_lite.client.api import Api, ApiError, Unreachable
from bd_lite.server import backup, paths
from switch_fixtures import EXPORT, FakeBd, ServerCase, answers, free_port


def outcome_lines(out):
    """The switch's own lines, without the report a switch to tracker prints first (tested in test_switch_report)."""
    return [line for line in out if line.startswith("bd-lite")]


class SwitchCommandTest(ServerCase):
    def run_switch(self, target, bd, api=None, backup=None, *, sync=True):
        out = []
        code = switch.switch(target, api=api or self.api, bd=bd, roots=[self.repos], backup=backup, out=out.append,
                             hook_home=self.tmp, sync=sync)
        return code, outcome_lines(out)

    def last_switch(self, target, ok):
        self.progress_file.write_text(json.dumps({"target": target, "started_at": "x", "finished_at": None,
                                                  "ok": ok, "error": None, "repos": []}), encoding="utf-8")

    def saved(self):
        return json.loads(self.progress_file.read_text(encoding="utf-8"))

    def hold_lock(self):
        switch_state.lock_path().write_text(json.dumps({"pid": os.getpid(), "started": time.time()}),
                                            encoding="utf-8")

    def test_the_current_mode_is_nothing_to_do(self):
        settings.write_mode("beads")
        bd = FakeBd()
        self.assertEqual((0, ["bd-lite: already in beads mode"]), self.run_switch("beads", bd))
        self.assertEqual([], bd.calls)
        self.assertFalse(switch_state.lock_path().exists())

    def test_a_busy_lock_refuses_and_runs_no_bd(self):
        settings.write_mode("beads")
        self.hold_lock()
        bd = FakeBd()
        code, out = self.run_switch("tracker", bd)
        self.assertEqual(1, code)
        self.assertIn("a switch is already running", out[-1])
        self.assertEqual([], bd.calls)
        self.assertTrue(switch_state.lock_path().exists())

    def test_a_busy_lock_refuses_before_the_unfinished_check(self):
        settings.write_mode("tracker")
        self.last_switch("tracker", None)
        self.hold_lock()
        code, out = self.run_switch("beads", FakeBd())
        self.assertEqual(1, code)
        self.assertIn("a switch is already running", out[-1])

    def test_a_good_switch_finishes_the_progress_file_and_frees_the_lock(self):
        settings.write_mode("beads")
        code, out = self.run_switch("tracker", FakeBd({**answers("alpha"), **answers("beta")}))
        self.assertEqual((0, "bd-lite: switched 2 repos to tracker"), (code, out[-1]))
        state = self.saved()
        self.assertTrue(state["ok"])
        self.assertIsNotNone(state["finished_at"])
        self.assertFalse(switch_state.lock_path().exists())

    def test_all_to_tracker_keeps_tracker_work_and_imports_the_beads_repo(self):
        settings.write_mode("beads")
        self.seed("alpha", "al", [{"title": "Tracker-only work", "description": "Keep these edits"}])
        self.api.post("/api/admin/repos", {"name": "beta", "prefix": "be"})
        self.api.post("/api/admin/mode", {"repos": {"beta": "beads"}, "default": "beads"})
        alpha = self.api.get_text("/api/r/alpha/export", {"all": "1"})
        replaced = []
        post = self.api.post

        def watch_post(path, body):
            if path == "/api/admin/replace-repos":
                replaced.extend(repo["name"] for repo in body["repos"])
            return post(path, body)

        bd = FakeBd({**answers("alpha"), **answers("beta")})
        with mock.patch.object(self.api, "post", watch_post):
            code, out = self.run_switch("tracker", bd, sync=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.api.get_text("/api/r/alpha/export", {"all": "1"}), alpha)
        self.assertEqual(replaced, ["beta"])
        self.assertEqual(bd.verbs("alpha"), [])
        listed = self.api.get("/api/r/beta/list")
        assert isinstance(listed, list)
        self.assertEqual([item["id"] for item in listed], ["be-1"])
        self.assertEqual(self.api.get("/api/modes"), {"default": "tracker", "repos": {
            "alpha": "tracker", "beta": "tracker"}})
        self.assertEqual(settings.read_mode(), "tracker")

    def test_all_to_tracker_imports_an_unregistered_repo_even_with_a_tracker_default(self):
        settings.write_mode("tracker")
        self.seed("alpha", "al", [{"title": "Tracker-only work"}])
        bd = FakeBd(answers("beta"))

        code, out = self.run_switch("tracker", bd, sync=False)
        self.assertEqual((code, out[-1]), (0, "bd-lite: switched 1 repo to tracker"))
        self.assertEqual(bd.verbs("alpha"), [])
        self.assertEqual(self.api.get("/api/modes"), {"default": "tracker", "repos": {
            "alpha": "tracker", "beta": "tracker"}})

    def test_tracker_switch_does_not_replace_work_from_a_second_client(self):
        settings.write_mode("beads")
        self.seed("alpha", "al", [{"title": "Keep alpha"}])
        self.api.post("/api/admin/mode", {"default": "beads"})
        other_api = Api(self.api.base_url)
        other_home = self.tmp / "other-client"
        other_home.mkdir()
        post = self.api.post
        other_result = []

        def switch_beta_first(path, body):
            if not other_result:
                # The first switch has selected beta but has not yet frozen writes.
                with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(other_home)}):
                    settings.write_mode("beads")
                    other_result.append(switch.switch("tracker", api=other_api, bd=FakeBd(answers("beta")),
                                                      roots=[self.repos], repo=self.repos / "beta", sync=False,
                                                      out=lambda _: None, hook_home=self.tmp))
                other_api.post("/api/r/beta/create", {"actor": "other", "issues": [{"title": "New tracker work"}]})
            return post(path, body)

        with mock.patch.object(self.api, "post", switch_beta_first):
            code, out = self.run_switch("tracker", FakeBd(answers("beta")), sync=False)
        self.assertEqual(other_result, [0])
        listed = self.api.get("/api/r/beta/list")
        assert isinstance(listed, list)
        self.assertEqual({issue["title"] for issue in listed}, {"Plain", "New tracker work"})
        self.assertEqual(code, 1, out)
        self.assertIn("already in tracker mode", out[-1])
        self.assertTrue(self.writable())
        self.assertEqual(self.api.get("/api/modes"), {"default": "beads", "repos": {
            "alpha": "tracker", "beta": "tracker"}})

    def test_retry_after_a_crash_resumes_only_the_frozen_repos(self):
        settings.write_mode("beads")
        self.seed("alpha", "al", [{"title": "Tracker-only work"}])
        self.api.post("/api/admin/mode", {"default": "beads"})
        alpha = self.api.get_text("/api/r/alpha/export", {"all": "1"})
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        with mock.patch.object(switch.time, "sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_switch("tracker", bd, sync=False)
        self.assertFalse(self.writable())
        self.assertEqual([], self.api.get("/api/r/beta/list"))

        before = self.saved()
        with (mock.patch.object(switch_state.Progress, "set_repos", side_effect=KeyboardInterrupt),
              self.assertRaises(KeyboardInterrupt)):
            self.run_switch("tracker", bd, sync=False)
        self.assertEqual(self.saved(), before)

        code, out = self.run_switch("tracker", bd, sync=False)
        self.assertEqual((code, out[-1]), (0, "bd-lite: switched 1 repo to tracker"))
        self.assertNotEqual([], self.api.get("/api/r/beta/list"))
        self.assertEqual(alpha, self.api.get_text("/api/r/alpha/export", {"all": "1"}))
        self.assertTrue(self.writable())

    def test_retry_after_lost_finish_and_abort_replies_does_not_copy_again(self):
        settings.write_mode("beads")
        post = self.api.post

        def lose_replies(path, body):
            if path == "/api/admin/tracker-switch":
                if body["action"] == "abort":
                    raise Unreachable(self.api.base_url)
                if body["action"] == "finish":
                    post(path, body)
                    raise Unreachable(self.api.base_url)
            return post(path, body)

        with mock.patch.object(self.api, "post", lose_replies):
            code, out = self.run_switch("tracker", FakeBd({**answers("alpha"), **answers("beta")}))
        self.assertEqual(code, 1, out)
        self.assertFalse(self.saved()["ok"])
        switch_id = self.saved()["tracker_switch"]
        self.assertTrue(self.writable())
        copied = self.api.get_text("/api/r/alpha/export", {"all": "1"})

        bd = FakeBd()
        with mock.patch.object(self.api, "post", wraps=post) as posts:
            code, out = self.run_switch("tracker", bd)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.saved()["ok"])
        self.assertEqual(self.saved()["tracker_switch"], switch_id)
        self.assertEqual(self.repo_states(), [("alpha", "done"), ("beta", "done")])
        self.assertFalse(any(call.args[0] == "/api/admin/replace-repos" for call in posts.call_args_list))
        self.assertEqual(self.api.get_text("/api/r/alpha/export", {"all": "1"}), copied)
        self.assertTrue(self.writable())
        self.assertEqual(settings.read_mode(), "tracker")
        self.assertFalse(any("reconcile" in line or "cannot safely resume" in line for line in out))

    def test_lost_finish_reply_is_success_when_abort_confirms_it_finished(self):
        settings.write_mode("beads")
        post = self.api.post

        def lose_finish_reply(path, body):
            reply = post(path, body)
            if path == "/api/admin/tracker-switch" and body["action"] == "finish":
                raise Unreachable(self.api.base_url)
            return reply

        with mock.patch.object(self.api, "post", lose_finish_reply):
            code, out = self.run_switch("tracker", FakeBd({**answers("alpha"), **answers("beta")}))
        self.assertEqual(code, 0, out)
        self.assertTrue(self.saved()["ok"])
        self.assertTrue(self.saved()["tracker_switch"])
        self.assertEqual(self.repo_states(), [("alpha", "done"), ("beta", "done")])
        self.assertTrue(self.writable())
        self.assertEqual(settings.read_mode(), "tracker")
        self.assertFalse(any("Could not roll back" in line for line in out))

    def test_unknown_tracker_switch_ids_still_need_recovery_after_a_finish(self):
        path = "/api/admin/tracker-switch"
        for finished in (False, True):
            with self.subTest(finished=finished):
                if finished:
                    self.api.post(path, {"action": "begin", "id": "done", "repos": {},
                                         "default": True, "resume": False})
                    self.api.post(path, {"action": "finish", "id": "done"})
                for action in ("abort", "begin", "finish"):
                    with self.subTest(action=action), self.assertRaises(ApiError) as caught:
                        self.api.post(path, {"action": action, "id": "unknown", "repos": {},
                                             "default": True, "resume": True})
                    self.assertEqual(caught.exception.status, 409)
                    self.assertIn("cannot safely resume", caught.exception.error)
                    self.assertIn("reconcile", caught.exception.error)

    def test_finished_tracker_switch_calls_are_noops_until_a_new_begin(self):
        path = "/api/admin/tracker-switch"
        begin = {"action": "begin", "id": "done", "repos": {}, "default": True, "resume": False}
        self.assertEqual(self.api.post(path, begin), {"ok": True})
        self.assertEqual(self.api.post(path, {"action": "finish", "id": "done"}), {"ok": True})
        for body in ({**begin, "resume": True}, {"action": "finish", "id": "done"},
                     {"action": "abort", "id": "done"}):
            self.assertEqual(self.api.post(path, body), {"ok": True, "finished": True})
            self.assertTrue(self.writable())
            self.assertEqual(self.api.get("/api/modes"), {"default": "tracker", "repos": {}})

        self.api.post(path, {**begin, "id": "new"})
        with self.assertRaises(ApiError) as caught:
            self.api.post(path, {**begin, "resume": True})
        self.assertEqual(caught.exception.status, 409)
        self.assertFalse(self.writable())
        self.api.post(path, {"action": "abort", "id": "new"})
        with self.assertRaises(ApiError) as caught:
            self.api.post(path, {**begin, "id": "new", "resume": True})
        self.assertEqual(caught.exception.status, 409)

    def test_interrupted_one_repo_tracker_switch_cannot_be_given_up_without_releasing_its_freeze(self):
        settings.write_mode("beads")
        self.seed("alpha", "al", [{"title": "Keep alpha"}])
        bd = FakeBd(answers("beta"))

        def switch_beta():
            return switch.switch("tracker", api=self.api, bd=bd, roots=[self.repos], repo=self.repos / "beta",
                                 sync=False, out=lambda _: None, hook_home=self.tmp)

        with mock.patch.object(switch.time, "sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            switch_beta()
        before = self.saved()
        code, out = self.run_switch("beads", FakeBd(), sync=False)
        self.assertEqual(code, 1, out)
        self.assertIn("run it again", out[-1])
        self.assertEqual(self.saved(), before)
        self.assertFalse(self.writable())
        self.assertEqual([], self.api.get("/api/r/beta/list"))

        self.assertEqual(switch_beta(), 0)
        self.assertTrue(self.writable())
        self.assertNotEqual([], self.api.get("/api/r/beta/list"))

    def test_second_client_does_not_count_an_in_flight_tracker_switch_as_done(self):
        bd = FakeBd(answers("beta"))
        with mock.patch.object(switch.time, "sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            switch.switch("tracker", api=self.api, bd=bd, roots=[self.repos], repo=self.repos / "beta",
                          sync=False, out=lambda _: None, hook_home=self.tmp)
        self.assertEqual(self.api.get("/api/r/beta/list"), [])
        self.assertFalse(self.writable())

        other_home = self.tmp / "other-client"
        other_home.mkdir()
        other_api = Api(self.api.base_url)
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(other_home)}):
            for roots, repo in (([], None), ([self.repos], self.repos / "beta")):
                with self.subTest(repo=repo):
                    out = []
                    code = switch.switch("tracker", api=other_api, bd=FakeBd(), roots=roots, repo=repo,
                                         sync=False, out=out.append, hook_home=self.tmp)
                    self.assertEqual(code, 1, out)
                    self.assertIn("switch to tracker is", out[-1])

    def test_default_only_tracker_switch_rolls_back_if_local_mode_write_fails(self):
        self.api.post("/api/admin/writable", {"writable": True})
        self.api.post("/api/admin/mode", {"default": "beads"})
        settings.write_mode("beads")
        out = []
        with mock.patch.object(settings, "write_mode", side_effect=OSError("cannot write mode")):
            code = switch.switch("tracker", api=self.api, bd=FakeBd(), roots=[], out=out.append, hook_home=self.tmp)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.api.get("/api/modes"), {"default": "beads", "repos": {}})
        self.assertEqual(settings.read_mode(), "beads")
        self.assertTrue(self.writable())

    def test_tracker_switch_cannot_release_another_clients_beads_freeze(self):
        self.seed("alpha", "al", [{"title": "Keep alpha"}])
        settings.write_mode("tracker")
        other_api = Api(self.api.base_url)
        other_home = self.tmp / "other-client"
        other_home.mkdir()
        bd = FakeBd()
        attempts = []

        def import_alpha(args, cwd, input_text=None):
            if args[:2] == ["import", "-"] and not attempts:
                # Another client tries a default-only switch, then a repo copy, after alpha was exported.
                with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(other_home)}):
                    for roots, repo in (([], None), ([self.repos], self.repos / "beta")):
                        settings.write_mode("beads")
                        attempts.append(switch.switch("tracker", api=other_api, bd=FakeBd(answers("beta")),
                                                      roots=roots, repo=repo, sync=False, out=lambda _: None,
                                                      hook_home=self.tmp))
                self.assertFalse(self.writable(), "the tracker switch released the beads freeze")
                with self.assertRaises(ApiError) as caught:
                    other_api.post("/api/r/alpha/create", {"actor": "other", "issues": [{"title": "Late work"}]})
                self.assertEqual(caught.exception.status, 409)
            return bd(args, cwd, input_text)

        code = switch.switch("beads", api=self.api, bd=import_alpha, roots=[self.repos], repo=self.repos / "alpha",
                             sync=False, out=lambda _: None, hook_home=self.tmp)
        self.assertEqual(attempts, [1, 1])
        self.assertEqual(code, 0)
        self.assertTrue(self.writable())
        self.assertEqual(self.api.get("/api/modes"), {"default": "tracker", "repos": {"alpha": "beads"}})

    def test_failed_tracker_copy_restores_prior_defaults_even_after_retry(self):
        self.seed("alpha", "al", [{"title": "Keep alpha"}])
        self.api.post("/api/admin/repos", {"name": "beta", "prefix": "be"})
        self.api.post("/api/admin/mode", {"repos": {"beta": "beads"}, "default": "tracker"})
        settings.write_mode("tracker")
        bd = FakeBd(answers("beta"))
        with mock.patch.object(switch.time, "sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_switch("tracker", bd, sync=False)

        locked_modes = self.api.get("/api/modes")
        self.assertEqual(locked_modes, {"default": "tracker", "repos": {"alpha": "tracker", "beta": "tracker"}})
        post = self.api.post

        def refuse_copy(path, body):
            if path == "/api/admin/replace-repos":
                # Send an invalid export to the real server, which rolls back the copy.
                body["repos"][0]["issues_jsonl"] = "not json"
            return post(path, body)

        with mock.patch.object(self.api, "post", refuse_copy):
            code, out = self.run_switch("tracker", bd, sync=False)
        self.assertEqual(code, 1, out)
        self.assertEqual(settings.read_mode(), "tracker")
        self.assertEqual(self.api.get("/api/modes"), {"default": "tracker", "repos": {
            "alpha": "tracker", "beta": "beads"}})
        self.assertTrue(self.writable())

    def test_a_legacy_interrupted_switch_cannot_replace_tracker_repos(self):
        self.seed("alpha", "al", [{"title": "Tracker-only work"}])
        self.api.post("/api/admin/writable", {"writable": False})
        progress = switch_state.Progress(self.progress_file, "tracker")
        progress.set_repos(["alpha", "beta"])
        alpha = self.api.get_text("/api/r/alpha/export", {"all": "1"})

        code, out = self.run_switch("tracker", FakeBd({**answers("alpha"), **answers("beta")}), sync=False)
        self.assertEqual(code, 1, out)
        self.assertIn("cannot safely resume", out[-1])
        self.assertEqual(alpha, self.api.get_text("/api/r/alpha/export", {"all": "1"}))
        self.assertFalse(self.writable())

    def test_retry_after_writes_were_reopened_does_not_skip_or_replace_pending_work(self):
        self.check_retry_after_reopening_writes(refreeze=False)

    def test_refreezing_writes_does_not_make_an_interrupted_switch_safe_to_retry(self):
        self.check_retry_after_reopening_writes(refreeze=True)

    def check_retry_after_reopening_writes(self, *, refreeze):
        settings.write_mode("beads")
        self.seed("alpha", "al", [{"title": "Keep alpha"}])
        self.api.post("/api/admin/mode", {"default": "beads"})
        bd = FakeBd(answers("beta"))
        with mock.patch.object(switch.time, "sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_switch("tracker", bd, sync=False)
        self.assertEqual([], self.api.get("/api/r/beta/list"))

        other_api = Api(self.api.base_url)
        other_api.post("/api/admin/writable", {"writable": True})
        other_api.post("/api/r/beta/create", {"actor": "other", "issues": [{"title": "New tracker work"}]})
        if refreeze:
            other_api.post("/api/admin/writable", {"writable": False})
        code, out = self.run_switch("tracker", bd, sync=False)
        self.assertEqual(code, 1, out)
        self.assertIn("cannot safely resume", out[-1])
        self.assertIn("RESTORE.md", out[-1])
        self.assertFalse(self.saved()["ok"])
        self.assertEqual(self.writable(), not refreeze)
        listed = self.api.get("/api/r/beta/list")
        assert isinstance(listed, list)
        self.assertEqual([issue["title"] for issue in listed], ["New tracker work"])

    def test_to_beads_takes_only_the_repos_the_server_knows(self):
        self.seed("alpha", "al", [{"title": "Plain"}])
        settings.write_mode("tracker")
        bd = FakeBd()
        self.assertEqual(0, self.run_switch("beads", bd)[0])
        self.assertEqual([], [verb for verb in bd.verbs("beta") if verb != "config get"])
        self.assertEqual([("alpha", "done")], self.repo_states())

    def test_a_repo_in_bd_lite_but_not_under_the_roots_stops_before_writes_go_off(self):
        self.seed("alpha", "al", [{"title": "Plain"}])
        self.seed("gamma", "ga", [{"title": "Elsewhere"}])
        settings.write_mode("tracker")
        bd = FakeBd()
        code, out = self.run_switch("beads", bd)
        self.assertEqual((1, "bd-lite switch beads failed: in bd-lite but not under the roots: gamma"), (code, out[-1]))
        self.assertEqual([], [verb for repo in ("alpha", "beta") for verb in bd.verbs(repo) if verb != "config get"])
        self.assertTrue(self.writable())
        self.assertEqual("tracker", settings.read_mode())

    def test_a_failed_push_is_printed_as_a_warning_and_the_switch_finishes(self):
        self.seed("alpha", "al", [{"title": "Plain"}])
        settings.write_mode("tracker")
        code, out = self.run_switch("beads", FakeBd({("alpha", "dolt push"): (1, "", "fatal: no auth\n")}))
        self.assertEqual((0, "bd-lite: switched 1 repo to beads"), (code, out[-1]))
        self.assertEqual("bd-lite: warning: alpha: push failed: fatal: no auth. The local Dolt DB has the data, "
                         "and the next push sends it.", out[-2])
        self.assertTrue(self.saved()["ok"])

    def test_a_dead_server_names_the_restore_runbook_and_keeps_the_mode(self):
        settings.write_mode("tracker")
        code, out = self.run_switch("beads", FakeBd(), api=Api(f"http://127.0.0.1:{free_port()}"))
        self.assertEqual(1, code)
        self.assertIn("RESTORE.md", out[-1])
        self.assertIn("bd-lite switch beads --from-backup", out[-1])
        self.assertEqual("tracker", settings.read_mode())
        self.assertFalse(self.saved()["ok"])
        self.assertFalse(switch_state.lock_path().exists())

    def make_backup(self):
        folder = self.root / "server" / "backups" / "2030-01-09"
        folder.mkdir(parents=True)
        (folder / "alpha.jsonl").write_text(EXPORT, encoding="utf-8")
        return folder

    def test_from_a_backup_a_dead_server_is_no_problem(self):
        settings.write_mode("tracker")
        folder = self.make_backup()
        # After the import beads holds what the backup held, so the check after it passes.
        bd = FakeBd({("alpha", "export --all"): (0, EXPORT, "")})
        code, out = self.run_switch("beads", bd, api=Api(f"http://127.0.0.1:{free_port()}"), backup=folder)
        self.assertEqual((0, "bd-lite: switched 1 repo to beads"), (code, out[-1]))
        self.assertIn("import -", bd.verbs("alpha"))
        self.assertEqual([], [verb for verb in bd.verbs("beta") if verb != "config get"])
        self.assertEqual("beads", settings.read_mode())

    def test_restore_reads_the_previous_day_while_a_backup_is_between_renames(self):
        folder = self.make_backup()
        staged = folder.with_name("staged")
        staged.mkdir()
        rename = Path.rename
        bd = FakeBd()
        results = []

        def restore_during_rename(path, target):
            result = rename(path, target)
            if path == folder:
                self.assertFalse(folder.exists())
                results.append(self.run_switch("beads", bd, api=Api(f"http://127.0.0.1:{free_port()}"),
                                               backup=folder, sync=False))
            return result

        with mock.patch.object(Path, "rename", restore_during_rename):
            backup._replace_snapshot(staged, folder)
        self.assertEqual(results, [(0, ["bd-lite: switched 1 repo to beads"])])
        self.assertIn("import -", bd.verbs("alpha"))

    def test_restore_finds_the_last_good_day_after_interrupted_publish(self):
        folder = self.make_backup()
        older = folder.with_name("2030-01-08")
        older.mkdir()
        staged = folder.with_name("staged")
        staged.mkdir()
        rename = Path.rename

        def interrupt_after_moving_day(path, target):
            result = rename(path, target)
            if path == folder:
                raise KeyboardInterrupt
            return result

        with mock.patch.object(Path, "rename", interrupt_after_moving_day), self.assertRaises(KeyboardInterrupt):
            backup._replace_snapshot(staged, folder)
        self.assertFalse(folder.exists())
        newest = switch.newest_backup(folder.parent)
        self.assertEqual(newest, folder)
        bd = FakeBd()
        code, out = self.run_switch("beads", bd, api=Api(f"http://127.0.0.1:{free_port()}"), backup=newest, sync=False)
        self.assertEqual(code, 0, out)
        self.assertIn("import -", bd.verbs("alpha"))

    def test_a_missing_backup_is_not_an_empty_restore(self):
        self.api.post("/api/admin/writable", {"writable": True})
        settings.write_mode("tracker")
        code, out = self.run_switch("beads", FakeBd(), backup=self.tmp / "missing", sync=False)
        self.assertEqual(code, 1, out)
        self.assertIn("backup folder", out[-1])
        self.assertEqual(settings.read_mode(), "tracker")
        self.assertTrue(self.writable())

    def offline_client(self, age):
        root = self.repos / "alpha"
        (root / ".git").mkdir(exist_ok=True)
        offline = Api(f"http://127.0.0.1:{free_port()}")
        native = self.root / "bd.exe"
        native.touch()
        (settings.config_home() / "config.json").write_text(
            json.dumps({"server_url": offline.base_url, "real_bd": str(native)}), encoding="utf-8")
        settings.write_mode("tracker")
        modes.cache_path().write_text(json.dumps({"fetched_at": time.time() - age, "server_url": offline.base_url,
                                                "default": "tracker", "repos": {"alpha": "tracker"}}),
                                      encoding="utf-8")
        return offline, native, ["-C", str(root), "list"]

    def test_offline_backup_recovery_hands_bd_to_native_with_a_fresh_or_expired_cache(self):
        folder = self.make_backup()
        for default in ("tracker", "beads"):
            for age in (0, modes.CACHE_SECONDS + 1):
                with self.subTest(default=default, cache_age=age):
                    offline, native, argv = self.offline_client(age)
                    settings.write_mode(default)
                    bd = FakeBd()
                    code, out = self.run_switch("beads", bd, api=offline, backup=folder, sync=False)
                    self.assertEqual(code, 0, out)
                    self.assertIn("import -", bd.verbs("alpha"))
                    with mock.patch.object(passthrough, "run_real_bd", return_value=7) as run_native:
                        self.assertEqual(main.main(argv), 7)
                    run_native.assert_called_once_with(argv, str(native))

    def test_failed_offline_backup_recovery_keeps_bd_in_tracker_mode(self):
        offline, _, argv = self.offline_client(modes.CACHE_SECONDS + 1)
        folder = self.make_backup()
        bd = FakeBd({("alpha", "import -"): (1, "", "import failed")})
        code, out = self.run_switch("beads", bd, api=offline, backup=folder, sync=False)
        self.assertEqual(code, 1, out)
        self.assertIn("import failed", out[-1])
        self.assertEqual(settings.read_mode(), "tracker")
        cache = modes.read_cache()
        assert cache is not None
        self.assertEqual(cache["repos"], {"alpha": "tracker"})
        with (mock.patch.object(passthrough, "run_real_bd", return_value=7) as run_native,
              contextlib.redirect_stderr(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as err):
            self.assertEqual(main.main(argv), 1)
        run_native.assert_not_called()
        self.assertIn(b"server not reachable", err.buffer.getvalue())

    def test_failed_offline_mode_write_keeps_bd_on_the_cached_tracker_route(self):
        offline, _, argv = self.offline_client(modes.CACHE_SECONDS + 1)
        settings.write_mode("beads")
        folder = self.make_backup()
        bd = FakeBd()
        with mock.patch.object(settings, "write_mode", side_effect=OSError("cannot write mode")):
            code, out = self.run_switch("beads", bd, api=offline, backup=folder, sync=False)
        self.assertEqual(code, 1, out)
        self.assertIn("cannot write mode", out[-1])
        self.assertIn("import -", bd.verbs("alpha"))
        with (mock.patch.object(passthrough, "run_real_bd", return_value=7) as run_native,
              contextlib.redirect_stderr(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as err):
            self.assertEqual(main.main(argv), 1)
        run_native.assert_not_called()
        self.assertIn(b"server not reachable", err.buffer.getvalue())

    def test_a_delayed_tracker_cache_save_cannot_undo_offline_restore(self):
        offline, native, argv = self.offline_client(0)
        self.seed("alpha", "al", [{"title": "Plain"}])
        folder = self.make_backup()
        get = self.api.get

        def delay_server_reply(path):
            answer = get(path)
            code, out = self.run_switch("beads", FakeBd(), api=offline, backup=folder, sync=False)
            self.assertEqual(code, 0, out)
            return answer

        # This is the same URL as the next bd call, but the reply was read before the server went away.
        with mock.patch.object(offline, "get", delay_server_reply):
            modes.fetch(offline)
        with mock.patch.object(passthrough, "run_real_bd", return_value=7) as run_native:
            self.assertEqual(main.main(argv), 7)
        run_native.assert_called_once_with(argv, str(native))

    def test_offline_handoff_does_not_depend_on_unlinking_the_live_cache(self):
        offline, native, argv = self.offline_client(0)
        cache = modes.cache_path()
        data = json.loads(cache.read_text(encoding="utf-8"))
        data["server_url"] = self.api.base_url
        cache.write_text(json.dumps(data), encoding="utf-8")
        folder = self.make_backup()
        unlink = Path.unlink

        def refuse_cache_unlink(path, *args, **kwargs):
            if path == cache:
                raise PermissionError("cannot unlink modes.json")
            return unlink(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", refuse_cache_unlink):
            code, out = self.run_switch("beads", FakeBd(), api=offline, backup=folder, sync=False)
        self.assertEqual(code, 0, out)
        with mock.patch.object(passthrough, "run_real_bd", return_value=7) as run_native:
            self.assertEqual(main.main(argv), 7)
        run_native.assert_called_once_with(argv, str(native))

    def test_from_a_backup_with_a_reachable_server_writes_go_off(self):
        self.seed("alpha", "al", [{"title": "Plain"}])
        settings.write_mode("tracker")
        folder = self.make_backup()
        bd = FakeBd({("alpha", "export --all"): (0, EXPORT, "")})
        self.assertEqual(0, self.run_switch("beads", bd, backup=folder)[0])
        self.assertFalse(self.writable())

    def test_backup_restore_owns_the_freeze_during_import(self):
        self.seed("alpha", "al", [{"title": "Plain"}])
        settings.write_mode("tracker")
        folder = self.make_backup()
        bd = FakeBd()
        other_home = self.tmp / "other-client"
        other_home.mkdir()
        other_api = Api(self.api.base_url)
        attempts = []

        def import_alpha(args, cwd, input_text=None):
            if args[:2] == ["import", "-"] and not attempts:
                with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": str(other_home)}):
                    settings.write_mode("beads")
                    attempts.append(switch.switch("tracker", api=other_api, bd=FakeBd(), roots=[],
                                                  out=lambda _: None, hook_home=self.tmp))
                self.assertFalse(self.writable())
                with self.assertRaises(ApiError) as caught:
                    other_api.post("/api/r/alpha/create", {"actor": "other", "issues": [{"title": "Late work"}]})
                self.assertEqual(caught.exception.status, 409)
            return bd(args, cwd, input_text)

        code, out = self.run_switch("beads", import_alpha, backup=folder, sync=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(attempts, [1])
        self.assertFalse(self.writable())

    def test_a_failed_switch_says_so_and_keeps_the_mode(self):
        settings.write_mode("beads")
        bd = FakeBd({**answers("alpha"), **answers("beta"), ("beta", "dolt pull"): (1, "", "fatal: no auth\n")})
        code, out = self.run_switch("tracker", bd)
        self.assertEqual((1, "bd-lite switch tracker failed: beta: bd dolt pull failed: fatal: no auth"),
                         (code, out[-1]))
        self.assertEqual("beads", settings.read_mode())

    def test_an_unfinished_switch_refuses_the_other_way(self):
        # A switch to tracker that died wrote the mode first, so beads may lack what agents wrote since.
        settings.write_mode("tracker")
        self.last_switch("tracker", None)
        bd = FakeBd()
        self.assertEqual((1, ["bd-lite: the last switch to tracker did not finish, run it again"]),
                         self.run_switch("beads", bd))
        self.assertEqual([], bd.calls)
        self.assertFalse(switch_state.lock_path().exists())

    def test_an_unfinished_switch_runs_again_though_the_mode_already_says_so(self):
        settings.write_mode("tracker")
        self.last_switch("tracker", False)
        code, out = self.run_switch("tracker", FakeBd({**answers("alpha"), **answers("beta")}))
        self.assertEqual((0, "bd-lite: switched 2 repos to tracker"), (code, out[-1]))
        self.assertTrue(self.writable())

    def test_an_unfinished_beads_switch_is_given_up_when_tracker_is_asked_and_the_mode_is_tracker(self):
        # A switch to beads that died left writes off and the mode on tracker.
        self.api.post("/api/admin/writable", {"writable": False})
        settings.write_mode("tracker")
        self.last_switch("beads", None)
        bd = FakeBd()
        self.assertEqual((0, ["bd-lite: given up, staying in tracker"]), self.run_switch("tracker", bd))
        self.assertEqual([], bd.calls)
        self.assertTrue(self.writable())
        state = self.saved()
        self.assertEqual((True, "given up, staying in tracker"), (state["ok"], state["error"]))
        self.assertIsNotNone(state["finished_at"])
        self.assertFalse(switch_state.lock_path().exists())

    def test_an_unfinished_tracker_switch_is_given_up_when_beads_is_asked_and_the_mode_is_beads(self):
        settings.write_mode("beads")
        self.last_switch("tracker", False)
        bd = FakeBd()
        self.assertEqual((0, ["bd-lite: given up, staying in beads"]), self.run_switch("beads", bd))
        self.assertEqual([], bd.calls)
        self.assertEqual("given up, staying in beads", self.saved()["error"])
        self.assertTrue(self.saved()["ok"])


class BackupFolderTest(ServerCase):
    def test_the_newest_dated_folder_is_the_default(self):
        root = switch.backups_root()
        self.assertEqual(self.root / "server" / "backups", root)
        self.assertIsNone(switch.newest_backup(root))
        for name in ("2030-01-08", "2030-01-09", "notes"):
            (root / name).mkdir(parents=True)
        self.assertEqual(root / "2030-01-09", switch.newest_backup(root))

    def test_the_admin_copy_of_the_rule_equals_the_servers(self):
        self.assertEqual(paths.backups_dir(), switch.backups_root())


class DryRunTest(ServerCase):
    def test_counts_both_sides_marks_a_difference_and_writes_nothing(self):
        self.seed("alpha", "al", [{"title": "Only one"}])
        settings.write_mode("tracker")
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        out = []
        self.assertEqual(0, switch.dry_run(self.api, bd, [self.repos], out=out.append))
        alpha = [row for row in out if row.startswith("alpha")]
        self.assertEqual(2, len(alpha))
        self.assertIn("differs", alpha[1])
        self.assertTrue(any(row.startswith("beta") and "not in bd-lite" in row for row in out))
        self.assertEqual({"config get", "export --all", "events export"},
                         {verb for repo in ("alpha", "beta") for verb in bd.verbs(repo)})
        self.assertEqual(["alpha"], [repo["name"] for repo in self.api.get("/api/repos")])
        self.assertEqual("tracker", settings.read_mode())


class OneRepoSwitchTest(ServerCase):
    def run_switch(self, target, bd, repo=None, roots=None):
        out = []
        code = switch.switch(target, api=self.api, bd=bd, roots=roots or [], repo=repo, out=out.append,
                             hook_home=self.tmp)
        return code, outcome_lines(out)

    def test_one_repo_to_tracker_and_back_leaves_the_others_and_the_default(self):
        settings.write_mode("beads")
        self.api.post("/api/admin/mode", {"default": "beads"})
        bd = FakeBd(answers("alpha"))
        self.assertEqual((0, ["bd-lite: switched 1 repo to tracker"]), self.run_switch("tracker", bd, self.repos / "alpha"))
        self.assertEqual({"default": "beads", "repos": {"alpha": "tracker"}}, self.api.get("/api/modes"))
        self.assertEqual("beads", settings.read_mode())
        self.assertNotIn("beta", [name for name, _, _ in bd.calls])
        self.assertEqual((0, ["bd-lite: alpha is already in tracker mode"]),
                         self.run_switch("tracker", FakeBd(), self.repos / "alpha"))
        back = FakeBd()
        self.assertEqual((0, ["bd-lite: switched 1 repo to beads"]), self.run_switch("beads", back, self.repos / "alpha"))
        self.assertEqual({"default": "beads", "repos": {"alpha": "beads"}}, self.api.get("/api/modes"))
        self.assertIn("import -", back.verbs("alpha"))
        self.assertTrue(self.writable())

    def test_one_repo_without_a_beads_database_cannot_go_to_tracker(self):
        (self.root / "plain").mkdir()
        code, out = self.run_switch("tracker", FakeBd(), self.root / "plain")
        self.assertEqual(1, code)
        self.assertIn("plain: no beads database in", out[-1])
        self.assertEqual({}, self.api.get("/api/modes")["repos"])

    def test_one_repo_bd_lite_does_not_hold_cannot_go_to_beads(self):
        code, out = self.run_switch("beads", FakeBd(), self.repos / "alpha")
        self.assertEqual((1, "bd-lite switch beads failed: alpha: not in bd-lite, nothing to switch to beads"),
                         (code, out[-1]))

    def test_a_repo_born_in_bd_lite_goes_to_beads_with_bd_init(self):
        born = self.root / "repos" / "gamma"
        born.mkdir()
        self.seed("gamma", "gx", [{"title": "Born here"}])
        bd = FakeBd()
        code, out = self.run_switch("beads", bd, born)
        self.assertEqual(0, code, out)
        self.assertEqual(["init", "--prefix", "gx", "--actor", switch.ACTOR], bd.calls[0][1])
        self.assertNotIn("config get issue_prefix", [" ".join(args[:3]) for _, args, _ in bd.calls])

    def test_all_to_beads_finds_a_born_repo_under_the_roots(self):
        settings.write_mode("tracker")
        (self.root / "repos" / "gamma").mkdir()
        self.seed("gamma", "gx", [{"title": "Born here"}])
        self.seed("alpha", "al", [{"title": "Plain"}])
        bd = FakeBd()
        code, out = self.run_switch("beads", bd, roots=[self.repos])
        self.assertEqual((0, "bd-lite: switched 2 repos to beads"), (code, out[-1]))
        self.assertEqual(["init", "--prefix", "gx", "--actor", switch.ACTOR],
                         [args for name, args, _ in bd.calls if name == "gamma"][0])
        self.assertEqual({"default": "beads", "repos": {"alpha": "beads", "gamma": "beads"}}, self.api.get("/api/modes"))

    def test_all_runs_when_the_mode_file_says_target_but_a_repo_does_not(self):
        settings.write_mode("tracker")
        self.seed("alpha", "al", [{"title": "Plain"}])
        self.api.post("/api/admin/mode", {"repos": {"alpha": "beads"}})
        bd = FakeBd(answers("alpha"))
        code, out = self.run_switch("tracker", bd, roots=[self.repos])
        self.assertEqual(0, code, out)
        self.assertIn("export --all", bd.verbs("alpha"))


class CliTest(ServerCase):
    def write_config(self, **config):
        (self.root / "client" / "config.json").write_text(json.dumps(config), encoding="utf-8")

    def real_bd(self):
        """A file where real_bd points, since the switch checks the beads bd exists."""
        path = self.root / "bd.exe"
        path.write_text("", encoding="utf-8")
        return str(path)

    def test_an_unknown_target_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["switch", "sideways", "--all"])
        self.assertEqual(2, caught.exception.code)

    def test_repo_or_all_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["switch", "tracker"])
        self.assertEqual(2, caught.exception.code)

    def test_without_real_bd_the_switch_says_where_to_set_it(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(switch, "switch") as run:
            self.assertEqual(1, cli.main(["switch", "beads", "--all", "--roots", str(self.repos)]))
        self.assertIn("no beads bd: real_bd is not set or missing", err.getvalue())
        self.assertIn("bd-lite init-config --real-bd <path to the beads bd>", err.getvalue())
        run.assert_not_called()

    def test_a_real_bd_that_is_gone_refuses_before_anything_changes(self):
        self.write_config(server_url=self.api.base_url, real_bd=str(self.root / "gone.exe"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(switch, "switch") as run:
            self.assertEqual(1, cli.main(["switch", "beads", "--repo", str(self.repos / "alpha")]))
        self.assertIn("no beads bd", err.getvalue())
        run.assert_not_called()

    def test_the_command_passes_the_roots_and_no_sync(self):
        self.write_config(server_url="http://127.0.0.1:1", real_bd=self.real_bd())
        with mock.patch.object(switch, "switch", return_value=0) as run, \
                mock.patch.object(cli, "_flip_native_readonly") as flip:
            self.assertEqual(0, cli.main(["switch", "tracker", "--all", "--roots", str(self.repos), "--no-sync", "--yes"]))
        self.assertEqual("tracker", run.call_args.args[0])
        self.assertEqual([self.repos], run.call_args.kwargs["roots"])
        self.assertIsNone(run.call_args.kwargs["repo"])
        self.assertFalse(run.call_args.kwargs["sync"])
        self.assertIsNone(run.call_args.kwargs["backup"])
        flip.assert_called_once_with("tracker")

    def test_one_repo_passes_its_folder_and_leaves_native_readonly(self):
        self.write_config(server_url="http://127.0.0.1:1", real_bd=self.real_bd())
        with mock.patch.object(switch, "switch", return_value=0) as run, \
                mock.patch.object(cli, "_flip_native_readonly") as flip:
            self.assertEqual(0, cli.main(["switch", "tracker", "--repo", str(self.repos / "alpha"), "--yes"]))
        self.assertEqual(self.repos / "alpha", run.call_args.kwargs["repo"])
        flip.assert_not_called()

    def test_tracker_without_a_terminal_needs_yes(self):
        self.write_config(server_url="http://127.0.0.1:1", real_bd=self.real_bd())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(cli.sys.stdin, "isatty", return_value=False), \
                mock.patch.object(switch, "switch") as run:
            self.assertEqual(1, cli.main(["switch", "tracker", "--repo", str(self.repos / "alpha")]))
        self.assertIn("pass --yes", err.getvalue())
        run.assert_not_called()

    def test_tracker_in_a_terminal_asks_and_yes_does_not(self):
        self.write_config(server_url="http://127.0.0.1:1", real_bd=self.real_bd())
        folder = str(self.repos / "alpha")
        with mock.patch.object(switch, "switch", return_value=0) as run, \
                mock.patch.object(cli.sys.stdin, "isatty", return_value=True):
            cli.main(["switch", "tracker", "--repo", folder])
            self.assertIs(cli._ask_go_on, run.call_args.kwargs["go_on"])
            cli.main(["switch", "tracker", "--repo", folder, "--yes"])
            self.assertIs(switch.go_on_always, run.call_args.kwargs["go_on"])
        with mock.patch("builtins.input", return_value=" Y "):
            self.assertTrue(cli._ask_go_on())
        with mock.patch("builtins.input", return_value=""):
            self.assertFalse(cli._ask_go_on())

    def test_a_repo_folder_that_does_not_exist_refuses(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(switch, "switch") as run:
            self.assertEqual(1, cli.main(["switch", "tracker", "--repo", str(self.root / "nope")]))
        self.assertIn("no folder at", err.getvalue())
        run.assert_not_called()

    def test_all_with_no_roots_says_how_to_set_them(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.dict(os.environ, {"BD_LITE_ROOTS": ""}), \
                mock.patch.object(switch, "switch") as run:
            self.assertEqual(1, cli.main(["switch", "tracker", "--all"]))
        self.assertIn("bd-lite init-config --roots", err.getvalue())
        run.assert_not_called()

    def test_from_backup_without_a_folder_takes_the_newest(self):
        self.write_config(real_bd=self.real_bd())
        newest = self.root / "server" / "backups" / "2030-01-09"
        newest.mkdir(parents=True)
        with mock.patch.object(switch, "switch", return_value=0) as run, mock.patch.object(cli, "_flip_native_readonly"):
            self.assertEqual(0, cli.main(["switch", "beads", "--all", "--roots", str(self.repos), "--from-backup"]))
        self.assertEqual(newest, run.call_args.kwargs["backup"])

    def test_from_backup_only_goes_to_beads(self):
        self.write_config(real_bd=self.real_bd())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(switch, "switch") as run:
            self.assertEqual(2, cli.main(["switch", "tracker", "--all", "--from-backup"]))
        self.assertIn("--from-backup only works with beads", err.getvalue())
        run.assert_not_called()

    def test_tracker_without_real_bd_and_without_beads_repos(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.write_config(server_url=self.api.base_url)
        settings.write_mode("beads")
        with mock.patch.object(cli, "run_bd") as run, mock.patch.object(cli, "_flip_native_readonly"):
            self.assertEqual(0, cli.main(["switch", "tracker", "--all", "--roots", str(empty), "--yes"]))
        run.assert_not_called()
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())

    def test_tracker_without_real_bd_and_with_beads_repo_refuses(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(cli, "run_bd") as run:
            self.assertEqual(1, cli.main(["switch", "tracker", "--all", "--roots", str(self.repos)]))
        self.assertIn("no beads bd", err.getvalue())
        run.assert_not_called()
