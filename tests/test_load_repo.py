import io
import json
import sys
from unittest import mock

from helpers import ClientCase

from bd_lite.admin import cli
from bd_lite.server import paths, writes


def _line(issue_id, title="from backup"):
    return json.dumps({"id": issue_id, "title": title})


class LoadRepoTest(ClientCase):
    def setUp(self):
        super().setUp()
        self.old = self.create()
        self.server.api.db.write(lambda c: writes.add_repo(c, "other", "ot"))
        self.server.api.db.write(lambda c: c.execute(
            "INSERT INTO issues(id, prefix, title, created_at, updated_at) VALUES ('ot-aaa', 'ot', 't', 'now', 'now')"))
        self.server.api.db.write(lambda c: writes.set_writable(c, False))

    def load(self, *lines, args=("--yes",), answer=None, prefix="gx"):
        file = paths.server_home() / "repo.jsonl"
        file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self.run_load(str(file), args=args, answer=answer, prefix=prefix)

    def run_load(self, file, *, args=("--yes",), answer=None, prefix="gx"):
        out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8") for _ in range(2))
        stdin = mock.Mock(isatty=lambda: answer is not None)
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err), \
                mock.patch.object(sys, "stdin", stdin), mock.patch("builtins.input", return_value=answer):
            code = cli.main(["load-repo", "repo", prefix, file, *args])
            out.flush()
            err.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.buffer.getvalue().decode("utf-8")

    def ids(self):
        with self.server.api.db.read() as conn:
            return [row[0] for row in conn.execute("SELECT id FROM issues ORDER BY id")]

    def test_a_good_file_replaces_one_repo_and_sends_the_token(self):
        self.server.api.token = "s3cret"
        paths.token_file().write_text("s3cret\n", encoding="utf-8")
        memory = json.dumps({"_type": "memory", "key": "k", "value": "v"})
        code, out, err = self.load(_line("gx-new"), _line("gx-wisp-abc"), _line("gx-new.1"), memory)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"issues": 3, "memories": 1, "events": 0})
        self.assertEqual(self.ids(), ["gx-new", "gx-new.1", "gx-wisp-abc", "ot-aaa"])

    def test_another_prefix_is_refused_and_named(self):
        code, _, err = self.load(_line("gx-new"), _line("my-shop-abc"))
        self.assertEqual(code, 1)
        self.assertIn("another prefix than gx: my-shop (for example my-shop-abc)", err)
        self.assertEqual(self.ids(), [self.old, "ot-aaa"])

    def test_missing_and_broken_files_are_refused(self):
        code, _, err = self.run_load(str(paths.server_home() / "nope.jsonl"))
        self.assertEqual(code, 1)
        self.assertIn("cannot read", err)
        code, _, err = self.load("not json")
        self.assertEqual(code, 1)
        self.assertIn("is not a beads JSONL file", err)
        self.assertEqual(self.ids(), [self.old, "ot-aaa"])

    def test_it_asks_before_it_replaces(self):
        for answer in ("", "n", None):
            with self.subTest(answer=answer):
                code, out, _ = self.load(_line("gx-new"), args=(), answer=answer)
                self.assertEqual(code, 1 if answer is None else 0)
                self.assertIn("1 items and 0 memories", out)
                self.assertEqual(self.ids(), [self.old, "ot-aaa"])
        self.assertEqual(self.load(_line("gx-new"), args=(), answer="y")[0], 0)
        self.assertEqual(self.ids(), ["gx-new", "ot-aaa"])

    def test_writes_on_is_refused_by_the_server(self):
        self.server.api.db.write(lambda c: writes.set_writable(c, True))
        code, _, err = self.load(_line("gx-new"))
        self.assertEqual(code, 1)
        self.assertIn("writable off", err)
        self.assertEqual(self.ids(), [self.old, "ot-aaa"])
