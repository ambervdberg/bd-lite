import json
import unittest
from pathlib import Path

import golden_steps

GOLDEN = Path(__file__).parent / "golden"


class GoldenFixturesTest(unittest.TestCase):
    def test_every_step_has_its_three_files(self):
        for step in golden_steps.STEPS:
            for suffix in (".out", ".err", ".exit"):
                self.assertTrue((GOLDEN / f"{step.name}{suffix}").exists(), f"{step.name}{suffix}")

    def test_every_capture_was_recorded(self):
        ids = json.loads((GOLDEN / "ids.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(ids), sorted(s.capture for s in golden_steps.STEPS if s.capture))

    def test_capture_id_reads_silent_text_and_json(self):
        self.assertEqual(golden_steps.capture_id("gx-4id\n"), "gx-4id")
        self.assertEqual(golden_steps.capture_id('{\n  "created_at": "x",\n  "id": "gx-wisp-1hr"\n}'), "gx-wisp-1hr")
        self.assertEqual(golden_steps.capture_id("✓ Created issue: gx-4id.1 — Child"), "gx-4id.1")

    def test_fill_replaces_names(self):
        self.assertEqual(golden_steps.fill(("show", "{first}", "-n", "0"), {"first": "gx-b8i"}), ["show", "gx-b8i", "-n", "0"])
