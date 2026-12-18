"""One switch at a time, and the progress file for a dashboard that shows the switch."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from bd_lite.admin import switch_state


class LockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "switch.lock"

    def write(self, pid, started):
        self.path.write_text(json.dumps({"pid": pid, "started": started}), encoding="utf-8")

    def owner(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["pid"]

    def test_a_free_lock_is_taken_and_names_this_process(self):
        switch_state.acquire_lock(self.path)
        self.assertEqual(os.getpid(), self.owner())

    def test_a_live_fresh_lock_refuses(self):
        self.write(os.getpid(), time.time())
        with self.assertRaises(switch_state.SwitchBusy) as caught:
            switch_state.acquire_lock(self.path)
        self.assertIn("a switch is already running", str(caught.exception))

    def test_a_lock_of_a_dead_process_is_taken_over(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.write(gone.pid, time.time())
        switch_state.acquire_lock(self.path)
        self.assertEqual(os.getpid(), self.owner())

    def test_a_lock_older_than_thirty_minutes_is_taken_over(self):
        # The age counts from the last progress save, which touches the lock.
        self.write(os.getpid(), time.time())
        old = time.time() - 31 * 60
        os.utime(self.path, (old, old))
        switch_state.acquire_lock(self.path)
        self.assertEqual(os.getpid(), self.owner())

    def test_a_half_written_lock_counts_as_live_while_new(self):
        # Another switch made the file a moment ago and has not written its pid yet.
        self.path.write_text("", encoding="utf-8")
        with self.assertRaises(switch_state.SwitchBusy):
            switch_state.acquire_lock(self.path)

    def test_a_half_written_old_lock_is_taken_over(self):
        self.path.write_text("", encoding="utf-8")
        old = time.time() - 120
        os.utime(self.path, (old, old))
        switch_state.acquire_lock(self.path)
        self.assertEqual(os.getpid(), self.owner())

    def stale_lock(self):
        self.write(os.getpid(), time.time())
        old = time.time() - switch_state.STALE_SECONDS - 10
        os.utime(self.path, (old, old))

    def test_a_takeover_rechecks_under_the_guard_and_keeps_a_lock_another_process_just_took(self):
        # This process judged the lock stale, but another took it over before this one got the guard.
        self.write(4242, time.time())
        real_is_live = switch_state._is_live
        views = [False]
        with mock.patch.object(switch_state, "_is_live", lambda path, now: views.pop() if views else real_is_live(path, now)), \
             mock.patch.object(switch_state, "pid_alive", return_value=True):
            with self.assertRaises(switch_state.SwitchBusy):
                switch_state.acquire_lock(self.path)
        self.assertEqual(4242, self.owner())
        self.assertFalse(self.path.with_name("switch.lock.takeover").exists())

    def test_a_fresh_takeover_guard_means_another_process_is_taking_over(self):
        self.stale_lock()
        guard = self.path.with_name("switch.lock.takeover")
        guard.write_text("{}", encoding="utf-8")
        with self.assertRaises(switch_state.SwitchBusy):
            switch_state.acquire_lock(self.path)
        self.assertTrue(guard.exists())

    def test_an_old_takeover_guard_left_by_a_crash_is_cleared(self):
        self.stale_lock()
        guard = self.path.with_name("switch.lock.takeover")
        guard.write_text("{}", encoding="utf-8")
        old = time.time() - 120
        os.utime(guard, (old, old))
        switch_state.acquire_lock(self.path)
        self.assertFalse(guard.exists())

    def test_release_leaves_a_lock_another_process_holds(self):
        self.write(4242, time.time())
        switch_state.release_lock(self.path)
        self.assertEqual(4242, self.owner())

    def test_release_removes_the_lock(self):
        switch_state.acquire_lock(self.path)
        switch_state.release_lock(self.path)
        self.assertFalse(self.path.exists())

    def test_release_retries_when_windows_holds_the_file(self):
        # The dashboard may have the lock open for a read, so the first unlink is refused.
        switch_state.acquire_lock(self.path)
        real_unlink = type(self.path).unlink
        refusals = [PermissionError("held by the dashboard")]

        def flaky_unlink(path, missing_ok=False):
            if refusals:
                raise refusals.pop()
            real_unlink(path, missing_ok=missing_ok)

        with mock.patch.object(type(self.path), "unlink", flaky_unlink):
            switch_state.release_lock(self.path)
        self.assertFalse(self.path.exists())

    def test_acquire_takes_over_a_stale_lock_when_windows_refuses_the_first_unlink(self):
        self.write(os.getpid(), time.time() - switch_state.STALE_SECONDS - 10)
        os.utime(self.path, (time.time() - switch_state.STALE_SECONDS - 10,) * 2)
        real_unlink = type(self.path).unlink
        refusals = [PermissionError("held by the dashboard")]

        def flaky_unlink(path, missing_ok=False):
            if refusals:
                raise refusals.pop()
            real_unlink(path, missing_ok=missing_ok)

        with mock.patch.object(type(self.path), "unlink", flaky_unlink):
            switch_state.acquire_lock(self.path)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["pid"], os.getpid())

    def test_this_process_is_alive(self):
        self.assertTrue(switch_state.pid_alive(os.getpid()))


class ProgressTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "switch.json"
        # Each save touches lock_path(), which must be a temp file here and never the user's own.
        env = mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_a_new_switch_starts_unfinished_with_no_repos(self):
        switch_state.Progress(self.path, "tracker")
        state = self.read()
        self.assertEqual({"target", "started_at", "finished_at", "ok", "error", "repos"}, set(state))
        self.assertEqual(("tracker", None, None, None, []),
                         (state["target"], state["finished_at"], state["ok"], state["error"], state["repos"]))

    def test_each_repo_step_and_the_end_land_in_the_file(self):
        progress = switch_state.Progress(self.path, "beads")
        progress.set_repos(["alpha", "beta"])
        progress.repo("alpha", "done")
        progress.repo("beta", "failed", "boom")
        progress.finish(False, "beta: boom")
        state = self.read()
        self.assertEqual([{"name": "alpha", "state": "done", "error": None},
                          {"name": "beta", "state": "failed", "error": "boom"}], state["repos"])
        self.assertEqual((False, "beta: boom"), (state["ok"], state["error"]))
        self.assertRegex(state["finished_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_each_save_renews_the_lock_so_a_long_switch_keeps_it(self):
        lock = switch_state.lock_path()
        lock.write_text(json.dumps({"pid": os.getpid(), "started": time.time() - 40 * 60}), encoding="utf-8")
        old = time.time() - 29 * 60
        os.utime(lock, (old, old))
        progress = switch_state.Progress(self.path, "tracker")
        progress.set_repos(["alpha"])
        self.assertLess(time.time() - lock.stat().st_mtime, 60)
        with self.assertRaises(switch_state.SwitchBusy):
            switch_state.acquire_lock(lock, now=time.time() + 2 * 60)

    def test_save_replaces_the_file_when_windows_refuses_the_first_replace(self):
        progress = switch_state.Progress(self.path, "lite")
        real_replace = os.replace
        refusals = [PermissionError("held by the dashboard")]

        def flaky_replace(src, dst):
            if refusals:
                raise refusals.pop()
            real_replace(src, dst)

        progress.state["target"] = "beads"
        with mock.patch("bd_lite.admin.switch_state.os.replace", flaky_replace):
            progress.save()
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["target"], "beads")
