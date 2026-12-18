"""Release step: a recorded beads repo goes to bd-lite and back, and beads exports the same issues.

It needs a real beads bd, so normal test runs skip it when none is found. Run it before a release with
`BD_LITE_REAL_BD=<path to beads bd> uv run python -m pytest tests/test_round_trip.py -v`.
"""

import functools
import json
import subprocess
import unittest
from pathlib import Path

from helpers import TempHomeCase
from round_trip_bd import find_beads_bd, is_bd_lite_client
from switch_fixtures import ServerCase
from bd_lite.admin import switch
from bd_lite.admin.bd_run import run_bd

RECORDED = Path(__file__).parent / "round_trip" / "beads_repo.jsonl"
BEADS_BD = find_beads_bd()


def comparable(export: str) -> list[dict]:
    """The export's records in a fixed order, since beads does not promise a line order."""
    records = [json.loads(line) for line in export.splitlines() if line.strip()]
    return sorted(records, key=lambda record: (record.get("_type", "issue"), record.get("id") or record.get("key")))


class FindBeadsBdTest(TempHomeCase):
    def write(self, name, content: bytes) -> Path:
        path = self.tmp / name
        path.write_bytes(content)
        return path

    def test_a_native_bd_on_path_is_found(self):
        native = self.write("bd", b"\x7fELF native beads")
        self.assertEqual(str(native), find_beads_bd({}, lambda name: str(native)))

    def test_bd_lites_own_client_is_never_taken(self):
        client = self.write("bd", b"#!/usr/bin/python\nfrom bd_lite.client.main import main\n")
        self.assertTrue(is_bd_lite_client(client))
        self.assertIsNone(find_beads_bd({}, lambda name: str(client)))
        self.assertIsNone(find_beads_bd({"BD_LITE_REAL_BD": str(client)}, lambda name: None))

    def test_the_env_var_wins_and_no_bd_is_none(self):
        native = self.write("beads-bd", b"\x7fELF")
        self.assertEqual(str(native), find_beads_bd({"BD_LITE_REAL_BD": str(native)}, lambda name: None))
        self.assertIsNone(find_beads_bd({}, lambda name: None))
        self.assertIsNone(find_beads_bd({"BD_LITE_REAL_BD": str(self.tmp / "missing")}, lambda name: None))

    def test_comparable_ignores_line_order(self):
        lines = RECORDED.read_text(encoding="utf-8").splitlines()
        self.assertEqual(comparable("\n".join(lines)), comparable("\n".join(reversed(lines))))


@unittest.skipUnless(BEADS_BD, "no beads bd found: set BD_LITE_REAL_BD to run the round trip release step")
class RoundTripTest(ServerCase):
    def test_a_beads_repo_goes_to_bd_lite_and_back_unchanged(self):
        bd = functools.partial(run_bd, BEADS_BD)
        repo = self.tmp / "roundtrip"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        self.run_ok(bd(["init", "--prefix", "rt", "--quiet"], repo))
        self.run_ok(bd(["import", "-"], repo, RECORDED.read_text(encoding="utf-8")))
        before = self.run_ok(bd(["export", "--all"], repo))
        self.assertEqual(5, len(comparable(before)))

        for target in ("tracker", "beads"):
            out = []
            code = switch.switch(target, api=self.api, bd=bd, roots=[], repo=repo, sync=False, out=out.append,
                                 hook_home=self.tmp)
            self.assertEqual(0, code, "\n".join(out))
        self.assertEqual({"roundtrip": "beads"}, self.api.get("/api/modes")["repos"])

        after = self.run_ok(bd(["export", "--all"], repo))
        self.assertEqual(comparable(before), comparable(after))

    def run_ok(self, done: subprocess.CompletedProcess) -> str:
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout
