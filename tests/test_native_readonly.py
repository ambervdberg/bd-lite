"""Native bd's `readonly` key: tracker mode sets it, beads mode removes it, every other line stays."""

from unittest import mock

from helpers import TempHomeCase

from bd_lite.admin import cli, native_readonly

NATIVE = "metrics:\n    disabled: false\n    notice_shown: true\nno-git-ops: true\n"


class NativeReadonlyTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.config = self.tmp / "home" / ".config" / "bd" / "config.yaml"
        patch = mock.patch.object(native_readonly, "config_path", return_value=self.config)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, text):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        with self.config.open("w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def read(self):
        with self.config.open(encoding="utf-8", newline="") as handle:
            return handle.read()

    def test_set_adds_the_key_and_keeps_the_other_lines(self):
        self.write(NATIVE)
        native_readonly.set_native_readonly()
        self.assertEqual(NATIVE + "readonly: true\n", self.read())

    def test_set_creates_a_missing_file_and_folder(self):
        native_readonly.set_native_readonly()
        self.assertEqual("readonly: true\n", self.read())

    def test_set_replaces_an_existing_value(self):
        self.write("a: 1\nreadonly: false\nb: 2\n")
        native_readonly.set_native_readonly()
        self.assertEqual("a: 1\nreadonly: true\nb: 2\n", self.read())

    def test_set_keeps_windows_line_endings(self):
        self.write("a: 1\r\nb: 2")
        native_readonly.set_native_readonly()
        self.assertEqual("a: 1\r\nb: 2\r\nreadonly: true\r\n", self.read())

    def test_set_leaves_a_nested_readonly_alone(self):
        self.write("metrics:\n    readonly: false\n")
        native_readonly.set_native_readonly()
        self.assertEqual("metrics:\n    readonly: false\nreadonly: true\n", self.read())

    def test_clear_removes_the_key_and_keeps_the_other_lines(self):
        self.write(NATIVE + "readonly: true\n")
        native_readonly.clear_native_readonly()
        self.assertEqual(NATIVE, self.read())

    def test_clear_keeps_a_missing_file_missing(self):
        native_readonly.clear_native_readonly()
        self.assertFalse(self.config.exists())


class SwitchFlipsReadonlyTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.config = self.tmp / "native.yaml"
        patch = mock.patch.object(native_readonly, "config_path", return_value=self.config)
        patch.start()
        self.addCleanup(patch.stop)

    def run_switch(self, target, code=0, real_bd="bd"):
        if real_bd:
            # The switch checks the beads bd exists before anything changes.
            (self.tmp / real_bd).write_text("", encoding="utf-8")
            real_bd = str(self.tmp / real_bd)
        args = mock.Mock(target=target, repo=None, roots=str(self.tmp), dry_run=False, from_backup=None, no_sync=True)
        config = mock.Mock(real_bd=real_bd, server_url="http://127.0.0.1:9")
        with mock.patch.object(cli.settings, "load_config", return_value=config), \
             mock.patch.object(cli.switch, "switch", return_value=code):
            return cli.cmd_switch(args)

    def test_switch_tracker_sets_it(self):
        self.config.write_text("a: 1\n", encoding="utf-8")
        self.assertEqual(0, self.run_switch("tracker"))
        self.assertEqual("a: 1\nreadonly: true\n", self.config.read_text(encoding="utf-8"))

    def test_switch_beads_removes_it(self):
        self.config.write_text("a: 1\nreadonly: true\n", encoding="utf-8")
        self.assertEqual(0, self.run_switch("beads"))
        self.assertEqual("a: 1\n", self.config.read_text(encoding="utf-8"))

    def test_a_failed_switch_leaves_it_alone(self):
        self.config.write_text("a: 1\n", encoding="utf-8")
        self.assertEqual(1, self.run_switch("tracker", code=1))
        self.assertEqual("a: 1\n", self.config.read_text(encoding="utf-8"))

    def test_no_real_bd_refuses_beads_and_skips_the_edit(self):
        self.assertEqual(1, self.run_switch("beads", real_bd=""))
        self.assertFalse(self.config.exists())

    def test_no_real_bd_still_switches_to_tracker(self):
        # Tracker mode needs no native beads when no repo holds a beads database.
        self.assertEqual(0, self.run_switch("tracker", real_bd=""))
        self.assertEqual("readonly: true\n", self.config.read_text(encoding="utf-8"))
