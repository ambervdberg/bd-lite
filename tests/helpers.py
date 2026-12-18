"""Shared test cases. Each one gets its own temp BD_LITE_HOME and BD_LITE_CONFIG_HOME."""

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock


def agent_homes(home: Path) -> dict[str, str]:
    """Env vars that point the agent tools' config folders into a temp home, never the real ones."""
    return {"CLAUDE_CONFIG_DIR": str(home / ".claude"), "CODEX_HOME": str(home / ".codex"),
            "COPILOT_HOME": str(home / ".copilot")}


class TempHomeCase(unittest.TestCase):
    def setUp(self):
        from bd_lite.client import repo

        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {"BD_LITE_HOME": str(self.tmp / "server"),
                                           "BD_LITE_CONFIG_HOME": str(self.tmp / "client")})
        env.start()
        self.addCleanup(env.stop)
        real_find_root = repo.find_root

        def find_root_inside_tmp(start):
            # A stray .git above the system temp folder must not count as a test repo.
            root = real_find_root(start)
            return root if root and self.tmp in (root, *root.parents) else None

        find_root = mock.patch.object(repo, "find_root", find_root_inside_tmp)
        find_root.start()
        self.addCleanup(find_root.stop)


class DbCase(TempHomeCase):
    """A fresh tracker DB with repo `repo` (prefix gx), writable on."""

    def setUp(self):
        super().setUp()
        from bd_lite.server import paths, writes
        from bd_lite.server.db import Db

        self.db = Db(paths.db_path())
        self.addCleanup(self.db.close)
        self.db.write(lambda c: (writes.add_repo(c, "repo", "gx"), writes.set_writable(c, True)))

    def create(self, **spec) -> str:
        from bd_lite.server import writes

        spec.setdefault("title", "A task")
        return self.db.write(lambda c: writes.create(c, "gx", "Claude", "g@example.com", spec))["id"]


class ServerCase(DbCase):
    """A live bd-lite server on a free port, backed by the DbCase DB."""

    def setUp(self):
        super().setUp()
        from bd_lite.server.serve import make_server

        self.server = make_server(self.db, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, method: str, path: str, body=None, *, header: bool = True) -> tuple[int, object]:
        data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        headers = {"X-BD-Lite": "1"} if header else {}
        request = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=10) as response:
                raw, status, kind = response.read(), response.status, response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            raw, status, kind = error.read(), error.code, error.headers.get("Content-Type", "")
        return status, json.loads(raw) if "json" in kind else raw.decode("utf-8")


class ClientCase(ServerCase):
    """The bd client in a git repo named `repo`, talking to the test server."""

    def setUp(self):
        super().setUp()
        from bd_lite.client import settings
        from bd_lite.client.commands import AGENT_ACTORS
        from bd_lite.proc import NO_WINDOW

        # Agent sessions export actor variables, which would mask the git name fallback tests.
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for variable in ("BEADS_ACTOR", *(variable for variable, _ in AGENT_ACTORS)):
            os.environ.pop(variable, None)

        self.repo_dir = self.tmp / "repo"
        self.repo_dir.mkdir()
        for cmd in (["git", "init", "-q"], ["git", "config", "user.name", "Golden"],
                    ["git", "config", "user.email", "g@example.com"]):
            subprocess.run(cmd, cwd=self.repo_dir, check=True, creationflags=NO_WINDOW)
        home = settings.config_home()
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.json").write_text(json.dumps({"server_url": self.url, "real_bd": ""}), encoding="utf-8")
        settings.write_mode("tracker")

    def bd(self, *args: str, stdin: bytes = b"") -> tuple[str, str, int]:
        from bd_lite.client import main

        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        fake_in = io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
        before = os.getcwd()
        os.chdir(self.repo_dir)
        try:
            with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err), mock.patch.object(sys, "stdin", fake_in):
                code = main.main(list(args))
        finally:
            os.chdir(before)
        out.flush()
        err.flush()
        return out.buffer.getvalue().decode("utf-8"), err.buffer.getvalue().decode("utf-8"), code


class WindowsLocks:
    def __init__(self):
        self.locked = {}

    def lock(self, path, *, delete_sharing=True):
        stat = path.stat()
        self.locked[(stat.st_dev, stat.st_ino)] = delete_sharing

    def sharing(self, path):
        try:
            stat = Path(path).stat()
        except FileNotFoundError:
            return None
        return self.locked.get((stat.st_dev, stat.st_ino))

    @staticmethod
    def denied(path, winerror):
        error = PermissionError(f"File is in use: {path}")
        error.winerror = winerror
        return error

    def patch(self, case):
        import shutil

        unlink, copy, rename = Path.unlink, shutil.copy2, os.rename

        def locked_unlink(path, *args, **kwargs):
            if self.sharing(path) is not None:
                raise self.denied(path, 5)
            return unlink(path, *args, **kwargs)

        def locked_copy(source, target, *args, **kwargs):
            if self.sharing(target) is not None:
                raise self.denied(target, 5)
            return copy(source, target, *args, **kwargs)

        def locked_rename(source, target, *args, **kwargs):
            if self.sharing(source) is False:
                raise self.denied(source, 32)
            return rename(source, target, *args, **kwargs)

        for patch in (mock.patch.object(Path, "unlink", locked_unlink),
                      mock.patch.object(shutil, "copy2", locked_copy),
                      mock.patch.object(os, "rename", locked_rename)):
            patch.start()
            case.addCleanup(patch.stop)
