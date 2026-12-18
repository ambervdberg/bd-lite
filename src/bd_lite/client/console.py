"""UTF-8 output whatever the console code page. bd writes UTF-8, and its readers decode it as such."""

import sys


def _write(stream, text: str) -> None:
    if not text or stream is None:
        return
    stream.flush()
    stream.buffer.write(text.encode("utf-8"))
    stream.buffer.flush()


def out(text: str) -> None:
    _write(sys.stdout, text)


def err(text: str) -> None:
    _write(sys.stderr, text)
