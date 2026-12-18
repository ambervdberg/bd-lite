"""The `/board` page: reads its asset files and inlines them, so the page needs no second request and no CDN.

The files are read on each request. They are small, and an edit shows on the next reload with no server restart.
"""

import json
import logging
import os
from pathlib import Path

from bd_lite.server import paths

ASSETS = Path(__file__).parent / "board_assets"


def frame_ancestors() -> list[str]:
    """Additional origins allowed to frame the board alongside itself."""
    return os.environ.get("BD_LITE_FRAME_ANCESTORS", "").split()


def csp_header(origins: list[str]) -> str:
    return "frame-ancestors " + " ".join(["'self'", *origins])


def custom_css() -> str:
    """The user's `board-custom.css` from the server home, or "" when it is absent or unreadable."""
    path = paths.server_home() / "board-custom.css"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as error:
        logging.getLogger("bd_lite.server").warning("board-custom.css skipped: %s", error)
        return ""
    # "<\/" keeps a stray "</style>" from closing the inline style block.
    return "\n" + text.replace("</", "<\\/")


def render(origins: list[str]) -> str:
    """The page HTML with its CSS and JS inlined and `origins` as the parents it takes a theme message from."""
    page = (ASSETS / "page.html").read_text(encoding="utf-8")
    page = page.replace("/*CSS*/", (ASSETS / "board.css").read_text(encoding="utf-8"))
    page = page.replace("/*MARKDOWN*/", (ASSETS / "markdown.js").read_text(encoding="utf-8"))
    page = page.replace("/*JS*/", (ASSETS / "board.js").read_text(encoding="utf-8"))
    page = page.replace("/*ATTACHMENTS*/", (ASSETS / "attachments.js").read_text(encoding="utf-8"))
    page = page.replace("/*DRAG*/", (ASSETS / "drag.js").read_text(encoding="utf-8"))
    # Last, since the marker sits in board.js, which the lines above put in. "<\/" keeps a "</script>" in an origin
    # from closing the inline script.
    page = page.replace("/*PARENTS*/[]", json.dumps(origins).replace("</", "<\\/"))
    # After every marker swap, so a marker-like comment in the user's file is never replaced. The page has one style block.
    return page.replace("</style>", custom_css() + "</style>", 1)
