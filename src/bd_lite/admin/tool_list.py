"""The setup list of AI tools to connect."""

import os
import shutil
import sys
import textwrap
from contextlib import contextmanager

from ..client import console


@contextmanager
def terminal_codes(platform: str):
    if platform != "win32":
        yield os.environ.get("TERM", "dumb") not in ("", "dumb")
        return
    import ctypes
    from ctypes import wintypes

    kernel = None
    handle = None
    old = wintypes.DWORD()
    enabled = False
    try:
        kernel = ctypes.windll.kernel32
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = kernel.GetStdHandle(-11)
        enabled = bool(kernel.GetConsoleMode(handle, ctypes.byref(old))
                       and kernel.SetConsoleMode(handle, old.value | 4))
    except (AttributeError, OSError):
        pass
    try:
        yield enabled
    finally:
        if enabled:
            kernel.SetConsoleMode(handle, old.value)


def choose(names, on: set[str], read_key, *, platform: str = sys.platform,
           width=None, write=None) -> set[str]:
    write = write or console.out
    width = width or (lambda: shutil.get_terminal_size().columns)
    chosen = set(on)
    current = 0

    def draw() -> int:
        columns = max(1, width() - 1)
        lines = ["Which AI tools do you want to use with bd-lite?"]
        lines += [("> " if index == current else "  ") + f"[{'x' if name in chosen else ' '}] {name}"
                  for index, name in enumerate(names)]
        lines += ["Space to switch on or off, Enter to continue"]
        rows = [row for line in lines for row in textwrap.wrap(line, columns, replace_whitespace=False,
                                                              drop_whitespace=False)]
        write("\n".join(rows) + "\n")
        return len(rows)

    if not names:
        return chosen
    with terminal_codes(platform) as escapes:
        rows = draw()
        while True:
            key = read_key()
            if key == "enter":
                write("\n")
                return chosen
            previous = current
            if key == "up":
                current = max(0, current - 1)
            elif key == "down":
                current = min(len(names) - 1, current + 1)
            elif key == "space":
                name = names[current]
                if name in chosen:
                    chosen.remove(name)
                else:
                    chosen.add(name)
            if key != "space" and current == previous:
                continue
            if escapes:
                write(f"\x1b[{rows}A\r\x1b[J")
            rows = draw()
