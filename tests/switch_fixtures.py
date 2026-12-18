"""A stand-in for the real bd and a bd-lite server on a free port, shared by the switch tests."""

import json
import socket
import subprocess
import threading
from pathlib import Path
from unittest import mock

from helpers import TempHomeCase
from bd_lite.admin import switch
from bd_lite.client.api import Api
from bd_lite.server import serve
from bd_lite.server.db import Db


AT = "2026-10-01T10:00:00Z"
EXPORT = "\n".join(json.dumps(record) for record in [
    {"_type": "issue", "id": "al-1", "title": "Plain", "status": "open", "priority": 2, "issue_type": "task",
     "created_at": AT, "updated_at": AT, "labels": ["team"]},
    {"_type": "issue", "id": "al-wisp-2", "title": "Signal", "status": "open", "priority": 2, "issue_type": "signal",
     "ephemeral": True, "created_at": AT, "updated_at": AT,
     "dependencies": [{"issue_id": "al-wisp-2", "depends_on_id": "al-1", "type": "discovered-from",
                       "created_at": AT, "created_by": "Claude", "metadata": "{}"}]},
]) + "\n"
EVENTS = json.dumps({"seq": 1, "ts": AT, "op": "create", "issue_id": "al-1", "actor": "Claude",
                     "issue": {"id": "al-1", "title": "Plain", "status": "open", "priority": 2,
                               "issue_type": "task"}}) + "\n"


def answers(repo):
    prefix = repo[:2] + "-"
    return {(repo, "export --all"): (0, EXPORT.replace("al-", prefix), ""),
            (repo, "events export"): (0, EVENTS.replace("al-", prefix), "")}


class FakeBd:
    """Answers like bd by repo folder and the first two args, and keeps each call with its stdin.

    `bd config get issue_prefix` answers the first two letters of the folder name, so repo `alpha` has prefix `al`.
    Other config keys answer empty. Like beads, `export --all` answers the lines `import -` took, unless an answer
    is given for it.
    """

    def __init__(self, answers=None):
        self.answers = dict(answers or {})
        self.calls = []
        self.imported: dict[str, dict] = {}

    def __call__(self, args, cwd, input_text=None, timeout=None):
        repo = Path(cwd).name
        self.calls.append((repo, list(args), input_text))
        key = " ".join(args[:2])
        answer = self.answers.get((repo, key))
        if isinstance(answer, list):
            # A list answers in turn, its last item for each call after. None acts like bd.
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        if answer is not None:
            code, out, err = answer
        elif key == "config get":
            code, out, err = 0, (repo[:2] + "\n") if args[2:3] == ["issue_prefix"] else "", ""
        elif key == "dolt remote":
            code, out, err = 0, "origin https://example.invalid/repo.git\n", ""
        elif key == "import -":
            for line in (input_text or "").split("\n"):
                if not line:
                    continue
                record = json.loads(line)
                self.imported.setdefault(repo, {})[record.get("id") or record.get("key")] = line
            # What `bd import - --json` prints when it skipped no row.
            code, out, err = 0, "{}\n", ""
        elif key == "export --all":
            code, out, err = 0, "".join(line + "\n" for line in self.imported.get(repo, {}).values()), ""
        else:
            code, out, err = 0, "", ""
        return subprocess.CompletedProcess(args, code, out, err)

    def verbs(self, repo):
        return [" ".join(args[:2]) for name, args, _ in self.calls if name == repo]


def make_repos(root: Path, *names: str) -> Path:
    for name in names:
        (root / name / ".beads").mkdir(parents=True)
        (root / name / ".beads" / "metadata.json").write_text("{}", encoding="utf-8")
    return root


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ServerCase(TempHomeCase):
    """A real bd-lite server on a free port, with the client config and mode file in a temp folder."""

    def setUp(self):
        super().setUp()
        # No test waits for other clients' mode caches.
        wait = mock.patch.object(switch, "CACHE_WAIT", 0)
        wait.start()
        self.addCleanup(wait.stop)
        self.root = self.tmp
        (self.root / "server").mkdir()
        (self.root / "client").mkdir()
        db = Db(self.root / "server" / "tracker.db")
        server = serve.make_server(db, "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(db.close)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.api = Api(f"http://127.0.0.1:{server.server_address[1]}")
        self.repos = make_repos(self.root / "repos", "alpha", "beta")
        self.progress_file = self.root / "client" / "switch.json"

    def seed(self, name, prefix, issues):
        self.api.post("/api/admin/repos", {"name": name, "prefix": prefix})
        self.api.post("/api/admin/writable", {"writable": True})
        self.api.post(f"/api/r/{name}/create", {"actor": "test", "owner": "", "issues": issues})

    def writable(self):
        return self.api.get("/api/health")["writable"]

    def repo_states(self):
        return [(entry["name"], entry["state"]) for entry in
                json.loads(self.progress_file.read_text(encoding="utf-8"))["repos"]]
