"""Read terminal keys without buffering input intended for the next question."""

import os
import select
import sys
from contextlib import contextmanager


def _windows_key() -> str:
    import msvcrt

    key = msvcrt.getwch()
    if key in ("\x00", "\xe0"):
        return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "other")
    if key == "\x03":
        raise KeyboardInterrupt
    if key == "\x1a":
        raise EOFError
    return {" ": "space", "\r": "enter", "\n": "enter"}.get(key, "other")


def _posix_key(fd: int) -> str:
    def read() -> bytes:
        key = os.read(fd, 1)
        if key in (b"", b"\x04"):
            raise EOFError
        if key == b"\x03":
            raise KeyboardInterrupt
        return key

    key = read()
    if key != b"\x1b":
        return {b" ": "space", b"\r": "enter", b"\n": "enter"}.get(key, "other")
    if not select.select([fd], [], [], 0.05)[0]:
        return "other"
    prefix = read()
    if prefix not in (b"[", b"O"):
        return "other"
    while select.select([fd], [], [], 0.05)[0]:
        char = read()
        if b"@" <= char <= b"~":
            return {b"A": "up", b"B": "down"}.get(char, "other")
    return "other"


@contextmanager
def key_reader(platform: str):
    if platform == "win32":
        yield _windows_key
        return
    import termios
    import tty

    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd, when=termios.TCSANOW)
        yield lambda: _posix_key(fd)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
