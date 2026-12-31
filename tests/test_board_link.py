"""The board login link: the token swap into an HttpOnly cookie, the cookie as a token, and `bd-lite board`."""

import argparse
import http.client
import io
import subprocess
import sys
import threading
from unittest import mock

from helpers import DbCase, TempHomeCase

from bd_lite.admin import board_link, cli
from bd_lite.proc import NO_WINDOW
from bd_lite.client import settings
from bd_lite.server import auth, serve, writes

TOKEN = "s3cret-token"


class CookieTokenTest(TempHomeCase):
    def test_the_board_cookie_counts_as_the_token(self):
        self.assertEqual(auth.presented_token({"Cookie": f"theme=dark; bd_lite_token={TOKEN}"}), TOKEN)
        self.assertTrue(auth.token_ok(TOKEN, {"Cookie": f"bd_lite_token={TOKEN}"}))
        self.assertFalse(auth.token_ok(TOKEN, {"Cookie": "bd_lite_token=wrong"}))
        self.assertFalse(auth.token_ok(TOKEN, {"Cookie": "other=1"}))

    def test_a_bearer_header_wins_over_the_cookie(self):
        headers = {"Authorization": "Bearer wrong", "Cookie": f"bd_lite_token={TOKEN}"}
        self.assertFalse(auth.token_ok(TOKEN, headers))

    def test_a_broken_cookie_header_is_no_token(self):
        self.assertEqual(auth.presented_token({"Cookie": 'bd_lite_token="unclosed'}), "")

    def test_cookie_header_is_http_only_strict_and_for_the_whole_site(self):
        header = auth.cookie_header(TOKEN)
        self.assertTrue(header.startswith(f"bd_lite_token={TOKEN}; "), header)
        for part in ("HttpOnly", "SameSite=Strict", "Path=/", f"Max-Age={365 * 86400}"):
            self.assertIn(part, header)

    def test_cookie_header_round_trips_a_token_with_odd_characters(self):
        odd = 'a;b "c"'
        self.assertEqual(auth.presented_token({"Cookie": auth.cookie_header(odd).split("; HttpOnly")[0]}), odd)


class BoardLoginTest(DbCase):
    def setUp(self):
        super().setUp()
        self.db.write(lambda c: writes.set_board_on(c, True))

    def api(self, token: str = TOKEN):
        server = serve.make_server(self.db, "127.0.0.1", 0, token)
        self.addCleanup(server.server_close)
        return server.api

    def test_right_token_sets_the_cookie_and_keeps_the_repo(self):
        response = self.api().handle("GET", "/board/login", {"token": [TOKEN], "repo": ["demo app"]}, {}, b"")
        self.assertEqual(response.status, 303)
        self.assertEqual(response.headers["Location"], "/board?repo=demo+app")
        self.assertEqual(response.headers["Set-Cookie"], auth.cookie_header(TOKEN))
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")

    def test_empty_repo_stays_all_repos_and_no_repo_stays_out(self):
        api = self.api()
        self.assertEqual(api.handle("GET", "/board/login", {"token": [TOKEN], "repo": [""]}, {}, b"")
                         .headers["Location"], "/board?repo=")
        self.assertEqual(api.handle("GET", "/board/login", {"token": [TOKEN]}, {}, b"").headers["Location"], "/board")

    def test_wrong_or_missing_token_is_401_with_no_cookie(self):
        api = self.api()
        for query in ({"token": ["wrong"]}, {}):
            response = api.handle("GET", "/board/login", query, {}, b"")
            self.assertEqual((response.status, response.content_type), (401, "text/html; charset=utf-8"))
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertIn(b"bd-lite board", response.body)

    def test_board_without_the_cookie_is_a_401_page_and_with_it_the_board(self):
        api = self.api()
        refused = api.handle("GET", "/board", {}, {}, b"")
        self.assertEqual((refused.status, refused.content_type), (401, "text/html; charset=utf-8"))
        self.assertIn(b"bd-lite board", refused.body)
        board = api.handle("GET", "/board", {}, {"Cookie": f"bd_lite_token={TOKEN}"}, b"")
        self.assertEqual((board.status, board.content_type), (200, "text/html; charset=utf-8"))

    def test_the_cookie_reads_and_writes_for_the_board(self):
        api = self.api()
        cookie = {"Cookie": f"bd_lite_token={TOKEN}"}
        self.assertEqual(api.handle("GET", "/api/repos", {}, cookie, b"").status, 200)
        write = api.handle("POST", "/api/r/repo/create", {}, {**cookie, "X-BD-Lite": "1"},
                           b'{"actor": "board", "issues": [{"title": "From the board"}]}')
        self.assertEqual(write.status, 200, write.body)

    def test_without_a_server_token_the_link_only_redirects(self):
        response = self.api("").handle("GET", "/board/login", {"repo": ["demo"]}, {}, b"")
        self.assertEqual((response.status, response.headers["Location"]), (303, "/board?repo=demo"))
        self.assertNotIn("Set-Cookie", response.headers)

    def test_live_login_then_board_with_the_cookie(self):
        server = serve.make_server(self.db, "127.0.0.1", 0, TOKEN)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", f"/board/login?token={TOKEN}&repo=repo")
        login = connection.getresponse()
        login.read()
        self.assertEqual((login.status, login.getheader("Location")), (303, "/board?repo=repo"))
        cookie = login.getheader("Set-Cookie").split(";")[0]
        connection.request("GET", "/board?repo=repo", headers={"Cookie": cookie})
        board = connection.getresponse()
        self.assertEqual(board.status, 200)
        self.assertIn(b"<html", board.read())


class BoardUrlTest(TempHomeCase):
    def test_links_with_and_without_a_token(self):
        base = "http://127.0.0.1:8790/"
        self.assertEqual(board_link.board_url(base, "", "demo"), "http://127.0.0.1:8790/board?repo=demo")
        self.assertEqual(board_link.board_url(base, "", ""), "http://127.0.0.1:8790/board?repo=")
        self.assertEqual(board_link.board_url(base, "", None), "http://127.0.0.1:8790/board")
        self.assertEqual(board_link.board_url(base, "t k", "my repo"),
                         "http://127.0.0.1:8790/board/login?token=t+k&repo=my+repo")
        self.assertEqual(board_link.board_url(base, "tk", None), "http://127.0.0.1:8790/board/login?token=tk")

    def test_chosen_repo_from_flags_then_the_folder(self):
        folder = self.tmp / "myrepo"
        (folder / "sub").mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True, creationflags=NO_WINDOW)
        args = argparse.Namespace(all=False, repo=None)
        self.assertEqual(board_link.chosen_repo(args, folder / "sub"), "myrepo")
        self.assertIsNone(board_link.chosen_repo(args, self.tmp))
        self.assertEqual(board_link.chosen_repo(argparse.Namespace(all=False, repo="other"), folder), "other")
        self.assertEqual(board_link.chosen_repo(argparse.Namespace(all=True, repo=None), folder), "")

    def test_shared_helper_limits_repo_roots_to_the_temp_home(self):
        from bd_lite.client import repo

        self.assertIsNone(repo.find_root(self.tmp))
        folder = self.tmp / "x"
        (folder / ".git").mkdir(parents=True)
        self.assertEqual(repo.find_root(folder), folder)


class BoardCommandTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(board_link, "Api", autospec=True)
        self.api = patch.start().return_value
        self.addCleanup(patch.stop)
        home = settings.config_home()
        home.mkdir(parents=True)
        (home / "config.json").write_text('{"server_url": "http://127.0.0.1:8799", "token": "tk"}', encoding="utf-8")

    def run_cli(self, *args):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(sys, "stdout", out):
            code = cli.main(["board", *args])
        out.flush()
        return out.buffer.getvalue().decode("utf-8"), code

    def test_start_prints_without_opening(self):
        with mock.patch.object(board_link, "has_desktop", return_value=True), \
                mock.patch.object(board_link.webbrowser, "open") as opened:
            out, code = self.run_cli("start", "--repo", "demo")
        self.assertEqual((code, out), (0, "http://127.0.0.1:8799/board/login?token=tk&repo=demo\n"))
        opened.assert_not_called()

    def test_start_posts_on_before_printing(self):
        self.api.post.side_effect = lambda *args: self.assertEqual(opened.call_count, 0)
        with mock.patch.object(board_link.webbrowser, "open") as opened:
            out, code = self.run_cli("start")
        self.api.post.assert_called_once_with("/api/admin/board", {"board": True})
        self.assertEqual(code, 0)
        self.assertIn("/board/login?token=tk", out)
        opened.assert_not_called()

    def test_stop_posts_off(self):
        with mock.patch.object(board_link.webbrowser, "open") as opened:
            self.assertEqual(self.run_cli("stop"), ("Board off.\n  Start it:          bd-lite board start\n"
                                                    "  Start and open it: bd-lite board start --open\n", 0))
        self.api.post.assert_called_once_with("/api/admin/board", {"board": False})
        opened.assert_not_called()

    def test_plain_board_shows_state_without_opening(self):
        for on in (True, False):
            self.api.get.return_value = {"board": on}
            with mock.patch.object(board_link.webbrowser, "open") as opened:
                out, code = self.run_cli("--repo", "demo")
            self.assertEqual(code, 0)
            self.assertEqual(out, "Board: on\nBoard on startup: off\nhttp://127.0.0.1:8799/board/login?token=tk&repo=demo\n" if on
                             else "Board: off\nBoard on startup: off\nTurn it on with: bd-lite board start\n")
            opened.assert_not_called()
        self.api.get.assert_called_with("/api/settings")
        self.api.post.assert_not_called()

    def test_board_open_prints_and_opens_the_same_address(self):
        self.api.get.return_value = {"board": True, "board_startup": True}
        with mock.patch.object(board_link, "has_desktop", return_value=True), \
                mock.patch.object(board_link.repo, "find_root", return_value=None):
            for flags, address in (
                ((), "http://127.0.0.1:8799/board/login?token=tk"),
                (("--repo", "demo"), "http://127.0.0.1:8799/board/login?token=tk&repo=demo"),
                (("--all",), "http://127.0.0.1:8799/board/login?token=tk&repo="),
                (("--base", "https://box.example"), "https://box.example/board/login?token=tk"),
            ):
                with self.subTest(flags=flags), mock.patch.object(board_link.webbrowser, "open") as opened:
                    self.assertEqual(self.run_cli("--open", *flags), self.run_cli(*flags))
                    opened.assert_called_once_with(address)
        self.api.post.assert_not_called()

    def test_board_open_when_off_or_headless_only_prints(self):
        for on, desktop in ((False, True), (True, False)):
            self.api.get.return_value = {"board": on}
            with self.subTest(on=on, desktop=desktop), \
                    mock.patch.object(board_link, "has_desktop", return_value=desktop), \
                    mock.patch.object(board_link.webbrowser, "open") as opened:
                self.assertEqual(self.run_cli("--open", "--repo", "demo"), self.run_cli("--repo", "demo"))
                opened.assert_not_called()
        self.api.post.assert_not_called()

    def test_open_before_start_survives_subparser_defaults(self):
        with mock.patch.object(board_link, "has_desktop", return_value=True), \
                mock.patch.object(board_link.webbrowser, "open") as opened:
            url = "http://127.0.0.1:8799/board/login?token=tk&repo=demo"
            self.assertEqual(self.run_cli("--open", "start", "--repo", "demo"), (url + "\n", 0))
            opened.assert_called_once_with(url)

    def test_unreachable_and_api_errors(self):
        for error, expected, code in (
            (board_link.Unreachable("http://127.0.0.1:8799"),
             "bd-lite server not reachable at http://127.0.0.1:8799\n", 1),
            (board_link.ApiError(403, "refused", 3, [], None), "Error: refused\n", 3),
        ):
            self.api.post.side_effect = error
            with mock.patch.object(board_link.console, "err") as err, \
                    mock.patch.object(board_link.webbrowser, "open") as opened:
                self.assertEqual(self.run_cli("start"), ("", code))
            err.assert_called_once_with(expected)
            opened.assert_not_called()

    def test_base_replaces_the_server_url(self):
        out, _ = self.run_cli("start", "--all", "--base", "https://box.tail1.ts.net:2443")
        self.assertEqual(out, "https://box.tail1.ts.net:2443/board/login?token=tk&repo=\n")

    def test_opens_the_browser_on_a_desktop(self):
        with mock.patch.object(board_link, "has_desktop", return_value=True), \
                mock.patch.object(board_link.webbrowser, "open", return_value=True) as opened:
            out, code = self.run_cli("start", "--repo", "demo", "--open")
        self.api.post.assert_called_once_with("/api/admin/board", {"board": True})
        opened.assert_called_once_with("http://127.0.0.1:8799/board/login?token=tk&repo=demo")
        self.assertEqual((code, out), (0, "http://127.0.0.1:8799/board/login?token=tk&repo=demo\n"))

    def test_open_prints_when_no_browser_opens(self):
        with mock.patch.object(board_link, "has_desktop", return_value=True), \
                mock.patch.object(board_link.webbrowser, "open", return_value=False):
            self.assertEqual(self.run_cli("start", "--repo", "demo", "--open")[0], "http://127.0.0.1:8799/board/login?token=tk&repo=demo\n")

    def test_open_without_a_desktop_only_prints(self):
        with mock.patch.object(board_link, "has_desktop", return_value=False), \
                mock.patch.object(board_link.webbrowser, "open") as opened:
            self.assertIn("/board/login", self.run_cli("start", "--repo", "demo", "--open")[0])
        opened.assert_not_called()

    def test_startup_on_posts_and_prints(self):
        self.assertEqual(self.run_cli("startup", "on"), ("Board on startup: on\n", 0))
        self.api.post.assert_called_once_with("/api/admin/board-startup", {"startup": True})

    def test_startup_off_posts_and_prints(self):
        self.assertEqual(self.run_cli("startup", "off"), ("Board on startup: off\n  Start it:          bd-lite board start\n"
                                                           "  Start and open it: bd-lite board start --open\n", 0))
        self.api.post.assert_called_once_with("/api/admin/board-startup", {"startup": False})

    def test_plain_board_shows_startup_on(self):
        self.api.get.return_value = {"board": False, "board_startup": True}
        self.assertEqual(self.run_cli(), ("Board: off\nBoard on startup: on\nTurn it on with: bd-lite board start\n", 0))

    def test_removed_print_flag_is_rejected(self):
        for args in (("--print",), ("start", "--print")):
            with self.assertRaises(SystemExit) as error, mock.patch.object(sys, "stderr", io.StringIO()):
                self.run_cli(*args)
            self.assertEqual(error.exception.code, 2)

    def test_repo_and_all_do_not_mix(self):
        with self.assertRaises(SystemExit), mock.patch.object(sys, "stderr", io.StringIO()):
            self.run_cli("start", "--repo", "demo", "--all")

    def test_has_desktop_on_linux_needs_a_display(self):
        with mock.patch.object(board_link.sys, "platform", "linux"):
            with mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
                self.assertFalse(board_link.has_desktop())
            with mock.patch.dict("os.environ", {"DISPLAY": ":0"}):
                self.assertTrue(board_link.has_desktop())
