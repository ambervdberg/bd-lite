import logging
import logging.handlers
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from bd_lite.server import run_log, serve


class RunLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"BD_LITE_HOME": self.tmp})
        self.env.start()
        os.environ.pop("BD_LITE_LOG", None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_windowless_server_logs_to_a_rotating_file(self):
        root = logging.getLogger()
        level, before = root.level, list(root.handlers)
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            path = run_log.redirect_output("serve")
            print("hello from pythonw")
            sys.stderr.write("traceback line\n")
            self.assertFalse(sys.stderr.isatty())
            logging.getLogger("bd_lite.server").info("request line")
        added = [handler for handler in root.handlers if handler not in before]
        for handler in added:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(level)
        self.assertEqual(path, Path(self.tmp) / "logs" / "serve.log")
        self.assertEqual(len(added), 1)
        self.assertIsInstance(added[0], logging.handlers.TimedRotatingFileHandler)
        self.assertEqual((added[0].when, added[0].backupCount), ("MIDNIGHT", 7))
        text = path.read_text(encoding="utf-8")
        for line in ("hello from pythonw", "traceback line", "request line"):
            self.assertIn(line, text)

    def test_windowless_backup_writes_to_a_dated_log(self):
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            path = run_log.redirect_output("backup", today=date(2030, 1, 2))
            print("hello from pythonw")
            sys.stderr.write("upload line\n")
            sys.stdout.close()
        self.assertEqual(path, Path(self.tmp) / "logs" / "backup-2030-01-02.log")
        text = path.read_text(encoding="utf-8")
        self.assertIn("hello from pythonw", text)
        self.assertIn("upload line", text)

    def test_console_run_keeps_its_console(self):
        self.assertIsNone(run_log.redirect_output("serve"))

    def test_server_output_reopens_a_closed_log(self):
        def close_then_print(handler):
            handler.close()
            self.assertIsNone(handler.stream)
            print("after close")

        path = self._windowless_serve(close_then_print)
        self.assertIn("after close", path.read_text(encoding="utf-8"))

    def test_server_output_replaces_a_lone_surrogate(self):
        path = self._windowless_serve(lambda handler: print("bad \udc80 path"))
        self.assertIn("bad ? path", path.read_text(encoding="utf-8"))

    def _windowless_serve(self, action):
        # Runs action inside a windowless serve redirect, then detaches the handler the redirect added.
        root = logging.getLogger()
        level, before = root.level, list(root.handlers)
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            path = run_log.redirect_output("serve")
            action(sys.stdout.handler)
        for added in [handler for handler in root.handlers if handler not in before]:
            root.removeHandler(added)
            added.close()
        root.setLevel(level)
        return path

    def test_prune_drops_logs_older_than_seven_days(self):
        folder = Path(self.tmp) / "logs"
        folder.mkdir()
        old, new = folder / "serve-old.log", folder / "serve-new.log"
        old.write_text("x")
        new.write_text("y")
        eight_days_ago = time.time() - 8 * 86400
        os.utime(old, (eight_days_ago, eight_days_ago))
        run_log.prune(folder)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_serve_redirects_before_it_starts(self):
        calls = []
        fake_server = mock.Mock(server_address=("127.0.0.1", 8790))
        fake_server.serve_forever.side_effect = lambda: calls.append("serve")
        with mock.patch.object(run_log, "redirect_output", side_effect=lambda command: calls.append(f"log:{command}")), \
                mock.patch.object(serve.update_check, "start"), \
                mock.patch.object(serve, "make_server", return_value=fake_server):
            self.assertEqual(serve.main(["serve"]), 0)
        self.assertEqual(calls, ["log:serve", "serve"])
