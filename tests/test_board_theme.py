"""Board theming: the token list in wiki/src/content/docs/guides/board-theming.md and board.css agree, and board-custom.css is inlined safely."""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bd_lite.server import board

ROOT = Path(__file__).parent.parent
CSS = (board.ASSETS / "board.css").read_text(encoding="utf-8")
ORIGIN = "http://127.0.0.1:8765"


def render_with(custom: bytes | None) -> str:
    with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"BD_LITE_HOME": home}):
        if custom is not None:
            (Path(home) / "board-custom.css").write_bytes(custom)
        return board.render([ORIGIN])


class TokenDocTest(unittest.TestCase):
    def test_doc_table_lists_exactly_the_root_tokens(self):
        root_block = CSS.splitlines()[0]
        css_tokens = set(re.findall(r"(--[\w-]+):", root_block))
        doc = (ROOT / "wiki" / "src" / "content" / "docs" / "guides" / "board-theming.md").read_text(encoding="utf-8")
        doc_tokens = set(re.findall(r"^\| `(--[\w-]+)` \|", doc, re.M))
        self.assertEqual(doc_tokens, css_tokens)

    def test_data_theme_blocks_set_only_the_color_scheme(self):
        self.assertIn(':root[data-theme="light"]{color-scheme:light}', CSS)
        self.assertIn(':root[data-theme="dark"]{color-scheme:dark}', CSS)
        self.assertNotIn("prefers-color-scheme", CSS)


class CustomCssTest(unittest.TestCase):
    def test_no_file_renders_the_plain_board(self):
        page = render_with(None)
        self.assertIn(CSS + "</style>", page)

    def test_file_rules_land_after_board_css(self):
        page = render_with(b":root{--bg:red}")
        self.assertIn(CSS + "\n:root{--bg:red}</style>", page)

    def test_style_end_tag_in_the_file_stays_inside_the_style_block(self):
        page = render_with(b"a{}</style><script>alert(1)</script>")
        self.assertEqual(page.count("</style>"), 1)
        self.assertIn("<\\/style>", page)

    def test_marker_text_in_the_file_is_not_replaced(self):
        self.assertIn("/*JS*/ /*PARENTS*/[]", render_with(b"/*JS*/ /*PARENTS*/[]"))

    def test_unreadable_file_is_skipped_and_logged(self):
        with self.assertLogs("bd_lite.server", level="WARNING") as logs:
            page = render_with(b"\xff\xfe\x00bad")
        self.assertIn(CSS + "</style>", page)
        self.assertIn("board-custom.css skipped", logs.output[0])


if __name__ == "__main__":
    unittest.main()
