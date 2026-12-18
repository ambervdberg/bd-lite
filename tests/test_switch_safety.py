"""The beads export a switch keeps, and the count checks that stop a switch."""

import json

from helpers import TempHomeCase
from bd_lite.admin import switch_safety


def line(**record):
    return json.dumps({"_type": "issue", **record})


class KeepExportTest(TempHomeCase):
    def test_the_export_lands_in_a_dated_folder_per_repo_in_the_server_home(self):
        folder = switch_safety.keep_beads_export("alpha", ['{"id": "al-1"}'], ['{"seq": 1}'], now=0)
        self.assertEqual(self.tmp / "server" / "switch-backups" / "alpha" / "1970-01-01T00-00-00Z", folder)
        self.assertEqual('{"id": "al-1"}\n', (folder / "issues.jsonl").read_text(encoding="utf-8"))
        self.assertEqual('{"seq": 1}\n', (folder / "events.jsonl").read_text(encoding="utf-8"))


class CountCheckTest(TempHomeCase):
    def test_beads_only_in_dolt_do_not_count_on_the_way_to_beads(self):
        tracker = [line(id="al-1", labels=["a"])]
        beads = [line(id="al-1", labels=["a"]), line(id="al-old", labels=["x", "y"]),
                 json.dumps({"_type": "memory", "key": "k", "value": "v"})]
        switch_safety.check_beads_counts("alpha", tracker, beads)

    def test_a_missing_comment_names_the_repo_and_both_numbers(self):
        tracker = [line(id="al-1", comments=[{"text": "hi"}])]
        with self.assertRaises(switch_safety.CountMismatch) as caught:
            switch_safety.check_beads_counts("alpha", tracker, [line(id="al-1")])
        self.assertEqual("alpha: counts differ after the switch: comments bd-lite 1, beads 0", str(caught.exception))

    def test_events_must_match_the_new_beads_events_on_the_way_to_tracker(self):
        same = [line(id="al-1")]
        switch_safety.check_tracker_counts("alpha", same, same, 2, 2)
        with self.assertRaises(switch_safety.CountMismatch) as caught:
            switch_safety.check_tracker_counts("alpha", same, same, 1, 2)
        self.assertEqual("alpha: events added in bd-lite 1, new beads events 2", str(caught.exception))
