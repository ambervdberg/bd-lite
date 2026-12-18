"""Locked Windows launchers can leave bin before they can be deleted."""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from helpers import TempHomeCase, WindowsLocks

from bd_lite import proc
from bd_lite.admin import locked_commands
from bd_lite.client import settings


class LockedCommandsTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.locks = WindowsLocks()
        self.locks.patch(self)

    def make(self, name):
        path = settings.config_home() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"launcher")
        return path

    def test_only_exact_command_names_and_regular_files_are_listed(self):
        self.assertEqual(locked_commands.moved_files(), [])
        valid = [self.make(f'{name}.exe.{"a" * 32}.old') for name in locked_commands.COMMANDS]
        for name in ('notes.old', 'bd.exe.old', f'bd.exe.{"g" * 32}.old',
                     f'bd.exe.{"a" * 31}.old', f'bd.exe.{"a" * 32}.old.extra'):
            self.make(name)
        (settings.config_home() / f'bd.exe.{"b" * 32}.old').mkdir()
        self.assertCountEqual(locked_commands.moved_files(), valid)

    def test_move_preserves_lock_and_delete_retries_it(self):
        path = self.make('bd.exe')
        self.locks.lock(path)
        moved = locked_commands.move_aside(path)
        self.assertFalse(path.exists())
        self.assertEqual(locked_commands.moved_files(), [moved])
        self.assertEqual(locked_commands.delete_moved_files(), [moved])
        self.locks.locked.clear()
        self.assertEqual(locked_commands.delete_moved_files(), [])
        self.assertFalse(moved.exists())

    def test_missing_during_delete_counts_as_gone(self):
        path = self.make(f'bd.exe.{"a" * 32}.old')
        path.unlink()
        with mock.patch.object(locked_commands, 'moved_files', return_value=[path]):
            self.assertEqual(locked_commands.delete_moved_files(), [])

    def test_own_file_uses_launcher_argument_and_samefile(self):
        path = self.make('bd-lite.exe')
        alias = path.parent / 'alias.exe'
        os.link(path, alias)
        with mock.patch.object(sys, 'orig_argv', ['python', str(alias)]):
            self.assertTrue(locked_commands.is_own_file(path))
            self.assertFalse(locked_commands.is_own_file(path.parent / 'absent'))
        with mock.patch.object(sys, 'orig_argv', ['python']):
            self.assertFalse(locked_commands.is_own_file(path))

    def test_move_failure_is_not_swallowed(self):
        path = self.make('bd.exe')
        self.locks.lock(path, delete_sharing=False)
        with self.assertRaises(PermissionError) as caught:
            locked_commands.move_aside(path)
        self.assertEqual(caught.exception.winerror, 32)

    def test_late_delete_passes_exact_paths_and_detaches_io(self):
        paths = [self.make(f'{name}.exe.{"c" * 32}.old') for name in locked_commands.COMMANDS]
        with mock.patch.object(subprocess, 'Popen') as popen:
            locked_commands.start_late_delete()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ['powershell', '-NoProfile', '-NonInteractive', '-Command', locked_commands.SCRIPT])
        self.assertNotIn('"', locked_commands.SCRIPT)
        self.assertCountEqual(kwargs['env'][locked_commands.FILES_ENV].split('|'), list(map(str, paths)))
        self.assertEqual(kwargs['creationflags'], proc.NO_WINDOW)
        self.assertEqual(kwargs['cwd'], tempfile.gettempdir())
        self.assertTrue(kwargs['close_fds'])
        for name in ('stdin', 'stdout', 'stderr'):
            self.assertEqual(kwargs[name], subprocess.DEVNULL)
        popen.return_value.wait.assert_not_called()

    def test_late_delete_gets_absolute_paths_and_no_powershell_7_modules(self):
        moved = self.make(f'bd.exe.{"a" * 32}.old')
        relative = os.path.relpath(moved.parent)
        with mock.patch.dict(os.environ, {'BD_LITE_CONFIG_HOME': relative, 'PSModulePath': 'C:/pwsh7/Modules'}), \
                mock.patch.object(subprocess, 'Popen') as popen:
            locked_commands.start_late_delete()
        env = popen.call_args.kwargs['env']
        self.assertEqual(env[locked_commands.FILES_ENV], str(moved))
        self.assertEqual(env[locked_commands.FOLDER_ENV], str(settings.bin_dir()))
        self.assertNotIn('PSModulePath', env)

    def test_only_own_bin_file_starts_late_delete(self):
        own = self.make('bin/bd-lite.exe')
        self.make('bin/bd.exe')
        self.make('bin/other.exe')
        with mock.patch.object(sys, 'orig_argv', ['python', str(own)]), \
                mock.patch.object(subprocess, 'Popen') as popen:
            self.assertEqual(locked_commands.own_bin_files(), [own])
            self.assertEqual(locked_commands.late_paths(), [own])
            locked_commands.start_late_delete()
        env = popen.call_args.kwargs['env']
        self.assertEqual(env[locked_commands.FILES_ENV], str(own))
        self.assertEqual(env[locked_commands.FOLDER_ENV], str(settings.bin_dir()))

    def test_non_own_bin_file_starts_no_process(self):
        self.make('bin/bd-lite.exe')
        with mock.patch.object(sys, 'orig_argv', ['python']), mock.patch.object(subprocess, 'Popen') as popen:
            locked_commands.start_late_delete()
        popen.assert_not_called()

    def test_no_files_starts_no_process(self):
        with mock.patch.object(subprocess, 'Popen') as popen:
            locked_commands.start_late_delete()
        popen.assert_not_called()

    def test_late_delete_oserror_propagates(self):
        self.make(f'bd.exe.{"a" * 32}.old')
        with mock.patch.object(subprocess, 'Popen', side_effect=OSError('cannot start')):
            with self.assertRaises(OSError):
                locked_commands.start_late_delete()

    @unittest.skipUnless(shutil.which('pwsh'), 'pwsh is not on PATH')
    def test_real_script_deletes_literal_paths_only(self):
        paths = [self.make(f"file{char}.old") for char in (' ', "'", '&', '%', '[x]')]
        neighbour = self.make('filex.old')
        done = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-NonInteractive', '-Command', locked_commands.SCRIPT],
                              env={**os.environ, locked_commands.FILES_ENV: '|'.join(map(str, paths))},
                              capture_output=True, timeout=40, creationflags=proc.NO_WINDOW)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(all(not path.exists() for path in paths))
        self.assertTrue(neighbour.exists())

    @unittest.skipUnless(shutil.which('pwsh'), 'pwsh is not on PATH')
    def test_real_script_retries_then_removes_only_empty_folder(self):
        for keep_other in (False, True):
            with self.subTest(keep_other=keep_other):
                path = self.make(f'folder [x] {keep_other}/bd-lite.exe')
                if keep_other:
                    neighbour = self.make(f'folder [x] {keep_other}/keep')
                held = path.open('rb')
                timer = threading.Timer(1, held.close)
                timer.start()
                try:
                    done = subprocess.run(
                        [shutil.which('pwsh'), '-NoProfile', '-NonInteractive', '-Command', locked_commands.SCRIPT],
                        env={**os.environ, locked_commands.FILES_ENV: str(path),
                             locked_commands.FOLDER_ENV: str(path.parent)},
                        capture_output=True, timeout=40, creationflags=proc.NO_WINDOW)
                finally:
                    timer.join()
                    held.close()
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertFalse(path.exists())
                self.assertEqual(path.parent.exists(), keep_other)
                if keep_other:
                    self.assertTrue(neighbour.exists())
