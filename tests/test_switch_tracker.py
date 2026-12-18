"""Switch to tracker: read every repo first, then copy them all into bd-lite in one call, then turn writes on."""

from unittest import mock

from bd_lite.admin import switch, switch_state
from bd_lite.client import settings
from switch_fixtures import FakeBd, ServerCase, answers


class ToTrackerTest(ServerCase):
    def setUp(self):
        super().setUp()
        settings.write_mode("beads")
        self.found = switch.find_repos([self.repos], FakeBd())

    def run_switch(self, bd):
        progress = switch_state.Progress(self.progress_file, "tracker")
        progress.set_repos([repo.name for repo in self.found])
        switch.to_tracker(self.api, self.found, bd, progress)

    def test_every_repo_is_pulled_read_and_copied_in_then_writes_go_on(self):
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        self.run_switch(bd)
        self.assertEqual(["dolt remote", "dolt pull", "export --all", "events export"], bd.verbs("alpha"))
        self.assertEqual("tracker", settings.read_mode())
        self.assertTrue(self.writable())
        self.assertEqual([{"name": "alpha", "prefix": "al"}, {"name": "beta", "prefix": "be"}],
                         sorted(self.api.get("/api/repos"), key=lambda repo: repo["name"]))
        listed = self.api.get("/api/r/alpha/list", {"all": "1", "include_ephemeral": "1", "limit": "0"})
        self.assertEqual(["al-1", "al-wisp-2"], sorted(item["id"] for item in listed))
        self.assertEqual(1, len(self.api.get("/api/r/alpha/events")))
        self.assertEqual([("alpha", "done"), ("beta", "done")], self.repo_states())
        self.assertEqual({"default": "tracker", "repos": {"alpha": "tracker", "beta": "tracker"}},
                         self.api.get("/api/modes"))

    def test_a_failed_copy_puts_the_server_modes_back_to_beads(self):
        self.api.post("/api/admin/repos", {"name": "alpha", "prefix": "al"})
        self.api.post("/api/admin/mode", {"repos": {"alpha": "beads"}, "default": "beads"})
        broken = FakeBd({**answers("alpha"), **answers("beta"), ("beta", "export --all"): (0, "not json\n", "")})
        with self.assertRaises(switch.SwitchError):
            self.run_switch(broken)
        self.assertEqual({"default": "beads", "repos": {"alpha": "beads", "beta": "beads"}}, self.api.get("/api/modes"))
        # The modes say beads again, so the other repos may write.
        self.assertTrue(self.writable())

    def test_the_mode_says_tracker_while_the_copy_runs_so_bd_writes_get_the_retry_message(self):
        # In beads mode a write during the copy would land in Dolt after its export and be lost.
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        seen = []

        def spy(args, cwd, input_text=None, timeout=None):
            seen.append(settings.read_mode())
            return bd(args, cwd, input_text)

        self.run_switch(spy)
        self.assertEqual({"tracker"}, set(seen))

    def test_a_repo_with_no_remote_is_not_pulled_and_still_lands(self):
        bd = FakeBd({**answers("alpha"), **answers("beta"), ("alpha", "dolt remote"): (0, "No remotes configured.\n", "")})
        self.run_switch(bd)
        self.assertEqual(["dolt remote", "export --all", "events export"], bd.verbs("alpha"))
        self.assertEqual(1, len(self.api.get("/api/r/alpha/events")))

    def test_a_failed_pull_changes_nothing_on_the_server(self):
        bd = FakeBd({**answers("alpha"), **answers("beta"), ("beta", "dolt pull"): (1, "", "fatal: no auth\n")})
        with self.assertRaises(switch.SwitchError) as caught:
            self.run_switch(bd)
        self.assertEqual("beta: bd dolt pull failed: fatal: no auth", str(caught.exception))
        self.assertEqual([], self.api.get("/api/r/alpha/list", {"all": "1"}))
        self.assertEqual({"default": "tracker", "repos": {"alpha": "beads", "beta": "beads"}}, self.api.get("/api/modes"))
        self.assertEqual("beads", settings.read_mode())
        self.assertTrue(self.writable())
        self.assertEqual([("alpha", "waiting"), ("beta", "failed")], self.repo_states())

    def test_a_rerun_after_a_failed_copy_finishes_and_adds_no_event_twice(self):
        broken = FakeBd({**answers("alpha"), **answers("beta"), ("beta", "export --all"): (0, "not json\n", "")})
        with self.assertRaises(switch.SwitchError):
            self.run_switch(broken)
        self.assertEqual("beads", settings.read_mode())
        self.assertEqual([], self.api.get("/api/r/alpha/list", {"all": "1"}))
        self.assertEqual([("alpha", "failed"), ("beta", "failed")], self.repo_states())
        self.run_switch(FakeBd({**answers("alpha"), **answers("beta")}))
        self.assertEqual("tracker", settings.read_mode())
        self.assertEqual(1, len(self.api.get("/api/r/alpha/events")))
        code = switch.switch("tracker", api=self.api, bd=FakeBd(), roots=[self.repos], out=lambda _: None)
        self.assertEqual(code, 0)
        self.assertEqual(1, len(self.api.get("/api/r/alpha/events")))

    def test_the_switch_waits_out_other_clients_mode_caches_after_the_mode_says_tracker(self):
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        seen = []

        def wait(seconds):
            seen.append((seconds, self.api.get("/api/modes")["repos"], self.writable(), list(bd.calls)))

        with mock.patch.object(switch, "CACHE_WAIT", 32), mock.patch.object(switch.time, "sleep", wait):
            self.run_switch(bd)
        self.assertEqual([(32, {"alpha": "tracker", "beta": "tracker"}, False, [])], seen)

    def test_the_beads_export_is_kept_in_switch_backups(self):
        self.run_switch(FakeBd({**answers("alpha"), **answers("beta")}))
        folders = list((self.root / "server" / "switch-backups" / "alpha").iterdir())
        self.assertEqual(1, len(folders))
        self.assertEqual(answers("alpha")[("alpha", "export --all")][1],
                         (folders[0] / "issues.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(answers("alpha")[("alpha", "events export")][1],
                         (folders[0] / "events.jsonl").read_text(encoding="utf-8"))

    def test_a_count_mismatch_after_the_copy_stops_and_puts_the_modes_back(self):
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        real = switch.Api.get_text

        def short_export(api, path, query=None):
            text = real(api, path, query)
            return text.splitlines()[0] + "\n" if path == "/api/r/beta/export" else text

        with mock.patch.object(switch.Api, "get_text", short_export), self.assertRaises(switch.SwitchError) as caught:
            self.run_switch(bd)
        self.assertTrue(str(caught.exception).startswith(
            "beta: counts differ after the switch: issues beads 2, bd-lite 1"), str(caught.exception))
        self.assertEqual("beads", settings.read_mode())
        self.assertEqual({"default": "tracker", "repos": {"alpha": "beads", "beta": "beads"}}, self.api.get("/api/modes"))
        self.assertEqual([("alpha", "failed"), ("beta", "failed")], self.repo_states())

    def test_an_events_mismatch_stops_the_switch(self):
        bd = FakeBd({**answers("alpha"), **answers("beta")})
        real = switch.Api.post

        def lying_copy(api, path, body):
            answer = real(api, path, body)
            if path == "/api/admin/replace-repos":
                answer["repos"]["alpha"]["events"] = 5
            return answer

        with mock.patch.object(switch.Api, "post", lying_copy), self.assertRaises(switch.SwitchError) as caught:
            self.run_switch(bd)
        self.assertIn("alpha: events added in bd-lite 1, new beads events 5", str(caught.exception))

    def test_one_repo_leaves_the_default_and_the_mode_file(self):
        alpha = [repo for repo in self.found if repo.name == "alpha"]
        progress = switch_state.Progress(self.progress_file, "tracker")
        progress.set_repos(["alpha"])
        self.api.post("/api/admin/mode", {"default": "beads"})
        switch.to_tracker(self.api, alpha, FakeBd(answers("alpha")), progress, default=False)
        self.assertEqual({"default": "beads", "repos": {"alpha": "tracker"}}, self.api.get("/api/modes"))
        self.assertEqual("beads", settings.read_mode())
        self.assertTrue(self.writable())
