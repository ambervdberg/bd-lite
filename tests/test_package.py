import os
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

import bd_lite
from bd_lite import proc


class PackageTest(unittest.TestCase):
    def test_version_is_set(self):
        self.assertRegex(bd_lite.VERSION, r"^\d+\.\d+\.\d+(\+g[0-9a-f]{7}|\+dev)?$")

    def test_no_window_is_an_int(self):
        self.assertIsInstance(proc.NO_WINDOW, int)

    def test_pyproject_scripts_point_at_main_functions(self):
        text = (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        for line in ('bd = "bd_lite.client.main:main"', 'bd-lite = "bd_lite.admin.cli:main"',
                     'bd-lite-server = "bd_lite.server.serve:main"'):
            self.assertIn(line, text)

    def test_python_is_new_enough(self):
        out = subprocess.run([sys.executable, "-c", "import sys; print(sys.version_info >= (3, 14))"],
                             capture_output=True, text=True, creationflags=proc.NO_WINDOW)
        self.assertEqual(out.stdout.strip(), "True")

    def test_client_start_loads_no_urllib_request(self):
        # urllib.request builds an SSL context, about 40 ms per bd call on Windows, and a loopback call needs none.
        code = "import sys, bd_lite.client.commands; print(sorted({'urllib.request'} & set(sys.modules)))"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, creationflags=proc.NO_WINDOW,
                             env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src")})
        self.assertEqual(out.stdout.strip(), "[]", out.stderr)

    def test_public_package_metadata(self):
        project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["readme"], "README.md")
        self.assertEqual(project["authors"], [{"name": "bd-lite contributors"}])
        self.assertEqual(project["urls"], {
            "Homepage": "https://github.com/ambervdberg/bd-lite",
            "Documentation": "https://ambervdberg.github.io/bd-lite/",
            "Changelog": "https://github.com/ambervdberg/bd-lite/blob/main/CHANGELOG.md",
            "Issues": "https://github.com/ambervdberg/bd-lite/issues",
        })
        self.assertEqual(set(project["classifiers"]), {
            "Development Status :: 4 - Beta",
            "Environment :: Console",
            "Intended Audience :: Developers",
            "Operating System :: Microsoft :: Windows",
            "Operating System :: POSIX :: Linux",
            "Operating System :: MacOS",
            "Programming Language :: Python :: 3",
            "Programming Language :: Python :: 3 :: Only",
            "Programming Language :: Python :: 3.14",
            "Topic :: Software Development :: Bug Tracking",
        })
        self.assertFalse(any(value.startswith("License ::") for value in project["classifiers"]))
