"""bd first on PATH: command links, login files and the Windows registry, all on temp homes and a fake registry."""

import os
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase, WindowsLocks

from bd_lite.admin import locked_commands, setup_path
from bd_lite.client import settings


class FakeRegistry:
    def __init__(self, user: str = "", machine: str = ""):
        self.user, self.machine, self.writes = user, machine, 0

    def read_user(self):
        return self.user

    def write_user(self, value):
        self.user, self.writes = value, self.writes + 1

    def read_machine(self):
        return self.machine


class PathCase(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        patch = mock.patch.object(Path, "home", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.venv = self.tmp / "venv" / "bin"
        self.venv.mkdir(parents=True)


class LinkCommandsTest(PathCase):
    def make(self, names):
        for name in names:
            (self.venv / name).write_bytes(b"launcher " + name.encode())

    def test_posix_links_each_command_and_a_rerun_changes_nothing(self):
        self.make(setup_path.COMMANDS)
        self.assertEqual(setup_path.link_commands("linux", self.venv), list(setup_path.COMMANDS))
        for name in setup_path.COMMANDS:
            link = settings.bin_dir() / name
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), (self.venv / name).resolve())
        self.assertEqual(setup_path.link_commands("linux", self.venv), [])

    def test_posix_replaces_an_old_file_from_uv_tool_bin_dir(self):
        self.make(setup_path.COMMANDS)
        settings.bin_dir().mkdir(parents=True)
        (settings.bin_dir() / "bd").write_bytes(b"old copy")
        self.assertIn("bd", setup_path.link_commands("linux", self.venv))
        self.assertTrue((settings.bin_dir() / "bd").is_symlink())

    def test_windows_copies_exe_files_and_skips_same_bytes(self):
        names = [n + ".exe" for n in setup_path.COMMANDS]
        self.make(names)
        self.assertEqual(setup_path.link_commands("win32", self.venv), names)
        self.assertEqual((settings.bin_dir() / "bd.exe").read_bytes(), b"launcher bd.exe")
        self.assertEqual(setup_path.link_commands("win32", self.venv), [])

    def test_windows_locked_file_says_what_to_do(self):
        self.make([n + ".exe" for n in setup_path.COMMANDS])
        with mock.patch.object(setup_path.shutil, "copy2", side_effect=PermissionError("in use")), \
                self.assertRaisesRegex(setup_path.PathError, "Close running bd calls"):
            setup_path.link_commands("win32", self.venv)

    def test_windows_replaces_locked_differing_file_and_keeps_old_move(self):
        names = setup_path.command_names("win32")
        self.make(names)
        setup_path.link_commands("win32", self.venv)
        old = settings.bin_dir() / "bd.exe"
        old.write_bytes(b"old")
        locks = WindowsLocks()
        locks.lock(old)
        locks.patch(self)
        self.assertEqual(setup_path.link_commands("win32", self.venv), ["bd.exe"])
        self.assertEqual(old.read_bytes(), (self.venv / "bd.exe").read_bytes())
        moved = locked_commands.moved_files()
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0].read_bytes(), b"old")
        with mock.patch.object(locked_commands, "delete_moved_files", wraps=locked_commands.delete_moved_files) as delete:
            self.assertEqual(setup_path.link_commands("win32", self.venv), [])
        delete.assert_called_once_with()
        self.assertEqual(locked_commands.delete_moved_files(), moved)
        self.assertTrue(all(settings.bin_dir() not in path.parents for path in moved))

    def test_windows_setup_reports_a_lock_without_delete_sharing(self):
        self.make(setup_path.command_names("win32"))
        setup_path.link_commands("win32", self.venv)
        path = settings.bin_dir() / "bd.exe"
        path.write_bytes(b"old")
        locks = WindowsLocks()
        locks.lock(path, delete_sharing=False)
        locks.patch(self)
        with self.assertRaisesRegex(setup_path.PathError, "Close running bd calls"):
            setup_path.link_commands("win32", self.venv)
        self.assertEqual(path.read_bytes(), b"old")
        self.assertEqual(locked_commands.moved_files(), [])

    def test_windows_setup_from_own_locked_file_names_venv_command(self):
        self.make(setup_path.command_names("win32"))
        setup_path.link_commands("win32", self.venv)
        path = settings.bin_dir() / "bd-lite.exe"
        path.write_bytes(b"old")
        locks = WindowsLocks()
        locks.lock(path, delete_sharing=False)
        locks.patch(self)
        with mock.patch.object(locked_commands, "is_own_file", return_value=True):
            with self.assertRaises(setup_path.PathError) as caught:
                setup_path.link_commands("win32", self.venv)
        self.assertEqual(str(caught.exception),
                         f"{path} runs this setup, so setup cannot replace it. Run {self.venv / 'bd-lite.exe'} setup instead.")
        self.assertEqual(path.read_bytes(), b"old")
        self.assertEqual(locked_commands.moved_files(), [])

    def test_windows_unlink_reports_empty_folder_that_cannot_be_removed(self):
        settings.bin_dir().mkdir(parents=True)
        with mock.patch.object(Path, "rmdir", side_effect=PermissionError("held folder")):
            self.assertEqual(setup_path.unlink_commands("win32"), [settings.bin_dir()])

    def test_missing_command_in_the_venv_is_refused(self):
        with self.assertRaisesRegex(setup_path.PathError, "uv tool install bd-lite"):
            setup_path.link_commands("linux", self.venv)

    def test_unlink_removes_commands_and_the_empty_folder(self):
        self.make(setup_path.COMMANDS)
        setup_path.link_commands("linux", self.venv)
        setup_path.unlink_commands("linux")
        self.assertFalse(settings.bin_dir().exists())
        self.assertTrue((self.venv / "bd").exists())

    def test_unlink_keeps_a_folder_with_other_files(self):
        self.make(setup_path.COMMANDS)
        setup_path.link_commands("linux", self.venv)
        (settings.bin_dir() / "mine").write_text("x", encoding="utf-8")
        setup_path.unlink_commands("linux")
        self.assertEqual([p.name for p in settings.bin_dir().iterdir()], ["mine"])


class ProfileTest(PathCase):
    def setUp(self):
        super().setUp()
        shell = mock.patch.object(setup_path, "login_shell", return_value="/bin/bash")
        shell.start()
        self.addCleanup(shell.stop)

    def test_zsh_adds_zprofile_and_rerun_changes_nothing(self):
        with mock.patch.object(setup_path, "login_shell", return_value="/usr/bin/zsh"):
            self.assertEqual(setup_path.add_to_profiles("linux"),
                             [self.home / ".profile", self.home / ".zprofile"])
            self.assertEqual((self.home / ".zprofile").read_text(), setup_path.profile_line() + "\n")
            self.assertEqual(setup_path.add_to_profiles("linux"), [])

    def test_fish_adds_path_and_rerun_changes_nothing(self):
        fish = self.home / ".config/fish/conf.d/bd-lite.fish"
        with mock.patch.object(setup_path, "login_shell", return_value="/usr/bin/fish"):
            self.assertEqual(setup_path.add_to_profiles("linux"), [self.home / ".profile", fish])
            self.assertEqual(fish.read_text(), f'fish_add_path --global --move --path "{settings.bin_dir()}"\n')
            self.assertEqual(setup_path.add_to_profiles("linux"), [])

    def test_fish_default_bin_uses_home(self):
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": ""}), \
                mock.patch.object(setup_path, "login_shell", return_value="/bin/fish"):
            setup_path.add_to_profiles("linux")
        fish = self.home / ".config/fish/conf.d/bd-lite.fish"
        self.assertEqual(fish.read_text(), 'fish_add_path --global --move --path "$HOME/.bd-lite/bin"\n')

    def test_remove_cleans_every_shell_on_linux_and_macos(self):
        for platform in ("linux", "darwin"):
            with self.subTest(platform=platform):
                profiles = [self.home / name for name in (".profile", ".bash_profile", ".zprofile")]
                for path in profiles:
                    path.write_text("keep\n" + setup_path.profile_line() + "\n")
                fish = self.home / ".config/fish/conf.d/bd-lite.fish"
                fish.parent.mkdir(parents=True, exist_ok=True)
                fish.write_text("fish_add_path --global --move --path bin\n")
                self.assertEqual(setup_path.remove_from_profiles(platform), [*profiles, fish])
                self.assertTrue(all(path.read_text() == "keep\n" for path in profiles))
                self.assertFalse(fish.exists())
                self.assertEqual(setup_path.remove_from_profiles(platform), [])

    def test_line_added_once_and_removed_again(self):
        profile = self.home / ".profile"
        profile.write_text("umask 022", encoding="utf-8")
        self.assertEqual(setup_path.add_to_profiles("linux"), [profile])
        self.assertEqual(setup_path.add_to_profiles("linux"), [])
        line = setup_path.profile_line()
        self.assertEqual(profile.read_text(encoding="utf-8"), f"umask 022\n{line}\n")
        self.assertEqual(setup_path.remove_from_profiles("linux"), [profile])
        self.assertEqual(profile.read_text(encoding="utf-8"), "umask 022\n")

    def test_custom_config_home_writes_its_full_path(self):
        self.assertIn(str(settings.bin_dir()), setup_path.profile_line())

    def test_default_home_writes_the_old_scripts_line(self):
        with mock.patch.dict(os.environ, {"BD_LITE_CONFIG_HOME": ""}):
            self.assertEqual(setup_path.profile_line(), setup_path.PROFILE_LINE)

    def test_bash_profile_gets_the_line_when_it_exists(self):
        (self.home / ".bash_profile").write_text("", encoding="utf-8")
        changed = setup_path.add_to_profiles("linux")
        self.assertEqual(changed, [self.home / ".profile", self.home / ".bash_profile"])

    def test_macos_uses_zprofile(self):
        self.assertEqual(setup_path.add_to_profiles("darwin"), [self.home / ".zprofile"])


class WindowsPathTest(PathCase):
    def test_puts_the_bin_folder_first_and_drops_an_old_copy(self):
        bin_dir = str(settings.bin_dir())
        registry = FakeRegistry(user=f"C:\\tools;{bin_dir};%LOCALAPPDATA%\\Volta")
        self.assertTrue(setup_path.put_first_on_user_path(registry))
        self.assertEqual(registry.user, f"{bin_dir};C:\\tools;%LOCALAPPDATA%\\Volta")
        self.assertFalse(setup_path.put_first_on_user_path(registry))
        self.assertEqual(registry.writes, 1)

    def test_matches_the_folder_in_any_case_and_with_a_trailing_slash(self):
        bin_dir = str(settings.bin_dir())
        registry = FakeRegistry(user=f"C:\\tools;{bin_dir.upper()}\\")
        setup_path.put_first_on_user_path(registry)
        self.assertEqual(registry.user, f"{bin_dir};C:\\tools")

    def test_empty_user_path(self):
        registry = FakeRegistry()
        self.assertTrue(setup_path.put_first_on_user_path(registry))
        self.assertEqual(registry.user, str(settings.bin_dir()))

    def test_remove_takes_only_our_folder(self):
        registry = FakeRegistry(user=f"{settings.bin_dir()};C:\\tools")
        self.assertTrue(setup_path.remove_from_user_path(registry))
        self.assertEqual(registry.user, "C:\\tools")
        self.assertFalse(setup_path.remove_from_user_path(registry))

    def test_machine_path_bd_stops_setup(self):
        volta = self.tmp / "volta"
        volta.mkdir()
        (volta / "bd.cmd").write_text("", encoding="utf-8")
        registry = FakeRegistry(machine=f"{self.tmp / 'empty'};{volta}")
        with self.assertRaisesRegex(setup_path.PathError, "machine PATH"):
            setup_path.check_machine_path(registry)

    def test_machine_path_without_bd_passes(self):
        setup_path.check_machine_path(FakeRegistry(machine=f"{self.tmp};;"))
