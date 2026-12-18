"""Running the real bd: output and exit code come back, and a timeout kills the whole tree."""

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from bd_lite.admin import bd_run


class RunBdTest(unittest.TestCase):
    def setUp(self):
        # The real children here are python, which takes -B (a valid no-op flag) where bd gets --readonly=false.
        patch = mock.patch.object(bd_run, "READONLY_OFF", "-B")
        patch.start()
        self.addCleanup(patch.stop)

    def test_pull_and_push_run_inside_a_job_on_windows(self):
        # A push opens its remote with bursts of git helpers that a tree kill cannot reach once their parent died.
        done = subprocess.CompletedProcess(["bd"], 0, b"pushed\n", b"")
        with mock.patch.object(bd_run, "sys", mock.Mock(platform="win32")), \
             mock.patch.object(bd_run.process_job, "run_in_job", return_value=done) as job:
            answer = bd_run.run_bd("bd", ["dolt", "push"], Path("repo"))
        self.assertEqual((0, "pushed"), (answer.returncode, answer.stdout.strip()))
        argv, timeout, limits = job.call_args.args
        self.assertEqual((["bd", "-B", "dolt", "push"], bd_run.BD_TIMEOUT), (argv, timeout))
        self.assertEqual(bd_run.process_job.JobLimits(1024, 4 * 1024 ** 3), limits)
        self.assertEqual("repo", job.call_args.kwargs["cwd"])

    def test_exit_code_output_and_input_come_through(self):
        code = "import sys\nprint(sys.stdin.read().upper())\nprint('warn', file=sys.stderr)\nsys.exit(3)"
        done = bd_run.run_bd(sys.executable, ["-c", code], Path.cwd(), input_text="hello")
        self.assertEqual(3, done.returncode)
        self.assertEqual("HELLO", done.stdout.strip())
        self.assertEqual("warn", done.stderr.strip())

    def test_no_input_gives_the_child_an_empty_stdin(self):
        done = bd_run.run_bd(sys.executable, ["-c", "import sys\nprint(len(sys.stdin.read()))"], Path.cwd())
        self.assertEqual("0", done.stdout.strip())

    def test_a_timeout_kills_the_grandchild_too(self):
        # bd's embedded Dolt keeps its lock while any child of it lives, so the whole tree must go.
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "late.txt"
            grandchild = f"import time, pathlib\ntime.sleep(3)\npathlib.Path({str(marker)!r}).write_text('x')"
            spawn = f"subprocess.Popen([sys.executable, '-c', {grandchild!r}])"
            child = f"import subprocess, sys, time\n{spawn}\ntime.sleep(60)"
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                bd_run.run_bd(sys.executable, ["-c", child], Path(tmp), timeout=1)
            self.assertLess(time.monotonic() - started, 15)
            time.sleep(4)
            self.assertFalse(marker.exists())


class ReadonlyFlagTest(unittest.TestCase):
    def test_readonly_false_is_the_first_argument(self):
        # Native bd refuses writes in tracker mode, and the switch's own bd calls must still write.
        child = mock.Mock(args=["bd"], returncode=0)
        child.communicate.return_value = (b"", b"")
        with mock.patch.object(bd_run.subprocess, "Popen", return_value=child) as popen:
            bd_run.run_bd("bd", ["list"], Path.cwd())
        self.assertEqual(["bd", "--readonly=false", "list"], popen.call_args.args[0])

    def test_a_push_still_runs_in_a_job_with_the_flag_first(self):
        done = subprocess.CompletedProcess(["bd"], 0, b"", b"")
        with mock.patch.object(bd_run, "sys", mock.Mock(platform="win32")),              mock.patch.object(bd_run.process_job, "run_in_job", return_value=done) as job:
            bd_run.run_bd("bd", ["dolt", "push"], Path("repo"))
        self.assertEqual(["bd", "--readonly=false", "dolt", "push"], job.call_args.args[0])


@unittest.skipUnless(sys.platform == "win32", "Job Objects are Windows only")
class ProcessJobSmokeTest(unittest.TestCase):
    def test_a_child_runs_inside_a_job(self):
        from bd_lite.admin import process_job

        done = process_job.run_in_job([sys.executable, "-c", "print('ok')"], 30,
                                      process_job.JobLimits(64, 512 * 1024 ** 2))
        self.assertEqual(0, done.returncode)
        self.assertIn(b"ok", done.stdout)
