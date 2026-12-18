"""bd init and the hand-off to beads for repos bd-lite does not know."""

import json
from pathlib import Path
from unittest import mock

from helpers import ClientCase

from bd_lite import agents_md
from bd_lite.client import passthrough, repo, settings
from bd_lite.server import writes


class InitTest(ClientCase):
    def _git_folder(self, name: str) -> Path:
        folder = self.tmp / name
        (folder / ".git").mkdir(parents=True)
        return folder

    def _repos(self) -> dict:
        return {entry["name"]: entry["prefix"] for entry in self.call("GET", "/api/repos")[1]}

    def test_init_registers_the_repo_with_a_prefix_from_the_folder_name(self):
        folder = self._git_folder("new-repo")
        out, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual((out, err, code), (f"✓ bd-lite repo new-repo registered with prefix new-repo\nAGENTS.md: added the bd prime section to {folder / 'AGENTS.md'}\n", "", 0))
        self.assertEqual(self._repos()["new-repo"], "new-repo")
        self.assertEqual((folder / "AGENTS.md").read_text(), agents_md.SECTION)
        _, err, code = self.bd("-C", str(folder), "create", "--title", "First")
        self.assertEqual((err, code), ("", 0))

    def test_init_takes_a_prefix_and_prints_json(self):
        folder = self._git_folder("other")
        out, err, code = self.bd("-C", str(folder), "init", "--prefix", "ot", "--json")
        self.assertIn("AGENTS.md: added", err)
        self.assertEqual((json.loads(out), code), ({"name": "other", "prefix": "ot"}, 0))

    def test_init_in_a_worktree_registers_the_main_repo_name(self):
        main = self._git_folder("mainrepo")
        (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
        tree = self.tmp / "wt"
        tree.mkdir()
        (tree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'wt'}\n", encoding="utf-8")
        _, _, code = self.bd("-C", str(tree), "init", "-p", "mr")
        self.assertEqual(code, 0)
        self.assertEqual(self._repos()["mainrepo"], "mr")

    def test_init_refuses_a_name_already_registered_and_keeps_its_prefix(self):
        _, err, code = self.bd("init", "--prefix", "zz")
        self.assertEqual((err, code), ('Error: repo "repo" is already registered in bd-lite\n', 1))
        self.assertEqual(self._repos()["repo"], "gx")

    def test_init_refuses_a_prefix_another_repo_holds(self):
        folder = self._git_folder("thief")
        _, err, code = self.bd("-C", str(folder), "init", "--prefix", "gx")
        self.assertEqual((err, code), ('Error: prefix "gx" already belongs to repo "repo"\n', 1))
        self.assertNotIn("thief", self._repos())

    def test_init_refuses_a_folder_with_beads_data(self):
        folder = self._git_folder("native")
        (folder / ".beads").mkdir()
        _, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual(code, 1)
        self.assertIn("bd-lite add-repo native <prefix> (it imports no beads)", err)
        self.assertIn("bd-lite init-config --real-bd <path>", err)
        self.assertIn("bd-lite switch tracker --repo", err)
        self.assertNotIn("native", self._repos())

    def test_init_and_ready_give_the_same_beads_folder_hint(self):
        from bd_lite.client import repo

        folder = self._git_folder("shared")
        (folder / ".beads").mkdir()
        _, init_err, _ = self.bd("-C", str(folder), "init")
        self.assertTrue(init_err.endswith(repo.beads_folder_hint(folder.resolve())), init_err)
        self.assertTrue(repo.unregistered_hint(folder).endswith(repo.beads_folder_hint(folder)))

    def test_init_refuses_while_the_server_is_read_only(self):
        self.db.write(lambda c: writes.set_writable(c, False))
        folder = self._git_folder("late")
        _, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual(code, 1)
        self.assertIn("read-only", err)
        self.assertIn("bd-lite writable on", err)
        self.assertNotIn("late", self._repos())
        self.assertFalse((folder / "AGENTS.md").exists())

    def test_init_needs_a_prefix_when_the_folder_name_gives_none(self):
        folder = self._git_folder("___")
        _, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual(code, 1)
        self.assertIn("bd init --prefix", err)

    def test_init_appends_to_an_existing_file(self):
        folder = self._git_folder("existing")
        path = folder / "AGENTS.md"
        path.write_bytes(b"# Instructions\r\n")
        _, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual((err, code), ("", 0))
        self.assertEqual(path.read_bytes(), b"# Instructions\r\n\n" + agents_md.SECTION.encode())

    def test_init_keeps_an_existing_section_and_refused_rerun_changes_nothing(self):
        folder = self._git_folder("marked")
        path = folder / "AGENTS.md"
        original = f"# Mine\n{agents_md.BEGIN}\ncustom text\n{agents_md.END}\n".encode()
        path.write_bytes(original)
        self.assertEqual(self.bd("-C", str(folder), "init")[2], 0)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.bd("-C", str(folder), "init")[2], 1)
        self.assertEqual(path.read_bytes(), original)

    def test_init_skips_a_source_checkout(self):
        folder = self._git_folder("source")
        package = folder / "src" / "bd_lite"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
        out, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual((err, code), ("", 0))
        self.assertNotIn("AGENTS.md", out)
        self.assertFalse((folder / "AGENTS.md").exists())

    def test_init_warns_after_registration_on_write_or_decode_errors(self):
        for name, error in (("denied", OSError("read only")),
                            ("badtext", UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid"))):
            with self.subTest(name=name):
                folder = self._git_folder(name)
                with mock.patch.object(agents_md, "add", side_effect=error):
                    out, err, code = self.bd("-C", str(folder), "init", "--json")
                self.assertEqual((json.loads(out)["name"], code), (name, 0))
                self.assertIn(name, self._repos())
                self.assertIn("warning:", err)
                self.assertIn("is registered", err)

    def test_init_keeps_a_non_utf8_file(self):
        folder = self._git_folder("binary")
        path = folder / "AGENTS.md"
        path.write_bytes(b"\xff")
        _, err, code = self.bd("-C", str(folder), "init")
        self.assertEqual(code, 0)
        self.assertIn("is registered", err)
        self.assertEqual(path.read_bytes(), b"\xff")

    def test_default_prefix_keeps_only_allowed_characters(self):
        cases = {"bd-lite": "bd-lite", "My Repo": "My-Repo", "_x.y": "x-y", "dots...": "dots", "..": ""}
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(repo.default_prefix(name), expected)


class UnknownRepoHandoffTest(ClientCase):
    def setUp(self):
        super().setUp()
        self.real = self.tmp / "beads" / "bd"
        self.real.parent.mkdir()
        self.real.write_text("")
        self._config(str(self.real))
        self.native = self.tmp / "native"
        (self.native / ".git").mkdir(parents=True)
        (self.native / ".beads").mkdir()
        run = mock.patch.object(passthrough, "run_real_bd", return_value=7)
        self.run_real_bd = run.start()
        self.addCleanup(run.stop)

    def _config(self, real_bd: str) -> None:
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": self.url, "real_bd": real_bd}),
                                                            encoding="utf-8")

    def test_unknown_repo_with_beads_goes_to_beads_with_a_note(self):
        args = ("-C", str(self.native), "list", "--status", "open")
        out, err, code = self.bd(*args)
        self.assertEqual((out, code), ("", 7))
        self.assertEqual(err, "bd-lite: native is not in bd-lite, so beads answers. "
                              f"Move it with: bd-lite switch tracker --repo {self.native.resolve()}\n")
        self.run_real_bd.assert_called_once_with(list(args), str(self.real))

    def test_a_write_goes_to_beads_too(self):
        _, _, code = self.bd("-C", str(self.native), "create", "--title", "x")
        self.assertEqual(code, 7)
        self.assertEqual(self.call("GET", "/api/repos")[1], [{"name": "repo", "prefix": "gx"}])

    def test_a_call_that_read_stdin_stays_and_gets_the_hint(self):
        _, err, code = self.bd("-C", str(self.native), "create", "--title", "x", "--stdin", stdin=b"body")
        self.run_real_bd.assert_not_called()
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("not in a bd-lite repo. Register it empty with: bd-lite add-repo native <prefix> (it imports no beads)."), err)

    def test_without_a_beads_bd_the_hint_stays(self):
        for real_bd in ("", str(self.tmp / "missing" / "bd")):
            with self.subTest(real_bd=real_bd):
                self._config(real_bd)
                _, err, code = self.bd("-C", str(self.native), "list")
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("not in a bd-lite repo. Register it empty with: bd-lite add-repo native <prefix> (it imports no beads)."), err)
        self.run_real_bd.assert_not_called()

    def test_unknown_repo_without_beads_says_run_bd_init(self):
        plain = self.tmp / "plain"
        (plain / ".git").mkdir(parents=True)
        _, err, code = self.bd("-C", str(plain), "list")
        self.assertEqual((err, code), ("not in a bd-lite repo, run bd init\n", 1))
        self.run_real_bd.assert_not_called()

    def test_a_known_repo_never_goes_to_beads(self):
        (self.repo_dir / ".beads").mkdir()
        _, _, code = self.bd("list")
        self.assertEqual(code, 0)
        self.run_real_bd.assert_not_called()


