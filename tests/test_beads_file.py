import unittest

import golden_steps

from bd_lite.client.beads_file import BeadsFileError, parse_beads_file


class BeadsFileTest(unittest.TestCase):
    def test_golden_body_matches_what_bd_stored(self):
        bead, = parse_beads_file(golden_steps.FILES["in/body1.md"])
        self.assertEqual(bead, {"title": "First task", "priority": "1", "issue_type": "feature",
                                "description": "Line one of the description.\n\n- a list item",
                                "acceptance_criteria": "- it works"})

    def test_several_beads_labels_and_deps(self):
        text = "## One\n### Labels\nhuman, area:ui\n### Dependencies\nblocks:gx-1, discovered-from:gx-2\n## Two\nIntro text\n"
        one, two = parse_beads_file(text)
        self.assertEqual((one["labels"], one["deps"]), (["human", "area:ui"], ["blocks:gx-1", "discovered-from:gx-2"]))
        self.assertEqual(two, {"title": "Two", "description": "Intro text"})

    def test_crlf_and_bom_files(self):
        text = "﻿## First task\r\n### Priority\r\n1\r\n### Description\r\nLine one.\r\n\r\n- item\r\n"
        bead, = parse_beads_file(text)
        self.assertEqual(bead, {"title": "First task", "priority": "1", "description": "Line one.\n\n- item"})

    def test_unknown_section_stays_in_the_description(self):
        # bd 1.3.1 drops unknown sections, bd-lite keeps them so no text is lost.
        bead, = parse_beads_file("## T\n### Description\nBody\n### Context\nWhy it matters\n")
        self.assertEqual(bead["description"], "Body\n\n### Context\nWhy it matters")

    def test_intro_and_description_section_are_joined(self):
        bead, = parse_beads_file("## T\nIntro\n### Description\nBody\n")
        self.assertEqual(bead["description"], "Intro\n\nBody")

    def test_text_before_the_first_title_is_an_error(self):
        with self.assertRaisesRegex(BeadsFileError, "text before the first ## title: Stray note"):
            parse_beads_file("\n  \nStray note\nmore\n## T\n")

    def test_blank_lines_before_the_first_title_are_fine(self):
        self.assertEqual(parse_beads_file("\n\n## T\n"), [{"title": "T"}])

    def test_empty_known_section_sets_no_key(self):
        self.assertEqual(parse_beads_file("## T\n### Priority\n### Labels\n\n### Description\nBody\n"),
                         [{"title": "T", "description": "Body"}])

    def test_no_heading_is_an_error(self):
        with self.assertRaisesRegex(BeadsFileError, "no issues found"):
            parse_beads_file("just text\n")
