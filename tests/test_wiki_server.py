import http.client
import io
import json
import os
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from scripts import build_pages, wiki_server


class ServerCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dist = self.root / "dist"
        self.state = wiki_server.BuildState()
        (self.root / "pyproject.toml").write_text("secret", encoding="utf-8")

    def built(self):
        for name, text in (
            ("index.html", "home"),
            ("index.md", "# Home"),
            ("llms.txt", "list"),
            ("guides/backup/index.html", "backup"),
        ):
            path = self.dist / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def get(self, path):
        server = wiki_server.make_server(self.dist, self.state, 0)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", path)
        answer = connection.getresponse()
        return answer.status, dict(answer.getheaders()), answer.read().decode()

    def test_serves_built_file_under_site(self):
        self.built()
        status, _, body = self.get("/site/index.html")
        self.assertEqual((status, body), (200, "home"))

    def test_markdown_and_text_content_types(self):
        self.built()
        self.assertEqual(self.get("/site/index.md")[1]["Content-Type"], "text/markdown; charset=utf-8")
        self.assertEqual(self.get("/site/llms.txt")[1]["Content-Type"], "text/plain; charset=utf-8")

    def test_folder_path_serves_its_index(self):
        self.built()
        self.assertEqual(self.get("/site/guides/backup/")[2], "backup")

    def test_folder_without_slash_redirects_relatively(self):
        self.built()
        status, headers, _ = self.get("/site/guides/backup")
        self.assertEqual((status, headers["Location"]), (301, "backup/"))

    def test_site_without_slash_redirects(self):
        status, headers, _ = self.get("/site")
        self.assertEqual((status, headers["Location"]), (301, "site/"))

    def test_building_page_when_no_build(self):
        status, _, body = self.get("/site/")
        self.assertEqual(status, 200)
        self.assertIn("The wiki is building", body)
        self.assertIn('http-equiv="refresh"', body)

    def test_old_build_served_while_building(self):
        self.built()
        self.assertEqual(self.state.status, "building")
        self.assertEqual(self.get("/site/")[2], "home")

    def test_failed_build_without_dist_says_why(self):
        self.state.set("failed", wiki_server.NEEDS_NODE)
        self.assertIn("The wiki needs Node and npm to build", self.get("/site/")[2])

    def rebuild(self, build, export=None):
        if export is None:
            def export(tag, dest):
                return dest / "wiki"
        with mock.patch.multiple(
            wiki_server, DIST=self.dist, NEXT=self.root / "dist.new", EXPORT=self.root / ".export-tmp"
        ):
            return wiki_server.rebuild(self.state, "/base/", "v0.10.0", build, export)

    def test_failed_rebuild_keeps_old_dist(self):
        self.built()
        self.assertFalse(self.rebuild(lambda wiki, base, out, release=None: (False, "x")))
        self.assertEqual((self.state.status, self.state.reason), ("failed", "x"))
        self.assertEqual(self.get("/site/")[2], "home")

    def test_successful_rebuild_swaps_dist(self):
        self.built()

        def build(wiki, base, out, release=None):
            self.assertEqual((wiki.name, base, release), ("wiki", "/base/", "0.10.0"))
            self.assertEqual(self.state.status, "building")
            out.mkdir()
            (out / "index.html").write_text("new", encoding="utf-8")
            return True, ""

        self.assertTrue(self.rebuild(build))
        self.assertEqual(self.state.status, "ready")
        self.assertEqual((self.dist / "index.html").read_text(encoding="utf-8"), "new")
        self.assertFalse((self.root / "dist.new").exists())

    def test_rebuild_builds_the_given_release_label(self):
        build = mock.Mock(return_value=(False, "x"))
        with mock.patch.multiple(
            wiki_server, DIST=self.dist, NEXT=self.root / "dist.new", EXPORT=self.root / ".export-tmp"
        ):
            wiki_server.rebuild(self.state, "/base/", "abc123", build, lambda ref, dest: dest / "wiki", release="1.0.0")
        self.assertEqual(build.call_args.kwargs["release"], "1.0.0")

    def test_rebuild_exports_next_to_the_output(self):
        seen = []

        def export(ref, dest):
            seen.append(dest.parent)
            return dest / "wiki"

        with mock.patch.multiple(
            wiki_server, DIST=self.dist, NEXT=self.root / "dist.new", EXPORT=self.root / ".export-tmp"
        ):
            wiki_server.rebuild(self.state, "/base/", "abc123", mock.Mock(return_value=(False, "x")), export)
        self.assertEqual(seen, [self.root / ".export-tmp"])
        self.assertEqual(os.stat(seen[0]).st_dev, os.stat(self.root).st_dev)

    def test_failed_export_keeps_old_dist(self):
        self.built()
        for error in (OSError("archive failed"), tarfile.ReadError("bad tar"), subprocess.TimeoutExpired("git", 30)):
            with self.subTest(error=error), mock.patch("sys.stdout", new_callable=io.StringIO) as stdout:
                build = mock.Mock()
                export = mock.Mock(side_effect=error)
                self.assertFalse(self.rebuild(build, export))
                build.assert_not_called()
                self.assertEqual((self.state.status, self.state.reason), ("failed", wiki_server.FAILED))
                self.assertIn(str(error), stdout.getvalue())
                self.assertEqual((self.dist / "index.html").read_text(encoding="utf-8"), "home")

    def test_path_outside_dist_is_404(self):
        for built in (False, True):
            if built:
                self.built()
            for path in ("/site/../pyproject.toml", "/site/%2e%2e/pyproject.toml", "/site//etc/passwd", "/site/%00"):
                with self.subTest(path=path, built=built):
                    self.assertEqual(self.get(path)[0], 404)

    def test_binds_loopback_even_when_host_is_wide(self):
        with mock.patch.dict(os.environ, {"HOST": "0.0.0.0"}):
            server = wiki_server.make_server(self.dist, self.state, 0)
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_address[0], "127.0.0.1")


class BuildCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.wiki = Path(folder.name)

    def locked(self, wanted, installed):
        (self.wiki / "node_modules").mkdir(exist_ok=True)
        (self.wiki / "package-lock.json").write_text(json.dumps({"packages": {"": {}, **wanted}}), encoding="utf-8")
        hidden = self.wiki / "node_modules" / ".package-lock.json"
        hidden.write_text(json.dumps({"packages": installed}), encoding="utf-8")

    def test_lock_matches_allows_only_missing_optional_packages(self):
        package = {"version": "1"}
        other_platform = {"version": "1", "optional": True}
        self.locked({"a": package, "b": other_platform}, {"a": package})
        self.assertTrue(wiki_server.lock_matches(self.wiki))
        self.locked({"a": package, "b": package}, {"a": package})
        self.assertFalse(wiki_server.lock_matches(self.wiki))
        self.locked({"a": {"version": "2"}}, {"a": package})
        self.assertFalse(wiki_server.lock_matches(self.wiki))

    def build(self, run, which="/bin/tool", **kwargs):
        with mock.patch.object(wiki_server.shutil, "which", return_value=which):
            return wiki_server.build_site(self.wiki, "/base/", self.wiki / "out", run, **kwargs)

    def test_build_site_without_npm_says_so(self):
        run = mock.Mock()
        self.assertEqual(self.build(run, which=None), (False, "The wiki needs Node and npm to build"))
        run.assert_not_called()

    def test_build_site_skips_ci_when_lock_matches(self):
        self.locked({}, {})
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0))
        self.assertEqual(self.build(run), (True, ""))
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][1:3], ["run", "build"])
        self.assertEqual(run.call_args.kwargs["env"]["WIKI_BASE"], "/base/")

    def test_build_site_sets_site_when_given(self):
        self.locked({}, {})
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0))
        with mock.patch.object(wiki_server.shutil, "which", return_value="/bin/tool"):
            self.assertEqual(
                wiki_server.build_site(self.wiki, "/base/", self.wiki / "out", run, site="https://wiki.example"),
                (True, ""),
            )
        self.assertEqual(run.call_args.kwargs["env"]["WIKI_SITE"], "https://wiki.example")

    def test_build_site_sets_release_only_when_given(self):
        self.locked({}, {})
        with mock.patch.dict(os.environ):
            os.environ.pop("WIKI_RELEASE", None)
            for release in (None, "0.10.0"):
                with self.subTest(release=release):
                    run = mock.Mock(return_value=subprocess.CompletedProcess([], 0))
                    self.assertEqual(self.build(run, release=release), (True, ""))
                    env = run.call_args.kwargs["env"]
                    if release is None:
                        self.assertNotIn("WIKI_RELEASE", env)
                    else:
                        self.assertEqual(env["WIKI_RELEASE"], release)

    def test_export_release_reuses_only_matching_installed_modules(self):
        self.locked({"a": {"version": "1"}}, {"a": {"version": "1"}})
        for version in ("1", "2"):
            with self.subTest(version=version):
                archive = io.BytesIO()
                content = json.dumps({"packages": {"a": {"version": version}}}).encode()
                with tarfile.open(fileobj=archive, mode="w") as tar:
                    entry = tarfile.TarInfo("wiki/package-lock.json")
                    entry.size = len(content)
                    tar.addfile(entry, io.BytesIO(content))
                run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=archive.getvalue()))
                dest = self.wiki / f"export-{version}"
                with mock.patch.object(wiki_server, "WIKI", self.wiki):
                    exported = wiki_server.export_release("v0.10.0", dest, run)
                self.assertEqual(exported, dest / "wiki")
                self.assertEqual((exported / "package-lock.json").read_bytes(), content)
                modules = exported / "node_modules"
                self.assertEqual(modules.is_symlink(), version == "1")
                if version == "1":
                    self.assertEqual(modules.resolve(), self.wiki / "node_modules")
                else:
                    self.assertFalse(modules.exists())
                self.assertEqual(run.call_args.args[0], ["git", "archive", "--format=tar", "v0.10.0", "wiki"])
                self.assertEqual(run.call_args.kwargs["cwd"], wiki_server.REPO)

    def test_export_release_without_installed_modules(self):
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            entry = tarfile.TarInfo("wiki/package-lock.json")
            entry.size = 2
            tar.addfile(entry, io.BytesIO(b"{}"))
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=archive.getvalue()))
        with mock.patch.object(wiki_server, "WIKI", self.wiki):
            exported = wiki_server.export_release("v0.10.0", self.wiki / "export", run)
        self.assertFalse((exported / "node_modules").exists())

    def test_export_release_reports_git_failure(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 1, stderr=b"archive failed"))
        with self.assertRaises(OSError):
            wiki_server.export_release("v0.10.0", self.wiki / "export", run)

    def test_build_site_reports_a_failed_step(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 1))
        self.assertEqual(self.build(run), (False, wiki_server.FAILED))
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][1], "ci")

    def test_pages_builder_passes_origin_base_and_output(self):
        build = mock.Mock(return_value=(True, ""))
        self.assertEqual(build_pages.main([str(self.wiki / "out")], build), 0)
        url = urlsplit(build_pages.PAGES_URL)
        build.assert_called_once_with(
            wiki_server.WIKI, url.path, self.wiki / "out", site=f"{url.scheme}://{url.netloc}",
        )

    def test_pages_builder_prints_failure_and_returns_one(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(build_pages.main([str(self.wiki / "out")], lambda *args, **kwargs: (False, "failed")), 1)
        self.assertEqual(stderr.getvalue(), "failed\n")


class ReleaseCase(unittest.TestCase):
    def test_latest_tag_uses_version_order_and_filters_non_releases(self):
        for tags, expected in (
            ("v0.10.0\nv0.9.0\nv0.2.1\nvfoo\n", "v0.10.0"),
            ("vfoo\nv0.10.0-rc.1\nnightly\nv0.9.0\n", "v0.9.0"),
            ("", None),
            ("vfoo\nnightly\n", None),
        ):
            with self.subTest(tags=tags):
                run = mock.Mock(side_effect=[
                    subprocess.CompletedProcess([], 0),
                    subprocess.CompletedProcess([], 0, stdout=tags),
                ])
                self.assertEqual(wiki_server.latest_tag(run), expected)
                self.assertEqual(run.call_args_list[0].args[0], ["git", "fetch", "origin", "--tags", "--quiet"])
                self.assertEqual(run.call_args_list[1].args[0], ["git", "tag", "--list", "v*", "--sort=-v:refname"])
                for call in run.call_args_list:
                    self.assertEqual(call.kwargs["cwd"], wiki_server.REPO)
                    self.assertEqual(call.kwargs["timeout"], 30)
                    self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)
                    self.assertEqual(call.kwargs["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.assertTrue(run.call_args.kwargs["capture_output"])
                self.assertTrue(run.call_args.kwargs["text"])

    def test_latest_tag_returns_none_when_git_tag_fails(self):
        for failure in (subprocess.CompletedProcess([], 1), OSError("git missing")):
            with self.subTest(failure=failure):
                run = mock.Mock(side_effect=[subprocess.CompletedProcess([], 0), failure])
                self.assertIsNone(wiki_server.latest_tag(run))

    def test_latest_tag_uses_local_tags_when_fetch_fails(self):
        for failure in (
            subprocess.CompletedProcess([], 1),
            subprocess.TimeoutExpired("git", 30),
            OSError("fetch failed"),
        ):
            with self.subTest(failure=failure), mock.patch("sys.stdout", new_callable=io.StringIO) as stdout:
                run = mock.Mock(side_effect=[failure, subprocess.CompletedProcess([], 0, stdout="v0.10.0\n")])
                self.assertEqual(wiki_server.latest_tag(run), "v0.10.0")
                self.assertIn("tag fetch failed, using local tags", stdout.getvalue())

    def test_public_main_fetches_into_its_own_ref_and_reads_version(self):
        run = mock.Mock(side_effect=[
            subprocess.CompletedProcess([], 0),
            subprocess.CompletedProcess([], 0, stdout="abc123\n"),
            subprocess.CompletedProcess([], 0, stdout='[project]\nname = "x"\nversion = "1.0.0"\n'),
        ])
        self.assertEqual(wiki_server.public_main(run), ("abc123", "1.0.0"))
        self.assertEqual(run.call_args_list[0].args[0], [
            "git", "fetch", "--quiet", "https://github.com/ambervdberg/bd-lite.git", "+main:refs/public/main",
        ])
        self.assertEqual(run.call_args_list[1].args[0], ["git", "rev-parse", "refs/public/main"])
        self.assertEqual(run.call_args_list[2].args[0], ["git", "show", "refs/public/main:pyproject.toml"])

    def test_public_main_is_none_when_git_fails(self):
        ok = subprocess.CompletedProcess([], 0, stdout="abc\n")
        for effects in (
            [subprocess.CompletedProcess([], 1)],
            [subprocess.TimeoutExpired("git", 30)],
            [OSError("git missing")],
            [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1), ok],
            [subprocess.CompletedProcess([], 0), ok, subprocess.CompletedProcess([], 0, stdout="no version")],
        ):
            with self.subTest(effects=effects), mock.patch("sys.stdout", new_callable=io.StringIO) as stdout:
                self.assertIsNone(wiki_server.public_main(mock.Mock(side_effect=effects)))
                self.assertIn("public main fetch failed", stdout.getvalue())

    def test_new_public_commit_rebuilds_with_its_release(self):
        state = wiki_server.BuildState()
        rebuild = mock.Mock(return_value=True)
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            built = wiki_server.check_for_release(state, "/base/", "old", lambda: ("new", "1.0.0"), None, rebuild)
        self.assertEqual(built, "new")
        rebuild.assert_called_once_with(state, "/base/", "new", release="1.0.0")

    def test_same_commit_does_not_rebuild(self):
        rebuild = mock.Mock()
        state = wiki_server.BuildState()
        self.assertEqual(
            wiki_server.check_for_release(state, "/base/", "abc", lambda: ("abc", "1.0.0"), None, rebuild), "abc",
        )
        rebuild.assert_not_called()

    def test_failed_build_retries_on_next_check(self):
        state = wiki_server.BuildState()
        rebuild = mock.Mock(side_effect=[False, True])
        source = mock.Mock(return_value=("new", "1.0.0"))
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            built = wiki_server.check_for_release(state, "/base/", "old", source, None, rebuild)
            self.assertEqual(built, "old")
            built = wiki_server.check_for_release(state, "/base/", built, source, None, rebuild)
        self.assertEqual(built, "new")
        self.assertEqual(rebuild.call_args_list, [mock.call(state, "/base/", "new", release="1.0.0")] * 2)

    def test_failed_fetch_keeps_last_site(self):
        state = wiki_server.BuildState()
        state.set("ready")
        rebuild, fallback = mock.Mock(), mock.Mock(return_value="v0.9.0")
        self.assertEqual(wiki_server.check_for_release(state, "/base/", "abc", lambda: None, fallback, rebuild), "abc")
        self.assertEqual(state.status, "ready")
        rebuild.assert_not_called()
        fallback.assert_not_called()

    def test_failed_fetch_without_a_site_builds_newest_local_tag(self):
        state = wiki_server.BuildState()
        rebuild = mock.Mock(return_value=True)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as stdout:
            built = wiki_server.check_for_release(state, "/base/", None, lambda: None, lambda: "v0.9.0", rebuild)
        self.assertEqual(built, "v0.9.0")
        rebuild.assert_called_once_with(state, "/base/", "v0.9.0")
        self.assertIn("wiki release v0.9.0", stdout.getvalue())

    def test_failed_fetch_without_site_or_tag_sets_failed(self):
        state = wiki_server.BuildState()
        rebuild = mock.Mock()
        self.assertIsNone(wiki_server.check_for_release(state, "/base/", None, lambda: None, lambda: None, rebuild))
        self.assertEqual(state.status, "failed")
        rebuild.assert_not_called()

    def test_watch_checks_until_stopped_and_remembers_built_tag(self):
        state = wiki_server.BuildState()
        stop = threading.Event()

        def check(state, base, built):
            if built == "v0.10.0":
                stop.set()
            return "v0.10.0"

        with mock.patch.object(wiki_server, "check_for_release", side_effect=check) as check_release:
            wiki_server.watch(state, "/base/", interval=0, stop=stop)
        self.assertEqual(check_release.call_args_list, [
            mock.call(state, "/base/", None),
            mock.call(state, "/base/", "v0.10.0"),
        ])


if __name__ == "__main__":
    unittest.main()
