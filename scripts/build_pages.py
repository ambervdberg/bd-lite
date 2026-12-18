"""Build the public wiki without publishing it."""

import argparse
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.wiki_server import WIKI, build_site  # noqa: E402

PAGES_URL = "https://ambervdberg.github.io/bd-lite/"


def main(argv: list[str] | None = None, build=build_site) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="Output folder on the same filesystem as wiki/")
    out = parser.parse_args(argv).out.resolve()
    url = urlsplit(PAGES_URL)
    ok, reason = build(WIKI, url.path, out, site=f"{url.scheme}://{url.netloc}")
    if not ok:
        print(reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
