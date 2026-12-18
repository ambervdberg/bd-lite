"""The marked bd prime section in a repo's AGENTS.md."""

from helpers import TempHomeCase

from bd_lite import agents_md


class AgentsMdTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "AGENTS.md"

    def test_add_to_a_missing_file_and_remove_deletes_it(self):
        agents_md.add(self.tmp)
        self.assertEqual(self.path.read_text(), agents_md.SECTION)
        self.assertIn("removed", agents_md.remove(self.tmp)[0])
        self.assertFalse(self.path.exists())

    def test_add_keeps_the_file_and_remove_restores_it(self):
        for original in ("# Rules\n\nBe kind.\n", "# Rules\n\nBe kind.", "# Rules\r\n\r\nBe kind.\r\n"):
            with self.subTest(original=original):
                self.path.write_bytes(original.encode())
                agents_md.add(self.tmp)
                text = self.path.read_bytes().decode()
                self.assertTrue(text.startswith(original))
                self.assertTrue(text.endswith(agents_md.SECTION))
                agents_md.remove(self.tmp)
                self.assertEqual(self.path.read_bytes().decode().rstrip(), original.rstrip())

    def test_rerun_adds_no_copy(self):
        self.path.write_text("# Rules\n")
        agents_md.add(self.tmp)
        self.assertIn("already", agents_md.add(self.tmp)[0])
        self.assertEqual(self.path.read_text().count(agents_md.BEGIN), 1)

    def test_an_old_section_is_replaced_in_place(self):
        self.path.write_text(f"top\n{agents_md.BEGIN}\nold text\n{agents_md.END}\nbottom\n")
        agents_md.add(self.tmp)
        self.assertEqual(self.path.read_text(), f"top\n{agents_md.SECTION}bottom\n")

    def test_remove_in_the_middle_keeps_text_around(self):
        self.path.write_text(f"top\n{agents_md.SECTION}bottom\n")
        agents_md.remove(self.tmp)
        self.assertEqual(self.path.read_text(), "top\nbottom\n")

    def test_markers_out_of_order_or_alone_are_not_a_section(self):
        for text in (f"{agents_md.END}\n{agents_md.BEGIN}\n", f"{agents_md.BEGIN}\nno end\n"):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertEqual(agents_md.remove(self.tmp), [])
                self.assertEqual(self.path.read_text(), text)

    def test_remove_without_a_file_does_nothing(self):
        self.assertEqual(agents_md.remove(self.tmp), [])
