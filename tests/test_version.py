import io
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from bd_lite import VERSION
from bd_lite.admin import cli
from bd_lite.server import serve


class VersionTest(unittest.TestCase):
    def test_admin_version_without_required_subcommand(self):
        self.check_version(cli.main)

    def test_server_version(self):
        self.check_version(serve.main)

    def check_version(self, main):
        out = io.StringIO()
        with mock.patch("sys.stdout", out), self.assertRaises(SystemExit) as error:
            main(["--version"])
        self.assertEqual(error.exception.code, 0)
        self.assertEqual(out.getvalue(), f"bd-lite {VERSION}\n")

    def test_version_matches_pyproject(self):
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        self.assertEqual(VERSION.split("+")[0], tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"])


if __name__ == "__main__":
    unittest.main()
