"""The built wheel holds each service file once, so git installs keep working."""

import shutil
import subprocess
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path

from bd_lite import proc

REPO = Path(__file__).parents[1]
SERVICES = REPO / "src" / "bd_lite" / "services"


class WheelTest(unittest.TestCase):
    def test_each_service_file_is_in_wheel_once(self):
        if shutil.which("uv") is None:
            self.skipTest("uv not on PATH")
        out = Path(tempfile.mkdtemp(prefix="bdl-wheel-"))
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        build = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(out), str(REPO)],
                               capture_output=True, text=True, creationflags=proc.NO_WINDOW)
        self.assertEqual(build.returncode, 0, build.stderr)
        (wheel,) = out.glob("*.whl")
        with zipfile.ZipFile(wheel) as zf:
            names = zf.namelist()
        counts = Counter(n for n in names if n.startswith("bd_lite/services/"))
        expected = {f"bd_lite/services/{p.name}" for p in SERVICES.iterdir() if p.is_file()}
        self.assertEqual(set(counts), expected)
        self.assertEqual({n: c for n, c in counts.items() if c > 1}, {})
        # The Claude Code plugin lives in dot folders, which a build could leave out.
        plugin = REPO / "src" / "bd_lite" / "agent_plugin"
        shipped = {"bd_lite/agent_plugin/" + p.relative_to(plugin).as_posix() for p in plugin.rglob("*.json")}
        self.assertEqual(len(shipped), 2)
        self.assertLessEqual(shipped, set(names))
