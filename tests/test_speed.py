import json
import os
import subprocess
import sys
import time

from helpers import ClientCase
from speed_data import BEADS, synthetic_export

from bd_lite.proc import NO_WINDOW
from bd_lite.server import jsonl


class SpeedTest(ClientCase):
    def test_list_json_of_502_beads_is_under_half_a_second(self):
        self.db.write(lambda c: jsonl.import_lines(c, "gx", synthetic_export()))
        command = [sys.executable, "-m", "bd_lite.client.main", "list", "--all", "--json", "-n", "0"]
        timings = []
        for _ in range(3):
            start = time.perf_counter()
            result = subprocess.run(command, cwd=self.repo_dir, env=dict(os.environ), capture_output=True,
                                    creationflags=NO_WINDOW)
            timings.append(time.perf_counter() - start)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            self.assertEqual(len(json.loads(result.stdout)), BEADS)
        self.assertLess(min(timings), 0.5, f"timings: {timings}")
